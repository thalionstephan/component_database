# Tests

```
.venv\Scripts\python.exe -m pytest              # all
.venv\Scripts\python.exe -m pytest -v           # per-test names
.venv\Scripts\python.exe -m pytest tests/test_valve_logic.py
```

Requires `pytest` in the venv (`python -m pip install pytest`).

## Scope — read this before trusting a green run

These tests are **hermetic**: no GT-SUITE, no SolidWorks, no license seat, no
network. GT-SUITE documents/parts and the `gtisoft` gateway are replaced by
fakes in `conftest.py`, and the variable-mapping workbook is generated on the
fly. They test *our* logic — which formula is selected, which XYTable is named,
what arithmetic is written, whether a session gets closed.

**A green run does NOT prove a generated `.gtc`/`.gtm` opens or simulates
correctly in GT-SUITE.** Attribute names (`EQUATION`, `NAMXYT`, `INPUT1/2`),
object names, and unit handling are asserted as *strings we pass to the API*,
not as things GT-SUITE accepted. Anything depending on real GT-SUITE, SolidWorks
COM, or the real component database still needs a manual run.

| File | Covers |
|---|---|
| `test_valve_logic.py` | Gain equation (all 8 realization × NO/NC combos), ball-valve detection, `NAMXYT` selection, switch travel-rate + Limiter/Filter branch + unit clearing, NO/NC read |
| `test_session_teardown.py` | GT session / license-seat release on success, failure, and cancellation (Version Update + Piping Automation) |
| `test_cancellation.py` | `OperationCancelled` contract, `ProgressReporter`, and that `extracting_data()` propagates cancellation while still swallowing per-component errors |
| `test_result_reporting.py` | The three QA-sheet outcomes stay distinct — `GENERAL ERROR` / `NOT VERIFIED` / numeric — in both `create_excel()` branches, plus `save_result()` and the `process_glx_file()` call site, including the no-comparison branch that used to raise `UnboundLocalError`, and that a `.err` simulation reaches the popup as well as the sheet |
| `test_ball_valve.py` | PV/SV realized as a ball valve: angle-sheet → BV template routing, detection agreeing with routing, the Cd-table abscissa resolving from either `Valve angle` or `Valve Lift` (the aliased `MappingValve` row), column alignment, the skip-and-continue mechanism that alias depends on, `process_ball_valve()`'s writes, and the full-stroke angle coming from the sheet in both places that need it — the `Gain` equation and `process_switch()`'s travel rate |
| `test_write_results_characterization.py` | Write Results WP-0 layer 1: what the GLX→Excel path does today, wrong behaviour included — the merge dropping `meta`, the one-argument header-helper call, the double-encoded unit literals, no template for type `O`, time series always read from the BoL document with unitless CSV headers, and two same-unit signals sharing one key. Runs against the fake result tree in `glx_fakes.py` |
| `test_write_results_acceptance.py` | Write Results WP-0 layer 2: the desired behaviour for the same findings, each `xfail(strict=True)` with the work package that fixes it, so the marker must be removed when the fix lands |
| `test_write_results_e2e_characterization.py` | Write Results WP-0, end-to-end layer 1: `run_pipeline()` over a generated world (three templates, a component list, fake BoL and EoL GLX; saved workbooks reopened). Records today's output (short-name filenames, every component served by the generic populator, empty OperatingPoints cells), keeps session cleanup and the workbook-save failure → `population_error` path as regression coverage, and pins that carrying `meta` through the merge alone makes every component fail |
| `test_write_results_e2e_acceptance.py` | Write Results WP-0, end-to-end layer 2: the desired output for the same world (long-name files, each component reaching its own populator, OperatingPoints values per component and per BoL/EoL case with the ruled 1.0 bar offset, EoL time-series document selection), each `xfail(strict=True, raises=AssertionError)` so only a wrong result counts as the expected failure |
| `test_write_results_families.py` | Write Results WP-2, activated populators end to end (heater, compressor, heat exchanger, reactor): dispatch exactly once, header row untouched, case placement, HE hot/cold sides, ruled gauge pressure where the populator already uses it, GeneralInformation statistics, the reported failure of an HE without species, and the present (empty) mixture output. Templates carry the real header text; data in `write_results_families.py` |
| `test_write_results_families_acceptance.py` | The same world, what is still wrong, each `xfail(strict=True, raises=AssertionError)` with its work package: WP-2b (header vocabulary, HE identity from config), WP-4 (compressor coolant collision, mixture output, H2 species, outlet species) |
| `test_write_results_wp3.py` | Write Results WP-3, pressure reference: one definition (no module carries 1.01325 or a second `to_barg`), absolute vs drop classification, ruled 1.0 bar in the saved workbook of every family (valve, pump, sensor, generic type O, heater, compressor, HE, reactor) and in GeneralInformation, every writer called alone to prove a pressure drop is never offset, full-precision cells with a display number format |
| `test_write_results_position_feedback.py` | Write Results, `Position Feedback` investigation (decision D-WR-6, open): the cell says `No` for a valve that has a same-number feedback component; the feedback never reaches the valve populator (type `O`); the registry key cannot match the current long names; the extractor-copied `position_feedback` attribute is never read. No acceptance test until the source is ruled |
| `test_write_results_lifecycle.py` | Write Results group A (D-WR-1): the case label, one file (everything used), two files (each contributes its own lifecycle, a mismatching case is excluded and reported, SoC cases keep their file), no silent overwrite, the metadata policy (provenance, unions, withheld properties, plot-order note), the SoC labels in `parse_case_label`, and four runs through `run_pipeline()` |
| `test_write_results_units.py` | Write Results WP-2b correction: the unit vocabulary, header-against-signal and dataset-against-plot-name checks, the shared header map and the reactor refusing a header in another unit, and four runs showing no value is written and the run reports it (header in the wrong unit, dataset in Pa, the HE cold-side cp header); an audit of the real templates (skipped without them) |
| `test_write_results_outcome_gaps.py` | Write Results WP-1, second slice: CSV exports counted from what was written and per-file failures reaching the outcome, the returned status and the saved summary agreeing, a failed or cancelled run carrying `exc.run_result` (including progress made before a cancel and secondary reporting errors), artifact paths being files that exist, a pipe counting as written only if the saved pipe list holds a populated row, and the Write Results tab touching Tk on the main thread only (widget stand-ins, no real window) |
| `test_write_results_wp2.py` | Write Results WP-2: the merge keeping block meta with its conflict policy, the source being a plain file name and path, the header-lookup contract (`sheet_helpers`) and the seven populators using it (pump, heater and compressor no longer crash or skip), real unit characters, dispatch by component type including the misfires the old name detectors had, and saved workbooks holding the independently specified values per case; plus the deliberately unchanged behaviour of the open decisions (a repeated case name taken from the later file, `OPU` a `missing_template` failure) |
| `test_write_results_artifacts_fresh.py` | A `RunResult` names only files this run produced: a previous run's summary or failure report left on disk is never reported when the current write fails |
| `test_gui_thread_queue.py` | `UiQueue` and the progress reporter, log handler and real `ResultsTab` against a REAL hidden Tk root with real threads: work runs on the main thread in order, no Tk call is made from a worker, a burst is drained over several ticks, and the legacy `after` fallback is shown to be a Tk call from the worker. Skips where Tk cannot start |
| `test_write_results_outcomes.py` | Write Results WP-1, truthful run outcomes: the four results and reconciled counts (successful, partial, failed, cancelled), the summary file carrying the same result, failures before any document is opened, a reporting error never replacing the original exception, GT cleanup on every path, no stale failure report after a clean or cancelled run, and the dialog the GUI shows. Runs `run_pipeline()` over the generated world |
| `test_filter_kv.py` | Filters (`FT`): the lift/Kv vs Δp/flow data-shape detector (both `KV`/`Kv` spellings, plus guards that a third spelling or a lone column is not detected), `FT`→`FT_KV` template routing, the `is_kv_driven()` write-route predicate, the `FlowPDropSimple` `VOLREF` write — last row only, in `m^3/h`, no `VREFDIA`, `DPREF`/`RHOREF` left to the template, and the imposed inlet flow proven equal to it — the multi-point warning, the object-library listing on a miss, a regression guard on the classic `FlowPDropTableRef` write, and `resolve_comparison()` on `short_name_resolved` across every component type |
| `test_reference_object_rename.py` | The `FlowPDropSimple` object renamed to `CD-Simple_<PDM>` after the value is written: the rename, lookups following it, the template name being part of the lookup key, dotted PDMs verbatim, failures logged not raised, both Kv component types renaming it while the (no-longer-present) Cd pair stays untouched, and the Δp/flow route untouched |
| `test_hand_valve_dp.py` | The imposed-flow verification: the Kv written to the standalone inlet's `FLOW` (m^3/h, list form, `COMP` untouched), the ploss_data->sheet fallback, the `short_name` guard, `find_result_part()`'s fallback chain, the signed Δp deviation with unit conversion and every NOT VERIFIED path, and that `create_excel()` colours negatives by magnitude |
| `test_hand_valve.py` | Hand valves (`H`): folder/GUI/comparison routing, `MappingH` selection, the sheet's units now being kept (the blanket `No Unit` rule went with the XY table), the lift/Kv block as paired columns, the `FlowPDropSimple` `VOLREF` write — last row only, in `m^3/h`, no `VREFDIA`, neither Cd object touched, the PDM renames the result lookup depends on, the imposed inlet flow proven equal to what was written, and the multi-point warning that matters here because a hand valve genuinely can sit part-open — and `calculate_KVs_direct()` — unit conversion, the Kvs-is-the-last-row rule, every unverified path, and the Δp ≠ 1 bar warning |
| `test_pressure_loss_fit.py` | `calculate_KVs_from_pressure_loss()`: unit-independence of the Δp/flow fit in BOTH columns - one curve written in any mix of mbar/Pa/bar and m3/h, L/min, L/h gives one answer, including the sheets carrying both bugs at once; reading each column's unit back from the sheet by GT key, NOT VERIFIED on an unknown unit, the no-op guards, and that extrapolating a correct component reports ~0 % |
| `test_overwrite_modes.py` | The three-way General radio group: the `is_new_pdm()` dot rule over real sheet names from both PDM generations, which modes overwrite, scope vs overwrite as separate questions, `sheets_to_build()` applying both filters in order with logged reasons, and that the tab's modes/labels/default agree with the core |
| `test_sheet_selection.py` | `is_data_sheet()`: every known non-data sheet exception against the real sheet name it exists for, case/whitespace handling, guards for both halves of the 2026-09 keyword bug (missing commas, capitalised entries), the PDM spellings that must stay data, and the substring consequence of the broad `"data"` keyword |
| `test_diameter_parsing.py` | Port-size parsing (`convert_dn_to_mm()`, `is_size_designation()`): DN sizes, G threads mapped to their DN equivalent per ISO 228, and OD tube sizes resolved to the **bore** (`OD6` = tube 6 x 1.5 → 3.0 mm, not 6.0); the port-size definition transcribed as `tube OD + wall` so every bore is checked against `OD - 2 x wall` on both its DN and OD halves; each spelling present in the real workbooks incl. two-value cells (`G 3/4 G3/4`, `DN20/DN25`, `OD6 OD12`); DN's numeric fallback and OD's deliberate lack of one; the struck-through `OD32`/`OD42` resolving with a warning; and the `"Rod 12"` false positive that the OD word boundary prevents |
| `test_excel_cache.py` | Memoised reads: equivalence with uncached reads, that disk reads actually stop, `header`/`engine` as part of the key, mutation isolation, mtime invalidation, no unbounded growth, and the `write_results` template-parameter parsers |

## Not covered

Live GT-SUITE/SolidWorks paths; `BuildGTModelFromSolidWorks` branch-building;
the `write_results` populators; the GUI itself. The open items in
`DOCUMENTATION.md` §10 are deliberately **not** pinned — they document current
broken behaviour, so tests asserting it would have to be inverted when fixed.

## If you add tests

Mutation-check them: reintroduce the bug, confirm the test actually fails, then
revert. Every test here was validated that way — and it paid for itself. The
NO/NC test kept passing with the old implementation restored, which is how the
"dead lookup" misdiagnosis in `DOCUMENTATION.md` was caught (the blank mapping
cell is `float('nan')`, and `nan is not None`, so the old code worked after
all). A test that passes with the bug present is worse than no test.

One honest exception worth knowing about: in `test_hand_valve.py`,
`test_missing_kv_column_writes_no_half_table` does not fail when the
`VLift is None or Kv is None` guard alone is flipped to `and` — the float
coercion below it raises first, so the write still never starts. The test pins
the *contract* (nothing written, `None` returned) rather than that one line;
breaking it takes removing both defences. Noted so the next mutation run reads
that survivor correctly instead of "fixing" a test that is doing its job.
