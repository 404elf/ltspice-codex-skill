---
name: ltspice-sim-v2
description: Design and verify electronic circuits and deliver editable LTspice schematics. Use for circuit diagram / 电路图 / 原理图 requests, implementing a transfer function or circuit from an image, and LTspice/SPICE design, edits, simulation, or troubleshooting. Short follow-ups such as 给我电路图 or 画出来 inherit the electronic-circuit context; an LTspice keyword is not required. Exclude theory-only explanations, non-electrical block/flow/decorative diagrams, and work explicitly targeting another EDA tool.
---

# LTspice Simulation v2

Interpret circuit-diagram requests and short follow-ups in the context of the preceding circuit, transfer function, or image. Carry forward the given design targets and treat the requested circuit diagram as a schematic deliverable even when the user does not mention LTspice or simulation. A request only to locate or open an existing diagram means retrieve it and its evidence, without redesigning it. Honor explicit theory-only, illustration-only, no-simulation, or other-EDA requests. This skill is independent of the legacy LTSPICE-AI project and `ltspice-circuit-simulator` skill.

## Start

Use the directory containing this `SKILL.md` as the skill root. Read `.ltspice-codex-config.json` there for the shared Python, LTspice, Weave, and output paths. Commands below use PowerShell syntax. With another shell or a process tool, pass the same executable and arguments using that host's quoting rules. Simulation requires access to the configured Windows programs and a writable output directory.

For a new host or a skill that does not appear in its catalog, follow the [host setup guide](references/host-setup.md). Reuse a working installation. For missing configuration or tool failures, read [setup and troubleshooting](references/operations.md).

The canonical `.net`/`.cir` reported by the runner is the circuit source of truth. Plan topology, values, loads, analyses, quantitative requirements, and relevant tolerances before running. For loaded filters, op-amp feedback, bridges, or buck startup, read the relevant [circuit checks](references/circuit-checks.md) before choosing values. Preserve explicit user constraints; state reasonable assumptions where details do not affect the decision.

