#!/usr/bin/env python3
"""Convert an exact netlist with layout, connectivity, and LTspice gates."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from run_ltspice import run_simulation
from validation_support import dependency_manifest
from output_lock import OutputBusyError, output_lock


ROOT = Path(__file__).resolve().parents[1]
CONFIG_NAME = ".ltspice-codex-config.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _resolve_path(value: object, base: Path) -> Path:
    path = Path(str(value)).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def _resolve_program(value: object, base: Path) -> str:
    text = str(value or "").strip()
    if not text or ("/" not in text and "\\" not in text and not Path(text).suffix):
        return text or "node"
    return str(_resolve_path(text, base))


ASC_DEPENDENCY_RE = re.compile(
    r"^(?P<prefix>.*?!\s*)(?P<kind>\.(?:include|lib))(?P<space>\s+)"
    r"(?P<token>\"[^\"]+\"|<[^>]+>|\S+)(?P<rest>.*)$",
    re.IGNORECASE,
)


def _dependency_target(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:
        return token[1:-1]
    if len(token) >= 2 and token[0] == "<" and token[-1] == ">":
        return token[1:-1]
    return token


def _dependency_token(path: str, original: str) -> str:
    if original.startswith("<") and original.endswith(">"):
        return f"<{path}>"
    if original.startswith('"') or any(char.isspace() for char in path):
        return f'"{path}"'
    return path


def rewrite_asc_dependency_paths(asc_text: str, net: Path, asc: Path) -> tuple[str, bool]:
    """Make staged NET dependencies resolvable from a top-level ASC.

    Weave emits directive text from the NET verbatim.  When the canonical NET
    lives in ``<circuit>_files`` but the user-facing ASC lives one level above,
    only the relative directive path needs deterministic relocation; no
    schematic coordinates are touched.
    """

    net_parent = net.resolve().parent
    asc_parent = asc.resolve().parent
    changed = False
    lines: list[str] = []
    for line in asc_text.splitlines():
        match = ASC_DEPENDENCY_RE.match(line)
        if not match:
            lines.append(line)
            continue
        requested = _dependency_target(match.group("token"))
        candidate = Path(requested).expanduser()
        if candidate.is_absolute():
            lines.append(line)
            continue
        resolved = (net_parent / candidate).resolve()
        if not resolved.is_file():
            lines.append(line)
            continue
        relative = os.path.relpath(resolved, asc_parent).replace(os.sep, "/")
        replacement = _dependency_token(relative, match.group("token"))
        if replacement != match.group("token"):
            changed = True
            line = (
                f"{match.group('prefix')}{match.group('kind')}{match.group('space')}"
                f"{replacement}{match.group('rest')}"
            )
        lines.append(line)
    return "\n".join(lines) + "\n", changed


def explicit_subcircuits(net: Path) -> list[str]:
    """Names whose definitions are supplied by this NET's readable dependencies."""

    text = net.read_text(encoding="utf-8", errors="replace")
    manifest = dependency_manifest(net, text)
    bodies = [text]
    paths = {item["resolved"] for item in manifest.get("files", []) if item.get("content_verified")}
    bodies.extend(Path(path).read_text(encoding="utf-8", errors="replace") for path in sorted(paths))
    return sorted({name.casefold() for body in bodies
                   for name in re.findall(r"(?im)^\s*\.subckt\s+(\S+)", body)})


def default_asc_path(net: Path) -> Path:
    """Use the delivery-root ASC convention for canonical support NETs."""

    if net.parent.name.casefold() == f"{net.stem}_files".casefold():
        return net.parent.parent / f"{net.stem}.asc"
    return net.with_suffix(".asc")


