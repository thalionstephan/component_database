# Write Results — decision register and work packages

Status: 2026-11-02, rulings updated 2026-12-07 (groups A, B, E) and 2026-12-08 (D-WR-7: sensors, pipes and `Res-` parts; WP-10 and WP-11 added, not committed). Scope: the GLX → Excel path in `write_results/` (extraction, merge, template population, pipe table, time-series CSV, run reporting).
Code base: toolbox commit `4f9a767`. The review itself changed nothing; the work packages WP-1 to WP-3 (below) have since changed `write_results/Pipeline` and are not committed.

This is a local register. The Nazara master documents are not in this tree, so nothing here is recorded in them yet.

Status words: **RULED** (owner's words, no open point), **PROVISIONAL** (owner answered in a note; the reading or a design consequence is still open), **PENDING** (needs an answer before implementation), **PROPOSED** (the review chose a behaviour and it is implemented provisionally; it is NOT an owner requirement and any part can change; nothing marked PROPOSED counts as accepted). Evidence ids (E-n) refer to section 2. A claim without an E-id is a reviewer claim that has not been reproduced.

---

## 1. Decision register

### D-WR-1 — Lifecycle (BoL / EoL) handling — RULED (2026-12-07: the proposed implementation is approved)

Owner, 2026-12-07, on the proposed behaviour of group A: "A sounds proper". Every row marked PROPOSED in the table below is thereby owner-confirmed; the table keeps the original status words for the record.

Owner, 2026-11-02, verbatim: "If a file contains EoL_100 and BoL_100 e.g. then use both according ot the selected EoL or BoL or if even both are selected use both. If still there is a EoL file and a BoL file use only those according to the file definition os BoL or EoL neglect the not matching. If there is only one file selected then use everything in there."

Working reading: one file selected → use every case in it. Two files selected → from the BoL file use BoL cases, from the EoL file use EoL cases.

Design constraints taken from the review (not owner rulings):
- File provenance and case labels are separate things. In two-file mode a case whose label disagrees with its file is **reported** (file, case name) before it is excluded, so a wrongly chosen file shows up instead of vanishing.
- SoC cases keep their source lifecycle, so identically named SoC cases from the two files cannot overwrite each other.
- The GUI export mode (EoL / BoL / BoL100 / EoL100) keeps its current scope, the time-series export, unless expanding it to the component tables is explicitly requested.

What is confirmed and what is proposed (2026-11-02; owner's follow-up: "Do not treat group A as approved ... the register must distinguish proposed behavior from owner-confirmed requirements"):

| Behaviour | Status |
|---|---|
| One file selected: use everything in it | **owner-confirmed** (the quoted rule) |
| BoL file and EoL file selected: use from each only the cases that match its definition, neglect the rest | **owner-confirmed** (the quoted rule) |
| A case name is never overwritten silently | **owner-confirmed as a requirement** ("silent case overwriting is a correctness defect"); the way it is met is proposed |
| A neglected case is reported (file, case) | PROPOSED (review constraint, not a ruling) |
| ...as a run error, so the run reads `partial` | PROPOSED |
| A case without a lifecycle label (`SoC-HP`, `SoC-LP`) takes its file's lifecycle in two-file mode (`BoL_SoC-HP`) | PROPOSED; the real file does not need it: its state-of-charge cases are named `EoL_-2` and `EoL_-1`, already labelled (see the real-GLX inspection); the SoC assignment is ruled (-1 = SOC-LP, -2 = SOC-HP) and lives only in `Pipeline/soc.py`, I-26 |
| A clash between sources keeps the first and is reported | PROPOSED |
| Block metadata merged by meaning: provenance collected, sets united, properties that disagree withheld and reported | PROPOSED |
| The component tables ignore the GUI export mode | PROPOSED (default, unconfirmed) |

The implementation is `Pipeline/lifecycle_merge.py` with tests `test_write_results_lifecycle.py` (39); every PROPOSED row can change there alone. It is provisional and NOT accepted.
- *One file* (no EoL file selected): every case in it, names exactly as extracted.
- *Two files*: the BoL file contributes the cases labelled `BoL_...`, the EoL file those labelled `EoL_...`; cases labelled for the other lifecycle are excluded and reported; unlabelled cases take the file's lifecycle; the BoL file is filtered even when the EoL file yields nothing.
- A case name present in more than one source is never overwritten (before, the later source won); the first is kept and the clash reported, and a caller that passes no report gets a `ValueError`.
- The label is the text before the first underscore, case-insensitive. `parse_case_label` now also reads `SoC-HP` as -1 and `SoC-LP` as -2.

Limits that remain, stated so they are not mistaken for done: (a) only the generic populator writes the SoC rows; the others compare the number with the template text `SOC-HP` and skip them, as before, without crashing; (b) in one-file mode the SoC cases keep their extracted names and still reach no row; (c) the time-series export still reads the BoL document (WP-6); (d) no real GLX was opened: the `BoL_`/`EoL_` naming is the code's own convention, and a file that names its cases differently would have them treated as unlabelled (renamed with the file's lifecycle in two-file mode), which WP-7 has to check on real data.

Closed 2026-12-07: the PROPOSED rows and the three reading points of group A are approved (Owner, 2026-12-07). The limits (a) to (d) above remain as work (I-32, WP-6, WP-7), not as open decisions.

### D-WR-2 — Feedback components — RULED

Owner, 2026-11-02: option b, "Fill them from `O.xlsx`"; note empty.

Scope of the ruling: the components whose type resolves to `O` (OPV, OBV, OSV, OCO): 48 in the current P&ID list (E-1). It is not extended to `OPU` (5), `S` (2), `B` (1) or the blank row (1).

Owner, 2026-12-07, on those remaining types: "report the[m]". They get no output file and stay reported as failures with reason `missing_template` in the failure report and the summary, so a run containing them is `partial`. This is the existing behaviour (pinned by `test_opu_stays_a_missing_template_failure_group_b`); no code change.

Constraint: one explicit dispatch path for feedback components (the generic populator), so no valve-populator skip has to be removed. `O.xlsx` having compatible sheets (E-4) does not show that the right cells get filled; that needs a saved-workbook test (WP-2).

### D-WR-3 — Gauge-pressure reference — RULED

Owner, 2026-11-02: option b, "Use 1.0 bar everywhere"; note empty. Gauge pressure = absolute − 1.0 bar for every component family.

Impact is not yet established. The first reading was "10 components change"; the search in E-3 found a third site (`simple_component_populator.py` lines 165-166), and which populator serves which family is not settled until WP-2 repairs dispatch. The impact is therefore measured by tests across families (WP-3), not asserted.

### D-WR-4 — Pipe identity — PROVISIONAL (reading reproducible, see E-2)

Owner, 2026-11-02, verbatim: "The pipe table only uses the names in the pipe table nothing else. So the names with the functional unit code and then 3 digits."

Reading: a pipe is `<two letters><three digits>` (for example `MX508`). The text after the name (`(116)`) is not part of the identity.

Design constraints: validate the complete identifier with a pattern before extracting the key (no blind five-character cut); match output rows to pipes exactly; report non-matching rows; when rows of one pipe disagree (E-2: `MX508`, fluid `MEL` vs `MES`) report the conflict and do not pick a row.

### D-WR-5 — Pipe baseline and maxima — RULED (2026-12-07)

Owner, 2026-11-02, verbatim: "Yes BoL and keep the maximum over the time trace, neglect outliers."

The 2026-11-02 answer was not enough to implement (which BoL case, the scope of the maximum, a spike rule with parameters).

Owner, 2026-12-07: baseline "BoL 100 %"; spike rule "follow your suggestion" (the suggestion put to the owner the same day, after the request to exclude solver-related peaks). Ruled:
- *Baseline columns:* the case `BoL_100`. If it is missing, the baseline stays empty and is reported (never another case taken in its place).
- *Maximum:* computed from the time trace of each case as the highest value the signal holds for at least **T_hold = 0.2 s** (minimum-duration rule), ignoring the first **t_start = 1.0 s** of the case (start-up window). Both are settings, not constants in code.
- Every excluded peak is reported (pipe, case, time, value) so it can be checked.
- Not used: percentile/trimmed maximum (cuts real short peaks, depends on trace length).

Settled 2026-12-08 (was: "still to establish, needs a GT-POST session"): whether the existing `Max…` datasets include solver peaks no longer matters. With the owner's ruling of 2026-12-08 (D-WR-7) the pipe table no longer reads `Res-` parts at all; maxima are computed from the stored time traces (WP-10 step A, settings `pipe_max_min_hold_s`, `pipe_max_ignore_first_s`), never from the `Res-` maximum datasets. What remains true: a spike shorter than the stored trace interval is not in the trace. Reading point, default unless the owner says otherwise: the "maximum" columns take the largest filtered maximum over all cases of the selected files, each case filtered on its own.

### D-WR-6 — Source of `Position Feedback` — PENDING (investigated 2026-11-02, nothing changed)

The cell says `No` for every valve. The investigation reproduced the chain and could not establish from the code or the data what the expected source is, so the constant is left alone until the owner rules.

How the cell is produced today (each link has a test in `tests/test_write_results_position_feedback.py`): the valve populator marks a valve as having feedback only when a feedback component passes THROUGH it first (`feedback_registry`). Since WP-2 the feedback components (OPV, OBV, OSV, OCO) are type `O` and go to the generic populator (D-WR-2), so the registry stays empty. Even if one arrived, the registry key is the text after the first underscore of the long name prefixed with `PV_`/`TV_`/`BV_` (`PV_AX_OPV_201` for `AS_AX_OPV_201`) while the valve is looked up by its long name (`AS_AX_PV_201`): the two cannot meet with the current naming (they could with the old `PV_33` / `OPV_33`). The registry is also a module-level global shared by every run. The extractor copies a GT part attribute `position_feedback` into the block meta when the part has one, and nothing reads it; whether any real GT part has the attribute is not known.

Facts (measured 2026-11-02, `TH0001_BOP_Status_Components_R00V03.xlsx`, sheet `Status`, 333 rows; templates read from `01_Template_Process_Data_For_Components`):
- 53 feedback-type components: OPV 22, OBV 14, OSV 10, OPU 5, OCO 2. Every one has the description `Position Indicator`.
- By the tag convention (same functional unit, matching kind OPV-PV, OBV-BV, OSV-SV, same number) 28 of the 46 valve feedbacks pair with a valve (OPV 16, OBV 3, OSV 9) and 18 do not: `AX_OPV_401`, `FX_OPV_401`, `MX_OPV_502`, `MX_OPV_504`, `WX_OPV_402`, `WX_OPV_404`; `MX_OBV_703`, `MX_OBV_704`, `RX_OBV_702`, `RX_OBV_703`, `RX_OBV_704`, `SX_OBV_301`, `SX_OBV_304`, `SX_OBV_901`, `SX_OBV_904`, `WX_OBV_603`, `WX_OBV_701`; `SX_OSV_501`. The five OPU and two OCO have no valve kind to pair with.
- 92 valves of kind PV, SV, BV, TV: 28 have a same-unit, same-number feedback (PV 16 of 20, SV 9 of 19, BV 3 of 49, TV 0 of 4).
- The same kind and number occurs in several functional units (`BV_201` and others), so any pairing has to include the unit.
- The templates PV, SV and TV have a `Position Feedback` row (GeneralInformation row 13); PEL has one (row 11) but is served by the generic populator, which never writes it. BV, CV, RV, VV and PC have no such row, so the 3 paired BVs have no cell to show it.
- No column of the component list declares a pairing; the only text about it is the description `Position Indicator`.
- Precedent from another artifact, not a ruling for this pipeline: for the Nazara actuator chart the owner ruled (2026-10-06, D-S) that the pairing is declared in an explicit `feedback` column and never inferred from the tag.

Options:
- (a) Derive from the component list at run time by the tag convention (unit + kind + number), report the unpaired indicators in the run summary. Cheap, matches the original intent; 18 of 46 indicators stay unattributed.
- (b) Explicit declaration: a column in the component list (or a small table of its own) names the feedback of each valve; the populator reads it. Unambiguous; someone has to fill it (the 28 tag pairs would be the pre-fill).
- (c) The GLX part attribute. Not verified; needs a GT-POST session (WP-7).

Sub-questions: do BV, CV, RV, VV and PC get a `Position Feedback` row (the 3 paired BVs show it today nowhere)? What happens to an indicator with no valve (report, skip, or its own sheet)?

Owner requirement, 2026-11-02 (follow-up message): the source cannot be established from the evidence given, an explicit column populated from tag pairing is "a reasonable proposal", but "28 matches out of 46 does not authorize treating the other 18 as No. Preserve an unknown/unresolved state and report ambiguous or missing associations." So whatever source is chosen, the cell has three states, Yes, No and unresolved; "No" may only be written where the absence of a feedback is established, never as the default for a valve whose pairing is unknown, and ambiguous or missing associations are reported in the run. Implemented 2026-11-02: the cell is `Yes` where a feedback is established and `unresolved` otherwise, never `No` (`valve_populator.position_feedback_text`), and every valve left unresolved is reported in the run (`left unresolved: Position Feedback ...`, status `partial`). The text `unresolved` is the review's choice (the owner allowed it or a blank cell); `No` will be written only where the absence of a feedback is established. The authoritative source of the pairing stays pending.

My proposal, not a ruling: (b), pre-filled from (a) so the owner confirms the 28 pairs and rules on the 18 unpaired indicators once, with every valve that has no confirmed answer left unresolved. No acceptance test is written until the source is ruled; writing one now would only freeze a guess.

### D-WR-7 — Sensors, pipes and `Res-` parts — RULED (2026-12-08)

Owner, 2026-12-08 (verbatim intent):
- Missing sensor: "If a sensor is missing please throw a warning and list it in the final report."
- Sensors: track the `SN_` blocks and the `SensorConn` to the part it reads (pipe, general flow split, T-split, thermal node, catalyst brick, orifice).
- Pipe values: "You don't need to interpolate: take for the pipe the averaged mass flow and the temperature, pressure, density etc. at the inlet." This SUPERSEDES the 2026-12-07 ruling "mean of the two pipe ends" for secondary values (WP-9) and closes the mid-pipe-vs-mean question (WP-8).
- Only sensors and pipes lose their `Res-` RLTCreator blocks. Components (valves, pumps, compressors) keep them, possibly inside a `.gtc`/`.gtsub`. "The code needs to search actively for the pipe names and find the pipe and extract the values from there."
- A new toolbox part and tab for visualization of measurement data versus GT results, based on `D:\D\Toolbox\02_Python\05_MeasurmentData_Tool` (WP-11).

Implemented by WP-10 (sensors and pipes, component `Res-` locator, missing-sensor warning) and WP-11 (visualization). Consequence for earlier text: WP-8 "the owner will delete the `Res-` parts" and "No fallback to `Res-` parts" now hold for sensors and pipes only; the future work package "`Res-` parts for pipes and non-sensor components" is no longer planned (pipes done, components keep theirs).

### D-WR-8 — Excluded-peak reporting threshold — PENDING (2026-12-08)

Why: the pipe maximum (D-WR-5) reports every excluded peak. On the `PipeDiams` run that gave 2532 notes over 84 pipes, of which only 36 differ from the kept value by more than 1 %; the rest are noise in the report.
Options: (a) report a peak only when raw and kept maximum differ by more than 1 % (recommended); (b) another threshold; (c) report all, as now.
D-WR-5's "every excluded peak is reported" stays in force until this is answered.

### D-WR-9 — Actuator detection in the visualization — PENDING (2026-12-08)

Why: the visualization must tell actuator channels from sensor channels. The old tool matches a substring; a substring also hits names that merely contain the letters.
Options: (a) substring match as in the old tool; (b) token match on the underscore-separated name (for example `_co_`), stricter, may miss a differently named actuator.

### D-WR-10 — Real .mf4 sample — PENDING (2026-12-08, needs a file from the owner)

Why: pairing of measurement channel names to GT result names (WP-11) was built without a real measurement file; it cannot be verified until one is supplied.

### D-WR-11 — Gas species values (G sensors) — PENDING (open since 2026-12-07, extended 2026-12-08)

Wire each channel to its own `SN_<name>-<channel>` SignalNode, or keep the two `Res-` parts (`Res-F2_G_801`, `Res-FX_G_801`) (see WP-8, WP-9). New since the ruling of 2026-12-08: sensors lose their `Res-` blocks, so the species values (`Hydrogen_Mass%`, `Water(l)_Mass%`, `Water(g)_Mass%`) of the G sensors disappear from the output until channel nodes exist in the model.

---

## 2. Evidence

Reproduce E-1 to E-3 with one command, from the `GT_Automation_Toolbox` folder (read-only, no GT session):

    .venv\Scripts\python.exe write_results\tools\evidence_checks.py

It prints the input hashes first; the counts below describe exactly these versions.

| Input | SHA-256 |
|---|---|
| `02_List_BOP_Components/TH0001_BOP_Status_Components_R00V03.xlsx` (143,779 bytes, modified 2026-06-17) | `3752bdf0cc6452f2a6f07e3d960271922fc15b69db30dbc07e033608f74493d3` |
| `03_PipeTable/20260617_PipeList_PIDV05-01.xlsx` (22,544 bytes, modified 2026-06-17) | `e6672bac6c84eaf14029a1c55dea537fe0204ffa690e7f72ed6fb6b59ddd219b` |
| `01_Template_Process_Data_For_Components/O.xlsx` (20,965 bytes, modified 2026-04-01) | `1ca2afe605b0f9cb36e2b6280a6720decebc4b902cb332a0e9581ac7adf78fcc` |

The script's output of 2026-11-02 matched every figure in E-1 to E-3.

**E-1 — Components and missing templates.**
Check: `load_components_and_templates(C.PID_EXCEL, C.TEMPLATE_DIR)` (`write_results/Pipeline/Results_Extraction/data_loader.py`), then count `component_type` and components with `template` empty.
Result: 332 components; 57 without a template: `O` 48, `OPU` 5, `S` 2, `B` 1, blank 1. Type counts: P 52, BV 49, O 48, T 44, CV 22, PV 20, SV 19, L 9, VV 8, HE 6, CR 6, FT 5, F 5, OPU 5, PU 5, G 4, TV 4, HT 3, RV 3, CO 2, S 2, H 2, WS 2, TK 2, B 1, IE 1, PEL 1, WD 1, blank 1.
Caveat: counts describe this workbook version only.

**E-2 — Pipe names.**
Check: `read_piping_from_excel(C.PIPING_EXCEL)` for the number of keys; `excel_cache.read_sheet(C.PIPING_EXCEL, 0, header=0, engine="openpyxl")` for rows. Name = column `Name`; identifier = text before `(`, stripped; pattern `^[A-Z]{2}\d{3}$`.
Result: 423 sheet rows; 19 rows fail the pattern (17 are ` ()`, 2 are `x (969)` and `x (192)`); 404 rows pass; they form 169 distinct pipes; the reader returns 169 keys. 102 pipes have more than one row. Within those 102, `Nominal Diameter` and `Inner Diameter [mm]` never differ; `Fluid` differs in one pipe, `MX508` (`MX508 (116)` = `MEL`, `MX508 (39)` = `MES`).
Caveat: whether the 19 rejected rows should be reported or ignored is a policy point; the pattern check does not decide it.

**E-3 — Pressure offset sites.**
Check: `grep -rn "1\.01325\|101325\|ABS_TO_GAUGE_OFFSET\s*=\|def to_barg" Pipeline --include=*.py` (archive excluded).
Result: shared constant `ABS_TO_GAUGE_OFFSET = 1.0` at `Pipeline/config.py:96`, imported by `he_populator`, `reactor_populator`, `sensor_populator`, `valve_populator`. Local `= 1.01325` at line 8 of `compressor_populator`, `heater_populator`, `pump_populator`. A third site subtracts 1.01325 inline: `simple_component_populator.py:165-166`. Seven populators define their own `to_barg()`.
Caveat: this is a static search. It does not show which populator writes which component's saved values.

**E-4 — `O.xlsx` structure.**
Check: `openpyxl.load_workbook(...O.xlsx)`, first rows of each sheet.
Result: sheet `GeneralInformation` (A1:C28: Date of file creation, Simulation file name, Project, P&ID Revision, P&ID Number, Designation, Nominal diameter, Measurement accuracy (end of life), Fluid, Fluid composition, Fluid min/max density) and sheet `OperatingPoints` (A1:D25: System state, Operating point, `Pressure [barg]`, `Temperature [°C]`; rows BoL/EoL × SOC-LP, SOC-HP, 0, 20 to 100).
Caveat: shows the layout only, not that the generic populator fills the correct cells.

**E-6 — Fixing the merge alone makes every component fail (experiment, 2026-11-02).**
Check: in the end-to-end world, patch `orchestrator.merge_glx_data` to carry `meta` through (no production change) and run `run_pipeline()`; this is the test `TestKeepingMetaAloneIsNotEnough`.
Result: no workbook is saved and all three components fail with `population_error`. The pump: `'int' object has no attribute 'endswith'` (its OperatingPoints writer iterates the header map `{column: label}` and calls `.endswith` on the column number). The valve and the sensor: `Cannot convert <document object> to Excel`, because `meta["source_file"]` is the GT document object and the generic populator writes it into the "Simulation file name" cell (`glx_res_extractor.py` line 248, `simple_component_populator.py` line 150).
Resolved by WP-2 (the merge keeps meta, the source is a plain path, the contract is fixed); the test that pinned it was removed with the fix.
Caveat: the "document object" is a fake in this world. A real GT document is also not a cell value, but its exact error text was not observed.

**E-5 — Not measured.**
Case names inside the real GLX files were not read (needs a GT-POST session); whether BoL and EoL case names collide today is unknown. What the `Max…` datasets contain is unknown.

---

## 3. Decisions by group (A to E ruled 2026-12-07)

**A — Lifecycle (D-WR-1).** RULED 2026-12-07 (Owner, 2026-12-07: "A sounds proper"), approving what was implemented on 2026-11-02: (1) in two-file mode a case that disagrees with its file is reported, then excluded (implemented: a run error, status `partial`); (2) SoC cases are kept with their source lifecycle (implemented in two-file mode; `SoC-HP` becomes `BoL_SoC-HP` / `EoL_SoC-HP`); (3) whether the component tables should obey the GUI export mode (default: no, nothing changed). If the owner answers differently, the change is in `Pipeline/lifecycle_merge.py` only.

**B — Feedback types (D-WR-2).** RULED 2026-12-07: the types resolving to `O` use `O.xlsx`; `OPU` (5), `S` (2), `B` (1) and the blank row (1) are reported as `missing_template` failures (existing behaviour).

**C — Pipe baseline (D-WR-5, part 1).** RULED 2026-12-07: `BoL_100`; missing → empty and reported.

**D — Pipe maxima (D-WR-5, part 2).** The case and time scope of the maximum, and a spike rule with explicit parameters (duration or threshold). Owner, 2026-12-07: the rule must exclude solver-related peaks; RULED the same day: maximum held for at least 0.2 s, first 1.0 s ignored, both as settings, excluded peaks reported (see D-WR-5).

**E — CSV export format.** RULED 2026-12-07 (Owner, 2026-12-07: "keep comma and decimal point"). The time-series CSV keeps the comma delimiter and the dot decimal; no change. WP-6 no longer waits on this.

D-WR-4's one remaining point defaults to "report a conflict": it does not need a first-or-last choice.

---

## 4. Work packages (testable, in order)

Every package ends with its tests green and no change to an unresolved policy. Unresolved numerical policies stay out of implementation. WP-0 and WP-1 do not depend on groups A to E; that is a dependency assessment, not a ruling on them. Lifecycle filtering, the unsupported-type policy and the pipe numerical policies stay outside both.

**WP-0 — Regression harness.** Two layers, kept in separate files so a known defect never blocks finishing the harness:
- *Characterization tests* assert what the code does today and pass today. Each is named after its finding and states that it records current behaviour.
- *Acceptance tests* assert the desired behaviour and are marked `xfail(strict=True)` with the work package that fixes them. When a fix lands the test starts passing and strict mode forces the marker to be removed.

Focused tests, one per finding (a single valve/pump/sensor scenario cannot verify them all):
- I-1: the merge keeps or drops `meta`.
- I-2: the valve and sensor header-helper call against the helper's real signature.
- I-3: the unit table's literals against real Unicode units.
- I-4: feedback template attachment (`OPV`, `OBV`, `OSV`, `OCO` against `TYPE_MAP` and the template folder).
- I-5: time-series document selection for each export mode, and the CSV header content.
- I-6: pressure and pressure-drop signals with the same unit and position in one case.

Plus one end-to-end scenario: a valve, a pump and a sensor with distinguishable BoL and EoL values, generated workbooks, extraction → merge → population, saved files reopened and read. Extend the shared fakes only for the GLX result-tree calls these paths use.
Acceptance: every finding I-1 to I-6 has a characterization test that passes today and an acceptance test that fails strictly; the end-to-end scenario runs and distinguishes wrong content from successful file creation.

*Status 2026-11-02, WP-0 test layers built.* Test command, as recorded (pytest cannot write to its default temp folder on this machine, so the base temp directory is explicit):

    .venv\Scripts\python.exe -m pytest tests -p no:cacheprovider --basetemp=<a writable folder>

Result: 771 passed, 15 xfailed. Nothing under `Pipeline/` changed.

Focused layer (fake result tree, `tests/glx_fakes.py`): `test_write_results_characterization.py` (17 pass) and `test_write_results_acceptance.py` (7 xfail). I-1, I-2, I-3, I-4, I-6 and the BoL-only document and unitless header of I-5 are reproduced at code level.

End-to-end layer (`tests/write_results_world.py` generates three templates, a component list and a fake BoL and EoL GLX; `run_pipeline()` runs for real, the saved workbooks are reopened): `test_write_results_e2e_characterization.py` (14 pass) and `test_write_results_e2e_acceptance.py` (8 xfail, each `xfail(strict=True, raises=AssertionError)` so only a wrong result counts and a crash cannot hide behind the marker). Each acceptance test was re-run with `--runxfail` and fails with the wrong-result message it claims. Covered: workbook naming, component identity, which populator is chosen (spied, not called through), OperatingPoints values per component and per case placement (`BoL_100`, `BoL_50`, `EoL_100`) specified independently from the inputs with the ruled 1.0 bar offset, EoL time-series document selection through `run_pipeline()`, a workbook-save failure reaching the summary as `population_error`, and session cleanup.

What is still not covered, and why:
- the EoL assertion checks only that the EoL document reaches extraction; whether the BoL one also does, and how conflicting cases are reported, wait on group A;
- fluid names, `OPU`/`S`/`B`, pipe and CSV behaviour have no end-to-end test (pending groups B to E, and WP-5/WP-6);
- the fake GLX is shaped by reading the extractor, so it shows the code's behaviour for that shape, not what a real GLX contains (E-5).

**WP-1 — Truthful outcomes.** Outcome contract (the run returns one of four results plus counts):

| Result | Meaning |
|---|---|
| successful | every requested item in every category is written or on the by-design skip list; zero failures; counts reconcile |
| partial | the run reached its end, and at least one item failed, or counts do not reconcile |
| failed | the run aborted, or nothing could be written, including a failure before any document was opened (missing `GTIHOME`, session start, template folder, document open) |
| cancelled | `OperationCancelled` was raised; counts so far are reported |

Categories and their unit: component workbooks (one per component), pipes (one per requested pipe, written only if the SAVED pipe list holds a populated row for it), time-series CSV files (one per series; a series with no data is skipped, a file that could not be written is failed). For each: requested = written + skipped + failed + unprocessed; a mismatch is itself reported as an error. `unprocessed` is the items a stopped run never reached.
Rules: a failure while writing the summary or failure report is added to the result as a secondary error and never replaces the original exception; GT POST cleanup runs on every path; `finalize()` runs in a `finally` with the matching result; a clean run removes or replaces the previous run's failure report. Keep the workbook-save failure-injection test as regression coverage (I-7 is refuted, the behaviour is correct).
Acceptance: injected failures in extraction, workbook save, summary write, time series and startup (before document opening) each produce the right result and counts; a subsequent clean run cannot inherit the previous failure report; cleanup is asserted on success, failure and cancel.
Depends on: nothing.

*Return/raise contract, confirmed 2026-11-02.* `run_pipeline()` RETURNS a `RunResult` for a run that reaches its end (successful or partial). A failed or cancelled run RAISES the original exception, unchanged in type and message, after writing its result to the summary; the full `RunResult` is attached to it as `exc.run_result`. Preserving the exception behaviour matters more than returning all four results. Documented in `run_result.py`, `DOCUMENTATION.md` (Tab 3) and here.

*Status 2026-11-02, WP-1 implemented in two slices.* Files: `Pipeline/run_result.py` (new), `orchestrator.py`, `Results_Creation/summary_writer.py`, `sensor_timeseries_csv_writer.py`, `write_pipe_table.py`, `gui/tabs/results_tab.py`; tests `test_write_results_outcomes.py` and `test_write_results_outcome_gaps.py`. Result with the recorded test command: 881 passed, 7 xfailed (after WP-2).

Slice 1: the four results and counts, the whole run (startup included) in one try, the summary finalized in a `finally`, a reporting error never replacing the original exception, GT cleanup on every path, no stale failure report after a clean or cancelled run, the GUI showing the result.

Slice 2, from review of slice 1:
- *CSV failures.* The writer now returns what it did (written, skipped, failed per file). The time-series count is per CSV file, taken from the writer, and a per-file failure or a sensor with no data at all is an error, so the run is partial. An exception in the extraction itself is reported as an error with zero files counted (the file count is unknown and is not guessed).
- *Status and file agree.* The failure report and diagnostics are written first, the status and errors are settled from their outcome, and only then is the summary file written, so the file and the returned result say the same. Only an error writing the summary file itself cannot be in that file; it is added to the returned errors.
- *The result on the exception.* A failed or cancelled run attaches the full `RunResult` to the original exception (`exc.run_result`), including secondary reporting errors; the GUI shows the counts and errors from it.
- *Interrupted phases.* The component phase fills its counts as it goes (the previous component's outcome is synced before each progress step, where a cancel can fire); what the run never reached is `unprocessed`, so a run cancelled after two of three workbooks reports `written 2, unprocessed 1`. The pipe phase sets `requested` as soon as the pipe list is read.
- *Artifact paths.* `RunResult.summary_json` and `failed_xlsx` are the files THIS run wrote successfully, taken from the summary writer (`SummaryWriter.produced`), or None. `Path.exists()` is not used: a previous run's file exists too, so a run whose own write failed would have reported the old one. A partial run caused only by time-series or reporting errors has no failure workbook and says so. Tested with a previous run's files left on disk and the current write made to fail.
- *Pipes.* A pipe counts as written only if the SAVED filled pipe list holds a populated row for it (`confirm_filled_rows`, which reopens the file and uses the fill's own row matching). Extracting values for a pipe is not enough: no row may match it, and a matched row may have received nothing. This is not a decision about pipe identity (D-WR-4 stays provisional); `P1` still catches `P10`, which is WP-5.
- *Tk.* Nothing a worker thread runs calls Tk. `ProgressReporter._on_ui_thread` used to call `root.after(0, fn)` from the worker, and so did `TkLogHandler.emit` for every log line, so the first version of this change (`after(0, ...)` from the worker) still depended on Tk marshalling the call. There is now a `UiQueue` (`toolbox/progress.py`): `post(fn)` only puts `fn` on a thread-safe queue, and the main thread drains it from a 50 ms `after` poll (at most 200 functions per tick). `App` owns one, starts it on the main thread, and passes it to the reporter and the log handler; `ResultsTab._run` posts its outcome to it. A real hidden Tk window with real threads showed that `_run` had been reading the form with `Entry.get()` from the worker, which Tk refuses unless a main loop is running; the form is now read on the main thread in `_collect_params` and handed to the worker. The old `root.after` path remains as the fallback for a reporter or handler built without a queue, and a test records that it IS a Tk call from the worker.

Mutation-checked: five specific breakages (no `run_result` on the exception, status settled before the report errors, no failure sync before a cancel, a pipe counted without checking the saved file, per-file CSV failures not propagated) are each caught by at least one test, and the files were restored byte-for-byte.

Still open, and stated plainly:
- *A half-launched GT session.* If `Application.get_instance` itself raises after launching a process, nothing here can close it: the library gives this code no handle to it. This is the ownership item already on record; WP-1 does not close it.
- *Skipped by design* is always 0: the policy for `OPU`/`S`/`B` and feedback types is pending (group B), so those components count as failed.
- The other tabs (Component Creation, Version Update, Delete Files, Piping) still read widgets and show dialogs from their worker threads. They benefit from the queue only through the reporter and the log handler; reading their forms and showing their dialogs on the main thread is not done.
- The Tk tests use a real, hidden Tk root with real threads, so they show real Tk behaviour; they skip where Tk cannot start. No window was ever looked at, so layout and appearance are untested.

**WP-2 — Identity, merge and dispatch.** Preserve `meta` through the merge; take `name_short` from the component records; one header-helper contract for all populators; lifecycle filtering per D-WR-1 with the conflict report; the `O` feedback path per D-WR-2; type table, available templates and dispatcher aligned for every supported type; corrected unit-literal encoding where needed. Also check saved-workbook fidelity once: whether the sensitivity label and custom XML parts survive an `openpyxl` load and save of a labelled template, and document the loss or the remedy.
Acceptance: valve, pump and sensor reach their intended populators and keep both lifecycles; saved-workbook test for the `O` template cells; every supported type passes the same dispatch/template check; the fidelity check has a recorded result.
Depends on: WP-0; group A and B answers for the filtering and `OPU`/`S`/`B` parts only.

*Status 2026-11-02, WP-2 settled scope implemented.* New: `Pipeline/Population/sheet_helpers.py`; tests `test_write_results_wp2.py` (59). Changed: `orchestrator.py`, `template_populator.py`, `valve_/sensor_/reactor_/he_/pump_/heater_/compressor_populator.py`, `glx_res_extractor.py`, `glx_runner.py`, `config.py`. Result: 881 passed, 7 xfailed.

Done:
- *Metadata survives the merge, by what a difference means* (`Pipeline/lifecycle_merge.py`). Provenance (`created`, `source_file`, `source_path`, `resolved_via`) differs between two files by design: the first is kept, file names and paths are collected in `source_files` and `source_paths`, and a difference is never a conflict. Sets: `plot_labels` is an ordered union (the first source's order, labels only the later source has appended in its order; a different relative order of the common labels is noted in the log, not an error, because the populators take their columns from the template) and `positions` a sorted union. Properties (the valve geometry, the fail position, anything else): two non-empty values that differ mean the two files do not describe the same component, so the value is WITHHELD, the key is listed in `meta_conflicts` and the run reports it as an error; a value missing in one source is taken from the other. Withholding is deliberate: recording a conflict would not make a picked nominal diameter correct. Copies are deep, so a merged block never aliases a source.
- *Identity comes from the component list.* `_with_identity` sets `name_short`, `component_long`, `component_type` (the normalised type, `O` for feedback), `raw_type` and `pid` on each block before population.
- *The type decides the populator.* Dispatch uses `component_type`; the old name-substring detectors are the fallback only for a caller that supplies none, and a test pins that. The substrings misfire: `CO` is the functional-unit code of every component of that unit and is inside `OCO`, `PU` is inside `OPU`. Valve and sensor type detection had the same flaw one level down: `extract_prefix` and `sensor_prefix` returned the text before the FIRST underscore of the long name, which is the functional-unit code (`AS` for `AS_AX_PV_201`), so the valve populator recognised no valve and returned without writing anything, silently.
- *One header-helper contract.* The shared helper's real signature is `(ws, labels, *, diag=False) -> {column: label}`. `sheet_helpers.py` names what the consumers actually need: `header_text_columns` (valve, reactor, HE: header text as written), `canonical_columns` (sensor: canonical label through the shared helper), `label_rows` (the GeneralInformation sheet of all four, writing the value column only so the template's unit cells are kept). Pump, heater and compressor iterated the shared helper's result backwards (`for label, col` over `{column: label}`), so the pump raised on `.endswith`, the heater and compressor operating-point writers raised the same way, and their mixture writers wrote nothing.
- *The source is plain.* The extractor stores `source_file` (the file name) and `source_path`, never the GT document object; the orchestrator passes the BoL and EoL paths. Block meta is JSON-serialisable (tested).
- *Unit literals.* Double-encoded `Â°C` and `Â·` in the extractor's unit tables, the valve temperature header label and the HE labels, and `â€“` in the HE designation, are the real characters. This is classification only: values are still not converted (WP-4).
- *Type O.* `TYPE_MAP` has `O`, so feedback components (OPV, OBV, OSV, OCO) get `O.xlsx`, and dispatch sends them to the generic populator (D-WR-2). The valve populator's skip of feedback valves is untouched and no longer reached for them.
- *Saved workbooks verified.* End to end through `run_pipeline()`: long-name files, each component reaching its own populator, valve, pump (temperature), sensor and feedback (temperature) values per case, valve gauge pressures and pressure drop, GeneralInformation project fields, a case a component lacks left empty.

Mutation-checked: ten specific breakages (merge dropping meta, dispatch ignoring the type, the pump loop backwards, valve type from the name prefix, `source_file` the document object, the valve label double-encoded, identity without the type, `O` missing from the type table, GeneralInformation labels not normalised, canonical columns not inverted) are each caught, and the files were restored byte-for-byte.

Deferred, with the current behaviour stated and pinned by a test:
- *Lifecycle filtering (group A).* Done afterwards on the same day, see D-WR-1. The EoL time-series document is still the BoL one (WP-6).
- *Unsupported types (group B).* `OPU` stays a `missing_template` failure (pinned: 5 requested, 4 written, 1 failed); `S`, `B` and the blank type are unchanged.
- *Saved-workbook fidelity.* Whether `openpyxl` load and save keeps the sensitivity label and custom XML of a real labelled template is not checked; it needs a real template and is still open.

Findings from this work, not fixed (each has a work package):
- *The generic populator writes absolute pressure under a `[barg]` header* and rounds every number to one decimal, so every component it serves (type O, tanks, water separators, drainers, ion exchangers, power electronics) is affected. Pinned as an expected failure (2.5 where 1.5 is expected); fixed in WP-3 (unit conversion beyond bar stays WP-4).
- *The sensor writer converts every signal whose name contains `Pressure`*, which includes `PressureDrop_bar` of an `FT`, so a pressure drop would lose 1.0 bar. Fixed in WP-3.
- *`Position Feedback` was always `No` (now `unresolved`, see D-WR-6).* The valve populator used to learn which valves have feedback from the feedback components passing through it; they no longer do, and the registry was order-dependent and keyed inconsistently anyway. Investigated separately; the expected source is an owner decision, see D-WR-6.
- *The dedicated populators run in production for the first time.* Until now the merge dropped the type, so everything went to the generic one. HE, reactor, heater, compressor and pump components now reach their own populators. A component that used to be written generically may now be recorded as `population_error`, visibly, instead. Their saved workbooks are now covered end to end, see the next block.
- *Template workbooks are opened and never closed* (`ResourceWarning: unclosed file` in tests): production code holds a handle on each template file until garbage collection.

*Status 2026-11-02, activated populators covered end to end.* `run_pipeline()` over a world with one heater, compressor, heat exchanger and reactor next to the valve, pump and sensor: templates whose OperatingPoints headers and GeneralInformation rows are copied from the real ones (read 2026-11-02), fake BoL and EoL parts, saved workbooks reopened. Files: `tests/write_results_families.py` (data and templates), helpers in `tests/write_results_world.py`, `tests/test_write_results_families.py` (42 tests that pass) and `tests/test_write_results_families_acceptance.py` (22 strict expected failures). Result: 923 passed, 29 xfailed. Mutation-checked: twelve breakages (four dispatch losses, the heater line corrupted again, a backwards header map, a case-placement error, hot/cold signal swaps, the offset back to 1.01325, a wrong statistic, a lost factor 1000) are each caught; files restored byte for byte.

What the tests assert today: each family reaches its own populator exactly once; the header row is not rewritten; numbers land at their own case (BoL_100, BoL_50, EoL_100) and nothing is written at a case the run lacks; HE hot and cold sides are filled from their own signals; HE and reactor gauge pressures use the ruled 1.0 bar (they read it from config); pressure drops are differences; GeneralInformation statistics and the HE worst-case rows; unit text the template holds in column C survives the reactor and HE writers.

The activated populators are NOT accepted: required columns are still empty (each one linked below to a finding and a work package, and since 2026-11-02 guarded by a test that names every unfilled header and its reason).

Defects found by this coverage:
- *Fixed:* `write_heater_general_information` contained the corrupted line `helpersws_info, triples, diag=diag` (a tuple unpack of `diag`), so every heater raised `TypeError` in the GeneralInformation writer and was recorded as `population_error`. Present in the committed code, never reached before WP-2. Now `helpers["write_first_page"](ws_info, triples, diag=diag)`.
- *Pinned, then fixed in WP-3 (same day):* heater and compressor subtract 1.01325 (operating-point cells and GeneralInformation); GeneralInformation values are rounded to one decimal in the cell (compressor density 1.234 is saved as 1.2). The heater writer converts `PressureDrop_bar` like an absolute pressure (a direct call returns -0.61325 for 0.4); the saved cell is right only because the mixture writer then overwrites the column with the raw value, because the shared header map returns every `PSEUDO_OK` column for any label list.
- *Pinned, WP-2b (label accepted by the owner 2026-11-02; fixed the same day, see its status block):* header vocabulary. The shared map knows `temperature inlet`, `density inlet`, `cp inlet`; the real heater and compressor headers say `Temperature at inlet`, `Temperature at outlet`, `Density at inlet`, `cp at inlet`, so those columns are never filled although the value was extracted. The reactor label table says `[degC]` and `Pressure at outlet`; the template says `[°C]` and `Pressure outlet`, so reactor temperatures and outlet pressure are never filled. `populate_he()` takes no project, revision or file arguments and writes the config constants (`Nazara`, `V02`, `PipeDiams`) into GeneralInformation instead of the values of the run.
- *Pinned, WP-4:* the compressor coolant signals share position and parameter with the fluid signals (Inlet + temperature, Inlet + pressure, no position + mass flow); the extractor keeps the first (I-6), so in this fake (fluid datasets first) every coolant value except the pressure drop is lost. Order in a real GLX is not known. No mixture cell is written for any family: the extractor files every `..._<species>_molefrac` plot under `case["species"]`; the heater and compressor look for those names in the parameter map; the reactor and HE need fluid information the orchestrator always passes as `{}`. `H2` is not in the extractor species list (the reactor lists `Inlet-Mixture_H2_molefrac`), and `Outlet-Mixture_*` has no bucket of its own: it lands in `Inlet_Mixture` and overwrites the inlet fraction.
- *Reported failure, characterised:* an HE block with no species fails with `IndexError` (`populate_he` indexes the first species of each side unchecked); the failure is recorded as `population_error` and the other components are written. The message is poor; the behaviour is truthful.
- *Pinned as the current state, not as an expectation (owner or template questions):* the HE fluid names are the first species token (`H2Og`, `H2Ol`) because `FLUID_CODE_MAP` is keyed by `'1'..'9'`, so the phase-transition check, which only knows `water` and `methanol`, always answers `No` (fluid-column interpretation, WP-4); the HE cold-side header reads `cp inlet [W/(mK)]`, a conductivity unit, so the cold specific heat is never written; the reactor template has a second density column, `Density inlet [kg/m3]`, that nothing writes; the compressor template column `Coolant heat [W]` has no source in the populator.

*Real-GLX inspection 2026-11-02, first part (completed in the block that follows it).* Asked for before the next implementation slice. What was established, and from what:
- *The configured GLX* is `PipeDiams.glx` (2.18 GB, 2026-06-29), 12 cases. A GT-POST session opened it read-only and ran the real extractor for 41 representative components (every HT, CO, HE, CR, PU, OPU and OCO of the list, two of each other kind): 23 of the 41 have NO result part under RLTCreator/Main (top-level or subassembly) in this file. Missing: all three heaters (`AX_HT_201`, `RX_HT_101`, `RX_HT_801`), the compressor `AX_CO_201` (`FX_CO_801` is present), the heat exchangers `AX_HE_201` and `CX_HE_901`, the reactors `FX_CR_801` and `RX_CR_801`, the pumps `WX_PU_401` and `WX_PU_402`, every feedback component probed (`OPV`, `OPU`, `OCO`), the valve `AX_PV_401`, the sensor `SX_P_001`, the tanks `CX_TK_301` and `CX_TK_901`. Present: `CX_HE_301`, `MX_HE_501`, `RX_HE_801`, `WX_HE_601`, `RX_CR_101/102/601/602`, `CX_PU_301`, `CX_PU_901`, `MX_PU_501`, `FX_CO_801`, `AX_BV_201`, `AX_FT_201`, `AX_PV_201`, `AX_P_201`, `CX_BV_906`, `CX_FT_301`. Consequence: the heater populator and (but for one component) the compressor populator cannot be checked against this file; components without a part are reported as failed by the run, and nothing in their workbook is a defect of the populator.
- *The March 2026 dump* (`99_Process_Summary/res_components_rlt.json`, 126 parts, EoL only, older model): case names `EoL_-2`, `EoL_-1`, `EoL_0`, `EoL_10` ... `EoL_100` (13); no HT or CO; HE blocks carry `Hot-`/`Cold-` signals with `cpInlet_JkgK` (unit `J/kg-K`) and species buckets `Hot_Mixture` and `Cold_Mixture`; CR blocks carry `Inlet-Temperature`, `Inlet-Pressure`, `Permeate-Pressure`, `Retentate-Mixture_H2_molefrac` and `Inlet-Mixture_*` species and NO `Outlet-Temperature` or `PressureOutlet_bar`; FT carries `PressureLoss_bar`, not `PressureDrop_bar`. This dump is older than the GLX and is evidence of the naming style, not of the current signals.
- *Not obtained, and why:* the signal and case names of the present GLX for the families. My first probe lost its extraction when a bug in its raw listing raised (dataset objects have `entity_name`, not `name`), and the session did not exit: GT-POST (v2026, PID 25308, started 17:02:39 by the probe) kept running after `close(force=True)`, with a Java stack in `GTPost.canExit` trying to open a dialog in a hidden session. A second probe then failed in `Application.get_instance` against that process. I asked to stop that one process and was denied, so it is still running and needs the owner's decision (stop PID 25308, or allow a probe on another port). The same close call is what `_close_gt_post_session` uses in production, so whether a production run leaves a session behind is open (finding I-27); the memory item on the ownership of a launched GT session stays open.
- *What the evidence already settles or contradicts:* (a) the real file has fewer cases (12) than the March dump (13); which case is missing, and what the SoC cases are called now, was not captured. (b) `config.SOC_MAP` is never used and contradicts the live code (`SOC-LP` = -1 there; the extractor, the generic writer and `parse_case_label` take -1 as `SoC-HP`): finding I-26, which of them is right is not established, and the SoC rows the generic populator writes in two-file mode depend on it. (c) The reactor populator expects `Outlet-Temperature` and `PressureOutlet_bar`, which the March CR blocks do not have: those two columns may be empty in a real run for a reason that is not a header problem; the current GLX has to say.

*Run report, 2026-11-02.* Problems met while populating a component reach the run as errors (status `partial`) through one channel, `orchestrator.population_issue_messages`, with a kind per reason: `unit` (a header or dataset in a unit that does not fit, no value written), `soc` (state-of-charge rows held back), `unresolved` (Position Feedback), `collision` (a signal that two names give differently). Consequence the owner should know: while D-WR-6 and I-26 are open, every run that contains a valve with a `Position Feedback` row (PV, SV, TV) is `partial` for that reason alone.

*Real-GLX inspection 2026-11-02, second part.* Owner's instructions: stop the orphaned process after verifying it, free port 25335, persist the probe's findings incrementally, inspect the real file without the production extractor, record the shutdown evidence, and resolve the SoC contradiction before accepting SoC values. PID 25308 was verified (v2026 `java.exe`, started 17:02:39, the only listener on 25335, no children) and stopped with approval; the v2027 sessions (5 processes) were never touched. The probe is `write_results/tools/probe_glx.py` (JSONL, written record by record; it needs no production extraction).
- *Case names.* `PipeDiams.glx` has 12 cases, case numbers 1 to 12, `case_label` equal to the name: `EoL_-2`, `EoL_-1`, `EoL_0`, `EoL_20`, `EoL_30`, `BoL_40`, `BoL_50`, ..., `BoL_100`. One file mixes both lifecycles, so with one file selected everything in it is used (the confirmed rule). The state-of-charge cases are already lifecycle-labelled (`EoL_-2`, `EoL_-1`); the datasets' X values are the case numbers 1 to 12, so the extractor's branch that turns X = -1 / -2 into `SoC-HP` / `SoC-LP` never fires for this file.
- *Values.* Every signal holds the SAME value in all 12 cases (for example the pump `MX_PU_501` flow is 3.6e-15 kg/h and the pressure 5 bar in every case), so this file cannot verify case placement, the BoL/EoL split or what -1 and -2 mean. It is a coverage and naming sample, not a representative operating-point result set.
- *The SoC contradiction (I-26) is not resolvable from this file.* Nothing in the GLX says which of `_-1` and `_-2` is high or low (`properties` of a case was not read); `config.SOC_MAP` (unused) says -1 is SOC-LP, the generic writer says -1 is SOC-HP. RULED 2026-11-03 (owner, verbatim: "-1 is SOC LP and -2 is SOC HP"): `ASSIGNMENT = {-1: "SOC-LP", -2: "SOC-HP"}` in `Pipeline/soc.py`. What follows describes the mechanism that was built while it was undecided and still holds. There is ONE definition, `Pipeline/soc.py`. Extraction (`map_case_label`), the case-label parser (`parse_case_label`) and the generic writer all ask it; the conflicting definitions (`config.SOC_MAP`, the extractor's X = -1 branch, the generic writer's inline table, the parser's) are gone, and a test fails if any file other than `soc.py` names the assignment. While it is undecided the generic writer writes NOTHING under a SOC row, a state-of-charge label parses to a non-number (`soc.UNASSIGNED`) that no writer can take for an operating point, and the run reports the rows it held back (`state-of-charge rows held back: ...`, run status `partial`). The other populators never wrote SoC rows. A boolean "confirmed" switch could not have resolved contradictory mappings, so there is none: the ruling is set in `soc.py` and everything follows; a test shows that swapping it swaps the rows, and tests for the undecided state (`ASSIGNMENT = None`) still hold the rows back and report them. After the ruling, a run with SoC cases writes them into the generic populator's SOC rows (case `_-1` into `SOC-LP`, `_-2` into `SOC-HP`) and no longer reports them as held back. Tests: `test_write_results_lifecycle.py` (the ruling, the parser, extraction, two files, the real case names `EoL_-1` / `EoL_-2`).
- *Coverage of the component list* (332 components against the 321 part names): 167 have a part under the exact name, 3 exist under a variant name and are reported as `no_glx_data` although the data is there (`AX_CV_201` is `Res-AX_CV_201-1`, `AX_CO_201` is `Res-AX_CO_201-1`, `WX_PU_401` is `Res-NC_WX_PU_401`: finding I-31), 162 have none (all 53 feedback components, 3 heaters, 2 HE, 2 CR, 1 PU, many valves and sensors). The three heaters of the list (`AX_HT_201`, `RX_HT_101`, `RX_HT_801`) are absent while the file has `RX_HT_501`, which is not in the list. These are coverage and list-versus-model limits of this file, not populator defects. Another representative GLX for heater, compressor, HE and CR is still to be found; candidates are the other system results in the same folder (`260429_SysMemProc_V04_Assembly-*.glx`, the `...SimpleHE401...` runs) and the standalone component results in the component database; none was opened.
- *Real signals per family* (all units as GT reports them):
  - *Heater* `RX_HT_501`: `MassFlow_kgh`, `TemperatureInlet_C`, `PressureInlet_bar`, `DensityInlet_kgm3`, `PressureOutlet_bar`, `VolumeFlow_m3h`, `PressureDrop_bar`, `Heat_W`, `Mixture_MeOHl_molefraction`, `cpInlet_JkgK`. The names are the ones the populator reads; there is NO outlet temperature (I-30: the template column `Temperature at outlet [°C]` has no source and is reported unavailable).
  - *Compressor* `FX_CO_801`, `F2_CO_801`: mass flow, inlet temperature, inlet and outlet pressure, inlet density, volume flow, `TemperatureRise_C`, `PressureRise_bar`; `AX_CO_201-1` adds `PressureRatio_-`, three `Mixture_*_molefrac` and the four coolant signals (`Coolant_TemperatureInlet_C`, `Coolant_PressureInlet_bar`, `Coolant_MassFlow_kgh`, `Coolant_PressureDrop_bar`) and has `DensityInlet_kgm3` twice. There is NO coolant heat signal anywhere (I-23 settled: unavailable).
  - *HE* (`CX_HE_301`, `MX_HE_501`, `RX_HE_801`, `WX_HE_401`, `WX_HE_601`): the signals the HE populator reads, with the `Hot-` and `Cold-` prefixes, `Hot-cpInlet_JkgK` and `Cold-cpInlet_JkgK` in J/kg-K, species per side. Evidence for I-24: the signal available for the cold side is a specific heat in J/kg-K, and the header says `[W/(mK)]`, a conductivity unit. The dimensions are inconsistent; that confirms a mismatch, not which quantity the template owner intended (a conductivity column and a mislabelled specific-heat column both fit the header). Nothing is mapped and the column is reported every run until the owner confirms the intent. One hot species label uses an underscore (`Hot_Mixture_CO2_molefrac`) next to hyphen ones.
  - *Reactor*: `RX_CR_601` / `602` have `TemperatureInlet_C`, `TemperatureOutlet_C`, `Heat_W`, `PressureInlet_bar`, `PressureOutlet_bar`, `DensityInlet_kgm3`, inlet and outlet species, `cpInlet_JkgK`, `cpOutlet_JkgK`; `RX_CR_101` / `102` have `PressureOutlet` without a unit suffix (unit bar) and `102` has `Retentate-` and `Permeate-` outputs. No volume flow. The populator was written for `Inlet-Temperature`, `Inlet-Pressure`, `Outlet-Temperature`, so on this file only mass flow, density and heat matched (I-29, fixed: each current name is read as the older one it stands for). The second density column (I-25): the only density is `DensityInlet_kgm3`; there are `cpInlet` and `cpOutlet`; nothing says what a second density column means, so it stays empty.
  - *Pump*: `MX_PU_501` has `PressureInlet_bar` and `PressureOutlet_bar`; `CX_PU_301`, `CX_PU_901` and `NC_WX_PU_401` have `PressureInletPressureOutlet_bar` and no `PressureInlet_bar`; `WX_PU_401` has `PressureOutlet` without a suffix. Pump inlet pressure is therefore empty for three of four pumps and the label `PressureInletPressureOutlet_bar` has no established meaning (I-28, open: needs the model owner).
- *Shutdown evidence (I-27).* Three GT-POST sessions started from this machine through `Application.get_instance(application_type="gtpost", port=25335)` and ended through the production sequence (close each document, then `app.close(force=True)`): PID 25308 (first probe), PID 43588 (third probe), PID 42688 (fourth probe). In each case the process was still alive and listening on 25335 after the close. For the last one the probe recorded the evidence: java PIDs before `[6156, 10828, 20792, 23180, 36388]`, launched `[42688]`, `document_close` returned, `app_close` returned `None`, and 42688 was alive and listening at 2, 5, 10, 20 and 40 seconds. The earlier Java stack was `GTPost.canExit` trying to open a dialog from a session whose `set_visible` does not exist (`GtpostApplication` has no such method; production swallows that error). The third probe's own "port free" readings were wrong: `netstat` prints the state in the display language, so the filter matched nothing (fixed: the probe now keys on the foreign address). Each orphan was stopped after verifying path, start time and listener, with the tool approval requested for that PID; 25335 was confirmed free each time. Whether a production run leaves a session behind was not measured (no production run was made), but it uses the same call. `close_all` was tested afterwards, see the next bullet.
- *`close_all` (owner asked for an isolated test).* Documented scope, from the API source (`gtisoft/core/application.py` in `gtsuite.jar`, read, not run): `Application.close_all(force=False)` is a STATIC method that calls `close(force)` on every `Application` instance CONNECTED BY THE CALLING PYTHON PROCESS (its private `__instances` map, keyed by port); it cannot reach another process's sessions, so the v2027 sessions are out of its reach; it is also registered with `atexit` with `force=False`. `close(force)` asks the application to shut itself down; by default GUI instances and `-persistent` headless ones ignore it, `force=True` makes it exit. The API keeps no handle to the process it launches (the `Popen` object is local to `__create_headless_instance`), which is the ownership gap. Two isolated sessions on port 25335, each after confirming the port was free and that the probe's own application was the only registered instance: (1) NO document opened, then `close_all(True)`: the launched java process (24412) was gone 2 seconds later and stayed gone, the port was released; (2) ONE tiny document (`STA_GLNH-50-80.glx`) opened and closed, then `close_all(True)`: the launched process (43648) was still alive and listening 2, 5, 10, 20, 40 and 60 seconds later and had to be stopped. `close_all(True)` and `close(True)` are the same call here, so `close_all` is no remedy: what keeps the process alive is that a document was opened in the session. The cause is not established (the earlier Java stack, `GTPost.canExit` building a dialog, fits a shutdown vetoed after a document has been open; unproven). A note on the first batch run: its own `close_all` call never happened because of a bug in the probe (a keyword argument named `kind` clashed with the record helper, fixed), and its session (41616) was stopped like the others.
- *Process handling for all of this:* every leftover process (25308, 43588, 42688, 41616, 43648) was identified before it was stopped by executable path (`GTI\v2026\`), start time (matching the probe launch) and its listening port 25335, each stop was requested through the tool approval for that PID alone, and after each one the port was confirmed free; the five v2027 processes were never touched. The first stop request (25308) was denied once and was not worked around; it was repeated only after the owner's instruction.

*GLX candidate inventory and inspection, 2026-11-02.* Owner's instruction: inventory first, then the smallest standalone files per family, then `SimpleHE401` for the HE and assembly runs for integration; match against actual parts and signals, record run dates and provenance. Tools: `write_results/tools/probe_glx_batch.py` (one session, several files, JSONL written record by record).
- *Inventory (file system only):* 1,293 GLX files. Component database: pumps 7 (0.8 to 2.0 MB), compressors 15 (0.2 to 29.5), heat exchangers 1 (0.4), valves 34, water separators 3, blower 1, electrical heater 1 (0.6), water drainer 1. `Desktop\GT`: 1,230 files in 19 folders, 0.2 MB to 47.9 GB (`260723_TuneFCEoL` 714 files, `260513_SystemV04` 190 files from 2026-05-13 to 2026-06-29, `05_HEFitting` 155 files, `260506_SystemV03` 65, `02_FC` 61, and smaller ones). The 20 `tmp_design_*` runs of `05_HEFitting` are being written today and were not opened.
- *Probed (11 files, one session), matched by parts and signals:*
  - *Standalone component models* (compressors `PressureLose-Comp`, `Compressor_v1`, `FasterCompressorCOntrolV03`; HE `STA_GLNH-50-80`; electrical heater `STA-009-006-0004`; pump `LNG-H1-LT-PU-3-01`; `260629_ELHeater\GTModel2`; all database copies carry the file date 2026-09-02; the model (`.gtm`) dates are 2025-03-10 for `PressureLose-Comp`, `FasterCompressorCOntrolV03` and `STA_GLNH-50-80`, 2025-05-16 for the electrical heater, 2026-09-02 for `Compressor_v1` and the pump; `GTModel2` was run 2026-06-29 18:20): each has ONE case `ign` and NO `RLTCreator`, so the pipeline cannot read them; they say nothing about `Res-` signal names. Not representative.
  - *`04_ReaktorFitting\ReactorFitting_complete.glx`* (2026-04-08, GTxCHEM 30-jun-2026 licence feature): 6 parts (`InputFlueGasSide-1`, `InputReformerSide-1` to `-5`), datasets labelled `1`, `2`, `3`, ...; no `Res-` parts. Not representative.
  - *`260612_HE801Evap\HE801_Evap_3-Counter-Flow_Packet43.glx`* (2026-06-13): one part `RLTCreator-1` with five unrelated datasets (`Tanode`, `WaterMassFlow`, `SteamTemperature`, ...). Not representative.
  - *System runs* (`260513_SystemV04`): `Assembly-6b` (56.7 MB, 2026-05-27 13:30, `.dat` 13:21, feature GTxCHEM), `Assembly-6f` (58.1 MB, 2026-05-27 14:01; its `.out` says ALL LICENSES IN USE and an `.err` exists, so that run did not complete normally) and `SimpleHE401-1b-1c` (459 MB, 2026-06-10 16:21, `.dat` 14:18). All three have ONE case, `EoL_100`, and 342, 342 and 312 parts with the `Res-` naming. For every family part probed (`AX_CO_201-1`, `FX_CO_801`, `F2_CO_801`, `CX_HE_301`, `MX_HE_501`, `CX_PU_301`, `CX_PU_901`, `MX_PU_501`, `NC_WX_PU_401`, `RX_CR_101`, `102`, `601`) the plot labels are IDENTICAL to those of `PipeDiams.glx` (same datasets, same units). None has a heater part (`RX_HT_501` exists only in `PipeDiams.glx`, 2026-06-29). The variant part names (`-1`, `NC_`) are the same in all of them.
- *Result:* no probed file adds signal names, a heater, or multiple cases beyond `PipeDiams.glx`; the standalone and fitting models are structurally unreadable by the pipeline. The heater populator can be checked on real data only through `RX_HT_501` of `PipeDiams.glx`, whose values are identical across its 12 cases. Not probed: the other ~170 runs of `260513_SystemV04`, `260506_SystemV03` and `260612_System_V05` (the 1.2 to 1.9 GB runs), where an older or newer model may carry heaters or distinct case values; they are large, and each needs a session that has to be stopped afterwards. Open: which of them the owner regards as representative.

**WP-2b — Template-header compatibility and run identity.** Label accepted by the owner on 2026-11-02. Scope, as the owner set it: the populators must fill the columns of the REAL template headers, and the project, revision and file names written into a workbook must be those of the run. The repairs proceed against independently specified saved-cell expectations (worked out from the fake inputs in `tests/write_results_families.py`). Out of scope until established: any mapping for a column whose quantity is not established (below).

*Status 2026-11-02, implemented.* Changed: the shared vocabulary (`VAR_TO_LABEL`) knows the heater and compressor wordings (`Temperature at inlet`, `Temperature at outlet`, `Density at inlet`, `cp at inlet`, and the three coolant headers); the reactor matches its columns by the header's quantity (`sheet_helpers.header_key`: the unit in brackets does not decide, so `[degC]`, `[°C]` and `[C]` are one column, and both `Pressure at outlet` and `Pressure outlet` are accepted); `populate_he()` takes the project, revision and P&ID number of the run and writes the files the results came from (`BoL, EoL`). An audit of all 26 real templates shows the new wordings occur only in the CO and HT templates, so no other family changes. Tests (ordinary tests in `test_write_results_families.py`): the three header groups, the unit-text rule, the writer-level coolant headers, the HE identity (and a second run with other values), and `TestNoColumnIsSilentlyEmpty`, which lists every header of the four families that stays empty with its finding and fails on any empty header that is not explained and on any explained header that gets filled. Mutation-checked: ten breakages, each caught.

*Correction accepted 2026-11-02: ignoring the bracketed unit identifies the quantity but does not make the value safe to write.* `Pipeline/Population/units.py` checks, before a value is written: (1) a template header against the signal it matched (an absolute pressure goes under `[barg]`, a pressure drop under `[bar]`, temperature under `[°C]`, `[kg/h]`, `[W]`, `[J/(kgK)]`, `[mole fraction]`; any other recognised unit, an unrecognised one such as `[g/l]`, or a conductivity unit under a specific heat refuses the match); the shared header map, the reactor and the HE do it; (2) a dataset's unit against the unit its plot name implies (`PressureInlet_bar` in bar): a mismatch withholds the values and records it. In both cases NO value is written and the run reports `unit mismatch, no value written: ...` (status `partial`). There is no conversion: Pa to bar, K to °C, kg/s to kg/h and the rest belong to WP-4, and until then a convertible but different unit is treated like an incompatible one. An audit of all 26 real templates found exactly one header that fails the check, the HE cold-side `cp inlet [W/(mK)]` (I-24), so there are no false positives; the HE run is therefore `partial` for that one reason, by design. Tests: `test_write_results_units.py` (79, including an audit of the real templates that is skipped on a machine without them). Mutation-checked: nine breakages, each caught.

Evidence for the HE identity: the earlier real outputs (June 2026, `04_Filled_Templates`) carry `Project` Nazara, `P&ID Revision` V02 and `P&ID Number` `00` for BV, CO, CR and HE alike, i.e. the values of the run; the current HE wrote the config constants and the component name.

Columns that stay empty on purpose, each reported instead of mapped (the owner's instruction: establish the meaning first, do not invent):
- I-24 HE cold side `cp inlet [W/(mK)]`: `W/(mK)` is thermal conductivity, not specific heat. Whether the header or the intended quantity is wrong is not established; no signal is mapped.
- I-25 reactor second density column `Density inlet [kg/m3]`, next to `Fluid density at inlet`: its side, position and operating-point context are not established; it is not given a copy of the first.
- I-23 compressor `Coolant heat [W]`: no source signal and unit has been identified (the populator reads none, and the March extraction of the real GLX has no compressor); reported as unavailable.
- I-19 and I-20 (coolant collision, mixtures) are WP-4, with their own acceptance tests in `test_write_results_families_acceptance.py`.

Also found by the header audit and not yet repaired (finding I-22, WP-2b): other real templates have headers the shared vocabulary does not know, so those columns are empty: `Density [kg/m3]` in P and T, `Pressure drop in [bar]` in CV, `Current [A]`, `Voltage [V]`, `Power [W]` in PEL, `Drained mass flow [kg/h]` in WD and WS. Whether the GLX has a signal for each is part of the real-GLX inspection.

*Status 2026-11-02, group A implemented PROVISIONALLY (proposed behaviour, not approved).* New: `Pipeline/lifecycle_merge.py`; `orchestrator.py` merges through `merge_lifecycles` and appends its report to the run errors; `parse_case_label` reads the SoC labels. Tests: `test_write_results_lifecycle.py` (39: the label, one file, two files, the SoC cases, no silent overwrite, the metadata policy, the label parser, four runs through `run_pipeline()` including a stale case in the EoL file and the SoC rows of the generic populator). The two tests that pinned the later-wins behaviour were removed and two meta-policy tests in `test_write_results_wp2.py` were rewritten (first-wins on a scalar became withheld). Result: 1015 passed, 21 xfailed. The tests pin the PROPOSED behaviour so a change is visible; they do not make it a requirement. Mutation-checked: eleven breakages (a mismatching case kept, a clash overwriting again, a property conflict picked, provenance treated as a property, the SoC label lost, two files treated as one, an empty value not filled, the report not handed to the run, the second file not told apart, the SoC label not parsed, the order note lost) are each caught; files restored byte for byte.

**WP-3 — Pressure reference.** One shared constant of 1.0 bar; remove the three local constants and the inline 1.01325; one `to_barg`.
Acceptance: independently calculated gauge pressures match saved cell values for each component family after WP-2.
Also in scope, found by WP-2: the generic populator applies no absolute-to-gauge conversion to its pressure columns; the sensor writer subtracts the offset from `PressureDrop_bar`; the heater writer converts `PressureDrop_bar` too. The rule (owner, D-WR-3): the 1.0 bar is subtracted only from an ABSOLUTE pressure that becomes a gauge pressure, never from a pressure drop. Values keep full precision in the cell; display rounding is a number format. The pump, heater, compressor and generic path are pinned by expected failures in `test_write_results_e2e_acceptance.py` and `test_write_results_families_acceptance.py`.
Depends on: WP-2 (so the test measures the populator that really runs).

*Status 2026-11-02, WP-3 implemented.* New: `Pipeline/Population/pressure.py` (`to_barg`, `to_bara`, `is_absolute_pressure`, `gauge_if_absolute`) and `write_number` in `sheet_helpers.py`; tests `tests/test_write_results_wp3.py` (46). Changed: pump, heater, compressor, HE, reactor, sensor, valve and generic populators and `write_first_page` in `template_populator.py`. Result: 967 passed, 21 xfailed (the eight pressure and precision tests that were pinned as expected failures now pass and live in `test_write_results_wp3.py`).

Done:
- *One definition.* `config.ABS_TO_GAUGE_OFFSET = 1.0` is the only constant; `pressure.to_barg` is the only conversion. The local 1.01325 constants of the pump, heater and compressor, the inline 1.01325 of the generic populator, and the per-module `to_barg` copies and inline `- ABS_TO_GAUGE_OFFSET` of the HE, reactor, sensor and valve are gone. Two static tests fail if a pipeline module carries `1.01325` or a second `def to_barg(`.
- *The offset belongs to absolute pressure only.* `is_absolute_pressure(label)` decides by the canonical GLX label: `PressureInlet_bar`, `PressureOutlet_bar`, `Pressure_bar`, `Coolant_PressureInlet_bar`, `Inlet-Pressure` become gauge; `PressureDrop_bar`, `PressureLoss_bar`, `Coolant_PressureDrop_bar` and every other quantity are left exactly as they are. Writers call it on their own, so no later writer can hide a wrong conversion (the heater's saved drop used to be right only because the mixture writer overwrote the column; its operating-point writer on its own returned -0.61325 for 0.4 bar).
- *Every family.* Saved-workbook tests with the ruled 1.0 bar for valve, pump, sensor `P`, the generic path (type O), heater, compressor, HE (both sides) and reactor, for the operating-point cells and, where the template has the row, the GeneralInformation min/max pressure. The generic populator used to write absolute pressure under a `[barg]` header (OP cells) and to subtract 1.01325 in GeneralInformation; it now converts both.
- *The sensor.* The writer no longer converts `PressureDrop_bar`, and the sensor statistics take only absolute pressure signals into the min/max inlet pressure (before, a filter's drop entered that statistic as a pressure and was then converted to a negative gauge value).
- *Precision.* Cells hold the value the simulation produced. `write_number` writes the value and sets the number format `0.0` only on a cell still on `General`, so the sheet shows what it showed before (one decimal) and a format the template already has is respected; the heater and compressor mixture fractions use `0.0000`. `write_first_page` and the generic operating-point writer no longer round.

Choices of the review, not owner rulings (PROPOSED): the display format `0.0` (one decimal, as the old rounding showed), setting it only on a cell still on `General`, and `0.0000` for the mixture fractions (superseded 2026-12-08 by the composition text, ruled 2026-12-09, see the WP-4 note). The 1.0 bar and "never subtract it from a pressure drop" are the owner's.

Visible differences for the owner to know: (1) generic-path components (type O, tanks, drainers, separators, ion exchangers, power electronics) now show gauge pressure in the operating-point cells, 1.0 bar lower than before; (2) pump, heater and compressor gauge values move from `abs - 1.01325` to `abs - 1.0`, that is up by 0.01325 bar; (3) an integer in GeneralInformation now displays as `10.0` (it was written as `10.0` too, but showed as `10` under the `General` format); (4) a cell value is no longer the rounded number, so anything reading the file by program (not by eye) now sees the full value.

Not changed here (still open): the compressor writer still expresses `Coolant_PressureDrop_bar` in mbar although the template column is not mapped; `write_first_page` still rewrites the unit text in column C; unit conversion for non-bar pressure units (WP-4); the HE phase-transition check still compares the extremes of the INLET temperature (not part of this package).

**WP-4 — Matching and numerical correctness.** Exact or explicitly unique valve matching with reported failures; semantic signal keys (pressure vs pressure drop); unit conversion including temperature offsets and absolute vs differential pressure; fluid-column interpretation; full-precision values.
Acceptance: reordering candidate valves or datasets cannot change a result; calculated examples match saved values.
Depends on: WP-2.

**WP-5 — Pipes.** Pattern-validated pipe identifier `^[A-Z]{2}\d{3}$` applied to the complete identifier before the key is taken, exact output matching, conflict report, reporting of the 19 rejected rows. Baseline and maxima as ruled in D-WR-5 (2026-12-07). The `Max…`-dataset inspection that this waited for is no longer needed: maxima come from the stored traces (WP-10, 2026-12-08).
Acceptance, with valid identifiers: `AX201` and `AX210` stay distinct; repeated rows of `AX201` collapse to one pipe; `MX508` is reported as a fluid conflict; malformed identifiers (`x (969)`, ` ()`, `AX2010`, `ax201`) are counted in the summary and never populate any pipe; output rows are matched exactly, so a rejected row can never fill a valid pipe.
Depends on: WP-0; groups C and D for the baseline and maxima part.

*Recorded for WP-5 (2026-11-02): pandas 3 and the nominal-diameter column.* `write_pipe_table()` assigns the DN text into column 4 of the pipe list. If that column holds no text yet, pandas reads it as float64 and pandas 3 refuses the assignment (`TypeError: Invalid value 'DN40' for dtype 'float64'`). The real pipe list does not trigger it today because that column is already populated (checked with `write_results/tools/evidence_checks.py`), so this is a robustness gap, not a current failure. Focused reproducer: `test_the_pipe_fill_handles_a_nominal_diameter_column_with_no_text_yet` in `tests/test_write_results_acceptance.py`, `xfail(strict=True, raises=TypeError)`.

*WP-4 result interpretation done 2026-12-08 (I-6, I-19, I-20; owner request 2026-12-08: "address the 14 known Write Results gaps … establish one shared result interpreter for both backends").* `Results_Extraction/result_interpreter.py` is the one place that turns datasets into blocks; the SQLite and the GT-POST backends only read datasets and call its `build_block` (both give the same `cases` for the same datasets, tested). Rules: (1) per case and position, the first signal of a quantity keeps the quantity key, every later distinct signal is kept under its own label (`#2` on a clash), a repeated label keeps the first: nothing is dropped (I-6, I-19); (2) species include `H2`; buckets `Inlet_Mixture`, `Outlet_Mixture` (new), `Hot_Mixture`, `Cold_Mixture` (I-20); (3) `fluid_info_for(data_map)` gives `composition_inlet/outlet/hot/cold` per case, passed by the orchestrator to the populators. Mixture cells: heater, compressor (inlet), HE (hot, cold sheet) and reactor (inlet, outlet) write the reactor's existing composition string (`N2:0.700; H2:0.300`, `format_mixture_str`, 3 decimals) through one writer `write_mixture_columns`; the reactor's own writer never matched a row (text vs number operating point) and now uses the shared row index. This string replaces the `0.0000` number cells proposed for the heater and compressor fractions; RULED 2026-12-09, owner in chat: "THe decimals are fine as you did it." (composition text, 3 decimals, for every family). PipeDiams golden: 12 cases each of `VolumeFlowOut2_m3h`, `VolumeFlowInlet_m3h`, `PressureOutlet2_bar`, `Water(g)_Vol%`, `Cold-Mixture_N2g_molefrac` were dropped before and are kept now; `RX_CR_602` inlet species are the inlet values (were the outlet ones); `*_H2_molefrac` are species now, nothing else changed. Found on the real model, open: `RX_HE_801` names its cold species `O2g`/`N2g` and `RX_CR_601`/`RX_CR_602` label `Inlet-MixtureCO2_molefrac` (no underscore), so these are not read as species (model labels or an owner rule needed); the WD and WS templates have a mixture column the generic populator does not fill; some datasets carry another signal's unit (e.g. `MassFlowOut2_kgh` in bar) and are withheld as unit mismatches, as before.

**WP-6 — Time series.** Route EoL requests to the EoL document, keep provenance, put units in headers. The CSV keeps the comma delimiter and dot decimal (group E, ruled 2026-12-07).

*Units in headers done 2026-12-08 (I-5, second half).* `sensor_timeseries_csv_writer.py` writes `time [<x_unit>],value [<y_unit>]`; a missing or empty unit leaves the bare `time` / `value`. Rows, delimiter, decimal, file names and counting unchanged. No reader of these CSVs exists in the toolbox.

*EoL routing done 2026-12-08 (I-5, first half).* `_run_timeseries_phase` reads the file the mode names: `bol`/`bol100` the BoL file, `eol`/`eol100` the EoL file, `all` both, merged with the group A rules of `lifecycle_merge` (unlabelled cases take their file's lifecycle, other-lifecycle cases are excluded and reported, a clash is reported, never overwritten). One-file mode reads the one file for every mode. An EoL mode with no EoL source in two-file mode is a run error, never a silent BoL read. The SQLite trace names the file actually read. Tests: `tests/test_write_results_timeseries_source.py`; the e2e acceptance test is an ordinary test now.
Acceptance: deliberately different BoL and EoL inputs export correctly; headers name time and value units.
Depends on: WP-2 (lifecycle rules); group E for the format.

**WP-7 — Acceptance on real data.** GT-POST run with the real templates and GLX files; selected valve, pump, sensor and pipe values traced from source dataset to saved cell, including EoL, SoC and converted units; every requested item reconciles to written, skipped or failed.
Acceptance: no open critical or major finding; every minor finding has a documented disposition (fixed, deferred with reason, or refused with reason).

**WP-8 — Sensor values from the traced connection, not from `Res-` parts.** Owner, 2026-12-07: "use the search and track down path rather than the Res Creator block"; the owner will delete the `Res-` parts. A sensor is found by name and its values are taken from the part it is connected to in the model.

Evidence (2026-12-07, `PipeDiams.dat`, the flattened model GT writes next to the GLX, Cp1252):
- A sensor appears as a `SignalNode` named `SN_<name>` and/or as a `SensorConn` named `<name>` or `<name>-<channel>` (the gas sensors have one per species, e.g. `AT_F2_G_801-H2`). `<name>` is the component's long name; its type is the second-last token (`PT_RX_P_601` → `P`).
- Line formats: part `<id> <12 digits> <Template> <Object> <Name> {n} attrs`; connection `<id> <12 digits> <...Conn> <Object> <from>.<port> <to>.<port> <Name> {n} attrs`. A `SensorConn` names the sensed part and its signal number (`<id>.<signal>`), `SENSLOC=` the position and `unitDef1=` the GT unit id (25 bar, 32 K, 79 kg/s, 264 %, 265 fraction).
- `.gtc` and `.gtsub` contents are flattened into the same file: parts of an external subassembly carry an `<instance>%` prefix, links across a subassembly border are ordinary `PhantomControlConn` lines (e.g. `SN_LS_WX_L_401` ← `FillingLevel-1` inside `PWTank`).
- 132 sensor-named parts of types P/T/F/H/G/L/S/B: 119 fed directly by a `SensorConn`, 11 through control parts, 2 are the physical part itself (accumulators `LT_CX_L_301`, `LT_CX_L_901`). Two level sensors are calculated from four pipe signals in a `MathEquation`. Flow sensors read a `PressureLossConn` that joins two pipes.

Phase 1 (no GT needed): `Results_Extraction/sensor_topology.py` builds the sensor map from the `.dat` with the GLX's stem — per sensor the name, type, how it was found (direct, through control parts, calculated, the part itself) and the sensed part(s) with signal, position and unit — and reports sensors with no source, conflicting sources, duplicate names, and differences against the component list. Tested on `.dat` excerpts, including a sensor inside a `%`-prefixed instance.

Phase 1 status: DONE 2026-12-07, not committed. `sensor_topology.py` + `tests/test_sensor_topology.py` (29 tests; full suite 1182 collected, 0 failures, 15 skipped). Beyond the plan, after review: a suffixed node `<name>-<n>` is an alias of `<name>` (conflict reported if it reads something else); type/unit plausibility (`unit_mismatch`: P bar, T K, F kg/s, H %, G fraction); `feed_part` = the part feeding a calculated sensor, where phase 2 must read its value. Not yet used by the run. On `PipeDiams.dat`: 127 sensors (direct 119, calculated 2, self 2, named SensorConn only 4), problems for the owner to check in the model:
- `PT_RX_P_502`: `SN_PT_RX_P_502` reads pipe `RX502`, its copy `SN_PT_RX_P_502-1` reads `RX_CR_101-Catalys-DistributorPart` (conflict).
- `TT_F2_T_802`, `TT_FX_T_802`: named temperature, read pressure (signal 1, bar) of `RET-Di20-7` / `FX807`.
- `TT_WX_T_607`, `TT_WX_T_608`: named temperature, read species mass flow (`h2o-vap` / `h2o`, kg/s) of part 864.

Phase 2 (needs one GT-POST session, blocked 2026-12-07 by "ALL LICENSES IN USE"): establish which case results the GLX stores for a `PipeRound`, a `PressureLossConn`, an `Accumulator` and a `MathEquation`, and their names and units. Only then: read the values the sensor populator already defines (`SENSOR_RESULTS`) from the traced part, wire the map into the run in place of `Res-<short>` for sensors, and route the sensor time series the same way. No fallback to `Res-` parts (owner, 2026-12-07).

Phase 2 is unblocked without GT (see WP-9): the sensor node's own case result `actvar` is the measured value at its position (`SN_PT_RX_P_601` actvar = `Res-RX_P_601` userrlt01; T sensors in °C = pipe `tinst` − 273.15; P at SENSLOC 0.5 lies between the pipe's `pinstl`/`pinstr`). The other quantities come from the sensed pipe's case results: `pavl/pavr` bar(abs), `tavl/tavr` K, `rhavl/rhavr` kg/m³, `favl/favr` g/s (`l`/`r` = the two pipe ends; verified against `Res-RX_T_501`). ~~Open for the owner: which end (or the mean) to use for the secondary values~~ SUPERSEDED 2026-12-08 (D-WR-7): take the averaged mass flow and the values at the inlet; no interpolation, no mean. Still open: time-averaged (`…av…`) vs end-of-case (`…inst…`) values.

Phase 2 status: DONE 2026-12-07, not committed (`sensor_values.py`, wired into the run by WP-9 S3/S4). Tests: full suite 1307/0/15 (collected / failures / skipped), measured before the separate defect fixes D1 (pandas-3 pipe table) and D2 (cp1252 diagnostics), which are not part of this work package.

Open owner decisions after the parity run on `PipeDiams` (2026-12-07):
- Gas species (G sensors): wire each channel to its own `SN_<name>-<channel>` SignalNode, or keep the two `Res-` parts (`Res-F2_G_801`, `Res-FX_G_801`). STILL OPEN 2026-12-08, now D-WR-11: the ruling that sensors lose their `Res-` blocks removes the G sensors' species values until channel nodes exist.
- Model wiring inconsistencies found by the parity run, to be corrected in the model: `RE_RX_P_103`, `RE_RX_P_502`, `RE_RX_P_802` and `WS_WX_P_602` take their temperature from another node; `CW_CX_P_902` reads another pipe; `FC_FX_P_801` has its pressure stored as MassFlow; the copy of `PT_RX_P_502` reads another pipe; `TT_F2_T_802` and `TT_FX_T_802` read pressure; `TT_WX_T_607` and `TT_WX_T_608` read species flow.
- ~~Mid-pipe value vs mean of the two ends: 31 small differences against the `Res-` values; keep the ruled mean or switch to the mid-pipe value.~~ SUPERSEDED 2026-12-08 (D-WR-7): neither; the inlet value is used.
- ~~`Res-` parts for pipes and non-sensor components: replacing them is a future work package; until then they must not be deleted.~~ SUPERSEDED 2026-12-08 (D-WR-7, WP-10): pipes and sensors no longer need their `Res-` parts (done); components (valves, pumps, compressors) keep theirs.

Not in scope (as written 2026-12-07; the pipe table part was done by WP-10 on 2026-12-08): non-sensor components still read `Res-` parts, and by the 2026-12-08 ruling they keep them.
Acceptance: every sensor of the component list is either mapped to a source or reported; phase 2 values for sampled sensors equal GT-POST's own values for the traced part.

**WP-9 — Extraction without GT-POST (no licence).** Owner, 2026-12-07: extract from the database and the `.dat` only, no GT licence. Evidence (2026-12-07, `PipeDiams.glx`): the GLX is a ZIP holding `<stem>.db` (SQLite, 11.4 GB unpacked, 31 s to extract), `<stem>.gtm` and `metadata.txt`. Read with stdlib `zipfile` + `sqlite3`, read-only:
- `tblgpcase` (case_number, label): case labels (`BoL_100`, `EoL_-2`, …; case 0 is a duplicate `EoL_-2` row of type `end`, to be checked).
- `tblcaserlt` (name, partid, casenumber, unitid, value): every case result of every part, including the `Res-` parts (`userrltNN`).
- `tblgprlt_name_overrides` (part_name, rlt_short_name, override_rlt_description, override_rlt_unitid): the labels of the `Res-` values (`userrlt01` → `MassFlow_kgh`, unit 81), 315 `Res-` parts — the same labels the GT-POST path reads as plot names.
- `tbltimerlt` (name, partid, casenumber, unitid, vector, col, min, max): time series; `vector` is a Java-serialised `float[]` (header `ac ed 00 05 … [F … xp`, int32 count, big-endian float32). Time axes are `time` rows per circuit (`GLOBAL`, `PW`, …); part → circuit via `tblpartcircuitmap*`. Decoding and the time-axis mapping still to be verified.
Plan: one reader module returning the same block structure as `extract_res_results` (so the populators stay unchanged), then sensors via WP-8, then time series and pipe table; the GT-POST path stays until a comparison on the same GLX shows equal values, then it is removed.

Owner rulings 2026-12-07: (1) secondary sensor values = **mean of the two pipe ends** (`…l`, `…r`) [SUPERSEDED 2026-12-08, D-WR-7: values at the pipe inlet, averaged mass flow]; (2) "use case rlt as well as time as we want to extract both": template values from the case results (the time-averaged `…av…` ones), time series from the time results; (3) unpacked database in a cache folder set in `settings.toml`, reused while the GLX is unchanged, optionally deleted after the run.

Further evidence (2026-12-07):
- Case 0 (`EoL_-2`, type `end`) has no rows in `tblcaserlt`/`tbltimerlt`; the cases with data are those in `tblsimulationcase` (1–12).
- Time axis: part → `tblpartcircuitmappart.value` (part id) → `tblpartcircuitmapparent` (casenumber, part, variable, circuit_number) → `tblcircuitinfo.part` (circuit name) → `tbltimerlt` row `name='time'`, `partid=<circuit name>`; its length equals the part's vector (9993 for `SN_PT_RX_P_601`, control circuit; 1000 for pipes). `variable` refers to `tblpartcircuitmapvariable` (1 = default).
- Stored units: `Res-` values have unit id 0 and are already in the label's unit; physical parts carry their unit id (25 bar, 32 K, 34 °C, 66 kg/m³, 80 g/s, 81 kg/h, 3 mm, 74 L/s, 79 kg/s; names from GT's `units.json`).
- Valve geometry (today GT-POST folder `Cd - Geometry`, "Adjacent Upstream/Downstream Diameter"): the connection's case results `dia1`/`dia2` (mm). Verified on 32 of 32 orifices with unequal neighbours: `dia1` = upstream (from-side) pipe end diameter, `dia2` = downstream.
- Sensor node `actvar` is stored with unit id 0 but is in the SensorConn's **user unit** `unitUsr1` (checked on all 119 direct sensors: P 25 bar, T 34 °C, F 81 kg/h — `FT_AX_F_201` 349.98 kg/h = `AX_F_201` `mflav` 97.216 g/s —, H 264 %, G 265 fraction).
- Labels the `Res-` parts give per sensor type today (the populators expect these): P `Pressure_bar, Temperature_C, Density_kgm3, MassFlow_kg/h`; T the same; H `Humidity_%` + those four; G `Hydrogen_Mass%, Water(l)_Mass%, Water(g)_Mass%, TemperatureIn_C, PressureIn_bar, DensityIn_kgm3`; F `MassFlow_kgh, TemperatureInlet_C, DensityInlet_kgm3, PressureInlet_bar, PressureOutlet_bar, PressureDrop_bar/PressureLoss_bar`. F goes to the generic populator, P/T/H/G to the sensor populator.
- Gas sensors (G): the `SN_` node measures one species only (`SN_AT_F2_G_801` ← SensorConn `BURNSPEC=N2`); the channels `AT_F2_G_801-H2`, `-H2Ol-1`, `-N2` (signal 15, mass fraction) end at `ign` and are only captured by `Res-F2_G_801` (`Hydrogen_Mass%`, `Water(l)_Mass%`, `Water(g)_Mass%`). SensorConn parts store only counters (`cntcn`, `cntscn`), and the pipe stores no species case results. Without the `Res-` part these values are not in the results at all. Owner decision needed before deleting `Res-F2_G_801`/`Res-FX_G_801`: wire each channel to its own `SN_<name>-<channel>` SignalNode (then `actvar` holds it), or keep these two `Res-` parts.
- Pipe diameter (today GT-POST "init" folder "pipe diameter"): pipe case result `dp_il`/`dp_ir` (mm; `Exh-DN125-1` 131.7 = `D1` in the `.dat`).

Implementation steps (each its own agent, reviewed before the next):
- S1 `Results_Extraction/glx_sqlite.py`: GLX → cached `.db` (atomic extract, cache key = GLX size + mtime), read-only access; cases, case results, `Res-` labels, time series with their time axis, unit names; settings `glx_cache_dir`, `glx_cache_keep`.
- S2 `Results_Extraction/sqlite_res_extractor.py`: same output as `extract_res_results` (labels, positions, species, unit check, SoC labels, valve geometry), proven equal on the same fake data.
- S3 sensor values from the WP-8 map: measured value = node `actvar`, secondary values = mean of the pipe ends (superseded 2026-12-08: inlet values, see D-WR-7 and WP-10); sensor time series; no `Res-` fallback.
- S4 orchestrator: backend `sqlite` (default) or `gtpost`; component, pipe and time-series phases on the database; no GT session for `sqlite`.

Status S1–S4: DONE 2026-12-07, not committed. Tests: full suite 1307/0/15 (collected / failures / skipped) before the defect fixes D1 (pandas-3 pipe table) and D2 (cp1252 diagnostics), which are separate. The `gtpost` path is still in place; its removal waits for the owner decisions listed under WP-8.

**WP-10 — Sensors and pipes without `Res-` parts.** Owner ruling 2026-12-08, D-WR-7. Status: DONE, not committed (2026-12-08).
- Step A: values read directly from the pipe or the sensed part, by the inlet rule (averaged mass flow; temperature, pressure, density and the rest at the inlet; no interpolation). Pipe table: baseline `BoL_100` plus Max, with the D-WR-5 rule; settings `pipe_max_min_hold_s` and `pipe_max_ignore_first_s`.
- Step B: a component `Res-` locator that searches actively by name (also `<instance>%Res-<short>` inside a `.gtc`/`.gtsub`); an ambiguous match is withheld, not guessed. A missing sensor raises a warning, is listed in a "# Missing sensors (N):" section of the diagnostics, in the summary JSON and as an error line of the run.

Evidence (`PipeDiams`):
- 92 of 169 pipes found; 77 have no part of that name (unchanged from before).
- BoL values against the old `Res-` values: 252 compared, 234 within 1e-6, 17 within 1e-3, 1 larger (FX806 temperature 25.547 against 26.272 degC: inlet instead of mid-pipe, expected under the ruling).
- 2532 excluded-peak notes over 84 pipes, 36 of them more than 1 % apart (see D-WR-8).
- Suite: 1368 passed, 14 xfailed, 0 failed.

Open: D-WR-8, D-WR-11. Not changed: component populators and the `Res-` parts of components.

**WP-11 — Visualization tab (measurement data versus GT results).** Owner ruling 2026-12-08, D-WR-7; based on `D:\D\Toolbox\02_Python\05_MeasurmentData_Tool`. Status: implemented; a review finding (the export is downsampled) is being corrected; not committed.
- New folder `visualization/core/`, new tab `gui/tabs/visualization_tab.py`, wired in `gui/app.py`.
- Dependencies added to `requirements.txt`: matplotlib 3.11.2, asammdf 8.8.35, mplcursors 0.7.1.
- Open: D-WR-9 (actuator detection), D-WR-10 (no real .mf4 sample, so the name pairing is unverified).

---

## 5. Findings carried from the review

Static confirmation means the code was read and the mechanism holds; it does not mean the pipeline was run.

| Id | Finding | Status |
|---|---|---|
| I-1 | `merge_glx_data` drops every block's `meta` (`orchestrator.py:37-46`); the populator reads `meta` (`template_populator.py:333`) and `name_short` (`:362`), which the extractor never sets | static confirmation; reproduced in WP-0 test (fake data) |
| I-2 | Valve and sensor populators call `map_horizontal_headers(ws)`; the helper needs `(ws, labels, diag=)` (`valve_populator.py:117`, `template_populator.py:121`) | static confirmation; reproduced in WP-0 test (fake data) |
| I-3 | Unit literals in `glx_res_extractor.py` lines 45, 105, 111 are double-encoded | static confirmation (bytes checked); reproduced in WP-0 test |
| I-4 | `normalize_type` yields `O`; `TYPE_MAP` has no `O` (`excel_io.py:77`, `config.py:37-68`) | confirmed at runtime, see E-1 |
| I-5 | Time series always read the BoL document; CSV headers carry no units (`orchestrator.py:257-277`, `sensor_timeseries_csv_writer.py:128-138`) | **fixed 2026-12-08 (WP-6)**: mode-routed source, units in headers |
| I-6 | Extractor keeps the first dataset per parameter key (`glx_res_extractor.py:378`) | **fixed 2026-12-08 (WP-4)** in the shared interpreter; seen in PipeDiams (5 signal kinds × 12 cases recovered) |
| I-7 | Workbook-save failure recorded as written | **refuted**: the save re-raises and the orchestrator records `population_error` (`template_populator.py:493-500`, `orchestrator.py:199-215`) |
| I-9 | After `meta` is preserved, `meta["source_file"]` (a document object) is written to a cell, and the pump writer raises on its header map; so the merge fix alone makes every component fail | reproduced in WP-0 end-to-end test, see E-6 |
| I-10 | The generic populator writes absolute pressure under a `[barg]` header and rounds to one decimal | reproduced in WP-2 end-to-end test (feedback component); **fixed in WP-3** (gauge conversion and full precision) |
| I-11 | Valve and sensor type detection used the text before the first underscore of the long name (the functional-unit code), so the valve populator wrote nothing and raised nothing | fixed in WP-2, reproduced end to end first |
| I-12 | Name-substring populator detectors misroute (`CO` unit, `OCO`, `OPU`) | fixed in WP-2 by dispatching on the component type |
| I-13 | Template workbooks are opened and not closed | seen as `ResourceWarning` in tests; not fixed |
| I-14 | The sensor writer converts `PressureDrop_bar` as a pressure, and the sensor statistics take a drop for an inlet pressure | static finding; reproduced and **fixed in WP-3** |
| I-15 | `write_heater_general_information` is the corrupted line `helpersws_info, triples, diag=diag`; every heater raised `TypeError` | reproduced in the families end-to-end run, **fixed** |
| I-16 | The heater writer converts `PressureDrop_bar` with the gauge offset; the mixture writer overwrites it afterwards because the shared header map returns every `PSEUDO_OK` column | reproduced (direct call returned -0.61325); **fixed in WP-3** |
| I-17 | Real heater, compressor and reactor header text is outside the shared vocabulary (`Temperature at inlet`, `Density at inlet`, `cp at inlet`, `[°C]` vs `[degC]`, `Pressure outlet`); the columns stay empty | reproduced; **fixed in WP-2b** |
| I-18 | `populate_he()` writes config constants (`Nazara`, `V02`, `PipeDiams`) as project, revision and simulation file, and the component name as P&ID number | reproduced; **fixed in WP-2b** |
| I-19 | Compressor coolant signals collide with fluid signals in the parameter map (first wins) | **fixed 2026-12-08 (WP-4)** |
| I-20 | No mixture cell is written for any family; `H2` missing from the species list; `Outlet-Mixture_*` overwrites the inlet bucket | **fixed 2026-12-08 (WP-4)** for HT, CO, HE, CR; WD/WS mixture column open |
| I-21 | An HE block without species raises `IndexError` (reported as `population_error`) | characterised; message to improve |
| I-22 | Other real templates have headers the shared vocabulary does not know (`Density [kg/m3]` in P and T, `Pressure drop in [bar]` in CV, `Current`, `Voltage`, `Power` in PEL, `Drained mass flow` in WD and WS) | measured by audit 2026-11-02; WP-2b, not yet repaired |
| I-23 | Compressor `Coolant heat [W]` has no source signal | settled by the real file: none of the compressors has a coolant-heat signal (`AX_CO_201-1` has the other four coolant signals); reported unavailable |
| I-24 | HE cold-side `cp inlet [W/(mK)]` names a conductivity unit | the dimensions are inconsistent (specific heat is J/(kg·K), W/(m·K) is thermal conductivity), which confirms a mismatch but NOT which quantity the template owner intended; the real cold-side signal is a specific heat in J/kg-K, which is evidence, not a ruling; the column stays unpopulated and is reported as a unit mismatch each run until the owner confirms the intent |
| I-25 | Reactor second density column `Density inlet [kg/m3]` | meaning not established (the real reactor has one density signal, `cpInlet` and `cpOutlet`); not copied |
| I-28 | Real pumps label their pressures inconsistently: `PressureInletPressureOutlet_bar` without `PressureInlet_bar` (`CX_PU_301`, `CX_PU_901`, `NC_WX_PU_401`), `PressureOutlet` without a suffix (`WX_PU_401`) | measured 2026-11-02; pump inlet pressure empty for three of four; meaning of the first label not established; open for the model owner |
| I-29 | The reactor populator reads `Inlet-Temperature`, `Inlet-Pressure`, `Outlet-Temperature`, `PressureOutlet_bar`; the current model says `TemperatureInlet_C`, `PressureInlet_bar`, `TemperatureOutlet_C`, `PressureOutlet_bar` or `PressureOutlet` | measured 2026-11-02; **fixed in WP-2b** by four exact, documented aliases (`REACTOR_SIGNAL_ALIASES`, a test pins the dictionary); if an old and a current name occur in one case with different values neither is trusted: no value is written and the collision is reported (`signal collision, no value written`); equal values are not a collision |
| I-30 | The real heater has no outlet-temperature signal | measured 2026-11-02; column reported unavailable |
| I-31 | Three components exist in the GLX under a variant name (`Res-AX_CV_201-1`, `Res-AX_CO_201-1`, `Res-NC_WX_PU_401`) and are reported `no_glx_data` | measured 2026-11-02; the lookup is exact; owner decides whether names or lookup change |
| I-26 | The SoC number-to-label assignment was contradictory (`config.SOC_MAP`, unused, said `SOC-LP` = -1; the extractor, the generic writer and `parse_case_label` said -1 = `SoC-HP`) | **RULED by the owner 2026-11-03: "-1 is SOC LP and -2 is SOC HP"**; set once in `Pipeline/soc.py`, all other definitions removed; the old extractor, generic-writer and parser assignment was the reverse of the ruling and is gone; the other populators still do not write SoC rows (I-32) |
| I-32 | Only the generic populator writes the SOC rows. Valve, sensor, pump, heater, compressor, reactor and HE match a row by comparing the case number with the template text (`-1` against `SOC-LP`), so they skip them, as before | open; now that the assignment is ruled, one shared row-matching helper driven by `soc.py` would let every populator fill them; that writes new values into SOC rows for those families, so it is proposed and waits for the owner |
| I-27 | A GT-POST session started by `Application.get_instance` that has opened a document is not ended by `close(force=True)` or by `close_all(True)` (same call); production uses `close(force=True)` | reproduced in every session that opened a document (5 of 5); a session that opened none ended normally; controlled pair recorded (24412 gone in 2 s, 43648 alive after 60 s); the API keeps no process handle; cause not established; five leftover processes stopped with approval after identity checks; whether production leaves a session behind per run is not measured; options for the owner: record the launched PID and stop that one process after a check, or attach to a GT-POST the owner starts and owns |
| I-8 | Valve matching takes the first candidate scoring 0.78; fallback returns another valve's data; fluid always `-`; `Y[-1]` read; no unit conversion on extracted values; GUI "finished" despite failures | reviewer claims, not reproduced |
