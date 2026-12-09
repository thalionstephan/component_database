# Refactoring plan: shared code instead of copies

Owner request (2026-12-08): "please condolidate the code refrarturing common function raterh doeing everything everywhere again".

This register tracks the consolidation. Six read-only searches on 2026-12-08 found the copies listed below; counts were re-measured by grep the same day. The owner decisions D-RF-1…5 were put on the decision page "Toolbox Refactoring Decisions" (items r1–r5) and ruled in chat on 2026-12-08: "for all points follow the recommendation".

## Rules for every phase

- Behaviour stays the same unless a decision below (or a settled fix) says otherwise.
- Old import paths keep working as thin re-exports until every caller has moved.
- Each phase ends with the full test suite green and a fresh-clone check; commit only on the owner's request.
- One implementing agent per file; Opus reviews.

## Decisions

| id | question | status |
|---|---|---|
| D-RF-1 | Where shared code lives and the phase order | RULED 2026-12-08, owner in chat: "for all points follow the recommendation": shared modules in `toolbox/`, phases R1–R6, old import paths kept as re-exports |
| D-RF-2 | DN table for the pipe table | RULED 2026-12-08, owner in chat: "for all points follow the recommendation": the component library's inner diameters (`DN_TO_MM`) for the whole toolbox; 120 of 311 parts in PipeDiams change DN |
| D-RF-3 | Negative pressure drop | RULED 2026-12-08, owner in chat: "for all points follow the recommendation": the negative value is written and each case is listed in the process summary |
| D-RF-4 | Worst-case margins | RULED 2026-12-08, owner in chat: "for all points follow the recommendation": HE ±30 °C/±3 bar and sensor +50 °C/+5 bar kept, both moved into the config |
| D-RF-5 | Model Viewer selection colour | RULED 2026-12-08, owner in chat: "for all points follow the recommendation": selection in the toolbox accent blue; red only for Delete |

## Settled without a decision (the template, the code or an earlier ruling decides)