def resolve_tools(
    weave_dir: Path | None,
    node: str | None,
    config_path: Path | None = None,
) -> tuple[Path, str]:
    """Resolve Weave and Node from explicit options or the local config."""

    config: dict[str, object] = {}
    config_file = (config_path or ROOT / CONFIG_NAME).resolve()
    if weave_dir is None or node is None or config_path is not None:
        if not config_file.is_file():
            if weave_dir is None:
                raise ValueError(f"configuration missing: {config_file}")
        else:
            try:
                loaded = json.loads(config_file.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"configuration invalid: {config_file}") from exc
            if not isinstance(loaded, dict):
                raise ValueError(f"configuration invalid: {config_file}")
            config = loaded
    if weave_dir is None:
        configured_weave = config.get("weave_cli") or config.get("weave_dir")
        if not configured_weave:
            raise ValueError("configuration missing weave_cli/weave_dir")
        weave_dir = _resolve_path(configured_weave, config_file.parent)
    else:
        weave_dir = weave_dir.resolve()
    node_value = node if node is not None else config.get("node", "node")
    return weave_dir, _resolve_program(node_value, config_file.parent)


def resolve_ltspice(ltspice: Path | None, config_path: Path | None = None) -> Path:
    """Resolve the LTspice executable used for the mandatory final ASC smoke."""

    if ltspice is not None:
        resolved = ltspice.resolve()
    else:
        config_file = (config_path or ROOT / CONFIG_NAME).resolve()
        if not config_file.is_file():
            raise ValueError(f"configuration missing: {config_file}")
        try:
            loaded = json.loads(config_file.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"configuration invalid: {config_file}") from exc
        if not isinstance(loaded, dict) or not loaded.get("ltspice"):
            raise ValueError("configuration missing ltspice")
        resolved = _resolve_path(loaded["ltspice"], config_file.parent)
    if not resolved.is_file():
        raise ValueError(f"LTspice executable missing: {resolved}")
    return resolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Weave-convert and verify an exact netlist.")
    parser.add_argument("--net", required=True, type=Path)
    parser.add_argument("--weave-dir", type=Path, help="Override the configured Weave CLI directory")
    parser.add_argument("--node", help="Override the configured Node executable")
    parser.add_argument("--ltspice", type=Path, help="Override the configured LTspice executable")
    parser.add_argument("--config", type=Path, help="Optional local Skill configuration")
    parser.add_argument("--asc", type=Path)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    try:
        with output_lock(args.net.resolve().parent):
            return _convert(args)
    except OutputBusyError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def _convert(args: argparse.Namespace) -> int:

    net = args.net.resolve()
    try:
        weave_dir, node = resolve_tools(args.weave_dir, args.node, args.config)
        ltspice = resolve_ltspice(args.ltspice, args.config)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    weave_js = weave_dir / "weave.js"
    asc = (args.asc.resolve() if args.asc else default_asc_path(net))
    result_path = (args.result.resolve() if args.result else
                   net.with_name(f"{net.stem}.weave-verification.txt"))
    if not net.is_file() or not weave_js.is_file():
        print("ERROR: netlist or weave.js missing", file=sys.stderr)
        return 2
    if asc.exists() and not args.force:
        print(f"ERROR: refusing to overwrite {asc}; use --force", file=sys.stderr)
        return 2
    asc.parent.mkdir(parents=True, exist_ok=True)
    result_path.parent.mkdir(parents=True, exist_ok=True)

    before = sha256(net)
    layout_path = result_path.with_suffix(".layout.json")
    symbol_roots = [asc.parent, net.parent, ltspice.parent / "lib" / "sym"]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        symbol_roots.append(Path(local_app_data) / "LTspice" / "lib" / "sym")
    conversion = run([
        node, str(Path(__file__).with_name("weave_layout.js")), "convert",
        str(weave_dir), str(net), str(asc), str(layout_path),
        json.dumps(explicit_subcircuits(net)),
        json.dumps([str(root) for root in dict.fromkeys(symbol_roots) if root.is_dir()]),
    ], weave_dir)
    verification = None
    layout: dict[str, object] = {}
    try:
        loaded_layout = json.loads(layout_path.read_text(encoding="utf-8"))
        if isinstance(loaded_layout, dict):
            layout = loaded_layout
    except (OSError, json.JSONDecodeError):
        pass
    layout_verdict = "PASS" if conversion.returncode == 0 and layout.get("status") == "PASS" else "FAIL"
    smoke_result: dict[str, object] | None = None
    smoke_verdict = "NOT_RUN"
    weave_verdict = "ERROR"
    verdict = "ERROR"
    dependency_paths_rewritten = False
    after = sha256(net)
    if conversion.returncode == 0 and asc.is_file() and after == before and layout_verdict == "PASS":
        asc_text = asc.read_bytes().decode("latin-1")
        rewritten, dependency_paths_rewritten = rewrite_asc_dependency_paths(asc_text, net, asc)
        if dependency_paths_rewritten:
            asc.write_bytes(rewritten.encode("latin-1"))
        verification = run([node, str(weave_js), "verify", str(net), str(asc)], weave_dir)
        match = verification.returncode == 0 and re.search(
            r"(?im)^\s*MATCH(?:\s|$)", verification.stdout or ""
        )
        weave_verdict = "MATCH" if match else "MISMATCH"
        if match:
            smoke_result = run_simulation(
                asc,
                ltspice,
                result_path.parent / f"{net.stem}-asc.run-report.json",
                artifact_stem=f"{net.stem}-asc",
                output_dir=result_path.parent,
            )
            smoke_verdict = "PASS" if smoke_result.get("ok") else "FAIL"
            verdict = "MATCH" if smoke_verdict == "PASS" else "ASC_SMOKE_FAILED"
        else:
            verdict = "MISMATCH"
    elif after == before and layout_verdict != "PASS":
        verdict = "LAYOUT_FAILED"
    else:
        verdict = "NET_CHANGED_OR_CONVERSION_FAILED"

    lines = [
        "Weave netlist-to-ASC verification",
        f"INPUT_NET={net}",
        f"OUTPUT_ASC={asc}",
        f"NET_SHA256_BEFORE={before}",
        f"NET_SHA256_AFTER={after}",
        f"WEAVE_VERDICT={weave_verdict}",
        f"LAYOUT_VERDICT={layout_verdict}",
        f"LAYOUT_REPORT={layout_path}",
        f"LAYOUT_MODE={layout.get('selected_mode')}",
        f"ASC_SMOKE={smoke_verdict}",
        f"VERDICT={verdict}",
        f"DEPENDENCY_PATHS_REWRITTEN={str(dependency_paths_rewritten).lower()}",
        f"CONVERSION_EXIT_CODE={conversion.returncode}",
        "CONVERSION_STDOUT_BEGIN", conversion.stdout.rstrip(), "CONVERSION_STDOUT_END",
        "CONVERSION_STDERR_BEGIN", conversion.stderr.rstrip(), "CONVERSION_STDERR_END",
    ]
    if verification is not None:
        lines.extend([
            f"VERIFICATION_EXIT_CODE={verification.returncode}",
            "VERIFICATION_STDOUT_BEGIN", verification.stdout.rstrip(), "VERIFICATION_STDOUT_END",
            "VERIFICATION_STDERR_BEGIN", verification.stderr.rstrip(), "VERIFICATION_STDERR_END",
        ])
    if smoke_result is not None:
        lines.extend([
            f"ASC_SMOKE_REPORT={smoke_result.get('input') and result_path.parent / f'{net.stem}-asc.run-report.json'}",
            f"ASC_SMOKE_RAW={smoke_result.get('raw')}",
            f"ASC_SMOKE_LOG={smoke_result.get('log')}",
            "ASC_SMOKE_ERRORS=" + json.dumps(smoke_result.get("errors", []), ensure_ascii=False),
        ])
    result_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"VERDICT={verdict}")
    print(f"WEAVE_VERDICT={weave_verdict}")
    print(f"LAYOUT_VERDICT={layout_verdict}")
    print(f"LAYOUT_REPORT={layout_path}")
    print(f"ASC_SMOKE={smoke_verdict}")
    print(f"ASC={asc}")
    print(f"RESULT={result_path}")
    return 0 if verdict == "MATCH" else 1


if __name__ == "__main__":
    raise SystemExit(main())
