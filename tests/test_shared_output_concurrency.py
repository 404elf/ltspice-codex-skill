"""Real-process concurrency tests; only simulator I/O and RAW decoding are faked."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(os.environ.get("TEST_SKILL_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "scripts"))
import run_validation_intent as intent


def worker(kind: str, argv: list[str]) -> int:
    import numpy as np
    import run_validation_suite as suite

    control = Path(os.environ["TEST_CONTROL"])
    label = os.environ["TEST_TASK"]

    def fake_simulation(net, executable, report, **kwargs):
        text = net.read_text(encoding="utf-8")
        value = float(re.search(r"(?im)^V1\s+out\s+0\s+(\d+(?:\.\d+)?)", text)[1])
        (control / f"{label}.entered").write_text(text, encoding="utf-8")
        deadline = time.monotonic() + 30
        while os.environ.get("TEST_HOLD") == label and not (control / "release").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("test coordinator did not release simulation")
            time.sleep(0.02)
        raw, log = net.with_suffix(".raw"), net.with_suffix(".log")
        raw.write_text(json.dumps({"value": value}), encoding="utf-8")
        log.write_text("Simulation successful\n", encoding="utf-8")
        report.write_text("{}\n", encoding="utf-8")
        with (control / "simulations.log").open("a", encoding="utf-8") as stream:
            stream.write(label + "\n")
        return {"ok": True, "returncode": 0, "fresh_raw": True, "fresh_log": True,
                "errors": [], "raw": str(raw), "log": str(log), "run_input": str(net)}

    def fake_arrays(raw, traces):
        value = json.loads(raw.read_text(encoding="utf-8"))["value"]
        return np.array([0.0]), {name: np.array([value]) for name in traces}

    if kind == "suite":
        suite.run_simulation = fake_simulation
        suite.raw_arrays = fake_arrays
        sys.argv = ["suite", *argv]
        return suite.main()
    if kind == "lease":
        from output_lock import output_lock
        with output_lock(Path(argv[0]), inherited=True):
            (control / f"{label}.entered").touch()
            deadline = time.monotonic() + 30
            while not (control / "release").exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("child lease was not released")
                time.sleep(0.02)
        print('{"ok":true}')
        return 0
    if kind == "intent":
        run = subprocess.run

        def launch_suite(command, **kwargs):
            return run([command[0], str(Path(__file__).resolve()), "--worker", "suite", *command[2:]], **kwargs)

        intent.subprocess.run = launch_suite
        return intent.main(argv)
    raise ValueError(kind)


class SharedOutputConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / "shared outputs"
        self.control = self.root / "control"
        self.control.mkdir()
        self.config = self.root / "legacy-config.json"
        self.config.write_text(json.dumps({"python": sys.executable, "ltspice": sys.executable,
                                           "weave_dir": ".", "output_root": str(self.output)}), encoding="utf-8")

    def net(self, project="project A", value=1):
        net = self.root / project / "rc.net"
        net.parent.mkdir(parents=True, exist_ok=True)
        net.write_text(f"* Concurrency fixture\nV1 out 0 {value}\nR1 out 0 1k\n.op\n.end\n", encoding="utf-8")
        return net

    def plan(self, name="plan", target=1):
        path = self.root / f"{name}.json"
        path.write_text(json.dumps({"analyses": {"op": ".op"}, "requirements": [
            {"name": "voltage", "analysis": "op", "signal": "V(out)", "measure": "value",
             "target": target, "tolerance": 0}]}), encoding="utf-8")
        return path

    def launch(self, net, plan, label, hold=False, kind="intent", output=None, lease=None):
        env = {**os.environ, "TEST_CONTROL": str(self.control), "TEST_TASK": label}
        if hold:
            env["TEST_HOLD"] = label
        if lease:
            env["LTSPICE_OUTPUT_LEASE"] = lease
        if kind == "intent":
            args = ["--net", str(net), "--intent", str(plan), "--config", str(self.config)]
        elif kind == "suite":
            args = ["--net", str(net), "--spec", str(plan), "--ltspice", sys.executable,
                    "--output", str(output)]
        else:
            args = [str(output)]
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", kind, *args],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   encoding="utf-8", env=env)

        def finish():
            (self.control / "release").touch()
            if process.poll() is None:
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()

        self.addCleanup(finish)
        return process

    def wait_started(self, process, label):
        deadline = time.monotonic() + 20
        while not (self.control / f"{label}.entered").exists():
            if process.poll() is not None:
                self.fail(f"worker exited before entering simulation: {process.communicate()}")
            if time.monotonic() > deadline:
                self.fail("worker did not enter simulation")
            time.sleep(0.02)

    def result(self, process, code=0):
        out, err = process.communicate(timeout=25)
        self.assertEqual(process.returncode, code, (out, err))
        return json.loads(out.strip().splitlines()[-1])

    def test_different_projects_with_same_basename_have_disjoint_paths(self):
        a, b = self.net(), self.net("project B", 2)
        x, y = intent.resolve_paths(a, self.config), intent.resolve_paths(b, self.config)
        for key in ("output", "support", "canonical_net", "asc", "weave_result"):
            self.assertNotEqual(x[key], y[key], key)
        self.assertEqual(intent.resolve_paths(a, self.config)["output"], x["output"])

    def test_parallel_projects_do_not_overwrite_net_or_evidence(self):
        a, b = self.net(), self.net("project B", 2)
        first = self.launch(a, self.plan("a", 1), "A", hold=True)
        self.wait_started(first, "A")
        second = self.launch(b, self.plan("b", 2), "B")
        other = self.result(second)
        (self.control / "release").touch()
        own = self.result(first)
        self.assertNotEqual(own["canonical_net"], other["canonical_net"])
        for item, value in ((own, 1), (other, 2)):
            text = Path(item["canonical_net"]).read_text(encoding="utf-8")
            self.assertIn(f"V1 out 0 {value}", text)
            summary = json.loads(Path(item["summary_path"]).read_text(encoding="utf-8"))
            self.assertEqual(summary["metrics"]["op.voltage"]["value"], value)

    def test_same_net_rejects_second_writer_before_changing_spec_or_artifacts(self):
        net = self.net()
        first = self.launch(net, self.plan("a"), "A", hold=True)
        self.wait_started(first, "A")
        paths = intent.resolve_paths(net, self.config)
        canonical = paths["canonical_net"].read_bytes()
        spec = (paths["support"] / "validation_spec.json").read_bytes()
        other = self.result(self.launch(net, self.plan("b", 2), "B"), 2)
        self.assertIn("OUTPUT_BUSY", other["error"])
        self.assertFalse((self.control / "B.entered").exists())
        self.assertEqual(canonical, paths["canonical_net"].read_bytes())
        self.assertEqual(spec, (paths["support"] / "validation_spec.json").read_bytes())
        (self.control / "release").touch()
        self.result(first)

    def test_direct_suite_and_finalizer_cannot_write_during_intent_validation(self):
        net = self.net()
        first = self.launch(net, self.plan(), "A", hold=True)
        self.wait_started(first, "A")
        paths = intent.resolve_paths(net, self.config)
        result = self.result(self.launch(paths["canonical_net"], paths["support"] / "validation_spec.json",
                                         "B", kind="suite", output=paths["support"]), 2)
        self.assertIn("OUTPUT_BUSY", result["error"])
        finalizer = subprocess.run([sys.executable, str(ROOT / "scripts" / "weave_convert.py"),
                                    "--net", str(paths["canonical_net"]), "--force"],
                                   capture_output=True, text=True, timeout=10)
        self.assertEqual(finalizer.returncode, 2)
        self.assertIn("OUTPUT_BUSY", finalizer.stderr)
        self.assertFalse(paths["asc"].exists())
        (self.control / "release").touch()
        self.result(first)

    def test_identical_request_and_canonical_alias_share_one_guard(self):
        net, plan = self.net(), self.plan()
        first = self.launch(net, plan, "A", hold=True)
        self.wait_started(first, "A")
        canonical = intent.resolve_paths(net, self.config)["canonical_net"]
        same = self.result(self.launch(canonical, plan, "B"), 2)
        self.assertIn("OUTPUT_BUSY", same["error"])
        self.assertFalse((self.control / "B.entered").exists())
        (self.control / "release").touch()
        self.result(first)

    def test_direct_suites_share_the_same_write_guard(self):
        net = self.net()
        spec = self.root / "spec.json"
        spec.write_text(json.dumps(intent.normalize_intent({"analyses": {"op": ".op"}})["spec"]))
        first = self.launch(net, spec, "A", hold=True, kind="suite", output=self.output)
        self.wait_started(first, "A")
        busy = self.result(self.launch(net, spec, "B", kind="suite", output=self.output), 2)
        self.assertIn("OUTPUT_BUSY", busy["error"])
        (self.control / "release").touch()
        self.result(first)

    def test_legacy_canonical_path_and_evidence_are_kept_in_place(self):
        legacy = self.output / "rc" / "rc_files" / "rc.net"
        legacy.parent.mkdir(parents=True)
        legacy.write_text(self.net().read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(intent.resolve_paths(legacy, self.config)["canonical_net"], legacy.resolve())
        self.result(self.launch(legacy, self.plan(), "A"))
        reused = self.result(self.launch(legacy, self.plan("updated", 2), "B"), 1)
        self.assertEqual(reused["canonical_net"], str(legacy.resolve()))
        self.assertEqual((reused["ltspice_calls"], reused["evidence_reused"]), (0, 1))
        # An unrelated external source may not silently claim this legacy folder.
        self.assertNotEqual(intent.resolve_paths(self.net("project B"), self.config)["output"], legacy.parent.parent)

    def test_modified_net_or_dependency_invalidates_evidence(self):
        net = self.net()
        model = net.with_name("device.lib")
        model.write_text(".model DTEST D(Is=1n)\n", encoding="utf-8")
        net.write_text(".include device.lib\n" + net.read_text(encoding="utf-8"), encoding="utf-8")
        self.result(self.launch(net, self.plan(), "A"))
        model.write_text(".model DTEST D(Is=2n)\n", encoding="utf-8")
        changed_model = self.result(self.launch(net, self.plan("b"), "B"))
        self.assertEqual((changed_model["ltspice_calls"], changed_model["evidence_reused"]), (1, 0))
        net.write_text(net.read_text(encoding="utf-8").replace("V1 out 0 1", "V1 out 0 2"), encoding="utf-8")
        changed_net = self.result(self.launch(net, self.plan("c", 2), "C"))
        self.assertEqual((changed_net["ltspice_calls"], changed_net["evidence_reused"]), (1, 0))

    def test_lease_releases_after_exception_and_stale_lock_fails_closed(self):
        from output_lock import output_lock, OutputBusyError
        with self.assertRaisesRegex(RuntimeError, "simulator failed"):
            with output_lock(self.output):
                raise RuntimeError("simulator failed")
        with output_lock(self.output):
            pass
        lock = self.output / ".ltspice-output.lock"
        lock.mkdir()
        (lock / "killed-writer").write_text("stale lease")
        with self.assertRaises(OutputBusyError):
            with output_lock(self.output):
                self.fail("stale ownership must not be guessed away")

    def test_child_keeps_guard_when_parent_context_exits(self):
        from output_lock import output_lock, OutputBusyError
        with output_lock(self.output) as lease:
            child = self.launch(None, None, "A", kind="lease", output=self.output, lease=lease)
            self.wait_started(child, "A")
        with self.assertRaises(OutputBusyError):
            with output_lock(self.output):
                self.fail("child still owns its output")
        (self.control / "release").touch()
        self.result(child)
        with output_lock(self.output):
            pass

    def test_evidence_reuse_reevaluates_limits_and_rejects_tampered_raw(self):
        net = self.net()
        initial = self.result(self.launch(net, self.plan("a"), "A"))
        stricter = self.result(self.launch(net, self.plan("b", 2), "B"), 1)
        self.assertEqual((stricter["ltspice_calls"], stricter["evidence_reused"]), (0, 1))
        raw = Path(initial["support_directory"]) / "rc.raw"
        raw.write_text("tampered", encoding="utf-8")
        fresh = self.result(self.launch(net, self.plan("c"), "C"))
        self.assertEqual((fresh["ltspice_calls"], fresh["evidence_reused"]), (1, 0))


def reproduce(report_path: Path):
    """Record a held A run, a completed B run, then A's publication."""
    case = SharedOutputConcurrencyTests()
    case.setUp()
    try:
        a, b = case.net(), case.net("project B", 2)
        first = case.launch(a, case.plan("a", 1), "A", hold=True)
        case.wait_started(first, "A")
        other = case.result(case.launch(b, case.plan("b", 2), "B"))
        b_summary = json.loads(Path(other["summary_path"]).read_text(encoding="utf-8"))
        (case.control / "release").touch()
        own = case.result(first)
        canonical = Path(own["canonical_net"])
        final = json.loads(Path(own["summary_path"]).read_text(encoding="utf-8"))
        report = {
            "checkout": str(ROOT),
            "same_canonical_path": own["canonical_net"] == other["canonical_net"],
            "same_summary_path": own["summary_path"] == other["summary_path"],
            "A_value": final["metrics"]["op.voltage"]["value"],
            "B_value_before_A_finished": b_summary["metrics"]["op.voltage"]["value"],
            "A_final_canonical_text": canonical.read_text(encoding="utf-8"),
            "A_summary_matches_its_canonical_hash": final["net_sha256"] == hashlib.sha256(canonical.read_bytes()).hexdigest(),
            "simulations": (case.control / "simulations.log").read_text().splitlines(),
            "simulator": "stub; no LTspice invoked",
        }
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report))
    finally:
        case.doCleanups()


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        raise SystemExit(worker(sys.argv[2], sys.argv[3:]))
    if len(sys.argv) > 2 and sys.argv[1] == "--reproduce":
        reproduce(Path(sys.argv[2]))
        raise SystemExit(0)
    unittest.main()
