# Setup and troubleshooting

Read only for installation/configuration work, helper failures, unsupported input, or implementation changes. Normal circuit work uses the intent entrypoint without rereading helper internals.

## Configuration

The local `.ltspice-codex-config.json` resolves paths relative to its own directory; normal installed configurations use absolute paths. Check existing configuration with an available Python:

```powershell
py -3 '<skill root>\bootstrap.py' --check-only
```

If missing or invalid, use `py -3 '<skill root>\bootstrap.py'` to set up the available dependencies, then recheck. Bootstrap may install Python packages and fetch the pinned Weave revision. Respect existing authorization and network/filesystem permissions; do not repeatedly reinstall dependencies for an engineering failure. LTspice itself must already be installed separately.

The intent runner uses `python`, `ltspice`, and `output_root`; the finalizer also uses configured `node` and `weave_cli`. Both entrypoints accept `--config '<config.json>'` for an explicitly needed alternate configuration. Do not change shared configuration simply to redirect one test run.

When updating a configured installation to a new Weave pin, install and check that revision separately, then update only the configured Weave CLI path. Bootstrap keeps each pinned checkout in its own tool directory; keep the previous CLI available until the new path passes finalization.

Use absolute script and input paths. Relative NET/intent paths resolve from the current working directory, whereas configuration paths resolve from the configuration directory. For a new circuit, placing its NET in `<output_root>/<circuit>/<circuit>_files/` avoids a redundant source copy. An input outside `output_root` is promoted to `<output_root>/<net-stem>-<source-id>/`, where the 12-character source ID hashes the resolved absolute input path (case-normalized on Windows). The same input path keeps the same destination; another project's same-named file gets a separate destination. Use the returned canonical path thereafter.

Existing output folders are not moved or deleted. To continue using an old folder and its evidence, pass its existing canonical NET, such as `<output_root>/rc/rc_files/rc.net`; paths already inside `output_root` retain their previous routing. External inputs do not automatically adopt an old basename-only folder, since its original project cannot be established reliably. Installed configuration and host links need no migration.

The intent entrypoint holds a write lease from canonical staging through suite completion. The suite and finalizer also respect that support folder's `.ltspice-output.lock` directory; only the intent's own child suite inherits its lease. A concurrent writer fails immediately with `OUTPUT_BUSY` and exit code 2, without rewriting the active plan, reports, or evidence. Retry when the first operation has ended. Normal exits and exceptions remove their leases. A forcibly killed process can leave a stale lock: confirm all writers have stopped before removing that lock directory, never delete an active lock to force a run.

This is single-writer protection for each command, not an immutable history or a lease across separate validation/finalization commands. Sequential edits of the same canonical NET intentionally update that delivery; independent tasks should keep separate source files or separate delivery folders. Do not manually edit shared NETs/dependencies during validation. The lower-level helpers' custom destination overrides must likewise stay within each task's delivery directory. Evidence reuse still checks circuit/analysis/dependency/tool fingerprints and artifact hashes, and re-evaluates current acceptance limits.

## Diagnose the actual failure

| Evidence | Next action |
| --- | --- |
| `stage: intent`, missing/ambiguous field, bad path | Correct representation or configuration; no LTspice call is needed to discover this. |
| Dry-run/dependency failure | Read summary errors. Resolve the stated analysis, parameter, or dependency issue without changing engineering requirements. |
| RAW/LOG/parser/fatal/timeout failure | Inspect the affected job's log and run report; a simulator exit code alone is insufficient. |
| Failed numeric requirement | Inspect measured value, coverage, and failing corner; adjust the justified analysis or design. |
| `no -3 dB crossing` / `outside simulated range` | Extend the analysis range or improve coverage; do not substitute the sweep boundary as a measurement. |
| Weave mismatch or ASC smoke failure | Read the verification report and ASC run report. Preserve electrical validation evidence; repair the conversion/model cause, then rerun finalization. |
| `LAYOUT_FAILED` or layout warnings | Read `LAYOUT_REPORT` for attempted modes, overlapping instances, unknown geometry, label moves, `selected.display`, and estimated text conflicts. The adapter tries bounded Weave alternatives, moves labels along existing wires, and can use a short verified lead when sliding a label does not clear it. For crowded passive values, set the intent's `schematic_display` to `compact` and rerun validation before finalizing the returned canonical NET; do not edit a validated NET after PASS. Inspect the final ASC when readability matters. |