- For an unspecified high-impedance voltage output, add a high-value `RLOAD` to ground. Do not add it to internal, storage, sensing, intentionally floating, or current-output nodes. Include any consequential load in the design and report.
- When selecting new R/L/C values, prefer common commercial nominal values that meet the original requirements. Explicit user values, existing-circuit constraints, and ideal/theoretical synthesis take precedence. Read [component selection](references/circuit-checks.md#component-selection) when choosing or replacing values; select before validation, then simulate the actual choices. This is a design preference, not an automatic rounding step in conversion or parameter display.
- Use the lightest complete plan: `QUICK` for simple nominal checks; `STANDARD` for ordinary analog/tolerance work; `STRICT` for switching, power, nonlinear, or critical feedback work; `BATCH` for repeated candidates. These are planning labels, not successive validation stages.
- **The runner executes only the declared analyses, requirements, and tolerances.** `AUTO` does not infer them; `STRICT` does not add checks; `BATCH` does not generate candidates. Decide the coverage yourself and avoid duplicate nominal runs.
- When a concrete device is required, use its readable model and `model_policy: real_device_required`. This rejects known generic placeholders; it does not certify model provenance or accuracy.

## Validate

1. Create or update the NET with the selected component values, explicit ground `0`, unique references, usable model dependencies, a runnable analysis directive, and `.end`. Before replacing existing user files, verify a rollback copy outside the delivery directory. Use the same delivery paths for ordinary updates.
2. Read [validation intent](references/validation-intent.md) when writing an intent. Save the small JSON plan in the support directory. If nominal and corner limits differ, keep separate requirements with `scope: nominal` and `scope: corners` in that same plan; default `scope: all` applies a limit to both.
3. Run one complete plan using absolute paths:

   ```powershell
   & '<configured Python>' '<skill root>\scripts\run_validation_intent.py' --net '<absolute NET>' --intent '<absolute intent.json>' --config '<skill root>\.ltspice-codex-config.json'
   ```

4. Read the compact result first: `status`, `failure_class`, `failed_requirements`, `summary_path`, `ltspice_calls`, and `evidence_reused`. Use its `canonical_net` for every subsequent step. Inspect the summary for measurements, artifact paths, and failure reasons; open RAW/LOG only when diagnosis or requested analysis needs them.
5. Fix the demonstrated cause and rerun the affected plan. Never remove requirements, loosen targets, omit requested corners, substitute models, or change the topology just to obtain PASS. A range/coverage failure can require a better analysis rather than different components. Do not repeat an unchanged failing command without new evidence.

The helper normalizes safe representation errors, checks the plan, stages dependencies, runs the existing suite, and manages evidence. Do not recreate these mechanisms in ad hoc scripts. New simulation jobs require fresh RAW/LOG and valid logs even when LTspice exits with code 0. Let the suite reuse fingerprint-matched evidence; old files alone are not proof. When only acceptance targets or limits change and the existing sweep covers the measurements, update those requirements and rerun the same plan to re-evaluate the evidence. Do not change sampling, directives, or circuit values merely to force a fresh simulation. Report zero new LTspice calls and the reused-evidence count when that occurs.

For each existing analysis kind, the runner updates the canonical NET when the intent supplies one unambiguous explicit directive. This keeps ordinary sweep-range changes in the delivered ASC. Supplemental analysis kinds and alternative sweeps remain validation-only; choose the delivery analysis deliberately in those cases. Confirm the delivered analysis covers the measurements the user needs to reproduce.

`.save` directives are removed from the canonical NET by default. Set `preserve_save: true` only when the user requests saved traces or restricted RAW variables, and include every trace needed by the requirements.

For dense passive circuits, prefer component names on the drawing and a readable `Parameters` section below it. The intent's `schematic_display` defaults to `auto`: at least eight simple top-level R/L/C cards, with at least four value strings longer than eight characters, select compact display. Choose `compact` explicitly when useful for a dense ladder or when the user requests names only; choose `inline` when values should remain beside the symbols. Simple circuits stay inline. The runner replaces numeric tokens with independent parameter references before electrical validation, keeping their full original precision and existing parameter/tolerance definitions. Complex expressions, device options, and subcircuit internals are left alone. Use the returned canonical NET; do not parameterize it after PASS or merge equal nominal values into shared parameters without an engineering reason.

## Finalize requested schematics

For a working 电路图 / 原理图, deliver the editable `.asc` and its validation evidence, unless the user explicitly requests a different output format. An SVG/PNG preview must come from the verified circuit; independently drawing symbols and wires or checking SVG/XML syntax does not verify electrical connectivity. If the user explicitly wants only an illustration or no simulation, respect that scope and label the result unverified.

For multistage experiments, keep the signal path easy to follow. The layout engine automatically recognizes supported three-op-amp instrumentation amplifiers and cascaded Sallen-Key low-pass stages. For other circuits with known functional stages, add optional [stage annotations](references/operations.md#functional-stage-layout) while authoring the NET, before validation. The user need not provide coordinates or annotations.

After electrical PASS, convert that exact canonical NET once:

```powershell
& '<configured Python>' '<skill root>\scripts\weave_convert.py' --net '<canonical_net>' --asc '<expected_asc>' --result '<expected_weave_result>' --config '<skill root>\.ltspice-codex-config.json'
```

Use paths from the compact result; `expected_asc` and `expected_weave_result` are destinations, not evidence that files already exist. For an existing ASC, add `--force` only after preserving its rollback copy. Do not hand-author or repair ASC coordinates.

The finalizer must exit successfully with `WEAVE_VERDICT=MATCH`, `LAYOUT_VERDICT=PASS`, `ASC_SMOKE=PASS`, and `VERDICT=MATCH`. It preserves canonical signal labels and explicit subcircuit model bindings using Weave's pin map, checks the resulting layout, and tries a bounded set of Weave layouts when necessary. It runs the one required LTspice smoke check only for the selected ASC; do not repeat the engineering suite for that check. Connectivity MATCH alone is insufficient. In BATCH, finalize only the selected candidates.

For a canonical NET marked for compact display by the runner, the finalizer hides eligible passive Value windows using LTspice's `Invisible` alignment and positions directives and grouped `.param` lines below the drawing. Parameterization alone does not hide `{L1v}`. Source waveforms and active-device model names remain visible. Inspect `selected.display` in the layout report for hidden instances and the parameter-section position. Values remain editable through the `.param` directives.

Read `LAYOUT_REPORT` when layout fails or reports warnings. Symbol bounding-box overlap blocks delivery. The finalizer can slide crowded labels along existing wires or add a short lead; each move is checked for MATCH and recorded, with existing component and wire positions preserved. Do not change circuit topology or acceptance targets to fix a layout failure.

When readability needs checking, inspect an [offline preview](references/operations.md#offline-visual-review) of the finalized ASC using its matching `.asy` symbols. Use the LTspice interface only when exact native rendering matters. Both layout text bounds and offline text placement are estimates; keep visual review separate from electrical validation.

## Deliver

Keep `<circuit>.asc` at the circuit-directory root and supporting files in `<circuit>_files/`: canonical NET, intent, RAW/LOG, summaries, models, plots, previews, and verification. The runner supplies the exact paths. Root-level NET/RAW/LOG sidecars from manual LTspice runs are not canonical evidence.

Report requested measurements and gate results, with links to the output directory, canonical NET, generated ASC, validation RAW/LOG, summary, and Weave result as applicable. Report failures as failures. PASS proves only the declared checks; a run without quantitative requirements proves execution, not compliance with unstated design targets. Stop once the requested checks and deliverables pass.