- **S-1 Visualization GT traces (fixed 2026-12-08).** `GlxDb` was used across threads (opened in one worker, read in another, closed on the Tk thread), which sqlite3 refuses: the tab could not read GT traces. The connection now allows any thread and a lock serialises queries. Regression test `tests/test_glx_sqlite.py::TestThreads`; checked on `PipeDiams.glx` (9,993-point trace).
- **S-2 GUI worker threads.** Component Creation, Version Update, Delete Files and Piping Creation called Tk (message boxes, widget changes, result windows, `root.after`) from the worker thread. All tabs move to `gui/runner.TaskRunner` (phase R1).
- **S-3 First-page min/max labels.** The simple populator writes `Fluid inlet min density` / `…mass flow`; all 25 templates use `Fluid min density` / `Fluid min mass flow`, so these values were never written for the types it fills. Fixed in R6 to the template labels.
- **S-4 Empty `tblsimulationcase`.** GLX files such as `2032.glx` give zero cases everywhere except the Model Viewer, which has a fallback. The fallback moves into the shared reader (R3).
- **S-5 Pipe extractor without `.dat`.** `orchestrator.py:558` calls `extract_pipe_results_sqlite` without `dat_path`, so pipe types are guessed from the results. The `.dat` is passed (R2).
- **S-6 One spelling for °C.** `visualization/core/gt_source.py` writes `degC`, the rest `°C`; the compare view can treat them as two units. One spelling `°C` (R4).
- **S-7 GUI tests skipped or failed at random (fixed 2026-12-08).** Destroyed Tk widgets, variables and images stay in reference cycles; when the cyclic collector first ran in a worker thread (the Model Viewer's results loader), their `__del__` called Tcl from that thread ("main thread is not in main loop"), the loader's first reply never arrived and later `Tk()` roots could not start. Three test modules also created and destroyed their own `Tk()`, which makes a later `Tk()` fail at random (`tests/mv_tk.py`). Fix: `tests/conftest.py` collects after each Tk test on the main thread; `test_gui_runner`, `test_gui_style`, `test_gui_thread_queue` use the shared root; the Model Viewer window collects on the main thread after it is destroyed. Suite 5 × 1975 passed, no skips, with unraisable warnings as errors.
- **Kept as is: Version Update's `-V(202[4-6]|2[4-6])`.** It does not match `-V2027`, which is correct: all 66 `-V2027` files are newer than their twins (saved with GT 2027.0, the twin with 2026.2), and Version Update deletes the suffixed file of a pair. Checked 2026-12-08.
- **Kept as is: pipe table pressures absolute.** The pipe list headers say `[bara]`.

## Work packages

| WP | scope | shared home | status |
|---|---|---|---|
| WP-R1 | GUI: one run lifecycle (`TaskRunner`), `UiQueue.call`, `form_row(browse=…, default=…, width=…)`, `browse_into`, `scrolled`, `table_window`, `set_enabled`; tabs converted; Model Viewer tab on the shared style | `gui/runner.py`, `gui/style.py`, `toolbox/progress.py`, `model_viewer/gui/palette.py` | done 2026-12-08: all seven tabs (Visualization with `exclusive=False`, `indeterminate=True`); Model Viewer window and tab on one palette built on `gui.style`, selection `#1565C0` (D-RF-5); real Delete run checked |
| WP-R2 | One `.dat` parser, read once per run and passed down | `toolbox/gt_dat.py` (D-RF-1) | done 2026-12-08: `DatModel` loaded once per GLX in the orchestrator and passed to sensor map, sensor values, pipe extractor (S-5) and layout; 0 differences on all 56 `.dat` files (55 in the repository, PipeDiams); golden check 0 differences; `tests/test_gt_dat.py` (31). The Model Viewer tab still reads the `.dat` itself once per open |
| WP-R3 | One GLX reader: case list with fallback, one case-label rule, one part search, one "last value"; the Model Viewer's second connection removed | `toolbox/glx_db.py` (D-RF-1) | done 2026-12-08: `glx_sqlite.py` re-exports `toolbox/glx_db.py`; `cases()` falls back to the result tables when `tblsimulationcase` is empty (S-4: `2032.glx` now has 5 cases, "Case 1"…"Case 5"); one `map_case_label`, `last_token_after_underscore`, `case_labels`, `last_case_value`; only `toolbox/glx_db.py` opens SQLite; PipeDiams golden identical; `tests/test_glx_db.py`. Kept apart: the two GT-POST dataset last-value helpers (`glx_res_pipe_extractor._get_last_value`, `valve_matching._dataset_last_value`) differ on an empty dataset |
| WP-R4 | One unit table and spelling, one converter, one DN table | `toolbox/units.py`, `toolbox/gt_units.py` | done 2026-12-08: one GT unit table (753 ids plus the toolbox spellings, 34 = `°C`, S-6); port sizes and flow/pressure converters moved out of Component Creation; one `map_dn`: the twelve sizes the pipe table always offered (DN15…DN200) with the library's inner diameters (D-RF-2); PipeDiams golden: 26 of 169 pipes one size up (25→32 ×15, 32→40 ×7, 40→50 ×4), nothing else; `tests/test_units.py`. `canonical()` keeps `degC` as an internal matching key (also in unit-mismatch messages) |
| WP-R5 | One GT-SUITE loader and session close, `gt_version` setting (default `v2026`); one file search | `toolbox/gt_session.py`, `toolbox/gt_files.py` | done 2026-12-08: callers switched except `orchestrator.py` and the PID script; Component Creation's close order (all documents, then the POST view unforced, then GT-ISE forced) kept exactly; a missing `GTIHOME` now raises `EnvironmentError` with a message instead of `KeyError`; `tests/test_gt_session_files.py`. Delete tab still has its own extension list |
| WP-R6 | Excel fill-in: one row index, one label writer, one sheet finder, one issue reporter, one pressure-drop helper; dead copies deleted | `Population/sheet_helpers.py`, `Population/pressure.py` | done 2026-12-08: SoC rows stay with the simple populator (`op_row_index(soc_rows=True)`; I-32 not extended); negative pressure drops written as they are and listed in the process summary, not counted as errors (D-RF-3); worst-case margins in `config.py` (D-RF-4); `tests/test_write_results_refactor_r6.py` |

## Owner question (ruled)

- **Q-RF-1 More pipe-table sizes? RULED 2026-12-08**, owner in chat: "yes use it also": all DN of `DN_TO_MM` are candidates (`PIPE_TABLE_DNS` is built from it). `DN_TO_MM` also has DN2, DN6, DN10, DN175, DN250 and DN300. With them as candidates, 204 instead of 118 of the 395 PipeDiams parts with a `dp_il` value change DN, 84 of them to DN6 or DN10 (8 mm bores become DN6) (measured 2026-12-08). PipeDiams golden against WP-R4: 21 of 169 pipes change, DN15→DN6 ×15 and DN15→DN10 ×6, nothing else.

## External review of 2026-12-08 (owner: "use it also")

Confirmed in the code before fixing; every fix has a regression test that fails without it.
- **Fixed:** GLX cache key now includes the resolved path and the archive member (`toolbox/glx_db.py`; two GLX with equal stem, size and mtime returned each other's results). Piping: decimal `D=`/`L=` parsed in full, malformed or missing ones raise; every `sensor_N` entry gets its own sensor; the selected file reaches the external subassembly, an empty selection stops before the model changes; the GUI's file chooser runs on the main thread (`select_file_cb`), no Tk from the worker. Component Creation: `process_gtm_model` returns a stage result and results are extracted only when this call simulated; the run also deletes the previous `.glx`/`.err` of the model first. Visualization: GT-state ranges cut in native GT time before the offset; moving average keeps the trace length for any window; a difference converts kPa/MPa/Pa/mbar/bar and °C/K and refuses other unit pairs (gauge vs absolute included), no difference drawn or exported then. Dead code removed: `_position_from_label`, `ResultsTab._set_ts_mode`, `RunResult.as_summary_fields`, the PID script's `inner_outer`, `HeadlessPipingAutomation._delegate` (`_dn_number` is used again by `PIPE_TABLE_DNS`).
- **Done the same day (owner: "address the 14 known Write Results gaps … then remove the hardcoded `v2026` and tackle the Component Creation run context"):** the 14 expected failures are ordinary passing tests (details in `write_results/DECISIONS_AND_WORK_PACKAGES.md`, WP-4/WP-6 notes and items I-5, I-6, I-19, I-20); one result interpreter for both backends (`write_results/Pipeline/Results_Extraction/result_interpreter.py`); Write Results loads GT through `toolbox.gt_session.load_gt_api` (the `gt_version` setting); Component Creation keeps its run state in `component_creation/core/run_context.py` (`RunContext`, fresh per `run_model_generation` call, passed as `run` to the stage functions; part handlers read it as `ctx.run`; no module globals left). Not run against GT-SUITE. Mixture cells hold the composition as text with three decimals (`N2:0.700; H2:0.300`); RULED 2026-12-09, owner in chat: "THe decimals are fine as you did it."
- **Open:** the PID export script repair (pending an explicit controller-to-parameter table from the owner); the findings on the real model listed in the WP-4 note (`O2g`/`N2g`, `Inlet-MixtureCO2_molefrac`, WD/WS mixture column, datasets with another signal's unit). Old cache folders (`stem_size_mtime`) in `%LOCALAPPDATA%` are no longer used and can be deleted.

## Findings from the searches, not part of this refactoring

Reported to the owner, not acted on:
- GT-POST case numbering is by position (`i+1`), the database path by `tblgpcase.case_number`; they agree only for gap-free numbering.
- The GLX cache folder is never purged, and `keep=False` in one tool can delete a copy another tool uses (shared `%LOCALAPPDATA%` cache).
- SoC rows are filled only by the simple populator (register item I-32 in `write_results/DECISIONS_AND_WORK_PACKAGES.md`).
- Sensor labels `MassFlow_kg/h` and `Humidity_%` have no unit suffix the unit check knows, so no unit check runs on them (values are still matched).