`failure_class` is a routing hint, not a definitive circuit diagnosis. Read the actual error before choosing an engineering change. After a failed attempted correction, retry only when a new identified cause or changed input justifies it; otherwise report the blocker and required missing information.

Readable `.lib`/`.include` dependencies can be staged under the support directory. Binary or non-text model assets may not be stageable; require a usable model or a targeted dependency fix. Do not rewrite the LTspice installation, silently drop dependencies, or substitute a generic device.

## Functional stage layout

The finalizer recognizes standard five-pin LTspice op-amp symbols in three-op-amp instrumentation amplifiers and non-inverting Sallen-Key low-pass sections, including voltage followers and cascades. It matches pin connectivity independent of instance names and component values. The structured candidate draws the differential pair, gain-setting resistor, feedback loops and interstage signal wires together. Extra unrecognized branches or symbol footprints take the ordinary Weave path.

For a different multistage circuit, the designing agent can supply functional groups as SPICE comments. Use one line per group in reading order, with a short ASCII title, and assign every top-level symbol exactly once. Include the sources, either with their input stage or in a separate group. For example, a two-section passive RC filter can carry these lines:

```spice
* @stage Input filter: V1 R1 C1
* @stage Output filter: R2 C2
```

Each group is laid out with Weave, then assembled from left to right. Identically named node labels connect groups. The complete schematic must pass the full-net connectivity and geometry checks and the normal LTspice run. A malformed or unsuccessful plan falls back to the ordinary candidates. Inspect `selected.options.signal_flow`, `selected.options.declared_stages`, `selected.stages`, and candidate errors in the layout report. Prefer the automatically recognized wired layout for supported circuits.

## Offline visual review

When the user asks about readability or a layout warning needs visual review, render the exact final `.asc` to PNG or SVG with an available local ASC/ASY renderer. Resolve the symbols from the circuit's staged `.asy` files and the matching installed LTspice library. Inspect the image directly for overlapping parts, wires through symbols, readable labels, and clear directives. For before/after comparisons use the same render scale and symbol library. Save any delivered preview in the support directory alongside the layout report.

Identify the image as an offline preview: fonts, label alignment, and glyphs can differ from LTspice, and missing symbol definitions must be reported. The preview supplements the layout report; connectivity, values, and simulation behavior still require their own checks. If a renderer is unavailable, report what the layout report establishes and that the image was not reviewed. Open the LTspice interface only when a material display question requires its exact rendering.

## Focused helpers

Use these only when the intent workflow does not cover the requested operation or when diagnosing a failure:

```powershell
& '<configured Python>' '<skill root>\scripts\run_ltspice.py' --input '<net-or-asc>' --ltspice '<LTspice.exe>'
& '<configured Python>' '<skill root>\scripts\run_validation_suite.py' --net '<net>' --spec '<canonical-spec.json>' --ltspice '<LTspice.exe>' --output '<support-dir>' --dry-run
& '<configured Python>' '<skill root>\scripts\parse_raw.py' --raw '<raw>' --trace '<name>'
```

The suite's `--dry-run` validates a canonical suite spec; it does not accept an engineering intent and does not prove electrical behavior. A successful intent run writes `validation_spec.json` in its support directory. Derived analyses can have multiple RAW/LOG pairs; get their paths from the summary rather than guessing a single filename.

For implementation changes, keep the intent adapter thin: normalization, configuration/path resolution, delegation to `run_validation_suite.py`, and compact reporting. Preserve the suite as the owner of simulation, metrics, corners, convergence handling, and evidence reuse. Run the existing unit tests and a targeted real simulation when changing those behaviors.
