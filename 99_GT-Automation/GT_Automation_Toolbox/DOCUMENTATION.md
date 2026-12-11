# GT Automation Toolbox — Documentation

**Version:** August 2026  
**Platform:** Windows 10/11, Python 3.11+, GT-SUITE 2026

---

## Table of Contents

1. [Overview](#1-overview)
2. [Quick Start](#2-quick-start)
3. [Configuration — settings.toml](#3-configuration--settingstoml)
4. [Project Structure](#4-project-structure)
5. [GUI Architecture](#5-gui-architecture)
6. [Tool Reference](#6-tool-reference)
   - [Tab 1 — Component Creation](#tab-1--component-creation)
   - [Tab 2 — Version Update](#tab-2--version-update)
   - [Tab 3 — Write Results](#tab-3--write-results)
   - [Tab 4 — Delete Files](#tab-4--delete-files)
   - [Tab 5 — Piping Creation](#tab-5--piping-creation)
   - [Tab 6 — Visualization](#tab-6--visualization)
   - [Tab 7 — Model Viewer](#tab-7--model-viewer)
7. [Piping Creation — Deep Dive](#7-piping-creation--deep-dive)
   - [Workflow Modes](#workflow-modes)
   - [Phase 1 — Build: SolidWorks → YAML](#phase-1--build-solidworks--yaml)
   - [YAML Blueprint Format](#yaml-blueprint-format)
   - [Phase 2 — Automation: YAML → GT-SUITE GTSUB](#phase-2--automation-yaml--gt-suite-gtsub)
   - [Combined Workflow Data Flow](#combined-workflow-data-flow)
   - [Technical Notes](#technical-notes)
8. [Extending the Toolbox](#8-extending-the-toolbox)
9. [GT-SUITE API Reference](#9-gt-suite-api-reference)
10. [Change Log](#10-change-log)

---

## 1. Overview

The GT Automation Toolbox is a Python desktop application (Tkinter GUI) that automates repetitive tasks in GT-SUITE simulation workflows. Seven tools are available as tabs in a single window.

| Tab | Purpose |
|-----|---------|
| Component Creation | Generate GT-SUITE component models from an Excel mapping database |
| Version Update | Batch-update version references in `.gtc` files across a folder tree |
| Write Results | Extract scalar and time-series simulation results into Excel templates |
| Delete Files | Clean up simulation output files by extension |
| **Piping Creation** | Build GT-SUITE piping sub-assemblies from SolidWorks assembly models |
| **Visualization** | Plot measurement data (`.mf4`/`.mdf`) next to GT results and compare them |
| **Model Viewer** | Show a GT model map from its `.dat` and the results of its `.glx`, without GT-SUITE or a licence (WP-MV1) |

**System requirements:**
- Python 3.11+ (`tomllib` used from stdlib; `tomli` as fallback on older versions)
- GT-SUITE 2026 (for Component Creation, Write Results, Piping Automation)
- SolidWorks (for Piping Creation — Build step only)
- `GTIHOME` environment variable pointing to the GT-SUITE installation root
- Windows (SolidWorks COM automation is Windows-only)

**Python dependencies:** `pywin32`, `numpy`, `pandas`, `openpyxl`, `pyyaml`, `py4j`, and for the Visualization tab `matplotlib`, `asammdf`, `mplcursors` (all pinned in `requirements.txt`; `mplcursors` is optional at run time, it only adds the hover read-out)  
All other dependencies (`tkinter`, `tomllib`, `re`, `threading`, `logging`) are stdlib.

`py4j` must match the gateway jar shipped with the GT-SUITE install it talks to — for GT-SUITE 2027 that is `py4j-0.10.9.9.jar` (in `%GTIHOME%\v2027\GTsuite\ext\libs\`), so pin `py4j==0.10.9.9` (GT-SUITE 2026 shipped 0.10.9.7; switched to 2027 on 2026-12-11). `gtisoft` is **not** a pip package: it is loaded out of `%GTIHOME%\<gt_version>\GTsuite\ext\gtsuite.jar` by the one shared loader `toolbox.gt_session.load_gt_api()`, which every backend calls before using GT-SUITE (`gt_version` in `[gt_suite]`, default `v2027` since 2026-12-11, `v2026` before; changed 2026-12-08, before that each backend appended a hardcoded `v2026` path itself). It therefore only requires a valid `GTIHOME` (a missing one raises `EnvironmentError` with a message) — never `pip install`. Only the standalone PID script (`controller_parameter_creation/`, hardcoded `v2025`; its repair waits for the owner's controller-to-parameter table) and the archived scripts in `write_results/Pipeline/00_Archive/` still build the path themselves.

Install the dependencies with `pip install -r requirements.txt` (generated from the working `.venv`; `gtisoft` is deliberately absent, see above).

---

## 2. Quick Start

```
cd GT_Automation_Toolbox
python gui_runner.py
```

The window opens at 1050 × 820 px. The shared log panel at the bottom streams all activity from every tab in real time (colour-coded: INFO white, WARNING amber, ERROR red).

To cancel any running operation, click the **Cancel** button. Progress is checked at each iteration; the worker thread exits cleanly after the current step completes.

---

## 3. Configuration — settings.toml

Edit `settings.toml` in the project root to configure paths and ports for your machine. The GUI pre-fills all Entry widgets from this file on startup. Changes in the GUI are runtime-only and are not written back to the file.

```toml
[paths]
root_dir    = "D:/component-database"
mapping     = "D:/.../VariableMapping.xlsx"
write_base  = "D:/.../write_results"
glx_bol     = "C:/.../PipeDiams.glx"
glx_eol     = ""

[gt_suite]
port_ise    = 25333   # GT-ISE application port
port_post   = 25335   # GT-POST application port
gt_version  = "v2027" # version folder under %GTIHOME%; the jar is <GTIHOME>/<gt_version>/GTsuite/ext/gtsuite.jar

[project]
name         = "Nazara"
pid_revision = "V02"
pid_number   = "00"

[piping]
sw_exe         = "C:/Program Files/SOLIDWORKS Corp/SOLIDWORKS/SLDWORKS.exe"
output_dir     = ""   # Directory where YAML blueprints are saved
template_gtsub = ""   # Path to PipingAutomation.gtsub template
component_lib  = ""   # Path to PipingComponentLibrary.gto
fluid_lib      = ""   # Path to FluidProperties.gto
port_piping    = 25125

[write_results]
glx_cache_dir           = ""     # unpacked GLX database; empty = %LOCALAPPDATA%/GT_Automation_Toolbox/glx_cache
glx_cache_keep          = true   # keep the unpacked database for the next run
extraction_backend      = "sqlite" # "sqlite" (no GT-SUITE) or "gtpost"
pipe_max_ignore_first_s = 1.0    # pipe table Max values: samples before this time are ignored
pipe_max_min_hold_s     = 0.2    # ... and a maximum must be held at least this long
```

Settings are loaded via `toolbox/config_loader.py` which exposes a `Settings` dataclass. All downstream modules that need configuration import via `load_settings()`, never by reading the file directly.

---

## 4. Project Structure

```
GT_Automation_Toolbox/
│
├── gui_runner.py                  Entry point — 9-line launcher
├── settings.toml                  Machine-specific configuration
│
├── gui/                           GUI layer
│   ├── __init__.py
│   ├── app.py                     App class: root window, notebook, log panel
│   ├── runner.py                  TaskRunner: one background run per tab, Tk only on the main thread (WP-R1)
│   ├── style.py                   One look for every tab: colours, fonts, form_row, buttons, table_window
│   └── tabs/
│       ├── __init__.py
│       ├── component_tab.py       Tab 1 — Component Creation
│       ├── version_tab.py         Tab 2 — Version Update
│       ├── results_tab.py         Tab 3 — Write Results
│       ├── delete_tab.py          Tab 4 — Delete Files
│       ├── piping_tab.py          Tab 5 — Piping Creation
│       └── visualization_tab.py   Tab 6 — Visualization
│       └── model_viewer_tab.py    Tab 7 — Model Viewer (model list, launcher)
│
├── pytest.ini                     Test config (pythonpath, testpaths)
├── tests/                         Hermetic test suite — no GT-SUITE/SolidWorks
│   ├── README.md                  Scope, what's NOT covered, mutation-check rule
│   ├── conftest.py                Fake GT parts/documents/gateway + fixtures
│   ├── test_valve_logic.py        Gain equation matrix, NAMXYT, switch rate
│   ├── test_session_teardown.py   License-seat release on success/failure/cancel
│   ├── test_cancellation.py       OperationCancelled contract & propagation
│   ├── test_excel_cache.py        Memoised reads: equivalence + invalidation
│   ├── test_diameter_parsing.py   DN/OD/G size resolution (exact-size lookup), pipe outlet document
│   ├── test_solidworks_connect.py Attach to a running SolidWorks, else launch the configured exe
│   ├── test_model_snapshot.py     Snapshot comparator: noise ignored, real changes caught
│   └── ...                        Plus per-component suites (ball valve, hand valve, filter, ...)
│
├── toolbox/                       Shared infrastructure
│   ├── __init__.py
│   ├── config_loader.py           Settings dataclass + load_settings()
│   ├── logging_setup.py           TkLogHandler, setup_logging()
│   ├── excel_cache.py             Memoised Excel reads (read_sheet/read_mapping)
│   ├── model_snapshot.py          Compare generated .gtc/.gtm + results against a baseline
│   ├── progress.py                ProgressReporter, OperationCancelled, UiQueue
│   ├── gt_session.py              load_gt_api() (gt_version), wait_for_port, open/close documents and sessions (WP-R5)
│   ├── gt_files.py                find_files(), safe_remove(), SIM_OUTPUT_SUFFIXES (WP-R5)
│   ├── gt_dat.py                  One .dat parser: DatModel, records, state tables (WP-R2)
│   ├── glx_db.py                  One GLX SQLite reader: open_glx, cases, traces, case labels, cache (WP-R3)
│   ├── gt_model.py                The .gtm stored in a GLX: confirm_state_lists()
│   ├── units.py                   Unit spelling, DN/port sizes, map_dn, flow/pressure converters (WP-R4)
│   └── gt_units.py                GT unit id -> name and category (753 ids) (WP-R4)
│
├── component_creation/
│   ├── config.py
│   └── core/
│       ├── component_creation_core.py
│       └── run_context.py         RunContext: the state of one run, passed as `run` (2026-12-08)
│
├── version_updated/
│   └── core/
│       └── model_update_core.py
│
├── write_results/
│   └── Pipeline/
│       ├── config.py
│       ├── orchestrator.py
│       ├── Models/                component.py, models.py
│       ├── Population/            per-component-type populators
│       ├── Results_Creation/      sensor_ts, summary, pipe tables
│       ├── Results_Extraction/    glx reader, data_loader, merger; result_interpreter.py = the one
│       │                          interpretation shared by the sqlite and gtpost backends
│       └── Utils/                 errors, diagnostics, fs
│
├── delete_files/
│   └── core/
│       └── delete_files_core.py
│
├── visualization/                 Visualization data layer (WP-11, no Tk)
│   └── core/                      catalog, signals, states, mdf_source, gt_source, compare, export
│
├── model_viewer/                  GT model viewer (WP-MV1, licence-free; `python -m model_viewer`)
│   ├── __main__.py                Standalone launcher: [file.dat|file.glx] [--cache-dir] [--no-keep]
│   ├── README.md                  Developer notes: file formats, units, API, tests
│   ├── core/                      No Tk
│   │   ├── dat_layout.py          read_layout(): parts, connections, compounds, case inputs from the .dat
│   │   ├── results.py             ModelResults: case results and time signals from the .glx; EXCLUDED_NAMES
│   │   ├── discovery.py           find_models(), glx_for_dat(): .dat/.glx pairs below a folder
│   │   └── gt_units.py            Re-export of toolbox/gt_units.py (kept for old imports)
│   └── gui/
│       ├── viewer_window.py       open_viewer(): map canvas, Info / Case results / Signals, worker thread
│       ├── symbols.py             Engineering symbols per GT template
│       ├── declutter.py           Overlap-free placement of symbols and labels
│       └── palette.py             The one diagram palette, built on gui/style.py (D-RF-5)
│
├── piping_creation/               Piping automation (added 2026-07)
│   ├── __init__.py
│   └── core/
│       ├── __init__.py
│       ├── BuildGTModelFromSolidWorks.py  Original SolidWorks extraction script
│       ├── PipingAutomation.py            Original GT-SUITE automation class
│       ├── build_core.py                  GUI wrapper for the Build step
│       ├── automation_core.py             HeadlessPipingAutomation (configurable ports/paths)
│       └── orchestrator.py               PipingOrchestrator — defines run_build/run_automation/
│                                          run_full, but run_full() is not actually called anywhere;
│                                          the real Build/Automation/Combined dispatch lives in
│                                          gui/tabs/piping_tab.py (see Section 7)
│
└── controller_parameter_creation/ Standalone script, not wired into any GUI tab
    └── PID_Controller-Parameter_v02.py
```

`write_results/main.py` also exists at the package root (separate from the `Pipeline/` subtree above).

---

## 5. GUI Architecture

### App class (`gui/app.py`)

The `App` class owns the root window and provides the interface used by all tabs:

```python
app.is_running() -> bool           # True if any tool is active
app.start_run()                    # Resets cancel flag, marks running (main thread)
app.finish_run()                   # Marks idle (worker thread finally block)
app.cancel()                       # Sets cancel flag; worker exits at next check
app.make_reporter(pb, lbl)         # Returns a ProgressReporter bound to this run
app.show_result_window(title, rows) # Opens a Treeview result popup
```

### Tab pattern

Every tab is a `ttk.Frame` subclass. Since 2026-12-08 (WP-R1) the tabs Component Creation, Version Update, Write Results, Delete Files, Piping Creation and Visualization share one run lifecycle, `gui/runner.TaskRunner`; before that each tab repeated its own start/run/finish code and four of them called Tk from the worker thread:

```
_start() [main thread]
  ├── read every form value (no widget is read later)
  └── runner.launch(work, done)        busy check (app run lock, or only this runner
                                       with exclusive=False), progress reset, run
                                       button disabled, worker started

work(reporter) [worker thread]
  └── calls the backend with reporter.update as progress_callback; no Tk call

done(result) [main thread, via app.ui]
  ├── result dialog / window
  ├── or "<name> cancelled by user." / the error text (overridable: on_cancelled, on_error)
  └── finally: run lock released, run button enabled
```

A worker that needs the user in the middle of a run (the Piping tab's file chooser, `select_file_cb`) asks through `app.ui.call(fn)`, which runs `fn` on the main thread and waits for its result. The Model Viewer tab only scans a folder; it runs its own worker thread and posts the result through `app.ui`.

### Thread safety

- Tkinter widget state is only modified from the main thread. Worker threads hand work over through a `UiQueue` (`toolbox/progress.py`) owned by `App`: `post(fn)` only puts `fn` on a thread-safe queue, and the main thread drains it from a short `after` poll. A worker therefore makes no Tk call; the older `root.after(0, fn)` from the worker is kept only as the fallback for a reporter or log handler built without a queue (changed 2026-11-02)
- Every tab follows this completely: the Write Results tab since 2026-11-02, the others since 2026-12-08 through `TaskRunner` (see Tab pattern). Forms are read on the main thread, workers call no Tk function, and dialogs, result windows and the run release happen on the main thread. Tests: `tests/test_gui_runner.py`, `tests/test_gui_thread_queue.py`.
- The GUI tests share one Tk root, and `tests/conftest.py` runs the cyclic garbage collector on the main thread after each Tk test: a destroyed widget collected in a worker thread calls Tcl from that thread and breaks later `Tk()` roots (REFACTORING_PLAN.md, S-7).
- `ProgressReporter.update()` calls `root.update_idletasks()` after updating the bar and label
- Cancellation uses a `_cancel_ref = [False]` mutable list; `reporter.is_cancelled()` reads `[0]`
- py4j (GT-SUITE Java bridge) DEBUG logs are suppressed at WARNING level in `setup_logging()` to prevent the Tkinter event queue from flooding

### Cancellation

`ProgressReporter.update()` raises when the cancel flag is set, so any backend that calls `progress_callback` regularly gets cancellation "for free" without needing an explicit `cancel_callback` parameter. **How responsive Cancel actually is therefore depends entirely on how often each backend calls the callback** — that is the thing to check when adding a new tool.

**`OperationCancelled` (added 2026-08):** `update()` previously raised a bare `RuntimeError("User cancelled")`, which was indistinguishable from a genuine failure. It now raises `toolbox.progress.OperationCancelled`, a `RuntimeError` subclass — so every pre-existing `except RuntimeError` / `except Exception` handler behaves exactly as before, while code that cares can tell a deliberate cancellation apart from an error. Two things use that:

1. **Component Creation / Write Results / Version Update tabs** catch it ahead of their generic `except Exception` and show an informational "Cancelled" message instead of a red error dialog for something the user explicitly asked for.
2. **`extracting_data()`** (Component Creation) re-raises it. Its blanket `except Exception` exists so one bad component can't abort the whole run — but the Postprocess-step `progress_callback` is invoked *inside* that `try`, so clicking Cancel there was being swallowed and the run simply continued to the next component. Verified both directions: a cancellation now propagates, and an unrelated per-component exception is still swallowed so the run degrades gracefully.

Because cancellation now propagates as an exception through backends whose GT sessions are closed in a `finally` (all of Component Creation, Write Results, Version Update, and Piping Automation as of 2026-08), cancelling no longer leaks a license seat either.

**Per-tool responsiveness:**

| Tab | Cancel granularity |
|---|---|
| Delete Files | Best — explicit `cancel_callback`, checked before every file |
| Version Update | Per file |
| Component Creation | Per component (several calls each: Create GTC / Create GTM / Run Simulation / Postprocess) |
| Write Results | Per component in the write phase (**improved 2026-08** — was 3–6 calls for the *entire* pipeline, so Cancel could hang for a whole phase) |
| Piping Creation | Weakest — only 2–3 checkpoints, all *between* Build and Automation. Neither `BuildGTModelFromSolidWorks` nor `PipingAutomation.process_yaml_data()` takes a progress/cancel callback, so neither phase can be interrupted while running |

### Logging

`setup_logging()` is called once in `App.__init__`. It adds a `StreamHandler` (console) and a `TkLogHandler` (log panel) to the root logger. Every module uses the standard pattern:

```python
import logging
logger = logging.getLogger(__name__)
logger.info("...")
```

The `TkLogHandler` appends each record to the panel on the main thread: through the `UiQueue` when `setup_logging(..., ui_queue=...)` is given one (the app does), so a logging worker makes no Tk call; otherwise through `widget.after(0, ...)`, which is a Tk call from the logging thread. It colour-codes by level:

| Level | Colour |
|-------|--------|
| DEBUG | `#6A84A0` muted blue-grey |
| INFO | `#D8E4F0` near-white |
| WARNING | `#F0A940` amber |
| ERROR | `#F06060` red |
| CRITICAL | `#FF4444` bold red |

---

## 6. Tool Reference

### Tab 1 — Component Creation

**Purpose:** Create GT-SUITE component models (`.gtc` or `.gtsub`) from a component database and an Excel variable-mapping file.

**Inputs:**
- Root folder — top-level directory of the component database
- Variable mapping file — `VariableMapping.xlsx`
- **General** — one exclusive choice of what to build (see below)
- Component type checkboxes — select which categories to process
- GT-ISE port (pre-filled from `settings.toml`, default 25333)

**Backend:** `component_creation/core/component_creation_core.run_model_generation()`

The function connects to a running GT-ISE instance, reads the mapping spreadsheet, iterates over selected component types, and sets attribute values via the GT-SUITE API. Results (component name, PDM, status) are shown in a popup Treeview when complete.

**Component database → folder mapping:** each selectable component type maps to one fixed subfolder name under the root directory (see `component_type_path()` in `component_creation_core.py`), e.g. `4_CheckValve` → `CV`, `15_Sensor` → `F`. The folder-name numeric prefixes are not consistently zero-padded or aligned with the GUI's internal selection key (e.g. key `"8"` → folder `9_ThrottleValve` → short name `TV`) — this is intentional/consistent between `component_tab.py`'s `_COMPONENT_MAP` and `component_type_path()`, just not a tidy 1:1 numbering. The folder immediately inside each component-type folder is normally treated as a supplier name. `05_Filter` used to keep its workbook directly inside the component-type folder and now has supplier folders like everything else (Ari, Eaton, Herose, KNF, …); the walk handles both, since `effective_dirs = dirs if len(dirs) > 0 else [None]` falls back to treating the component-type folder itself as the supplier (`NO_SUPPLIER`). `15_Sensor` (updated 2026-07) now splits first by sensor kind, with suppliers *and* the GTC/GTM templates nested one level deeper, inside the mass-flow subfolder:

```
15_Sensor/
├── 1_MassFlowSensor/            ← only this kind is processed
│   ├── F_Template-GTC.gtc       ← template, looked up here (fallback)
│   ├── F_StandAlone.gtm         ← template, looked up here (fallback)
│   ├── <Supplier A>/            ← F_<Supplier A>.xlsx lives here
│   └── <Supplier B>/
├── 2_TemperatureSensor/         ← excluded
├── 3_PressureSensor/            ← excluded
├── 4_HumiditySensor/            ← excluded
└── 5_LevelSensor/               ← excluded
```

Only suppliers under `1_MassFlowSensor` are generated into GT-SUITE components; the other four sensor-kind folders are skipped entirely (logged as `[SKIP] Sensor type not supported: ...`). Support for the other sensor kinds is not yet implemented.

**The "General" radio group — what gets built (third option added 2026-09).** One exclusive choice, driving two independent questions:

| Mode | Value | Which sheets | Existing files |
|---|---|---|---|
| Overwrite ALL | `"yes"` | every data sheet | replaced |
| Only missing | `"no"` | every data sheet | kept, component skipped |
| Only new PDM numbers | `"new"` | only PDM numbers **without** the dotted structure | replaced |

The database carries two generations of PDM number — the dotted `003.020.0024` form and the plain `2297` form — so `"new"` is the switch for "build the current-generation components and leave the legacy ones alone". `is_new_pdm()` is exactly "no `.` in the sheet name", which also excludes names that merely embed a dotted number (`Archive-003.037.0002`, `Valve_block-006.000.0281`) and includes non-numeric ones that have no dot (`DN25Intermediate`, `TestRigExhFlap`, and also `List` — narrowing *that* is the sheet-exception list's job, not this switch's).

The two questions are deliberately separate functions, because a mode can narrow the scope *and* overwrite: `in_overwrite_scope(sheet_name, mode)` decides whether a sheet is built at all (only `"new"` narrows it), and `overwrites_existing(mode)` decides whether an existing file is replaced (`"yes"` and `"new"` do). All three save/skip sites now ask `overwrites_existing()`; an unrecognised mode falls through to the "only missing" behaviour rather than silently writing nothing, which is what the old `if 'yes' / elif 'no'` pair did.

The GUI's group is a `StringVar` over a class-level label/value table (`ComponentTab._OVERWRITE_MODES`), so the modes the tab offers can be checked against the modes the core understands without starting Tk — and the value reaches `run_model_generation()` verbatim, with no translation step. The default is unchanged: **Overwrite ALL**.

`sheets_to_build(sheet_names, overwrite_mode)` applies both filters in workbook order and logs the reason for each skip. It exists as its own function for the same reason `is_data_sheet()` does: `creating_model_sequence()` needs a live GT-SUITE session to reach, so a filter inlined there cannot be tested — which is how the keyword bug below survived. A mutation that deletes either filter from the loop is now caught.

**Workbook and sheet selection (fixed 2026-09):** inside each supplier folder, `creating_model_sequence()` opens only files named `<short_name>_*.xlsx` that sit **directly** in that folder — subfolders are skipped, as are entries whose name starts with `96_`/`97_`/`98_`/`99_`. So a workbook nested one level deeper (e.g. `4_CheckValve/WITT/003.020.0120/CV_003_020_0120_v01.xlsx`, or anything under a `00_Data`/`99_Data` folder) is never read.

Within a workbook the rule is **"use what is in the document"**: every sheet is taken to be one component's data unless its name matches a known exception. That list is `NON_DATA_SHEET_KEYWORDS`, matched case-insensitively as a *substring* of the sheet name (which is what makes `OverviewMeOH500` and `Template_PDMNr` match), and the check is `is_data_sheet()`.

Both used to be inline in `creating_model_sequence()`, and the keyword list carried **two defects that hid each other**:

```python
    "table",
    "overview",
    "DataExstracted"      # ← no comma
    "Data"                # ← no comma
    "Uebersicht"
]
```

Python concatenates adjacent string literals, so those three entries became a single `'DataExstractedDataUebersicht'` — the list had 14 entries, not 16, and no sheet name can contain that string. And the comparison is against `sheet_name.strip().lower()`, so three capitalised entries could not have matched *even with* the commas; every keyword that did work is lower-case. No syntax error and no warning either way.

The consequence was silent and permanent: the sheets those exceptions exist to exclude were built as components, one folder per supplier, on every run — `DATA` and `Uebersicht` under `5_SafetyValve`, `DataExstracted_RITAG` under `4_CheckValve/RITAG` — each with real `.gtc`/`.gtm` files and a `NOT VERIFIED` row in the QA sheet. The list is now module level (one entry per line, all lower-case, all comma-terminated) behind `is_data_sheet()`, which is also what made it testable: `creating_model_sequence()` needs a live GT-SUITE session to reach, so nothing could pin the old inline list. Old and new were diffed across all **387 reachable sheets** in the database: exactly **4** change status, and they are precisely those three names.

**Sheets that are still built although their names are not PDM numbers** — `List` (three `3_PressureControlValve` suppliers), `TestRigExhFlap`, `DN25Intermediate`, `CheckValveFromAirSupplyModule`, `Valve_block-006.000.0281`, `Archive-003.037.0002`. That follows from the rule, not from an oversight: a sheet is data unless it matches a known exception, and none of these do. Excluding any of them is one new keyword; the alternative — a positive rule about what a sheet must contain to count — was considered and deliberately rejected, because the workbooks are the source of truth. The junk folders and QA rows produced before the fix are still on disk; removing them is a data decision, not a code one.

**GT-ISE/GT-POST session lifecycle (fixed 2026-07):** `run_model_generation()` starts GT-ISE (`port_ise`) and attaches a GT-POST view to it (`Application.get_instance(application_type='gtpost', port=port_post, from_application=ise_app)`). The whole database walk and generation loop runs inside a `try/finally`; the `finally` always calls `_close_gt_sessions(ise_app, post_app)`, which closes every open document on both applications, releases the GT-POST adapter (`post_app.close()` — this only decrements a reference count, since it is a view *into* GT-ISE, not a separate process), and finally force-closes GT-ISE itself (`ise_app.close(force=True)`), which is what actually ends the process and frees its license seat. Since 2026-12-08 the open and close go through `toolbox/gt_session.py` (`load_gt_api`, `close_sessions`); the close order above is kept exactly.

**Run state — `RunContext` (2026-12-08).** The state of a run used to live in module globals (`app`, `doc_gtc`, `doc_gtm`, `results`, the current component and model, …), so a second run in the same GUI session started with the first run's results and documents. It now lives in one `RunContext` (`component_creation/core/run_context.py`), created fresh by every `run_model_generation()` call and passed explicitly as the first parameter `run` to the stage functions (`creating_model_sequence`, `creating_gtc_model`, `process_gtm_model`, `running_simulation`, `extracting_data`, `process_glx_file`, `create_excel`, `find_templates`, `save_result`, …). The part handlers read it as `ctx.run` (`ProcessingContext.run`). The module has no `global` statement left. `run_model_generation()`'s signature and return value (`run.results`) are unchanged, so the GUI call is the same. Tests: `tests/test_component_creation_run_context.py`. Not yet run against GT-SUITE.

**Stale results are not judged (2026-12-08, external review).** `process_gtm_model()` returns its stage (`GTM_SIMULATED`, `GTM_NO_TEMPLATE`, `GTM_EXISTS`, `GTM_SIM_DISABLED`), and `extracting_data()` runs only when this call simulated (`GTM_SIMULATED`). Before a simulation `running_simulation()` deletes the model's previous `.dat`, `.out`, `.sim`, `.wrn`, `.glx` and `.err`, so a result left over from an earlier run can no longer decide this run's outcome. Tests: `tests/test_component_creation_stage_result.py`.

Previously the function never closed either application — not even on a successful run — so GT-ISE stayed running (and holding a license) after Component Creation finished. Since **Write Results** starts its own, separate GT-POST session on a different port, running it afterwards without closing the Component Creation session required a second license seat at the same time. `process_glx_file()`'s GLX-document close was similarly not exception-safe (a comparison/Excel-writing error would leave that document open); it is now wrapped in `try/finally` as well.

**Startup race on the GT-ISE gateway — fixed 2026-10 (diagnosed 2026-09; the diagnosis below is the original; see the fix at the end of this section).** A run can die at the very first step with two `ERROR py4j.java_gateway ... ConnectionRefusedError` tracebacks followed by `RuntimeError: Could not launch application; an unknown error occurred.` Neither traceback is the failure: `gtisoft`'s `Application.__connect_to_gateway()` catches its own exception and returns `(None, None)`, but py4j logs the exception before it does. What `Application.get_instance(port=...)` actually does is

1. try to connect to the port — refused when nothing is running yet (first traceback),
2. launch `%GTIHOME%\bin\gtisec.bat -v<version> -gateway -port <port>`,
3. read that process's stdout until a `GATEWAY_PORT=` line appears,
4. connect **once**, with no retry — and `raise RuntimeError` if that single attempt fails (second traceback).

GT-ISE prints `GATEWAY_PORT=` before its socket is accepting, so on a cold start step 4 loses the race by a second or two and the whole run is lost. Verified piece by piece on the reference machine: launching a headless instance works, connecting from the venv's py4j (0.10.9.7) works and returns 691 units, a licence seat was free, and the same init that had just failed succeeded in 0.1 s a few minutes later — because the instance the failed run had launched was by then listening. That is the other half of the problem: **the orphaned instance keeps running and keeps its licence seat**, since the `try/finally` above never gets a handle to close.

Two ways round it until it is fixed. Start the gateway yourself and wait for it to announce itself, so step 1 succeeds and steps 2-4 never run:

```powershell
& "$env:GTIHOME\bin\GTisec.bat" -v2026 -gateway -port 25333    # wait for GATEWAY_PORT=25333
```

Or simply re-run: a failed attempt usually leaves a working instance on the port. Check for orphans with `netstat -ano | findstr 2533` before blaming licences.

**The mitigation (2026-10) — narrower than a fix.** `_start_ise()` calls `get_instance()` once; if that raises `RuntimeError`, it waits (up to `GATEWAY_RETRY_TIMEOUT`, 60 s) until the port accepts connections, then calls it once more (at most two calls). Waiting makes the retry *likely* to attach to the instance the failed attempt launched rather than start another. It is not a guarantee: reading the vendor source, `get_instance()` launches a new headless instance whenever its own gateway handshake fails, even on a port that accepts TCP. And when `get_instance()` raises we never receive a handle, so an instance it launched cannot be closed from this code. What this changes in practice: the common cold-start race now succeeds on the retry (the handshake works once GT-ISE is ready), and when it does not, the final error states that a GT-ISE may still be running on the port holding a licence seat and how to find it (`netstat -ano | findstr <port>`). The run's `finally` closes the session only when acquisition returns a handle. Session acquisition sits inside the cleanup `try`, so a failure starting GT-POST also closes GT-ISE, and `HeadlessPipingAutomation.__init__` closes a session it acquired before a later construction step failed. Also unchanged: an instance this code did not launch (started by hand, or left by another tool) is attached to and force-closed at the end.

*Not done — a decision for whoever owns the licence seats:* guaranteed ownership would mean launching the gateway ourselves (`GTisec.bat -v2026 -gateway -port <port>`), keeping the process handle, waiting for the port, and only then calling `get_instance()` so it can only attach; a failed acquisition would terminate that handle. That duplicates the vendor's launch logic and has to be validated on a real GT-SUITE machine.

**Template lookup (`find_templates()`):** for every component type, `<short_name>_Template-GTC.gtc` / `<short_name>_StandAlone.gtm` are looked up first in the component-database root, then as a fallback inside the component-type folder itself (`root`). For `F` (sensor) specifically, there is a second fallback: `root/1_MassFlowSensor/`, since the sensor templates are stored there rather than directly under `15_Sensor`.

**Ball-valve template routing — `resolve_short_name()` (fixed 2026-07):** `PV` and `SV` components can physically be realized as a ball valve rather than a linear-lift actuator, in which case `find_templates()` must load the `BV` template files instead of the `PV`/`SV` ones. `resolve_short_name()` decides this by checking whether the supplier's `"Max. valve angle"` row actually has a value, not merely whether the row label is present — both `"Max. valve lift"` and `"Max. valve angle"` exist as fixed rows in every PV/SV supplier sheet, with only the one that applies filled in, so a presence-only check matched every sheet and routed every PV/SV to the `BV` template regardless of how it was actually realized.

`resolve_short_name()`'s `"BV"` result (`short_name_resolved`) selects **which template files to build from** — it is not the component's identity. A PV or SV realized as a ball valve is still a PV or SV: it is saved (`<short_name>_<PDM>.gtc` / `.gtm`), tracked in `ctx.short_name` during part processing, matched by prefix during simulation/extraction/cleanup, and recorded in the results sheet under its original `short_name` (`"PV"`/`"SV"`), never `"BV"`. Only `find_templates()` (called from `creating_gtc_model()` and `process_gtm_model()`) ever sees `short_name_resolved`; `creating_gtc_model()`, `process_gtm_model()`, `running_simulation()`, `extracting_data()`, `process_glx_file()`, and `cleanup_simulation_files()` all take/use the original `short_name` instead. `process_gtm_model()`'s signature therefore carries both: `short_name` (identity) and `short_name_resolved` (template variant, used only for its own `find_templates()` call). Genuine standalone `BV` components are unaffected — for those, `short_name` already *is* `"BV"`.

**Ball-valve sheets — lift becomes angle (fixed 2026-09):** a valve realized as a ball valve has no lift; its stroke is an **angle**, and a supplier sheet says so in two places at once:

| Block | Lift-based PV/SV | Realized as a ball valve |
|---|---|---|
| Geometry row | `Max. valve lift`, in mm | `Max. valve angle`, in degrees |
| Cd-table abscissa (`Calculation reference data`) | `Valve Lift`, a 0-1 fraction | `Valve angle`, in degrees |
| Cd columns | `Forward CD` / `Reverse CD` | unchanged |

The **first** substitution has always been understood — it is exactly what `resolve_short_name()` and `is_ball_valve_component()` key on (above). The **second** was not: `MappingValve`'s `ValveAngleCoefficient` row named only `"Valve Lift"` for the `THETA` breakpoints. On an angle-labelled sheet that lookup missed while `Forward CD`/`Reverse CD` still resolved, so `process_ball_valve()` wrote the Cd *values* over the template's default *angles* — a Cd curve re-indexed onto the wrong abscissa, whose only symptom was one `[ERROR] TABLE 'Valve Lift' NOT FOUND` line in an otherwise successful run.

Fixed **in the mapping workbook rather than in code**, by naming both spellings against the same GT key:

```
ValveAngleCoefficient | Valve Lift,Valve angle,Forward CD,Reverse CD | THETA,THETA,CD11,CD22
```

That works because `call_variable_mapping()` zips the two comma-separated lists pairwise and `continue`s past a pair whose Excel label is not present in the sheet — so whichever spelling the sheet uses fills `THETA`, and the other is skipped with a harmless `[ERROR] TABLE not found` line. Verified against both sheets in the database that take this path:

| Sheet | Header | `THETA` before | after |
|---|---|---|---|
| SV `2297` (Gemüe) | `Valve angle` | **missing** | `[0, 90]` |
| PV `007.001.0156` (Norgren) | `Valve Lift` | 19 points | 19 points, unchanged |

Two things to keep in mind. `Valve Lift` is retained only for Norgren, which stores **degrees** under the lift label — the angle spelling is the convention for new sheets, and the alias exists so the older sheet need not be rewritten. And the fix is **data, not code**: `VariableMapping.xlsx` is not in version control, so a restore from an older copy silently reverts it. `tests/test_ball_valve.py` mirrors the row in its fixture and pins the skip-and-continue mechanism the row depends on, but it cannot see the real workbook — the change is recorded in that workbook's own `ChangeLog` sheet instead.

A detail worth not being surprised by: an angle sheet usually writes `°` in the unit cell, which is not a name GT's unit table carries, so `call_variable_mapping()` logs `[WARNING] Unknown unit '°' → fallback` and falls back to `No Unit`. That is the correct outcome — `THRANG` and `THETA` are written unitless — and Norgren avoids the warning only by leaving the unit cell empty.

**Δp vs. flow correlation (fixed 2026-07):** `calculate_KVs_from_pressure_loss()` (used for `F`, `FT`, `CV` — flow sensors, filters, check valves) compares the simulated flow at the simulated Δp against a curve fitted through the supplier's Excel Δp/Q data points. It now fits `Q = Kv · √Δp` with the exponent **fixed at 0.5** — the standard valve/orifice Kv sizing law (the same relation `write_results/Pipeline/00_Archive/CalcKv.py`'s `_kv_liquid()` uses: `Kv = Q · √(ρ_rel/Δp)`) — instead of the previous `np.polyfit(log(dp), log(Q), 1)`, which fit the exponent freely from the log-log data.

The free-exponent fit could match the handful of supplier points closely while landing on an exponent noticeably different from the physically correct 0.5, since 2-parameter regressions are sensitive to noise in sparse data. Because `Δp^n` diverges very differently for different `n`, a fitted exponent that was merely "close enough" within the supplier's data range produced increasingly poor extrapolation the further `dp_sim` fell outside that range. Fixing `n = 0.5` leaves only one parameter (`Kv`) to fit — far more robust with few points — and matches the actual underlying physics, so it extrapolates correctly by construction rather than by chance. `[WARNING] poor regression quality` (R² < 0.95) now indicates the supplier data itself deviates from the √Δp law (e.g. a mixed laminar/turbulent regime) rather than an exponent-fitting artifact.

**Δp column units (fixed 2026-09):** the supplier Δp column was converted with a hardcoded `dp_val / 1000.0` and an `# assume mbar` comment. Of the 91 `F`/`FT`/`CV` sheets, **88 are mbar — but two are `Pa`** (FFT `006.002.0001`, MannHummel `006.002.0002`) **and one is `bar`** (CV Ruck `003.020.0124`). For those the whole Δp axis was 100× / 1000× off, and that one line produced two symptoms at once:

- `k = Σ(q·√Δp)/ΣΔp` scales by **√s**, so `k` came out 10× low for a Pa sheet and 31.6× high for a bar sheet — and the reported error with it;
- the simulated Δp then fell outside the mis-scaled fitted range, so `[WARNING] Δp outside Excel range → extrapolation` fired at the same moment.

Which is why the reported symptom was *"the error explodes every time it extrapolates"*. **Extrapolation was never the cause.** With the exponent pinned at 0.5 the law is monotonic and extrapolates smoothly — an exploding error that coincides with that warning is the fingerprint of a **scale error on the Δp axis**, and it is worth reading it that way next time.

The fix reads the unit the sheet declares (`resolve_excel_dp_unit()`) and routes each value through `convert_pressure_to_bar()` — the same central converter every other comparison uses, which already handles `mbar`/`bar`/`Pa`. Two details:

- The Excel label for the Δp column comes from the same mapping row the write used, paired by **GT key** (`DP`/`DPRP`, per `DP_GT_KEYS`) rather than by the order of the comma-separated lists, so re-ordering a mapping row cannot make it read the flow column's unit as a pressure. `mapping_sheet_for()` was extracted from `call_variable_mapping()` so both sides resolve the same sheet by construction.
- A unit the converter does not know reports **NOT VERIFIED** rather than a number computed on a guess — guessing is what caused this. A *missing* unit cell still falls back to mbar (with a warning), since that is the house convention and no sheet in the database lacks one.

Measured on the real workbooks: `k` for the two Pa sheets went 2706.9 → 27069.4 and 2636.6 → 26365.9, the bar sheet 15791.96 → 499.39, and both mbar sheets were identical to four decimals. **Existing QA numbers for the three affected components will change on their next run** — CV Ruck `003.020.0124` currently reports 99.77 %, which is this bug, not the model.

**The flow column had the same bug, in a worse form (fixed 2026-09):** it had **no conversion at all** — `q_val = float(q)` — so it was implicitly m³/h. 67 sheets are; **10 are `L/min` and one is `L/h`**. Reading L/min as m³/h makes the supplier flow 16.67x too large, and `k` with it, which reported **94.0 %** error on a component sitting exactly on its own curve; `L/h` is 1000x, giving **99.9 %**. That is what the 80–100 % cluster in the QA sheet actually was, and the predictions land on the reported numbers:

| Sheet | Flow | Δp | Predicted | QA sheet |
|---|---|---|---|---|
| MannHummel `006.002.0003` | L/min | mbar | 94.00 % | 94.44 % |
| Schwer `006.002.0014` | L/min | mbar | 94.00 % | 94.01 % |
| Schwer `003.037.0003` | L/min | mbar | 94.00 % | 92.85 % |
| Siemens `2028` / `2253` / `2262` | L/min | mbar | 94.00 % | 93.90 / 96.83 / 95.02 % |
| Schwer `007.001.0121` | **L/h** | mbar | 99.90 % | 99.84 % |
| FFT `006.002.0001` | L/min | **Pa** | (both) | 82.86 % |
| MannHummel `006.002.0002` | L/min | **Pa** | (both) | 85.47 % |
| Ruck `003.020.0124` | L/min | **bar** | (both) | 99.77 % |

The last three carry **both** unit bugs, and on the two Pa sheets they partly cancelled — Pa made `k` 10x small while L/min made it 16.7x large, netting 1.7x — which is why they reported 83–85 % rather than 94 %. Ruck compounded instead: 31.6 × 16.7 = 527x. Fixing only the Δp column would have left all three ~94 % out.

`convert_flow_to_m3h()` gained `L/min` (× 0.06) and `L/h` (× 0.001) — additive, since both previously returned `None`. `resolve_excel_dp_unit()` became `resolve_excel_column_unit(..., gt_keys, default)`, called once per column with `DP_GT_KEYS` / `FLOW_GT_KEYS`. Measured on the real workbooks, `k` after the fix: FFT 2706.9 → 1624.2, MannHummel `0003` 247.1 → 14.83, Schwer `003.037.0003` 14.83 → 0.8895, Ruck 15792.0 → 29.96, Schwer `007.001.0121` 24.17 → 0.0242; the m³/h + mbar sheets unchanged to four decimals. **Thirteen components will report different — correct — errors on their next run.**

**Closed (2026-09):** `np.mean()` over the simulated traces was suspected as a second cause, since `calculate_KVs_direct()` and `calculate_KVs_Value()` both take `values[0]` instead. It is not one — the standalone runs are steady-state, so the mean of a flat trace is its value. Left as `np.mean()`: equivalent here, and slightly more robust to sampling noise. It would **not** be equivalent if any of these models ever became transient.

**Hand valves (`H`) — the Kv path (documented 2026-09, rebuilt 2026-09-10):** a hand valve has no actuator, so almost none of the valve machinery in this section applies to it — no NO/NC state, no `Gain` equation, no `SignalGenerator` signal, no opening/closing time, no ball-valve template routing. What it has instead is a **lift/Kv table** on the supplier sheet, and that table *is* the model. `H` is fully implemented and has been producing components for a while (`04_Valves/7_HandValves` currently holds Ari, Heco, HyLok, Landefeld, Nieruf, Pfister and Schwer); it is simply implemented along a different path from every other component type, which is what this entry documents.

Two things make that path easy to miss. There is **no `process_hand_valve()` and no `"HandValve"` key in `process_functions`** — even though `component_type_path("7")` returns the triple `("7_HandValves", "H", "HandValve")`, that third element is only a label and nothing dispatches on it. And the H behaviour is not one function but a handful of `short_name`-conditional branches scattered across functions whose main job is something else — two in `call_variable_mapping()`, three in `process_pressure_loss_conn()`, plus one `prefix_comparison` entry. The GTC template's part list is short enough to give in full:

| Part | Object | Dispatches to | Effect for `H` |
|---|---|---|---|
| `Inlet`, `Outlet`, `1` | `def` | — | not in `process_functions`, skipped |
| `Inlet_Pipe` / `Outlet_Pipe` | `PipeRound` | `process_pipe_inlet()` / `process_pipe_outlet()` — routed by **part name**, the one exception to object-type dispatch | port diameter. `MappingH` has no `PipeInletDia`/`PipeOutletDia` row, so both take the `"Nennweite"` fallback and its `convert_dn_to_mm()` conversion |
| `Template` | `PressureLossConn` | `process_pressure_loss_conn()` | renamed to the PDM, then writes the Kv (below) |
| `Res` | `RLTCreator` | — | not in `process_functions`, skipped. Publishes the named RLTs (`PressureDrop_bar`, `VolumeFlow_m3h`, …) off the component's own ports |

**What the H branch writes (changed 2026-09-10).** Every other component that reaches `process_pressure_loss_conn()` (`F`, `FT`, `CV`, `WD`) writes a `FlowPDropTableRef` — a Δp/flow curve to be fitted later. A hand valve has no such curve. It used to write the template's `FlowCoefficient` + `XYTable` pair instead — the whole lift/Kv table into `Cd-Table_values` as `USER1`/`USER2`, plus `VREFDIA` on `Cd-Table`. It now writes **one number**:

| GT target | Source column | Note |
|---|---|---|
| `VOLREF` (`FlowPDropSimple` object `CD-Simple`) | the LAST row of `"Kv"` | the fully open Kv, in `m^3/h` — which is what Kv means, so it is the flow the object's `DPREF` of 1 bar refers to |

Nothing else. `DPREF` (1 bar) and `RHOREF` stay as the template ships them, and there is no `VREFDIA` because `FlowPDropSimple` has none.

**Why the bore left the model.** `FlowCoefficient` is an IEC-60534 valve object: it reads the Kv (`FLOWCOEF`, in `m^3/(hr-sqrt(bar))`) *together with* `VREFDIA` and the `FL`/`FF`/`FD`/`XT` factors. A Kv the bore could never pass therefore has no consistent solution, and that is what put the Landefeld hand valves at 5767 %, 352 % and 218 %: their sheets ask for Kv 24 through a 9 mm bore, Kv 50 through 15 mm, Kv 37 through 12 mm, where a fully open bore of that size passes 3.2, 9.0 and 5.8 m³/h at 1 bar. `FlowPDropSimple` — GT's "Orifice Diameter Calculated from Single ∆P and Flow Rate Data Point" — has no reference diameter at all: it derives the effective orifice area from `VOLREF` / `DPREF` / `RHOREF`. The contradiction has nowhere left to arise. The sheets' `"Reference Diameter"` still sets the inlet and outlet pipes; it no longer describes the restriction.

**The lift curve is gone, and nothing was driving it.** `FlowPDropSimple` is a single operating point, so a multi-row lift/Kv table collapses to its last row. That would matter for a hand valve, which can physically sit part-open — except that the template lost its `SignalGenerator-1` and `ActuatorConn` parts in the same rebuild, leaving `Inlet → Inlet_Pipe → Template → Outlet_Pipe → Outlet` plus the `Res` RLTCreator. There is no signal to index a lift axis with, and every hand-valve sheet in the database is two rows (shut, fully open) in any case. `warn_if_curve_is_discarded()` logs it if a sheet ever carries intermediate points.

**The mapping row is unchanged and still returns the whole table.** `MappingH`'s `ValveFlowRate` maps one python variable onto two comma-separated Excel columns and two GT keys (`"Valve lift in fraction, Kv"` → `USER1,USER2`). Only `USER2[-1]` is used now; `USER1` is read for the multi-point warning. The row is shared with `MappingFilter`, which is why it stays paired. `ValveReferenceDia` → `VREFDIA` is dead for the pressure-loss write and left in the workbook rather than churned out of it.

**Each component's object is renamed (added 2026-09-10).** Both Kv templates call it `CD-Simple`, so every generated hand valve and filter would otherwise carry an object under that one name. `rename_reference_object()` renames it to `CD-Simple_<PDM>` once the value is written — last, because the write resolves the object by its template name.

Renaming through `Object.object_name` makes GT re-point every reference to it, verified live and in the saved XML against the Cd pair this replaced: the part's `PLOSSREF` followed to `Cd-Table_<PDM>` and the FlowCoefficient's `FLOWCOEF` to the XYTable. Dotted PDMs go in verbatim — `CD-Simple_003.020.0263` is a name GT accepts.

It is belt and braces. External sub-assemblies keep their own object namespace, so two components' objects cannot collide: importing `H_2412.gtc` and `H_2429.gtc` into one GTM left the parent's object library at 10 entries, with the sub-assemblies appearing as templates `H_2412` / `H_2429` and none of their internals merged in. But the parent's object view does not show nested content either, so that observation cannot distinguish "separate namespaces" from "not displayed", and a workflow that flattened a component into its parent would make two `CD-Simple` meet — silently, both valves then sharing one Kv.

**Units are no longer stripped for `H`.** `call_variable_mapping()` used to tag every `H` value `No Unit` before any other unit handling, because the XY table's ordinates are raw numbers in the unit the table is already declared in and letting GT apply the sheet's `m^3/h` on top would have rescaled them. `VOLREF` is an ordinary attribute written with an explicit `UNITS['m^3/h']`, so the rule went with the table. It was blanket — it stripped the `mm` off `"Reference Diameter"` too, which was only harmless because the `VREFDIA` write site re-applied `UNITS['mm']` itself — so removing it outright is the simplification, not narrowing it.

**Verification — imposed flow, measured Δp (changed 2026-09).** The standalone used to impose 1 bar and compare the simulated flow against the sheet's Kv (`calculate_KVs_direct()`). That comparison silently measured something else. Substituting a valve's own law `Q = Kv·√Δp` into `|Q_sim − Kv| / Kv` cancels the Kv completely:

```
error = |Kv·√Δp − Kv| / Kv = |1 − √Δp|
```

So the number reported nothing about the Kv — only how far the **valve's own** Δp landed from 1 bar. The standalone imposes its 1 bar across the whole assembly (two 50 mm pipes plus the valve), and the valve only gets the share its resistance commands, so the shortfall grows with the Kv relative to the line size. Inverting the errors from the 2026-09 run shows exactly that: 003.020.0263 at 4.7 % saw 0.909 bar, 2212 at 5.7 % saw 0.889 bar, while 2429 at 83.1 % saw **0.029 bar** and 2243 at 87.2 % saw **0.016 bar**. Three "good" components were simply the ones that happened to sit near 1 bar.

It now runs the other way round, which removes the pipes from the question:

| Step | What happens |
|---|---|
| Impose | `process_boundary_flow()` writes the valve's Kv into the standalone `Inlet`'s **`FLOW`** attribute, in `m^3/h` |
| Measure | `calculate_dp_deviation()` reads `Average Pressure Drop Between Adjacent Volumes` from the valve's own result part |
| Compare | `((Δp − 1 bar) / 1 bar) × 100`, **signed** — positive means the model is more restrictive than the sheet's Kv |

Because the drop is read *across the valve*, whatever the pipes do no longer enters the number. The reference Kv is still the **last** row of `USER2` (fully open), which is the point the 1 bar definition refers to.

**GT specifics, all verified against the live session rather than assumed:**

- The `Inlet` part's GT template is **`BoundaryFlow`**, object name `Inlet`. Its attributes are `FLOW, DOWNST, INPRES, INDENS, MASS, VELO, MFLX, TEMP, COMP, INIT, ...`. **`FLOW` is "Volumetric Flow Rate" in `m^3/h`** and is the active radio (`is_radio_on` → `True`). **`COMP` is the fluid *Composition*** and holds `'Water'` — writing a Kv there would clobber the fluid, not set a flow.
- `'m^3/h' in app.gtt.units` is `True`, so the write is `part.attribute_values['FLOW'].set_value([kv], UNITS['m^3/h'])`. `set_value()` always takes a **list**.
- The result part is **not** `f"{PDM}!{PDM}"`. On a real GLX (`Ari/2412/01_Standalone/H_2412.glx`) the part is named plainly `2412`, and `get_all_parts('2412!2412')` matches nothing. `find_result_part()` therefore tries `PDM`, then `PDM!PDM`, then `*!PDM`, and logs which form hit — GT-POST's tree shape depends on how the standalone template wraps the GTC, so neither form can be assumed.
- `get_all_parts()` supports wildcards and returns an `EntityList` that is itself a selector, so `get_all_parts(...).get_all_plots(...).get_dataset()` chains. `dataset.data.Y` holds the values and `dataset.y_unit.unit_name` the unit — routed through `convert_pressure_to_bar()` so mbar or Pa cannot read as a 1000× deviation.
- Every guard returns `None`, which `create_excel()` renders as the grey **NOT VERIFIED** state rather than a `0.00 %` pass.

**Signed results changed the colouring.** This is the first comparison that can return a negative, and `create_excel()` compared `relative_error > 5` bare — so −22 % fell through to the "≤ 2 %" bucket and rendered as a clean pass. Both of its near-duplicate branches now colour on `abs(relative_error)`. Nothing else moves: every other comparison already returns a magnitude.

**`FT_KV` filters were converted the same way (2026-09-10).** `FT_KV_StandAlone.gtm` gained a `BoundaryFlow` inlet — part `Inlet`, object `Inlet`, `FLOW` the active radio in `m^3/h`, exactly the hand-valve shape — so a filter with a lift/Kv sheet now has its Kv imposed and its drop measured too. The shared predicate is `is_kv_driven()`: true for `H` always and for an `FT` whose sheet carries the lift/Kv table, which is precisely the set of Kv-driven components. A classic `FT` keeps its `BoundaryPressure` inlet, whose object is not named `Inlet`, so the dispatcher never reaches `process_boundary_flow()` for it — and `resolve_comparison()` still sends it to the `Q = Kv·√Δp` fit, since it has no Kv to impose. Both then moved off the Cd pair onto `FlowPDropSimple` — the filter first, the hand valve hours later — so `is_kv_driven()` ended up governing the write as well, and is the only predicate left.

**Nothing routes to `calculate_KVs_direct()` any more.** Both of its former users moved to `calculate_dp_deviation()`. It is kept, and kept covered by tests, because it is the correct comparison for a standalone that imposes pressure — with the caveat the hand valves demonstrated, that the reading only means anything if the component really sees 1 bar. Worth deleting if no template goes back to that scheme.

**Known issue, not yet fixed (flagged 2026-09, affects every component type): `process_pipe_outlet()` reads the wrong document during the GTC pass.** `process_pipe_inlet()` looks its part up in `doc_gtc` (falling back to `doc_gtm`), but `process_pipe_outlet()` reads `doc_gtm` *only*. Both are dispatched from `creating_gtc_model()`'s loop over the **GTC** parts, where `doc_gtm` is still `None` on the first component of a run and points at the *previous* component's standalone model after that — so the GTC's own `Outlet_Pipe` is not the part being written. The resulting `AttributeError` is swallowed by the `make_safe_process()` wrapper, so it surfaces only as one `ERROR in process_pipe_outlet` line in the log. `process_gtm_model()` dispatches the same two functions over the GTM parts afterwards, where `Outlet_Pipe` *is* found correctly, so the standalone model does get its outlet diameter; what the GTC keeps is the template default. Every template carries `Inlet_Pipe` and `Outlet_Pipe` (`PV`, `SV`, `CV`, `H`, …), so this is not `H`-specific — it is called out here because for a hand valve those two parts are the only geometry there is. The mirror-image case (`process_pipe_inlet()` finding a *closed* `doc_gtc` during the GTM pass) has not been verified against a live GT-SUITE session and may behave differently; both directions should be checked before this is changed.

**Filters (`FT`) — two supplier data shapes (added 2026-09, rebuilt 2026-09-10):** a filter sheet used to always carry a Δp/flow curve. Suppliers now also deliver a **lift/Kv table**. The shape of the data decides everything:

| | Δp/flow sheet | lift/Kv sheet |
|---|---|---|
| Table columns | `Volume Flow` / `Pressure Drop` | `Valve lift in fraction` / `KV` |
| Templates | `FT_Template-GTC.gtc` + `FT_StandAlone.gtm` | `FT_KV_Template-GTC.gtc` + `FT_KV_StandAlone.gtm` |
| Written into | `FlowPDropTableRef` `dp_Table` → `FLOWF_VFR`,`DPRP` | `FlowPDropSimple` `CD-Simple` → `VOLREF` (one number, as for `H`) |
| Mapping row | `FlowRateFilter` | `ValveFlowRate` (only the last Kv is used) |
| Verified by | `calculate_KVs_from_pressure_loss()` — the `Q = Kv·√Δp` fit | `calculate_dp_deviation()` — the Kv imposed as the inlet flow, the drop across the component measured against 1 bar |

**Why `FlowPDropSimple` and not the Cd pair (changed 2026-09-10).** The FT_KV template was a copy of `H_Template-GTC.gtc`, Cd pair and all, and the `H` write path served both. Then the filter moved off it, and later the same day the hand valve followed — so the two are literally the same path again, just a different one. The reasoning is set out under **Hand valves** above: `FlowCoefficient` weighs the Kv against a `VREFDIA` it can contradict, `FlowPDropSimple` derives the orifice area from `VOLREF` alone. For a filter the collapse to a single point costs nothing at all, since a filter has no lift to sit at.

Its four attributes, with the values the template ships:

| Attribute | Long name | Unit | Written by |
|---|---|---|---|
| `VOLREF` | Reference Volumetric Flow Rate | `m^3/h` (default `m^3/s`) | **the toolbox** — the fully open Kv |
| `DPREF` | Reference Pressure Drop | `bar` → `1` | the template |
| `RHOREF` | Reference Density | `kg/m^3` → `1000` | the template |
| `IMULTPIPE` | Flow Definition if # of Identical Pipes/Flowsplits > 1 | — | the template |

`DPREF` and `RHOREF` are deliberately left to the template: for a Kv they are *always* 1 bar and 1000 kg/m³, so writing them per component would only add a way to disagree with `calculate_dp_deviation()`'s `TARGET_DP_BAR`.

**Read the verification for what it is.** With the orifice sized from `VOLREF` at `DPREF = 1 bar`, imposing `VOLREF` at the inlet and asking for 1 bar back is very nearly tautological — expect a couple of tenths of a percent, from the standalones' water at 20 °C (998.2 kg/m³) against `RHOREF`. Note the two templates disagree on `RHOREF`: `FT_KV` says 1000, `H` says 998, so the residual lands either side of zero. Both are far inside the 2 % band, and neither is worth writing per component. It confirms that the Kv was written and that the model solves; it says nothing about whether the Kv is physically deliverable. Nothing checks that any more, by decision: `FlowPDropSimple` cannot produce the nonsense the old object did, so there is no failure left for the number to catch. If it is ever wanted, `PressureLossConn` publishes an RLT `dia` — "Orifice Diameter (End of Cycle)", in mm — which is the diameter GT derived and can be compared against the sheet's Reference Diameter.

**One detector, three decisions.** `sheet_has_kv_table(df)` is true when a `"Valve lift in fraction"` table *and* a Kv table both resolve with values. Everything keys off it:

- `resolve_short_name()` returns `FT_KV_TEMPLATE`, so `find_templates()` opens the other pair (reading the workbook, before any `ProcessingContext` exists);
- `is_kv_driven(ctx)` picks the object, the mapping row and the write inside `process_pressure_loss_conn()`;
- `resolve_comparison()` picks `calculate_dp_deviation` when `short_name_resolved` is `FT_KV`.

Routing and writing therefore read the same criterion through the same function and cannot drift apart — the failure mode called out for the ball valve above, avoided by construction here.

**One predicate, after a day of being three.** For a few hours `uses_cd_table()` meant `H`, `uses_flow_pdrop_simple()` meant `FT_KV`, and `is_kv_driven()` was their union — the split existed because the two wrote different objects. The hand valve then followed onto `FlowPDropSimple` as well, and the distinction lost its referent. What remains is `is_kv_driven(ctx)`: `H` always, plus an `FT` whose sheet carries a lift/Kv table. It selects the object, the mapping row and the excitation, all three.

Two consequences of the collapse are easy to miss:

- the blanket `No Unit` rule in `call_variable_mapping()` is **gone**, not narrowed. It existed only to keep XY-table ordinates from being scaled twice, and there is no XY table left. Mapped values for `H` and `FT_KV` now resolve the sheet's units like every other component's. That reaches the geometry for filters: `MappingFilter` maps `PipeInletDia`/`PipeOutletDia` to `"Reference Diameter"`, which used to arrive as a bare number and now arrives as `mm`. `H` is unaffected — `MappingH` has no such row, so its pipes already took the Nennweite fallback with an explicit `mm`.
- `ValveReferenceDia` → `VREFDIA` is dead in both `MappingFilter` and `MappingH`. The rows are left in the workbook rather than churned out of it.

**The comparison stopped sniffing `ploss_data`.** `resolve_comparison()` used to infer "this is an FT_KV" from a `USER2` key in whatever the write returned — an indirection that broke the moment the write stopped producing that key. It now takes `short_name_resolved`, which `resolve_short_name()` already decided when it picked the templates, threaded through `extracting_data()` and `process_glx_file()`. A KV filter with no `ploss_data` had nothing written into `VOLREF`, so it returns `None` (**NOT VERIFIED**) instead of falling through to a Δp/flow fit the sheet has no columns for.

**Where the GT names come from.** `C:\Program Files\GTI\v2026\resrc\gtise2026_db.gtt` is a SQLite database holding GT's whole template registry — `Template` (id → name), `Attribute` (id, `Name`, `LongName`, `UnitID`, `TemplateID`), `Unit`, `Plot`, `RLTVariable`. Open it read-only (`?mode=ro&immutable=1`) and every t_id / a_id in a saved `.gtc` resolves without a GT session or a licence seat. That is where `FlowPDropSimple` (779), `VOLREF`/`DPREF`/`RHOREF`/`IMULTPIPE`, `RLTCreator` (298) and the unit ids below were established. Useful ids: 3 `mm`, 25 `bar`, 66 `kg/m^3`, 69 `m^3/s`, 70 `m^3/h`, 265 `fraction`, 724 `m^3 / (hr-sqrt(bar))`.

**The `Res` part is an `RLTCreator` (added to the filter templates 2026-09-10).** Both filter templates and `H` carry one, publishing named RLTs off the component's own ports — `MassFlow_kgh`, `PressureDrop_bar`, `TemperatureInlet_C`, `DensityInlet_kgm3`, `PressureInlet_bar`, `PressureOutlet_bar`; `H` adds `VolumeFlow_m3h`. The filters said `PressureLoss_bar` where `H` said `PressureDrop_bar`; unified on `PressureDrop_bar` so one lookup could serve all three. Nothing reads them today — `calculate_dp_deviation()` reads the standard RLT `dpav` by its description, `"Average Pressure Drop Between Adjacent Volumes"` — but they are the more robust source if that ever changes. The RLTCreator addresses its signals by part name (`3:Template:25:25`) and the write path renames that part to the PDM; GT re-points it, verified in a generated file (`3:2243:25:25`).

**`"FT_KV"` names a template pair, never a component.** The identity stays `FT`: files are `FT_<PDM>.gtc`/`.gtm`, `ctx.short_name` is `FT` during part processing, and the QA row says `FT` — the same identity-vs-template split as a PV/SV realized as a ball valve.

**Two spellings, one row.** Filter sheets head the column `KV`; hand-valve sheets use `Kv`, and the lookup is case-sensitive. `MappingFilter`'s `ValveFlowRate` row therefore lists both against the same GT key, exactly like the ball-valve `THETA` row:

```
ValveFlowRate | Valve lift in fraction,KV,Kv | USER1,USER2,USER2
```

Anything else — `Kvs`, say — is deliberately *not* guessed: an unrecognised spelling leaves the sheet on the Δp route, where the missing `Volume Flow` columns fail visibly, rather than half-filling the Kv object. Only the row's LAST value is used, so `USER1` (the lift column) is read for the multi-point warning and otherwise discarded — the row is shared with `H`, which needs the whole curve. `ValveReferenceDia` → `VREFDIA` was added in the same edit and is now dead for filters, since `FlowPDropSimple` has no reference diameter; the row is left in the workbook rather than churned out of it.

**What this fixes.** Before it, a lift/Kv filter sheet was built from the plain `FT` template and `call_variable_mapping(ctx, ["FlowRateFilter"])` returned `{}` — no `Volume Flow`/`Pressure Drop` rows to find. Nothing was written, the component silently kept the template's default Δp table, and the comparison then reported NOT VERIFIED. Two such sheets were already in the database when this was implemented (Ari `1990`, Herose `2065`), neither yet generated. Both now resolve `USER1`/`USER2` and the correct `VREFDIA`, verified against the real workbooks; a classic sheet (Ari `003.037.0013`) still writes `FLOWF_VFR`/`DPRP`/`flowtype` to `dp_Table` and is still fitted.

**Valve-opening equation — `Gain` block (fixed 2026-07):** `process_math_equation()` sets the `EQUATION` attribute of the `MathEquation` part named `Gain` in the `PV`/`SV`/`BV` GTC/GTM templates, computing the effective valve opening from the compound model's `open` input. It must distinguish four cases: whether the component is a Proportional Valve (`PV`) or a Switch Valve (`SV`), and whether that valve is realized as a linear-lift actuator or a ball valve. The component is a ball valve if `ctx.short_name` is already `"BV"` (true only for a genuine standalone `BV` component — see the identity-vs-template split described above), or if `call_variable_mapping(ctx, ["ValveAngle"])` resolves to an actual non-`NaN` value for the `"Max. valve angle"` row (same value-presence requirement as `resolve_short_name()`'s template routing — an earlier, presence-only version of this check misclassified every lift-based PV/SV as a ball valve, since `"Max. valve angle"` and `"Max. valve lift"` both exist as fixed rows on every PV/SV sheet with only the relevant one populated). Because `ctx.short_name` always carries the original PV/SV identity — including during the GTM stage, per the fix above — this branch correctly tells a PV-as-ball-valve apart from an SV-as-ball-valve in both the GTC and GTM part-processing passes.

| Type | Normally Open (`NO`) | Normally Closed (`NC`) |
|---|---|---|
| PV, lift-based | `=(100-open)*[Lift]/100` | `=open*[Lift]/100` |
| PV, ball valve | `=(100-open)/100*<angle>` | `=open/100*<angle>` |
| SV, lift-based | `=(1-open)*[Lift]` | `=open*[Lift]` |
| SV, ball valve | `=(1-open)*<angle>` | `=open*<angle>` |

`open` is a 0–100 percentage in both PV branches and a 0–1 fraction in both SV branches; ball-valve branches scale by the valve's full-stroke **angle** instead of the `[Lift]` case-setup parameter (set from the `ValveLiftGain` mapping just before the equation is written, lift branches only). Previously the function always wrote a single lift-style equation regardless of PV/SV or lift/ball-valve (`=(1-open)*[Lift]` for `NO`, `=open*[Lift]` for `NC`) — missing the `/100` percentage scaling entirely, using the wrong `(1-open)` complement for `NO` on percentage-based PVs, and never routing ball-valve-realized PV/SV components to an angle-based equation at all.

`<angle>` is `resolve_ball_valve_angle(ctx)` (added 2026-09): the supplier's `"Max. valve angle"` row — `ValveAngle` → `THRANG`, the same row that identifies the valve as a ball valve and the same value `process_ball_valve()` writes to the `BallValve` part. It was a hardcoded `90` until then, so a valve whose stroke is not 90° was commanded past its own travel while its `THRANG` said otherwise. A genuine standalone `BV` resolves no `ValveAngle` (those sheets record the stroke as `"Max. valve lift"` in degrees) and falls back to **90**, which is what every such sheet in the database holds — so the change is a no-op for every component that exists today. The value is formatted with `:g`, so an integral angle still reads `=open*90` rather than `=open*90.0`.

`process_switch()` takes its ball-valve stroke from the same helper, so the travel rate is `<angle> / opening_time` rather than `90 / opening_time`. The two had to move together: a rate built on 90° while the command tops out at 60° describes a valve that does not exist — it would report reaching full open sooner than it can.

**Correction (2026-08, SV-lift swap):** the SV-lift row above previously read `NO = open*[Lift]`, `NC = (1-open)*[Lift]` — the opposite of what's shown now. Confirmed backwards by regenerating a known-NC component (Gemüe SV, sheet `2283`, `Normally Open/Close = "NC"`), which produced `=(1-open)*[Lift]` — the complement/inverse formula, which behaves like a NO valve, not NC. The other three branches (PV lift, PV ball, SV ball) all agree on the same convention — NC gets the direct formula (`open*...`), NO gets the complement (`(1-...)*...`) — so the SV-lift formulas were swapped to match. This is the bug behind the reported "Gemüe 2283 is NC but the generated component has a normally-open Gain block". Now pinned by a parametrised test over all eight realization × NO/NC combinations, plus an explicit guard test against this exact regression.

**`resolve_normally_open_close()` (refactored 2026-08 — see correction below):** `NormallyOpenClose` is never written to a GT attribute; it only selects which equation / XYTable to apply. It is now read straight from the Excel cell via `get_excel_single()` (same pattern as the `VREFDIA` fallback), normalising case/whitespace and rejecting anything that isn't `NO`/`NC`, and is shared by `process_math_equation()` and `process_signal_generator()`.

> **Correction — an earlier revision of this document claimed the old mapping-table lookup was "dead" and that every valve therefore silently defaulted to `"NO"`. That was wrong**, and the SV-lift entry above previously repeated the error by asserting its NC branch "had never executed". Verified empirically: `MappingValve`'s blank `Short Name in GT` cell arrives from pandas as `float('nan')`, and **`nan is not None`**, so it slips past `call_variable_mapping()`'s `if excel_var is None or short_gt is None: continue` guard rather than being skipped. `str(nan)` then keys the result dict under the literal string `'nan'`, and the old `next(iter(attributes.values()))[0]` read it back correctly. So the old lookup *did* return the right NO/NC value — the SV-lift swap was a genuine, fully-reachable bug, which is exactly why it was observable in the field.
>
> The refactor is therefore a **robustness improvement, not a bug fix**: it removes the dependency on that `'nan'`-key accident (which would collide if two blank-short-name attributes were ever requested together) and adds validation the old inline code lacked — previously any stray cell content was passed through verbatim, and every downstream `val == 'NO'` comparison would quietly treat it as NC. Both properties are pinned by tests. The lesson worth keeping: `is None` is not a blank-cell check for pandas data — use `pd.isna()`.

**`SignalGenerator` / `NAMXYT` (fixed 2026-07):** every `PV_StandAlone.gtm` / `SV_StandAlone.gtm` / `1_ProportionalValves/BV_StandAlone.gtm` / `2_SwitchValves/BV_StandAlone.gtm` template contains a `SignalGenerator` part (named `SignalGenerator-1`) whose output feeds the `open` input of the wrapped `SubAssemblyExternal` — i.e. it drives the standalone simulation's valve-position test signal. Its `NAMXYT` attribute names which pre-built `XYTable` object to read that signal from; every template ships with both `ValveOpeningTime-NC` (0% → 100% at t=20s — starts closed) and `ValveOpeningTime-NO` (100% → 0% at t=20s — starts open) already defined, but `NAMXYT` was hardcoded to `"ValveOpeningTime-NC"` in every template and no code ever touched it — so every standalone simulation used the "starts closed" signal regardless of the component's actual NO/NC state, giving wrong results specifically for real NO valves. A new `process_signal_generator()` sets `NAMXYT` to `"ValveOpeningTime-NC"` or `"ValveOpeningTime-NO"` per `resolve_normally_open_close(ctx)`, registered under `"SignalGenerator"` in `process_functions`. It operates on `doc_gtm` (not `doc_gtc`) since the part only exists in the standalone GTM template — same reasoning as `process_sub_assembly_external()` above. The dedicated `10_BallValve/BV_StandAlone.gtm` (genuine standalone `BV`) uses a differently-named/typed object (`ValveAnglePercentage`, driven from a fixed case-setup parameter) instead, so it's unaffected by this dispatch.

**`SignalGenerator` — table name or constant angle (changed 2026-09).** `NAMXYT`'s long name is **"Constant or Dependency Reference Object"**: it holds *either* the name of an object *or* a plain number. `2_SwitchValves/BV_StandAlone.gtm` had its `ValveOpeningTime-NC`/`-NO` tables deleted and now drives the valve from a constant, so `process_signal_generator()` branches:

| Standalone | `NAMXYT` gets |
|---|---|
| carries the opening-time tables — lift-based `PV`/`SV`, `1_ProportionalValves/BV_StandAlone.gtm` | `"ValveOpeningTime-NC"` / `"-NO"` per `resolve_normally_open_close()`, as before |
| no tables — `2_SwitchValves/BV_StandAlone.gtm` | the valve's full-stroke angle from `resolve_ball_valve_angle()`, written as a number |

The discriminator is `has_opening_time_tables(doc_gtm)` — the presence of the tables, **not** `SGNLTYPE`, which reads `constant_or_reference` in *both* styles (verified live on both templates). Keying on the model rather than on which template was converted means the PV standalone keeps working untouched and converts by itself when its tables go too. `set_value([90.0])`, `[90]` and `["90"]` all read back as `90.0`, so the numeric write is confirmed; it goes in as a list because `set_value()` treats every attribute as a vector. The genuine `10_BallValve` standalone is unaffected: its signal object is named `ValveAnglePercentage`, so the object-name dispatcher never reaches it.

Worth knowing when reading the model: the GTC's `Gain` still scales the incoming signal (`=open*<angle>` for a ball-valve `SV`), and only the `.gtm` template was changed here — the GTC is untouched by design. The commanded angle is therefore the signal times the angle, and a value beyond the Cd table's last `THETA` breakpoint reads that last point.

**Switch opening/closing travel rate — `Switch_Open-Close` (changed 2026-08):** `process_switch()` handles the `Switch` part in the `PV`/`SV`/`BV` GTC templates, renaming it to `Switch_Open-Close` and setting `INPUT1` (from the supplier's `"Opening Time"`) and `INPUT2` (from `"Closing Time"`). It previously scaled both by a fixed magic constant (`*= 0.993 / 5`). It now converts each time into a **travel rate** — full stroke divided by time:

| Realization | Travel used | `INPUT1` | `INPUT2` |
|---|---|---|---|
| Lift-based PV/SV | max lift [mm] (`ValveLiftGain` → Excel `"Max. valve lift"`) | `lift / opening_time` | `lift / closing_time` |
| Ball-valve-realized PV/SV (and genuine `BV`) | full-stroke angle (`ValveAngle` → Excel `"Max. valve angle"`; 90° when the sheet has no such row) | `angle / opening_time` | `angle / closing_time` |

The lift/angle split reuses the same `is_ball_valve_component(ctx)` helper as the `Gain` equation above (extracted from `process_math_equation()` so both paths share one definition of "is this actually a ball valve"). Because the written value is now a rate (mm/s or °/s) and no longer a time, the seconds unit inherited from the `ValveOpeningTime`/`ValveClosingTime` mapping lookup is explicitly replaced with `No Unit` — otherwise GT-SUITE would apply a time unit to a speed. Both rates are computed into locals first and only written if *both* succeed, so a failure (missing mapping, zero time) leaves the part untouched rather than writing a mix of converted and raw values.

**This conversion is applied only when a `Limiter` part is actually connected in the component's GTC.** A connected `Limiter` is what consumes a slew rate; if the template instead routes through a `FirstOrderFilter`, that block wants the raw time directly as its time constant, so the times are written through unchanged (keeping their seconds unit). The check is `_find_connected_part_by_object_name(doc_gtc, "Limiter")`, which walks `doc_gtc.parts` — i.e. it tests **actual connected parts, not the object library**. This matters: all four current templates carry a `FirstOrderFilter` in their object table as an unused, unconnected leftover while `Limiter` is the one actually wired into the model, so a library-presence check would have matched every template and picked the wrong branch every time.

**Known issue, not yet fixed (flagged 2026-08): `process_gain()` overwrites a manually-set `Gain` value.** `process_gain()` is dispatched for GT-SUITE's built-in `Gain` object type, and all four valve templates contain such a part (raw template name `Gain-1`). For any component that is not `WD`, it unconditionally renames the part to `Percentage-to-mm` and overwrites its `GAIN` attribute with `ValveLiftGain / 100` from the supplier sheet — there is no guard checking whether a value is already present or should be preserved. So a value set by hand in `PV_Template-GTC.gtc`, `SV_Template-GTC.gtc`, or either `BV_Template-GTC.gtc` is silently replaced the next time that component is generated. (Note this is a *different* part from the `MathEquation` block that `process_math_equation()` renames to `Gain` — that one holds the open/close `EQUATION` and is not affected.) Not yet changed pending a decision: restrict `process_gain()` to `WD` only, or skip the write when the template already carries a value.

**`Generate Models` / `Run Simulation` checkboxes (fixed 2026-07):** `component_tab.py` builds an `options` dict (`do_generation`, `do_simulation`, `do_comparison`) from its "Generate Models (GTC/GTM)" and "Run Simulation" checkboxes and passes it into `run_model_generation()`. That function accepted `options`, defaulted it when `None`, and then never read it again — `creating_model_sequence()` always ran the full generate → simulate → extract pipeline regardless of the checkboxes. `run_model_generation()` now reads `do_generation`/`do_simulation` out of `options` and threads them through `creating_model_sequence()` into `process_gtm_model()`'s new `run_simulation` parameter: unchecking "Generate Models" skips a component's GTC/GTM creation (and, since there's then nothing to extract, its comparison/cleanup) entirely for that run; unchecking "Run Simulation" still builds and saves the GTC/GTM files but skips the `running_simulation()` call. `do_comparison` is still unused — there is no GUI toggle for it (`component_tab.py` always passes `True`), so nothing observable depends on it yet.

**"NOT VERIFIED" result state (fixed 2026-08):** `process_glx_file()` coerced a `None` comparison result to `relative_error = 0`. All three comparison functions return `None` from a long list of guard paths — GLX part or plot missing, flow dataset absent, unit conversion failed, `validate_physical_values()` rejecting Q ≤ 0 or Δp ≤ 0, missing `ploss_data`, missing supplier Δp/Q columns, fewer than two usable regression points, `Kv == 0`, `Q_expected ≤ 0` — every one of which means *"this component was not verified"*. `create_excel()` then coloured by magnitude, so `0` fell into the `<= 2 %` bucket and was written as a clean white **0.00 %** row: the total absence of verification rendered not merely as a pass, but *better than* a genuinely good component (which would honestly report e.g. 0.8 %). A reviewer scanning for red and orange rows read the outright failures as the best results in the batch. The same `0` also reached the GUI results popup via `save_result()`.

`create_excel()` now distinguishes three states explicitly — `is_warning` (the simulation itself failed → `"GENERAL ERROR"`, red), `relative_error is None` (it ran but could not be verified → `"NOT VERIFIED"`, grey `BFBFBF`), and numeric (red / orange / white by magnitude) — in **both** of its near-duplicate branches, so re-running an already-recorded component is covered too. `save_result()` translates `None` to the same label, because `show_result_window()` renders `r.get("error") or r.get("status")` and a raw `None` is falsy, which would have shown an empty cell and hidden the failure again.

Two things worth knowing before touching this code. First, the `None → 0` coercion was **load-bearing**, not gratuitous: `create_excel()` compares `relative_error > 5`, and `None > 5` raises `TypeError: '>' not supported between instances of 'NoneType' and 'int'`. Deleting the coercion without adding the new branch crashes — verified by mutation test. Second, a genuine `0.0` deviation is still a legitimate pass and still renders white; the fix distinguishes *unverified* from *perfect*, it does not blanket-flag low numbers. Both properties are pinned by tests in `tests/test_result_reporting.py`.

**Fixed 2026-09 (the account below is the original diagnosis; see Section 10, 2026-09): `RV` *and* `WD` components crashed the post-processing step silently. They now reach the sheet as NOT VERIFIED, because `process_glx_file()` sets `relative_error = None` before the comparison lookup.** `prefix_comparison` (the dict routing each `short_name` to its post-simulation Excel comparison function) has no entry for `"WD"`, even though Water Drainer is a fully real, selectable component type (its own folder, its own `process_pipe_wd`/`process_flowsplit_wd`/`process_gain` "WD" branch, checkbox key `"12"`). In `process_glx_file()`, the `if short_name in prefix_comparison: ... else: print("Missing function...")` branch never assigns `relative_error` in the `else` case, and the very next line unconditionally calls `create_excel(sheet, PDM, book, relative_error, ...)` — raising `UnboundLocalError: local variable 'relative_error' referenced before assignment` for every `WD` component, every time. That exception propagates out of `process_glx_file()`'s `try` (whose `finally` only closes the GLX document) up to `extracting_data()`'s own blanket `except Exception as e: print(f"Extraction error: {e}")`, which swallows it — so `WD` components silently never get a row in `simulation_results.xlsx`, and the log shows only a generic-looking one-line error instead of an obvious, permanent gap. Separately, even for component types that *are* in `prefix_comparison`: a `None` return (any of the comparison functions' "missing plot"/"invalid flow"/"not enough data" guards) is converted to `relative_error = 0` a few lines above, which `create_excel()` then renders identically to a genuinely-verified perfect match (white/unhighlighted row) — so "could not verify" and "verified and perfect" are indistinguishable in the QA sheet. Not yet fixed pending a decision on what `WD`'s actual comparison reference data should be (or whether it should just be skipped cleanly, without a crash).

---

### Tab 2 — Version Update

**Purpose:** Re-save `.gtc`/`.gtsub` files across a folder tree through a running GT-SUITE instance, so every component ends up in whatever GT-SUITE version is listening on the given port.

**Inputs (corrected 2026-07 — no version-string field exists):**
- Root folder to scan
- Port — the running GT-SUITE (GT-ISE) instance to re-save files through, default from `settings.toml` `[gt_suite] port_ise` (25333)

There is no "target version string" input, and the mechanism is not a text/string replace: `run_model_update()` opens each matched file via `app.documents.open_document(...)` against the GT-SUITE instance on `port` and calls `doc.save_as(file)`, so the file is rewritten in whatever version that GT-SUITE process actually is. `process_gtc`/`process_gtsub`/`process_gtm` flags exist in the backend signature but are hardcoded (`True, True, False`) by `version_tab.py` with no corresponding GUI toggle.

**Backend:** `version_updated/core/model_update_core.run_model_update()`

**Destructive pre-pass — delete old-version files:** before any file is re-saved, `run_model_update()` deletes every matched file whose name contains an old version suffix (`-V2024`/`-V2025`/`-V2026`/`-V24`/`-V25`/`-V26`, case-insensitive) — this is a real, irreversible deletion with no backup, not mentioned anywhere in the UI. **Since 2026-10 the deletion happens after the conversion, and only for a file whose replacement exists and converted successfully** (same folder, same name without the `-Vxxxx` token: `X-V2026.gtc` needs `X.gtc`). The old copy is the only recovery point, so it is kept when the replacement is missing (`kept_no_replacement`; it is re-saved in place instead) or fails to convert (`kept_replacement_not_converted`).

**Fixed 2026-07:** two issues in this pre-pass. (1) GTIHOME validation and the `gtisoft` import used to happen *after* the deletion loop — if `GTIHOME` was unset or the import failed, files were already deleted with no replacement generated before the crash. Validation now runs before any file is removed. (2) A deletion failure was silently swallowed (`except Exception: pass`), making a partially-failed cleanup look identical to a fully successful one. Failed deletions are now appended to the results list as `{"status": "delete_failed", "error": ...}` entries, which `show_result_window()` already renders since it reads result dicts defensively.

**GT-SUITE session lifecycle (fixed 2026-08):** `run_model_update()` called `Application.get_instance(port)` and then *never closed the session at all* — there was no `app.close()` anywhere in the module and no `try/finally` around the function body, so **every** run (success, error, or cancellation) permanently leaked a GT-SUITE session holding a license seat. This was the worst of the three leaks because this tool defaults to port **25333** — the same port Component Creation uses — so a leaked session meant the next Component Creation run would attach to a stale, already-populated GT-ISE instead of a clean one. The whole body now runs inside `try/finally`, with the `finally` calling a new `_close_gt_session()` (mirroring Component Creation's `_close_gt_sessions()`): it closes every open document, then `app.close(force=True)` to end the process and release the seat.

A second, compounding leak in the same function: the per-file block sequenced `doc.close()` *after* `doc.save_as(file)` inside a single `try`, so whenever `save_as` raised — a realistic outcome here, since re-saving old/incompatible-version files is the tool's entire purpose — `doc.close()` was skipped and that document stayed open inside the (never-closed) session. Failed files therefore accumulated open documents on top of the base leak. `doc.close()` now runs in a per-file `finally`. Verified against a simulated GT session across three paths — clean success, `save_as` raising, and mid-run cancellation — all of which now reach `app.close(force=True)`.

---

### Tab 3 — Write Results

**Purpose:** Populate Excel report templates with scalar simulation results and optionally extract sensor time series from GT-POST `.glx` files.

**Inputs:**
- Project, PID revision, PID number — written into template headers
- GLX BoL / GLX EoL — result files from beginning-of-life and end-of-life cases
- POST Port — GT-POST port to connect to (default from `settings.toml`, `[gt_suite] port_post`, 25335)
- Write Components — populate component result columns
- Write Pipe Tables — populate piping diameter/length summary sheets
- Extract Sensor Time Series — extract time-series data for all sensors
- Time series mode: All / EoL / BoL / BoL100 / EoL100

**Backend:** `write_results/Pipeline/orchestrator.run_pipeline()`

The pipeline reads the GLX files via the GT-POST API, matches sensor names to Excel template rows, runs each component type through its dedicated populator, and writes the filled templates to the output directory.

**GT-POST session lifecycle (fixed 2026-07):** `run_pipeline()` opens its GT-POST session with `Application.get_instance(application_type="gtpost", port=port_post)`. Everything from opening the GLX files through writing the summary runs inside a `try/finally`; the `finally` always calls `_close_gt_post_session()`, which closes every open document (`Documents` has no bulk-close method, so each is closed individually via `post_app.documents[name].close()`) and then calls `post_app.close(force=True)` to actually terminate the headless GT-POST process and its py4j gateway connection.

Previously the session was left running in two ways: (1) `Application.get_instance()` was called without a `port`, so every run spawned a brand-new headless GT-POST process on an ephemeral port instead of attaching to the configured one; (2) cleanup called `post_app.close_all_documents()`, a method that does not exist on the API (silently swallowed by a bare `except Exception`), so documents and the application process itself were never actually closed — and since cleanup ran only after the full pipeline body with no `try/finally`, any exception skipped cleanup entirely.

**Component population — broken imports (fixed 2026-07):** `template_populator.py`'s dispatch to the HE, Reactor, and Pump populators used bare, function-local `import he_populator as he` / `import reactor_populator as rx` / `import pump_populator as pu` statements. Nothing on `sys.path` makes `write_results/Pipeline/Population/` importable as a bare top-level package (only the project root is added, in `config.py`), so every HE, Reactor, or Pump component raised `ModuleNotFoundError` the moment it reached this dispatch branch. All three are now imported properly at module load via their full `write_results.Pipeline.Population.<module>` path, matching how the other populators (`populate_heater`, `populate_compressor`, `populate_valve`, `is_reactor`, `is_pump`) were already imported in the same file. Fixing the import also exposed a second, previously-masked bug: the HE dispatch call was passing `project`/`pid_revision`/`pid_number`/`fluid_info_by_component_and_case` keyword arguments that `populate_he()`'s actual signature (`wb, component_obj, *, helpers=None, var_to_label=None, diag=False`) doesn't accept — it derives everything it needs from `component_obj`/`wb` internally. The call site now passes only the arguments `populate_he()` actually takes.

**Per-component progress (improved 2026-08):** `_run_component_phase()` reported a single `prog_step("Writing components")` for its entire loop. Since `progress_callback` is also what raises on cancellation, that made Cancel unresponsive for the whole (longest) phase of the run, with no per-component feedback. It now reports once per component, placed *before* the loop's `continue` guards so the bar advances for skipped components too. The step budget is widened by `len(components) - 1` immediately after `load_components_and_templates()` (the component count isn't known when `total_steps` is first computed); `prog_step` closes over `total_steps` and so picks up the new value. With N components and both phases enabled the totals line up exactly: `1 + 3 + 2 + (N-1)` steps issued and budgeted.

**Per-component error isolation (fixed 2026-07):** the component-population loop in `run_pipeline()` already degraded gracefully for three failure cases — missing short name, no matching GLX block, missing template file — via `summary.add_failed(...)` followed by `continue`. The actual `populate_templates_from_memory(...)` call for a found, valid component had no equivalent try/except: any exception there (e.g. the `ModuleNotFoundError` above, before it was fixed) aborted the entire Write Results run, including pipe-table writing, sensor time-series extraction, and the summary file itself — the very diagnostics meant to record per-component failures never got written. That call is now wrapped in try/except, recording a `"population_error"` failure via `summary.add_failed(...)` and continuing to the next component instead of aborting the run.

---

**Extraction without GT-SUITE (added 2026-12-07, WP-8 / WP-9; sensors and pipes reworked 2026-12-08, WP-10).** The setting `extraction_backend` in `[write_results]` of `settings.toml` chooses how results are read:

| Backend | What it does |
|---|---|
| `sqlite` (default) | Reads the SQLite database inside the `.glx` and the `.dat` beside it. No GT-SUITE, no licence, no GT-POST session (the POST Port field is not used). |
| `gtpost` | The old path through a GT-POST session (needs `GTIHOME` and a licence). Kept for comparison. |

*Inputs for `sqlite`.* The `.glx` and its `.dat` with the same name in the same folder. GT writes the `.dat` on every run; it is the flattened model, including the contents of the `.gtc` and `.gtsub` files.

*Cache.* A `.glx` is a ZIP; its database is unpacked once, about 5 times the size of the `.glx` (e.g. 11 GB for a 2.2 GB `.glx`). It goes to `glx_cache_dir` (empty = `%LOCALAPPDATA%/GT_Automation_Toolbox/glx_cache`) and is reused while the `.glx` is unchanged (key: size and modification time). `glx_cache_keep = false` deletes it after the run. If a `.glx` is edited, the folder of the old version stays until you delete it by hand. The `.glx` itself is never written to.

*Sensors (reworked 2026-12-08, WP-10).* A sensor is found by its name in the `.dat`: a `SignalNode` `SN_<name>` and/or a `SensorConn` named `<name>` or `<name>-<channel>`. It is traced to the part it measures. Sensors and pipes no longer use any `Res-` part (owner rulings 2026-12-07 and 2026-12-08); the values come from the results of the parts themselves, with no interpolation (`Results_Extraction/sensor_values.py`).
- The measured value (pressure, temperature, humidity, flow) is the `actvar` of the sensor's `SN_<name>` node, in the sensor's user unit (`unitUsr1` of its `SensorConn`). A sensor with no node or no `actvar` falls back to the sensed part and is reported `measured_from_part`.
- The other values come from the sensed part, by its kind:
  - pipe or catalyst brick: mass flow = mean(`favl`, `favr`); temperature, pressure and density at the INLET end. The inlet is the left end when the case-averaged mass flow is >= 0, else the right end (reported `inlet_is_right_end`). If there is no flow the value is omitted and reported `inlet_unknown`.
  - flow split: `pav`, `tav`, `rhav`; no mass flow.
  - thermal node: temperature only. Accumulator: pressure, temperature, density.
  - orifice or pressure-loss connection: mass flow `mflav`; inlet and outlet values from the adjacent parts (pressure drop = inlet minus outlet).
- The database unit id of each result is checked; an unexpected unit omits the value and is reported (`unit_unexpected`).
- Nothing is invented. A quantity the part does not have is left empty and reported (`quantity_not_available`), as are: sensor not in the model, gas species (the node measures one species only), conflicting sources, and a unit that does not fit the sensor type.

*Valves.* The geometry (upstream and downstream diameter) is found by a precise match of `<sub-unit>_<type>_<number>` in the connection name. A valve with no match or with several matches gets no geometry and is reported, never guessed. This differs from the `gtpost` path, whose similarity match can attach another valve's geometry.

*Other components (valves, pumps, compressors, ...)* keep their `Res-<short>` blocks, now read from the database. A block is found at top level or inside a `.gtc`/`.gtsub` as `<instance>%Res-<short>` (also nested, `a%b%Res-<short>`; `GlxDb.parts_ending_with()`). If two candidates exist the block is withheld and reported (`res_problems`, "Res block withheld"). The `Res-` parts of these components must therefore NOT be deleted; the sensor and pipe `Res-` parts are no longer used.

*Pipe table (reworked 2026-12-08, WP-10, `sqlite_pipe_extractor.py`).*
- The pipe is found by its name in the database: an exact match (case-insensitive), else the single part whose name ends with it. A `Res-` part is never taken; more than one candidate means none is taken and the reason goes to the notes.
- BoL values (temperature, pressure, mass flow) come from the case labelled `BoL_100` and are read like the sensor values above (inlet end, no interpolation). If there is no such case, or more than one, the BoL values stay empty and a note says so.
- Max values (temperature, pressure, mass flow) come from the time traces, each case on its own, largest value over all cases, with the D-WR-5 rule: samples in the first `pipe_max_ignore_first_s` (default 1.0 s) are ignored, and a maximum only counts when it is held for at least `pipe_max_min_hold_s` (default 0.2 s). Every peak excluded by this rule is written to the notes (`excluded peak: ...`). Open owner decision: a threshold deciding which excluded peaks are reported; currently every one is noted.
- The diameter is the part's `dp_il` result (mm) at the last case. Its DN is the size whose inner diameter in the component library's table (`toolbox.units.DN_TO_MM`, DIN 2448) is nearest (`map_dn`), over every size of that table, DN2 to DN300 (D-RF-2 and Q-RF-1, ruled 2026-12-08; before, the pipe table used its own list DN15…DN200 with mostly outer diameters, so an 8 mm bore became DN15 and now becomes DN6). An exact tie goes to the smaller DN.

*Missing sensors (WP-10).* A sensor that is not in the model, matches more than one sensor, or has no source (`not_in_model`, `ambiguous_match`, `no_source`) is reported by name: one warning in the log per file and sensor, a `# Missing sensors (N):` section in the diagnostics text next to the summary, `missing_sensors` and `missing_sensors_count` in the summary JSON, and an error line in the run (`missing sensors: N: ...`), so the run outcome is `partial`.

*New settings in `[write_results]`:* `glx_cache_dir` (default empty), `glx_cache_keep` (`true`), `extraction_backend` (`"sqlite"`), `pipe_max_ignore_first_s` (`1.0`), `pipe_max_min_hold_s` (`0.2`).

*Time series* come from the database as well and now include flow sensors (F). Since 2026-12-08 (WP-6, register I-5) the export mode chooses the file it reads: `BoL`/`BoL100` the BoL result, `EoL`/`EoL100` the EoL result, `All` both, merged by the same lifecycle rule as the component phase (`lifecycle_merge`, see "Combining the BoL and EoL files"). With no EoL file selected every mode reads the one file. A selected file that has no open source is reported as a run error, never replaced by the other file. Each CSV has a header with units, `time [s],value [<unit>]` (the bare name when the unit is unknown). Tests: `tests/test_write_results_timeseries_source.py`.

*One result interpreter (2026-12-08).* Both backends, `sqlite` (`sqlite_res_extractor.py`) and `gtpost` (`glx_res_extractor.py`), only read datasets and pass them on as entries `(label, unit, {case: value}[, short])`. Every interpretation rule lives once, in `Results_Extraction/result_interpreter.py` (`build_block`, `fluid_info_for`): label, position, unit check, parameters and species. Two rules changed with it:
- *Signal identity (I-6, I-19).* Within one case and position the first signal of a quantity keeps the quantity key (`pressure`, `temperature`, …), which existing readers such as the HE populator use. Every later distinct signal is kept under its own label (`PressureDrop_bar`, `Coolant_PressureDrop_bar`); a clash gets `#2`, `#3`. A repeated label keeps its first value. Before, a second signal of a quantity overwrote or dropped the first, so pressure drops and the compressor coolant signals were lost. On `PipeDiams.glx` five signals per case are now kept that were dropped before (`VolumeFlowOut2_m3h`, `VolumeFlowInlet_m3h`, `PressureOutlet2_bar`, `Water(g)_Vol%`, `Cold-Mixture_N2g_molefrac`).
- *Species (I-20).* `H2` is a species. Mole fractions go to `Inlet_Mixture`, `Outlet_Mixture`, `Hot_Mixture` or `Cold_Mixture` by their prefix; outlet fractions no longer overwrite the inlet ones (on `PipeDiams.glx` reactor `RX_CR_602` showed its outlet composition as inlet).

Tests: `tests/test_result_interpreter.py` (including one test that feeds the same data through both backends and expects the same block).

*Summary file.* For `sqlite` the summary JSON has extra sections: `backend`, `sensor_trace` (per sensor what was reported instead of filled), `valve_not_found` (valve and reason), `sensor_map_problems` (problems found in the model while building the sensor map), `res_problems` (a `Res-` block withheld because two candidates were found) and `pipe_notes` (e.g. a pipe diameter that could not be resolved, excluded peaks), plus `missing_sensors` and `missing_sensors_count` when a sensor is missing. The same items are counted as run errors, so such a run reads `partial`.

Open owner decisions and the model wiring found by the first comparison are listed in `write_results/DECISIONS_AND_WORK_PACKAGES.md` (WP-8, WP-9, WP-10).

---

**Run outcome (added 2026-11-02).** A Write Results run ends in one of four results, defined in `write_results/Pipeline/run_result.py`:

| Result | Meaning | How the caller gets it |
|---|---|---|
| `successful` | every requested item was written or skipped by design, nothing failed, the counts reconcile, no error was recorded | `run_pipeline()` **returns** a `RunResult` |
| `partial` | the run reached its end, but an item failed, the counts do not reconcile, or a secondary error was recorded | **returned** |
| `failed` | the run aborted, including a failure before any document was opened (missing `GTIHOME`, session start, document open) | the **original exception is raised**, unchanged; the full `RunResult` is attached as `exc.run_result` |
| `cancelled` | the user cancelled | `OperationCancelled` is **raised**; `exc.run_result` is attached |

Returning for completed runs and re-raising for failed and cancelled ones is deliberate: every existing caller and test expects the exception, and preserving it matters more than returning all four results. The result is written to the summary file first in every case.

Counts are kept per category, and for each one `requested = written + skipped + failed + unprocessed`. The units: a component workbook per component; a pipe per requested pipe, written only if the **saved** pipe list holds a populated row for it; a time-series CSV file per series (a series with no data is skipped, a file that cannot be written is failed). `unprocessed` is what a run that stopped early never reached; the component phase counts as it goes, so a run cancelled after two of three workbooks reports `written 2, unprocessed 1`. A category that does not add up is reported as an error.

The failure report and diagnostics files are written first, then the status and errors are settled from their outcome, then the summary file is written, so the file and the returned result agree: a failed failure report makes a successful run `partial` in both. A reporting error is a secondary error recorded next to the original; it never replaces the original exception and never skips the GT cleanup. A clean run removes the previous run's failure report. `RunResult.summary_json` and `failed_xlsx` are the files THIS run wrote successfully (taken from the summary writer, not from `Path.exists()`, which would also find a previous run's file), or `None`.

Known limits: *skipped by design* is always 0 until the feedback-type policy is decided, so those components count as failed; the time-series count is per file and an extraction that fails outright reports zero files rather than a guess; and if `Application.get_instance` itself raises after launching a GT-POST process, nothing here can close that process (the library gives no handle to it; this is the open session-ownership item, and this change does not close it). The decisions and work packages behind this are in `write_results/DECISIONS_AND_WORK_PACKAGES.md`.

**Identity, merge and dispatch (added 2026-11-02).** Each component's result block carries its identity from the component list: `name_short`, `component_long`, `component_type` (the normalised type, `O` for the feedback types OPV, OBV, OSV and OCO), `raw_type` and `pid`. The **type** decides which populator runs (`HE`, `CR`, `CO`, `HT`, `PU`, the valve types, the sensor types), and everything else, including type `O`, goes to the generic populator. Name substrings are only the fallback for a caller that supplies no type, because they misfire: `CO` is the functional-unit code of every component of that unit, and `PU` is inside `OPU`. The same flaw sat in the valve and sensor populators, whose own type detection took the text before the first underscore of the long name; with the current naming (`<unit>_<sub-unit>_<type>_<number>`) that is the functional-unit code, so the valve populator recognised no valve and returned without writing or raising anything.

**Combining the BoL and EoL files (added 2026-11-02, `Pipeline/lifecycle_merge.py`).** With one file selected every case in it is used. With a BoL and an EoL file selected, the BoL file contributes the cases labelled `BoL_...` and the EoL file those labelled `EoL_...`; a case labelled for the other lifecycle is **excluded and reported** as a run error (file, case names, number of components), so the run reads `partial`. A case without a lifecycle label (`SoC-HP`, `SoC-LP`) keeps its file's lifecycle (`BoL_SoC-HP`, `EoL_SoC-HP`). A case name is never overwritten: a clash keeps the first and is reported. Block metadata is merged by what a difference means: provenance (`created`, `source_file`, `source_path`, `resolved_via`) is collected and never a conflict; `plot_labels` and `positions` are unions; any other property (the valve geometry, the fail position) on which the two files give different values is **withheld** (not written) and reported, because picking one would be a guess. `meta["source_file"]` is the file name and `source_path` the path, never the GT document object. All of these rules are owner-confirmed: the first two and the no-silent-overwrite requirement on 2026-11-02, the reporting of a mismatching case, the SoC rule, the clash handling, the metadata policy and the GUI export mode on 2026-12-07 (register group A). Since 2026-12-08 the time-series export follows the same rule (see "Time series" above); before, it always read the BoL document.

The header lookups have one contract (`Pipeline/Population/sheet_helpers.py`): the shared helper takes `(ws, labels, *, diag=False)` and returns `{column: label}`; `header_text_columns`, `canonical_columns` and `label_rows` return what each populator needs, and the GeneralInformation writers write the value column only, so the template's unit cells survive. Feedback components are filled from `O.xlsx` (decision D-WR-2); `OPU`, `S`, `B` and the blank type get no file and are reported as `missing_template` failures (group B, ruled 2026-12-07).

Not fixed here, and worth knowing: `Position Feedback` is always `No`; several real heater, compressor and reactor header texts are outside the shared header vocabulary, so those columns stay empty (WP-2b); no mixture cell was written for any component family (fixed 2026-12-08, see "Mixture cells" below); and the HE writes config constants as project and revision. HE, reactor, heater, compressor and pump components now reach their own populators and each is covered end to end. Details and tests in `write_results/DECISIONS_AND_WORK_PACKAGES.md`.

**State-of-charge rows (2026-11-02, ruled 2026-11-03).** The real results name their state-of-charge cases `EoL_-2` and `EoL_-1`. The owner ruled: case -1 is SOC-LP and case -2 is SOC-HP. That assignment is written once, in `Pipeline/soc.py` (`ASSIGNMENT`); extraction, the case-label parser and the generic writer follow it, and the older definitions, which said the opposite, are removed. The generic populator therefore fills the SOC rows. The other populators still skip them (register I-32). Setting `ASSIGNMENT = None` returns every consumer to the undecided state, in which nothing is written under a SOC row and the run reports it.

**Position Feedback (2026-11-02).** The valve templates PV, SV and TV have a `Position Feedback` row. It reads `Yes` where a feedback is established and `unresolved` otherwise, never `No`, and each unresolved valve is reported in the run; the authoritative source of the pairing is still undecided (register D-WR-6).

**Template-header compatibility and run identity (WP-2b, 2026-11-02).** The populators match the columns of the REAL template headers: the shared vocabulary knows the heater and compressor wordings, and the reactor matches by the header's quantity, ignoring the unit written in brackets. The heat exchanger writes the project, revision and P&ID number of the run and the names of the files the results came from, not the settings file's. Columns whose meaning is not established are left empty and listed, never mapped by guess: the HE cold-side `cp inlet [W/(mK)]` (a conductivity unit), the reactor's second density column and the compressor's `Coolant heat [W]`; the coolant columns and every mixture column were empty because of WP-4 (both filled since 2026-12-08: the coolant signals through the signal-identity rule, the mixtures as described under "Mixture cells"). `TestNoColumnIsSilentlyEmpty` lists each empty header of the four families with its reason. The bracketed unit does not decide the match but IS checked before a value is written (`Population/units.py`): a header in another unit than its signal, or a dataset in another unit than its plot name, gets no value and the run reports a `unit mismatch` (no conversion; that is WP-4). Other real templates have unmatched headers too (register I-22). The configured GLX (`PipeDiams.glx`) has no result part for 23 of 41 representative components, among them every heater probed, so the heater populator cannot be checked against it (register, "Real-GLX inspection").

**Pressure reference (WP-3, 2026-11-02).** Gauge pressure is absolute pressure minus **1.0 bar** for every component family (decision D-WR-3). `config.ABS_TO_GAUGE_OFFSET` is the only constant and `Pipeline/Population/pressure.py` the only conversion (`to_barg`, `to_bara`). The offset is applied only to an **absolute** pressure that becomes a gauge pressure; `is_absolute_pressure(label)` tells the two apart by the canonical GLX label, so `PressureDrop_bar`, `PressureLoss_bar` and `Coolant_PressureDrop_bar` are never offset (a drop is a difference; the offset cancels). Cells hold the full-precision value; display rounding is an Excel number format (`0.0`, set only on a cell still on `General`, so a format the template already has is respected). Tests: `test_write_results_wp3.py`.

**Mixture cells (2026-12-08, register I-20; format confirmed by the owner 2026-12-09: "THe decimals are fine as you did it.").** A mixture cell holds the composition as text, species and mole fraction rounded to three decimals, e.g. `N2:0.700; H2:0.300`, always built by `template_populator.format_mixture_str`. The heater and compressor (inlet) and the heat exchanger (hot and cold side) write it through one helper, `template_populator.write_mixture_columns`; the reactor (inlet and outlet) through its own `write_reactor_mixtures`, which now finds its operating-point rows with the shared `op_row_index`. Before, the heater and compressor wrote a number with the format `0.0000`, and the reactor's writer never found its row, so no family got a mixture value. The text form is the one the reactor template already used. Not yet filled: the mixture column of the WD and WS templates (the generic populator has no mixture writer). Labels the interpreter does not recognise as species stay out of the mixture: on `PipeDiams.glx` the cold side of `RX_HE_801` (`O2g`, `N2g`) and the `Inlet-MixtureCO2_molefrac` label of `RX_CR_601`/`RX_CR_602` (no `_` after `Mixture`); both wait for a model label fix or an owner rule. Tests: `tests/test_write_results_mixtures.py`.

### Tab 4 — Delete Files

**Purpose:** Remove simulation output files by extension to free disk space after a run.

**Extensions:** `.dat`, `.glx`, `.out`, `.err`, `.gtsub`, `.wrn`, `.sim`, `.glxlog`

Select individual extensions using the checkboxes. The tool recurses into all subdirectories of the selected root folder and shows a results table with file path and deletion status.

---

### Tab 5 — Piping Creation

**Purpose:** Build a GT-SUITE piping sub-assembly (`.gtsub`) from a SolidWorks assembly model. The process runs in two phases that can be used independently or chained.

See Section 7 for the full workflow description.

---

### Tab 6 — Visualization

**Purpose:** Plot measurement data from `.mf4`/`.mdf` files next to GT simulation results, and compare a measured channel with its GT sensor (WP-11).

**Where the code lives:** `visualization/core/` is the data layer without Tk (`catalog.py` media map, actuator prefixes and state tables; `signals.py` the `Trace` object, filters, time shift, downsampling; `states.py` state events; `mdf_source.py` measurement files; `gt_source.py` GT results; `compare.py` pairing, window statistics, difference; `export.py`). `gui/tabs/visualization_tab.py` holds only the GUI; it runs file and database work on a worker thread and draws on the main thread (same pattern as Tab 3).

**Origin:** ported from the measurement data tool `05_MeasurmentData_Tool` (v3 tkinter GUI plus the v4b filters). The old tool's runtime `pip install` was dropped; the dependencies are pinned in `requirements.txt`.

**Inputs:**
- Measurement: one or more `.mf4`/`.mdf` files (read with `asammdf`, per channel on demand; a file that cannot be opened is listed and the others still load).
- GT: a result `.glx`, read straight from its SQLite database and the `.dat` beside it, with no GT-SUITE and no licence. The unpacked database is cached in `glx_cache_dir` (`[write_results]`, see Tab 3). A sensor's GT trace is the `actvar` of its `SN_<name>` node, in the user unit of its `SensorConn`. The GLX field is pre-filled with `glx_bol`.
- GT states (2026-12-08): every state-machine part (`FiniteStateManager` or `EventManager`) records `activevent`, the 1-based number of its active state. The names come from the `.dat` beside the GLX: a `FiniteStateManager` object's first table (one `% <name> …` row per state), an `EventManager` object's `EVENTDESC` list. They are read per file, because models differ (the main state machine has between 8 and 36 states) and names repeat (`Wait`), so a state is shown as number and name (`12 Wait`). The names are checked against the model copy stored inside the GLX (the `.gtm` the run used): if that copy holds a different list, the machine is marked "names differ from the model that was run". A part the copy does not contain is not checked and not marked. Checked on 441 `.dat` files under the GT model folders (2363 state tables, no parse failure) and on `PipeDiams.glx` (the 36 recorded outputs of the main machine match the active state's row). Code: `toolbox/gt_dat.py` (`StateTable`, `DatModel.state_machines`), `toolbox/gt_model.py` (`confirm_state_lists`), `visualization/core/states.py` (`numbered_state_events`), `GtResult.state_machines()` / `states()`.
- Legacy: a GT `.pkl` (dict of `{name: {time, value, unit}}` plus `state_machine`). Only open pickles you made yourself. Its states are named by the fixed table `catalog.GT_SIM_STATE_NAME` (15 numbers), which fits only the model it was written for.

**How to use:**
1. Measurement sub-tab: add files, **Load**. The state events (MainState/SubState/StepState) are listed; tick the states whose time ranges should be used (no state selected = the whole trace).
2. GT sub-tab: pick the `.glx`, **Load**, choose the case. The GT sensors appear with type and unit. **State machine** lists the model's state machines, largest first (the main machine); **GT states** shows its states in the chosen case. Tick states to use their time ranges for the GT traces when no measurement state is ticked.
3. Select channels and GT sensors (the search box filters the list).
4. Choose the filter: None, Moving average or PT1 (window or time constant in seconds), and the GT time offset in seconds (shifts the GT time axis to align it with the measurement).
5. **Plot selected** draws one subplot per unit with a shared time axis (measurement solid, GT dashed). More than 10000 points are downsampled for drawing only.
6. **Suggest pairs** lists measurement channel / GT sensor pairs with the same type letter and number, scored higher when the GT subsystem code also appears in the channel name. Ties are marked and never picked automatically; you confirm the pair. **Plot pair** draws both traces and their difference (measurement minus GT, on the measurement time base, over the time overlap) with mean/min/max statistics. Since 2026-12-08 the difference converts between pressure units (Pa, kPa, MPa, mbar, bar) and between °C and K; any other pair of different units (gauge against absolute pressure included) raises `compare.UnitMismatch`, and then no difference is drawn or exported. GT-state time ranges are cut in native GT time before the time offset is applied, and the moving average keeps the trace length for any window.
7. **Export plotted...** writes the plotted traces to `.xlsx` or `.csv`: one sheet, a time column and one column per trace.

**New dependencies:** `matplotlib==3.11.2`, `asammdf==8.8.35`, `mplcursors==0.7.1`.

**Known limits:**
- Pairing assumes the type letter and number appear in the channel name (a token `p`/`t`/`f`/`h` followed by a number). It has not yet been checked against a real `.mf4`.
- Actuator detection is a substring match on the prefixes in `catalog.ACTUATOR_PREFIXES`, as in the old tool (so `co` also hits `cooling`). Open owner question.
- `GtResult` reads the `SN_<name>` node `actvar` only; a sensor without one is left out and noted.

### Tab 7 — Model Viewer

**Purpose:** Show the map of a GT model (parts, connections, compounds) redrawn from its `.dat`, and the results stored in its `.glx` when a part is clicked — all without GT-SUITE, GT-POST or a licence (WP-MV1).

**Where the code lives:** `model_viewer/core/` is the data layer without Tk (`dat_layout.py` map, `results.py` results, `discovery.py` model search, `gt_units.py` unit table); `model_viewer/gui/viewer_window.py` is the viewer window; `gui/tabs/model_viewer_tab.py` is the tab (model list, launcher). File formats, module map and public API are described for developers in `model_viewer/README.md`.

**How to use the tab:**
1. **Root folder** is pre-filled from the settings root directory; **Browse...** changes it. Nothing is scanned automatically.
2. **Scan** looks for models below the root: a `.dat` with a `.glx` of the same name beside it. It runs on a worker thread and **Cancel** stops it (the partial list is kept). The folders `.git`, `.venv`, `venv`, `__pycache__`, `node_modules` and `.claude` are skipped.
3. The list shows Model, Folder (relative to the root), Results date and GLX size (MB). The **Filter** box narrows it live (substring of the relative path, case-insensitive).
4. **Open** (or double-click a row) opens the viewer for the selected model. **Open file...** takes a `.dat` or a `.glx` and looks up its partner beside it; a `.dat` without `.glx` opens as a map only, a `.glx` without `.dat` is an error.

**The viewer window:** the map appears at once from the `.dat`; the results open in the background (the status line says "Loading results ..." / "Results loaded: N case(s)"). A model without a `.glx` shows the map only ("no results file").
- *Navigation:* mouse wheel zooms around the cursor; right or middle mouse button drag pans; **Fit** shows the whole map. A compound (a subassembly drawn as a dark-framed box) is entered by double-click; **Up** or a click on a name in the breadcrumb (Main > Sub ...) goes back out. **Find** (type a part name, Enter) jumps to the next part whose name contains the text, switching to its map level if needed; Enter again goes to the next match.
- *Drawing:* parts are coloured by role (flow blue, boundaries green, control orange, mechanical grey); wires by kind (flow solid dark blue, mechanical solid grey, signal thin dashed orange). A part with no results has a grey label once the results are loaded. Labels are hidden when zoomed far out.
- *Selecting:* a click on a part, a connection icon or a compound selects it (red outline); a click on empty map clears the selection. The right-hand notebook follows:
  - **Info** — name, template, object, id, circuits, overrides, connected parts.
  - **Case results** — one row per result: Name, Unit, Description, and one column per case (case label from the file, "Case N" if none).
  - **Signals** — the time signals of the part with their units; select one or more, tick the cases, press **Plot**. One subplot per unit with a shared time axis [s], legend `signal [unit] – case label`, with the matplotlib navigation toolbar.
- **Case setup** (toolbar) opens a table of the model's case inputs from the `.dat`: Parameter, Unit, Label and one column per case; the constants valid for every case are shaded.

**Standalone:** `python -m model_viewer [file.dat|file.glx] [--cache-dir DIR] [--no-keep]` from the toolbox root. Without a path a file dialog asks for one. `--cache-dir` overrides the cache folder and `--no-keep` deletes the extracted database when the viewer closes; the defaults come from `settings.toml`.

**Cache settings reused:** the viewer reads the `.glx` through the same reader as Write Results and uses `[write_results]` `glx_cache_dir` and `glx_cache_keep` (see Tab 3 and §3): the unpacked database is cached and reused while the `.glx` is unchanged. The tab passes both to the viewer.

**Physical values only:** only parts named in the `.dat` are queried (this drops `GLOBAL`, the `Flow 1 (Column 1)` circuit rows and `PARAMETER`), and on those parts the solver and bookkeeping results are dropped: circuit bookkeeping (`circ`, `circ_phy`, ...), step and iteration counters, convergence monitors, run-time statistics and the time vectors. The list is the constant `EXCLUDED_NAMES` in `model_viewer/core/results.py`; change it there. Units come from the unit id: first the spelling of `glx_sqlite.UNIT_NAMES`, then the vendored GT unit table `toolbox/gt_units.py` (753 ids copied from GT 2026; `model_viewer/core/gt_units.py` re-exports it since 2026-12-08), else the id as a number. The GT install is never read at run time.

**Symbols and legend (WP-MV2):** every part and connection icon is drawn as an engineering symbol chosen by its GT template (`model_viewer/gui/symbols.py`, own P&ID-style vector drawings; GT's icon artwork is not used). The main parts have dedicated symbols: pipe (flanged bar), orifice (circle, black outline, white inside), valve (bow-tie with actuator), check valve (one-way triangle against a stop bar), heat exchanger (ring with zig-zag); valves and orifices are GT *connections*, so their symbols sit on the wire. Further categories: boundary, compressor / fan, turbine, heat transfer, mechanical, sensor, actuator, control blocks (gain, Σ, f(x), PID, if/switch, lookup table, signal generator …), result, other. Style: small technical line drawings (dark slate outlines on white, muted blue for flow-path equipment, light grey for control blocks, red only for the selection), one stroke weight; a symbol keeps a readable screen size at any zoom (equipment 22–40 px, control blocks and sensors 18–30 px, connection icons 16–26 px, pipe bars 5–10 px thick) instead of filling its GT box, and clicks, the selection outline and wire ends follow the drawn symbol. No overlaps (`model_viewer/gui/declutter.py`): parts stay at their GT positions; colliding symbols shrink to their minimum size and connection icons slide along their own wire; each label takes the first free spot around its symbol (below, above, right, left, then the corners; main parts first) and is shown only in the hover tooltip when no spot is free. A test checks every level of every model in the database for zero overlaps. A legend in the top-left corner of the map (toolbar toggle **Legend**, click its header to collapse) lists only the categories and wire styles present on the current map level. Labels have a minimum size and a white backing; connection icons are labelled only in the hover tooltip; at low zoom only the main parts keep their label. The Info tab shows a model summary until something is selected; a selected part's wires are drawn red. To give a new GT template its symbol, add it to the matching rules in `symbols.py` (`symbol_for`) and to the expected-category table in `tests/test_model_viewer_symbols.py`.

**Threading:** the Tk thread draws; the scan runs on its own worker thread and hands its result to Tk through `app.ui` (§5). Each viewer window starts one worker thread that opens the results, owns the SQLite connection (a connection belongs to the thread that created it) and answers every later request from a queue; the Tk thread polls the replies every 50 ms and never calls the results reader itself. The worker never touches Tk. Closing the window ends the worker; an open still running on a huge file finishes on its own and then closes.

**Known limits (WP-MV1):**
- Wires attach at the box edge, not at the exact GT port position (the `.dat` has no port positions).
- The GEODATA scale is fitted from the wire bend points, not documented by GT: centre = digits × 20 px, size = digits × 10 px. Check a new model type by eye.
- Labels can overlap in dense maps.
- The first open of a large `.glx` extracts its database into the cache and can take minutes; the map is usable meanwhile. Later opens reuse the cache.
- Result descriptions exist only for user result lists (`RLTCreator` / `Res` parts); other results show an empty Description.
- `tblsimulationcase` may be empty in a `.glx` (as in 2032); the cases are then taken from the result tables, labelled from `tblgpcase` or "Case N".

---

## 7. Piping Creation — Deep Dive

### Workflow Modes

Select the workflow using the checkboxes at the top of the Piping Creation tab:

| Checkbox state | Workflow |
|---|---|
| Only "Create pipe blueprint" checked | **Build only** — SolidWorks → YAML |
| Only "Create GT model from blueprint" checked | **Automation only** — YAML → GTSUB |
| Both checked | **Combined** — Build then Automation in one run |

The Run button is disabled until at least one checkbox is checked.

**Correction (2026-07):** this checkbox → workflow dispatch is implemented in `gui/tabs/piping_tab.py:_run()`, which checks `do_build`/`do_auto` directly and calls `run_build()` then `run_automation()` sequentially for the combined case. `piping_creation/core/orchestrator.PipingOrchestrator` does define `run_build()`, `run_automation()`, and a `run_full()` method that looks like it should implement "Combined" — but `run_full()` is never called from anywhere in the codebase; it's dead code, not the mechanism actually running Combined mode.

---

### Phase 1 — Build: SolidWorks → YAML

**Core script:** `piping_creation/core/BuildGTModelFromSolidWorks.py`  
**GUI wrapper:** `piping_creation/core/build_core.py`

#### Prerequisites

- The target assembly must be loaded in SolidWorks. If SolidWorks is already running, the tool attaches to it; otherwise it launches the executable from the **SolidWorks executable** field (`[piping] sw_exe`) and waits up to 120 s for it to start — open the assembly once it is up
- The assembly must be set to **Resolved** (not Lightweight) in SolidWorks
- Configure the **YAML output directory** field before running
- The assembly should represent one complete, self-contained fluid sub-system

#### Step-by-step

When you click **Run** with "Create pipe blueprint" checked, the tool:

**Step 1 — Connect to SolidWorks**  
Attaches to the running instance via COM (`GetActiveObject("SLDWORKS.Application")`); if none is running, launches the configured executable and polls until it registers (`connectToSW(exe)`). Then reads the active assembly and prepares the measurement interface.

**Step 2 — Select Inlets** *(dialog appears)*  
Select all inlet components in SolidWorks, then click OK in the dialog. The first component in the selection order becomes the algorithm's start point for the first branch. All selected inlets seed additional branches.

**Step 3 — Select Outlets** *(dialog appears)*  
Select all components where flow ends — including tanks, vents, and dead-end pipes — then click OK.

**Step 4 — Select Branch-end Sensors** *(dialog appears)*  
Select any sensors located at the terminal end of a flow branch (not inline sensors — those are detected automatically). Click OK; empty selection is also valid.

**Step 5 — Select Special Parts** *(dialog appears)*  
If any components have non-standard PDM identifiers that need to be included, select them now. Otherwise click OK with no selection.

**Step 6 — Branch-building algorithm** *(automatic, no interaction)*  
The algorithm iterates over all PDM-valid components, building ordered branches from inlet to outlet by comparing bounding-box overlap and SolidWorks distance measurements. Branches are created at flow splits; the algorithm continues until all components are assigned or maximum tolerance is reached.

**Step 7 — Refine flow branches** *(automatic)*  
Post-processing: fasteners, sealings, and non-flow PDMs are removed; T-splits and merges are identified; sensor attachment points are mapped; branches are oriented consistently (inlet first).

**Step 8 — Port descriptions** *(dialog per inlet/outlet)*  
For each inlet component, a text dialog asks for a port description (e.g. `"N2 supply"`). For each outlet, a similar dialog asks for the outlet description (enter `"cap"` to terminate without a port).

**Step 9 — YAML saved**  
The blueprint is written to `<output_dir>/flowBranches_YYYYMMDD_HHMM.yaml`. In combined mode, the path is automatically filled into the YAML file field for the Automation step.

#### Branch-building algorithm detail

`branchBuildingLoop()` starts from the first selected inlet. For each component at the current branch tip:

1. **Bounding-box pre-filter** — checks if boxes of the tip and candidate overlap within current tolerance (starts at 2 mm)
2. **Distance measurement** — uses `swMeasure.Calculate` to determine `IsIntersect` or distance < tolerance/2
3. **Match count dispatch:**
   - 0 matches → increase tolerance by 2 mm; restart if tolerance ≤ 10 mm, else move to next branch
   - 1 match → append to current branch; reset tolerance
   - 2+ matches → create one new branch per match (flow split); append the split component as the first element of each

Components at outlets or secondary inlets terminate the current branch. Unused inlets seed new branches automatically.

`refineFlowBranches()` post-processes the raw branches:
- Removes PDMs in the filter list (`003.005`, `003.033`, hose nipples, sealings)
- Identifies flow splits (T or X) and merges
- Detects sensors at branch ends and maps them to their attachment component
- Reverses branches where an inlet appears at the end instead of the start

#### PDM classification

| PDM prefix | GT type | Notes |
|---|---|---|
| `003.020`, `003.037` | `from_component` | Heat exchangers, special components |
| `007.*` | `from_component` | Valves |
| `009.*` | Sensor | Not placed in model — attached to adjacent pipe |
| `011.*` (straight) | `straight_pipe` | Diameter and length extracted automatically |
| `011.*` (curved) | `from_local` | Non-straight pipes require a local .gtsub |
| `012.*` | `from_local` | Bends — always local |
| `006.*` | `from_component` | Special valves |

**Known issue, not yet fixed (flagged 2026-07):** the `003.020`/`003.037` sub-classification in `BuildGTModelFromSolidWorks.py` checks `component.Name2.split(".")[1]` — the raw SolidWorks component path string — instead of the already-parsed `pdm_no` variable used everywhere else in the function. Depending on assembly path depth/naming, this can misclassify a component between `from_component` and `std`. A correct version of this same check (using the parsed PDM) exists in unused legacy code nearby (`createExcelFromComponentList`), suggesting this is a regression rather than intentional. Left unfixed pending verification against real SolidWorks assembly naming.

---

### YAML Blueprint Format

The handoff file between Build and Automation is a flat YAML list. Each entry represents one flow element in the order components appear along the flow path.

```yaml
# Inlet port
- id: 0
  type: port
  port: "Inlet_1"
  port_descr: "N2 supply"        # entered by user during Build

# Straight pipe with sensor
- id: 1
  type: straight_pipe
  pdm: "011.001.0042"
  dimension: "D=25.0 L=450.5"   # mm, extracted from SolidWorks geometry
  sensor_1: "PT001"              # P&ID instrument tag

# Flow split (T-piece)
- id: 2
  type: t_split
  pdm: "003.001.0055"
  ref: "t_split_1"               # label referenced by downstream branch

# Component from library (valve)
- id: 3
  type: from_component
  pdm: "007.001.0200"
  pnid_name: "XV001"             # P&ID tag (used as GT part name)
  file_path: "D:/components/XV001.gtc"

# Component on a split branch
- id: 4
  type: from_local
  pdm: "012.001.0010"
  connect_from: "t_split_1"     # resumes from the named split point

# Flow merge
- id: 5
  type: t_merge
  pdm: "003.001.0055"
  ref: "t_merge_1"
  connect_from: "t_split_1"
  connect_to: "t_merge_1"

# Elevation change
- id: 6
  type: straight_pipe
  pdm: "011.001.0100"
  dimension: "D=32.0 L=800.0"
  elevation: 320.5               # mm; omitted if 0

# Outlet port
- id: 7
  type: port
  port: "Outlet_1"
  port_descr: "N2 vent"

# Dead end
- id: 8
  port: "cap"
```

**Correction (2026-07):** the "Dead end" example previously showed `type: cap`. That contradicts the Key Fields table below (which correctly documents `"cap"` as a `port` value) and the actual code: `BuildGTModelFromSolidWorks.py` sets `column_dict['port'] = 'cap'` and never sets `type` to `"cap"`; `PipingAutomation.py`'s `process_yaml_data()` dispatches `handle_cap` from the `port` check, not from its `type` match-case (which has no `'cap'` branch). The example now matches the table and the code.

**Key fields:**

| Field | Description |
|---|---|
| `id` | Sequential integer, assigned by Build |
| `type` | Element type (see table above) |
| `pdm` | PDM number without suffix (e.g. `"011.001.0042"`) |
| `port` | Port identifier — `"Inlet_N"`, `"Outlet_N"`, or `"cap"` |
| `port_descr` | Human-readable description used as the port's `DESC` attribute |
| `dimension` | For straight pipes: `"D=<mm> L=<mm>"`. Decimals are read in full (`D=25.4`, also `D=25,4`); since 2026-12-08 a missing or non-numeric `D=`/`L=` raises a `ValueError` naming the PDM instead of building a pipe from a truncated number |
| `pnid_name` | P&ID tag; used as GT part name for valves and components |
| `file_path` | Absolute path to `.gtc` or `.gtsub` file. When it is empty the run asks for the file: in the GUI a file chooser on the main thread (`PipingOrchestrator(..., select_file_cb=...)`), headless it stops with an error. An empty selection stops before the model is changed (2026-12-08) |
| `ref` | Named label on a split or merge node |
| `connect_from` | `ref` of the split point this branch starts from |
| `connect_to` | `ref` of the merge point this branch ends at |
| `elevation` | Elevation difference from previous component in mm |
| `sensor_1` | Instrument tag of attached sensor (up to `sensor_3`) — **fixed 2026-07**: `BuildGTModelFromSolidWorks.py`'s multi-sensor branch did `for x in range(atch_index):` (passing a list to `range()`), raising `TypeError` for any component with more than one attached sensor, i.e. whenever `sensor_2`/`sensor_3` would apply. Now `range(len(atch_index))`. Since 2026-12-08 `handle_sensor()` creates one sensor for every `sensor_1` … `sensor_N` entry; before, only the first got one. |
| `cad_ass_no` | SolidWorks assembly component name (informational) |

---

### Phase 2 — Automation: YAML → GT-SUITE GTSUB

**Core class:** `piping_creation/core/PipingAutomation.PipingAutomation`  
**GUI wrapper:** `piping_creation/core/automation_core.HeadlessPipingAutomation`

#### Prerequisites

- GT-SUITE must be running and listening on the configured port (default 25125 — different from the ISE/POST ports used by other tabs)
- The template GTSUB, component library (`.gto`), and fluid library (`.gto`) must be accessible
- All `file_path` fields in the YAML that reference `.gtc` or `.gtsub` files must point to valid files

#### Required inputs

| Field | Description |
|---|---|
| GT port | Port of the running GT-SUITE instance (default 25125) |
| YAML file | Blueprint from the Build step (auto-filled in combined mode) |
| System prefix | Short identifier prepended to all part names (e.g. `BO`, `N2`, `LNG`) |
| Fluid state | Initial fluid condition — select from the 12 available options |
| Template GTSUB | `PipingAutomation.gtsub` — blank template with ExternalConn stubs |
| Component lib | `PipingComponentLibrary.gto` — component object library |
| Fluid lib | `FluidProperties.gto` — fluid initial state definitions |
| Output GTSUB | Destination path for the generated model |

#### Available fluid states

`Init_AnodeOffgas`, `Init_BurnerOffgas`, `Init_CathodeOffgas`, `Init_Condesate`, `Init_CW-EL`, `Init_CW-HT`, `Init_CW-LT`, `Init_LNG`, `Init_N2`, `Init_PW`, `Init_REF`, `Init_SeloxAir`

#### What the automation does

`process_yaml_data()` dispatches most entries to a handler based on the `type` field, with one exception noted below:

| YAML type | GT-SUITE action |
|---|---|
| `port` (inlet) | Creates `SubAssExternalConn`, sets `PORT#` and `DESC`; positions at left edge |
| `port` (outlet) | Creates `SubAssExternalConn`, links to previous part |
| `straight_pipe` | Creates `PipeRound` object with `D1`, `PIPEL`, `DXP` attributes; sets `PTCini` |
| `std` | Copies object from component library, places in model |
| `from_component` | Creates `SubAssemblyExternal` from `.gtc` file; adds valve signal connection |
| `from_local` | Creates `SubAssemblyExternal` from `.gtsub` file |
| `t_split` | Places `FlowSplitGeneral` or `FlowSplitTRight`; records reference for downstream links |
| `t_merge` | Places merge T-piece; creates flow link back to the recorded split part |

**Correction (2026-07):** `cap` (dead-end, places `BoundaryFlowCap`) is not one of the `type` match-case branches at all — it's dispatched from the same `port`-field check as the inlet/outlet rows above, since Build always writes a dead end as `port: "cap"` (see the YAML Blueprint Format correction above), never `type: cap`.

After all components are placed, `ElevationActivated()` sets the `ELEV` attribute on pipe parts and the `ACCELF` flag on flow splits.

`AddSensor()` creates a `SignalNode` and `SubAssExternalConn` for each attached sensor (`PT`, `TT`, `FT`, `MT`, `PI` prefixes map to the corresponding GT link type).

`ValveSignalConnection()` creates a `SignalNode` and control port for each valve that is not in the skip list (`cv`, `pc`, `ft`, `pr`, `rv`, `tk`).

After processing, `RenamePart()` prepends `<prefix>_` to all part names. The model is saved to the output path with `doc.save_as()`.

---

### Combined Workflow Data Flow

```
SolidWorks (assembly, Resolved)
        │
        │  win32com.client.Dispatch("SLDWORKS.Application")
        ▼
[4 × user selection dialog]
  Inlets → Outlets → Branch-end sensors → Special parts
        │
        │  branchBuildingLoop()
        │    bounding-box overlap + swMeasure.Distance
        │    tolerance 2 mm → 4 mm → ... → 10 mm
        ▼
ordered_components[branch][position]
        │
        │  refineFlowBranches()
        │    remove fasteners/sealings, detect splits/merges
        ▼
refined_comps, flow_splits, merge_comps, sensors_attached
        │
        │  createYAMLFromComponentList()
        │    PDM classification, [inlet/outlet port description dialogs]
        ▼
flowBranches_YYYYMMDD_HHMM.yaml  ──→  saved to output_dir
        │
        │  (combined mode passes path directly)
        │  (Automation-only mode: browse to file)
        ▼
HeadlessPipingAutomation.run_headless()
        │
        │  app.documents.open_document(template_gtsub)
        │  app.documents.open_document(component_lib)
        │  app.documents.open_document(fluid_lib)
        ▼
GT-SUITE document (in memory)
        │
        │  process_yaml_data() — one GT-SUITE part per entry
        │  RenamePart()        — prefix_ all part names
        │  doc.save_as()
        ▼
<output>.gtsub
```

---

### Technical Notes

#### Why `builtins.input` is monkey-patched

The original `BuildGTModelFromSolidWorks.py` and `createYAMLFromComponentList()` use `input()` to block execution while the user acts in SolidWorks or types port descriptions. In the GUI context, worker threads cannot call Tkinter dialogs directly (thread-safety). `build_core.py` replaces `builtins.input` with a callback that schedules a `simpledialog.askstring` on the main thread via `root.after(0, ...)`, blocks the worker with a `threading.Event` until the user responds, and restores the original `input` in a `finally` block.

#### Why `builtins.open` is intercepted

`createYAMLFromComponentList` saves the YAML to a hardcoded `D:\Toolbox\...` path. The `open()` intercept in `build_core.py` detects writes to files matching `flowBranches_*.yaml` and redirects them to the user-configured `output_dir`.

#### Why module globals are injected

`branchBuildingLoop` and `createYAMLFromComponentList` reference `swSelData` and `sensors` as module-level globals (originally set in the script's `__main__` block). After importing the module, `build_core.py` sets `_bm.swSelData` and `_bm.sensors` directly on the module object before calling the functions.

#### GT-SUITE API preservation

**Correction (2026-07):** `HeadlessPipingAutomation` actually overrides three methods, not two — `initialize_gt_environment()` (configurable port), `load_libraries_and_documents()` (configurable paths), and also `initialize_variable()` (`automation_core.py`). All other methods — every call to `create_part()`, `create_link()`, `attribute_values[...].set_value()`, `save_as()` — are inherited from `PipingAutomation`. The GT-SUITE API call sites are frozen and must not be refactored.

The `__getattr__` delegation itself is narrower than it may sound: `run_headless()` calls `PipingAutomation.process_yaml_data(self, yaml_data)` and `PipingAutomation.RenamePart(self)` as explicit unbound-method calls, not `self.process_yaml_data(...)` — `__getattr__` only fires on a failed attribute lookup, so it isn't exercised for these top-level entry points at all. It is exercised for the *nested* calls made from inside those methods (e.g. `self.handle_std(...)`), which is where the delegation actually matters for keeping the frozen API call sites untouched.

#### GT-SUITE session lifecycle (fixed 2026-08)

`HeadlessPipingAutomation` opens a GT-SUITE `Application` (port 25125) plus **three** documents — `self.doc` (template GTSUB), `self.CompLib`, `self.FluidLib` — and nothing ever closed any of them. Neither `automation_core.py`, `orchestrator.run_automation()`/`run_full()`, nor `piping_tab.py` contained a single `.close()` call, and the original interactive `PipingAutomation` has no `close()`/`cleanup()` method to inherit — so every Automation-only or Combined run permanently leaked a GT-SUITE session holding a license seat and three open documents.

A new `HeadlessPipingAutomation.close()` closes the three documents and then calls `app.close(force=True)`; `orchestrator.run_automation()` wraps `run_headless()` in `try/finally` so the session is released even when the run fails partway through.

One subtlety worth preserving if this is ever refactored: `close()` reads its attributes via `self.__dict__.get(...)`, **not** `getattr(self, name, None)`. The documents only exist once `load_libraries_and_documents()` has run, so teardown after an early failure must tolerate them being absent — but this class's `__getattr__` fallback *imports `PipingAutomation` on every missed lookup*, which can raise `ModuleNotFoundError` (e.g. a missing `pyyaml`) rather than the `AttributeError` that `getattr`'s default would swallow. Teardown must never itself be the thing that raises, so it bypasses the descriptor protocol entirely. Verified across three paths: a bare instance (nothing opened), a fully-loaded instance, and a document that refuses to close — in the last case the application is still force-closed, so a stuck document cannot strand the license seat.

---

## 8. Extending the Toolbox

### Adding a new tab

1. Create `gui/tabs/your_tab.py` with class `YourTab(ttk.Frame)`, constructor `(master, app)`
2. In `gui/app.py`, import `YourTab` and add: `notebook.add(YourTab(notebook, self), text="Your Tool")`
3. Follow the tab lifecycle pattern: `_start()` → daemon thread → `make_reporter()` → `finish_run()` in finally

### Adding configuration keys

1. Add keys to `settings.toml` under an appropriate section
2. Add fields with defaults to the `Settings` dataclass in `toolbox/config_loader.py`
3. Parse in `load_settings()` from the corresponding section dict
4. Pre-fill GUI entry widgets from `app._settings` in the tab's `_build_ui()` method

### Running the tests

```
.venv\Scripts\python.exe -m pytest
```

A hermetic pytest suite lives in `tests/` (added 2026-08; 2240 passed, no expected failures and no skips on 2026-12-08, run from PowerShell with an explicit `--basetemp` on this machine; from Git Bash Tk does not start and the GUI tests skip, so such a run does not count) — no GT-SUITE, no SolidWorks, no license seat. GT-SUITE documents/parts, its object library and the `gtisoft` gateway are replaced by fakes in `tests/conftest.py`; workbooks are generated on the fly. It covers the valve equation matrix (all eight realization × NO/NC combinations), `NAMXYT` selection, the switch travel-rate conversion including the Limiter/Filter branch, DN/G port-size parsing, the Kv path both hand valves and KV filters share — the `FlowPDropSimple` `VOLREF` write and its imposed-flow Δp check — the ball-valve angle sheet and its Cd-table label handling, the filter's two data shapes and the template/comparison routing between them, which workbook sheets count as component data, the three build modes, unit-independence of the Δp/flow fit in both columns, GT session teardown on success/failure/cancellation, the `OperationCancelled` contract, and the Excel cache (equivalence, invalidation, `header`/`engine` keying, mutation isolation).

**A green run does not prove a generated `.gtc`/`.gtm` is valid in GT-SUITE** — attribute names and units are asserted as the strings we pass to the API, not as things GT-SUITE accepted. See `tests/README.md` for scope, what's deliberately not covered, and the mutation-checking convention (reintroduce the bug, confirm the test fails, revert — this is how the `NormallyOpenClose` misdiagnosis was caught).

### Adding a backend function

All backend functions receive a `progress_callback(current, total, message)` callable and a `cancel_callback() -> bool` callable. They must check `cancel_callback()` regularly and raise `RuntimeError("User cancelled")` or return early when it returns `True`.

---

## 9. GT-SUITE API Reference

These call patterns are used across the toolbox. The exact signatures are frozen — do not change the GT-SUITE API call sites when refactoring.

```python
# Connect to application
from gtisoft.core.application import Application
app = Application.get_instance(port)
app = Application.get_instance(application_type="gtpost", port=25335, from_application=ise_app)

# Units
UNITS           = app.gtt.units
UNIT_CATEGORIES = app.gtt.unit_categories

# Documents
doc     = app.documents.open_document(path)
doc.save_as(path)

# Parts
part    = doc.parts.create_part(template_name, object_name,
                                 location_x=x, location_y=y)
part    = doc.parts.create_part(template_name, object_name, part_name,
                                 location_x=x, location_y=y)
parts   = doc.parts.find_parts(template_name, object_name, name_filter)

# Objects
results = lib.objects.find_objects(template_name, object_name)
obj     = lib.objects.get_object(template_name, object_name)
copy    = doc.objects.create_object_copy(obj)
copy    = doc.objects.create_object(template_name, object_name)

# Attributes
part.attribute_values["KEY"].set_value(value)
part.attribute_values["KEY"].set_value(value, UNITS["mm"])
part.attribute_override_values["KEY"].set_value(value)
part.attribute_values["KEY"].is_checkbox_on = True
part.attribute_values["KEY"].is_radio_on    = True

# Links
link = doc.links.create_link(
    start_part_name, start_port, start_conn_type,
    end_part_name,   end_port,   end_conn_type,
)

# Results (GT-POST)
cases   = doc.cases
rlts    = doc.get_case_rlts(case_index)
```

**Port numbers used in this project:**

| Application | Port | Used by |
|---|---|---|
| GT-ISE | 25333 | Component Creation, Version Update |
| GT-POST | 25335 | Write Results, **and** Component Creation (`run_model_generation()` also attaches a GT-POST view via `from_application=ise_app` to read back `.glx` results after generation — see Tab 1) |
| GT-SUITE (piping) | 25125 | Piping Creation — Automation step |

---

## 10. Change Log

Per-change rationale lives inline in the sections above (search for the year-month tag, e.g. `fixed 2026-08`); this is the index.

### 2026-12

**Component Creation — GT-SUITE v2027, check-valve smoothing, review and robustness fixes (2026-12-11)**

- GT-SUITE v2027 is the default (`gt_version`, `py4j==0.10.9.9`). Templates saved by an older version are opened evolved (`toolbox.gt_session.open_template`, option `rec`, not renamed); GT-ISE writes the evolved template back over the same file, so the first run per type upgrades its templates. The standalone `.gtm` is pointed at the generated compound before it is saved (`point_subassemblies_to`), because v2027 refuses a model with a dangling reference; `RV_StandAlone.gtm`'s subassembly object was renamed `SubAssemblyExternal` like the other templates.
- Check valves: TAU is the promoted parameter `TimeConstant` of `CV_Template-GTC.gtc`, filled from the sheet's "Valve Lift Time". The cracking step is smoothed (`smooth_cracking_step`): the zero-flow point moves to 80 % of the first flow point's Δp (never upwards) and 8 points on a monotone Hermite S-curve are inserted; every supplier point from the first flow point on is kept, and the raw table is used for verification.
- One failing component no longer aborts the run: it is closed without saving, reported as `ERROR: …` in the results window and as `GENERAL ERROR` in the results workbook, and the run continues. A failed part handler (`make_safe_process` records it in `run.part_errors`) stops the save instead of leaving template values in a file named after the PDM. Δp/flow tables are checked before writing (`validate_flow_table`: equal length, finite, non-negative, flow strictly rising, Δp never falling).
- Fixed: endless wait when a simulation's `.out` lacks the success line (now 600 s limit, stops on `.err`, cancel works); documents left open (simulation off, error paths); errors in postprocessing and runs without a result file now produce a result; stale values and colours in existing result rows; WD pipe diameters were never written (chosen by part name instead of object name); the standalone inlet pipe was written to the closed `.gtc`; NaN, `-` and DN cells written to GT; a ball-valve standalone was driven with the angle instead of the fully open command (SV 0/1, PV/BV 0/100 %); WD hysteresis was never routed (object `Hysteresis-1`); WD volume unit ignored; progress total counted system folders.
- GUI (owner, 2026-12-11): one GT session per GUI instead of per run (`toolbox.gt_session.GTSessionCache`; reused while ports and version match and `app.version` answers; only documents are closed after a run). "Release GT licence" (next to Cancel) and closing the window close GT-ISE/GT-POST and free the single GTautomation licence, which a reused session otherwise holds. A "GT version" dropdown above the ISE port lists the installed `v20xx` folders under `%GTIHOME%` (default `gt_version`); a version change releases the session and re-imports `gtisoft` from that version's jar. A py4j mismatch (v2026 ships 0.10.9.7, the venv has 0.10.9.9) is logged as a warning, not blocked; untested against a running v2026.
- Tests: 2397 passed (`test_gt_session_reuse.py`, `test_gt_version_select.py`, `tests/test_cv_smoothing.py`, `test_run_robustness.py`, `test_data_correctness.py`, `test_template_evolution.py`, `test_subassembly_reference.py`, `test_gui_runner_output.py`). Not yet run against GT-SUITE for all component types.

**Write Results — sensors and pipes read without `Res-` parts (WP-10, 2026-12-08)**

Sensor values come from the `SN_<name>` node and the sensed part (inlet end of a pipe chosen by the flow sign, no interpolation); the pipe table reads BoL from `BoL_100` and Max from the time traces with the D-WR-5 hold rule; component `Res-<short>` blocks are found inside `.gtc`/`.gtsub` as `<instance>%Res-<short>`; missing sensors are warned, listed and make the run `partial`; new `[write_results]` keys `pipe_max_ignore_first_s`, `pipe_max_min_hold_s`. Details under Tab 3, "Extraction without GT-SUITE".

**Visualization tab (WP-11, 2026-12-08)**

New Tab 6: measurement data (`.mf4`/`.mdf`) next to GT results read from the `.glx` without a licence, filters, pairing, difference and export. Details under Tab 6. New pinned dependencies `matplotlib`, `asammdf`, `mplcursors`.

**Shared code instead of copies (WP-R1 to WP-R6, 2026-12-08, owner rulings D-RF-1 to D-RF-5 and Q-RF-1)**

Duplicated code moved into shared modules: one GUI run lifecycle (`gui/runner.TaskRunner`, Tk only on the main thread in every tab), one `.dat` parser (`toolbox/gt_dat.py`, read once per run), one GLX reader (`toolbox/glx_db.py`, with the case-list fallback for GLX files whose `tblsimulationcase` is empty), one unit and DN table (`toolbox/units.py`, `toolbox/gt_units.py`, `°C` as the only spelling), one GT-SUITE loader and session close (`toolbox/gt_session.py`, new setting `gt_version`), one file search (`toolbox/gt_files.py`) and one set of Excel fill-in helpers (`Population/sheet_helpers.py`, `Population/pressure.py`). Behaviour changes, each ruled: the pipe table maps diameters with the library's inner diameters over all its DN sizes (D-RF-2, Q-RF-1); a negative pressure drop is written as it is and listed in the process summary (D-RF-3); the HE and sensor worst-case margins are in `write_results/Pipeline/config.py` (D-RF-4); the Model Viewer selects in the toolbox accent blue (D-RF-5). The first-page `Fluid min density` / `Fluid min mass flow` labels now match the templates. Old import paths remain as re-exports. Register and details: `REFACTORING_PLAN.md`.

**Visualization — GT state names (2026-12-08)**

The Visualization tab lists the state machines of a GLX and the names of their states, read from the `.dat` and checked against the model stored in the GLX. Details under Tab 6, "GT states".

**External review fixes (2026-12-08)**

GLX cache folders are keyed by a hash of the resolved path, archive member, size, time and CRC (two GLX files with the same name no longer share a cache); Piping reads decimal dimensions, creates every listed sensor and asks for a missing file on the main thread; Component Creation extracts results only when the run simulated and deletes the previous results first; the Visualization difference converts or refuses units. Details under Tab 1, Tab 5 (YAML fields), Tab 6 and in `REFACTORING_PLAN.md`.

**Write Results — the 14 known gaps closed; run context (2026-12-08)**

One result interpreter for both backends (`result_interpreter.py`); no signal is dropped (pressure drops and coolant signals kept); `H2` and outlet species recognised; mixture cells filled as composition text with three decimals (format confirmed by the owner 2026-12-09); the time-series export reads the file its mode names; CSV headers carry units; Write Results loads GT-SUITE through the shared loader instead of a hardcoded `v2026`. Component Creation keeps its run state in a `RunContext` instead of module globals. The 14 expected failures are now passing tests; the suite runs 2240 passed, no expected failures. Not yet run against GT-SUITE. Details under Tab 1 ("Run state") and Tab 3 ("One result interpreter", "Time series", "Mixture cells"); register items in `write_results/DECISIONS_AND_WORK_PACKAGES.md`.

### 2026-11

**Write Results — identity, merge and dispatch (WP-2)**

The dedicated populators were unreachable: the merge dropped each block's metadata, the extractor never set `name_short`, and both populator type checks and the name-substring detectors assumed a naming scheme the component list no longer uses, so every component went to the generic populator. Metadata now survives the merge, identity and type come from the component list and the type decides the populator, the header lookups have one explicit contract, the source is a plain file name, the unit literals are the real characters, and feedback components are filled from `O.xlsx`. Lifecycle filtering (group A) and the `OPU`/`S`/`B` policy (group B) are deliberately unchanged and pinned by tests. Details under Tab 3, "Identity, merge and dispatch". Tests: `test_write_results_wp2.py`.

**Write Results — heater, compressor, heat exchanger and reactor covered end to end**

The four populators WP-2 made reachable were never exercised on a saved workbook. `run_pipeline()` now runs over a generated world with one component of each, templates carrying the real header text, and the saved files are read back (`test_write_results_families.py`; what is still wrong is pinned in `test_write_results_families_acceptance.py`). One crash this exposed is fixed: the heater GeneralInformation writer contained a corrupted line and raised `TypeError` for every heater. Still open and recorded in `write_results/DECISIONS_AND_WORK_PACKAGES.md` (I-15 to I-21): the heater and compressor still use their own 1.01325 bar offset, several real template headers are outside the shared header vocabulary so those columns stay empty, the HE writes config constants as project and revision, compressor coolant signals can be lost to a name collision, and no mixture cell is written for any family. Test count 923 passed, 29 expected failures.

**Write Results — pressure reference (WP-3)**

One 1.0 bar offset for every family, applied only to absolute pressure and never to a pressure drop; the pump, heater and compressor no longer subtract their own 1.01325, the generic populator now converts to gauge, the sensor no longer offsets a filter pressure drop or counts it as an inlet pressure; cells keep full precision and Excel number formats do the display rounding. Details under Tab 3, "Pressure reference". Tests: `test_write_results_wp3.py`. Test count 967 passed, 21 expected failures.

**Write Results — BoL and EoL files combined without overwriting (group A)**

Provisionally (proposed, not approved), two selected files no longer overwrite each other's cases: each contributes only its own lifecycle, mismatching cases are excluded and reported, state-of-charge cases keep their file's lifecycle, and block metadata the files disagree on is withheld and reported. Details under Tab 3, "Combining the BoL and EoL files". Tests: `test_write_results_lifecycle.py`; `Position Feedback` is investigated in `test_write_results_position_feedback.py` (decision D-WR-6 open, nothing changed). Test count 1015 passed, 21 expected failures.

**Write Results — units checked before writing, SoC rows gated, real GLX inspected**

A header's unit and the signal's unit are checked before a value is written (no conversion yet); the reactor reads the signal names of the current model; the HE writes the run's identity; state-of-charge rows are held back until the assignment is confirmed; the real results file was inspected (case names, signals, coverage, shutdown behaviour) and the findings are in the register (I-23 to I-31). The GT-POST close call used by the pipeline does not end the session it closes (I-27). Test count 1113 passed, 15 expected failures.

**Write Results — corrections after the owner's review (2026-11-02)**

The state-of-charge assignment has ONE definition (`Pipeline/soc.py`, undecided) that extraction, the case-label parser and the writers all follow, and the conflicting definitions are gone; `Position Feedback` is written as `unresolved` and reported instead of `No`; reactor signal aliases are four exact documented mappings and a collision of an old and a current name withholds the value and is reported; population problems reach the run through one report channel with a kind per reason. A GT-POST session that has opened a document is not ended by `close(force=True)` or `close_all(True)` (register I-27). Test count 1130 passed, 15 expected failures.

**Write Results — worker threads no longer call Tk**

`UiQueue` (`toolbox/progress.py`): workers post to a queue the main thread drains. Used by the progress reporter, the log handler and the Write Results result dialog; the Write Results form is read on the main thread. A `RunResult` names only files this run produced. Tested with a real hidden Tk window and real threads.

**Write Results — truthful run outcomes (WP-1)**

A run can no longer look complete when it is not. `run_pipeline()` returns a `RunResult` (`successful` or `partial`) for a run that reaches its end and raises the original exception, with the result attached, for a failed or cancelled one. Counts reconcile per category and include what a stopped run never reached. CSV exports are counted from what was written, per-file failures reach the outcome, the saved summary and the returned result agree, a pipe counts as written only if the saved pipe list holds a populated row for it, artifact paths are files that exist, a clean or cancelled run leaves no stale failure report, and the Write Results dialogs run on the Tk main thread. Details under Tab 3, "Run outcome". Tests: `test_write_results_outcomes.py`, `test_write_results_outcome_gaps.py`; the review that led to it, the decision register and the remaining work packages are in `write_results/DECISIONS_AND_WORK_PACKAGES.md`.

### 2026-10

**Component Creation — fractional sizes and the stale outlet document (fixed 2026-10)**

| Bug | Where | Fix |
|---|---|---|
| `DN2.4` → 2.0 mm and `DN6.5` → 6.0 mm: `int(float(...))` truncated a fractional nominal onto a table key. `OD6.5` resolved through the `OD6` bore the same way. | `_designation_to_mm()` | Only a whole-number size hits the table. A fractional `DN` falls through to its numeric reading (2.4, 6.5 mm); a fractional `OD` stays unresolved. |
| `process_pipe_outlet()` always queried the module-level `doc_gtm`, which is `None` on the first component and the previous component's GTM afterwards, so the GTC's own `Outlet_Pipe` kept its template default (the GTM pass was unaffected). | `process_pipe_outlet()` | `ProcessingContext.doc` carries the stage's own document (set in `creating_gtc_model()` and `process_gtm_model()`); the outlet reads `ctx.doc`. Other processors still read the module globals (replaced by `RunContext` on 2026-12-08, see Tab 1). |

**Piping Creation — the SolidWorks executable field is wired (2026-10)**

`connectToSW(exe)` attaches to a running SolidWorks via `GetActiveObject`; only if none is running does it launch the configured executable and poll up to 120 s for it to register. Any other COM error is raised rather than read as "not running". `run_build()` runs in its own COM apartment (`CoInitialize`/`CoUninitialize`), because each Build starts a fresh worker thread. After a fresh launch there is no active document, so Build stops with "open the assembly, then run again".


**Cleanup safety and startup (2026-10)**

| Change | Where | Note |
|---|---|---|
| Old-version files are deleted only after their replacement converted | `run_model_update()` / `_replacement_path()` | See Version Update. |
| Delete Files asks first: a confirmation lists the file count per extension, and exactly the confirmed files are deleted (no rescan) | `delete_tab.py` / `delete_files(files=...)` | The default extension selection is unchanged (all ticked, `.gtsub` included) pending the operator's decision on whether that is intended. |
| The GT-ISE gateway startup race is retried once after the port opens (a mitigation, not an ownership guarantee); a final failure now names a possible orphaned instance; session acquisition is cleaned up on failure (Component Creation and Piping) | `_start_ise()`, `run_model_generation()`, `HeadlessPipingAutomation.__init__` | See Tab 1, "Startup race on the GT-ISE gateway". |
| The GUI starts without `GTIHOME` | `glx_runner.py`, `orchestrator.py` | The GT-POST extractors, which need `GTIHOME` at import time, are imported where they are used. `run_pipeline()` now puts `gtsuite.jar` on `sys.path` itself before its first vendor import (the extractor import used to do it). Write Results still requires `GTIHOME` when run; the other tabs no longer do. |

**Real-output snapshots — comparison tooling (2026-10)**

`toolbox/model_snapshot.py` compares what a generated model *means*, not its bytes, so the component-creation refactor can be checked against real output. A `.gtc`/`.gtm` is XML; the comparator drops the debug header comment (time stamp, host, licence server) and embedded images (`compound_icons`, `image_section`), masks `comment` dates, renames UUIDs by first appearance (a regenerated id compares equal, a changed reference structure does not), compares numbers with a relative tolerance (default 1e-9), and matches children by tag and key (`name`, `a_id`, `id`, `t_id`, `file`), so reordering is not a difference. The GTC copy embedded in a GTM (`on_the_fly_gtc`, base64) is decoded and compared as a model like any other, matched by its `file` attribute; only the session `id` on the embedded root is masked. An incomplete capture is never a MATCH: a missing directory or a baseline without models cannot be compared (exit 2), and a model missing from the new capture, an extra generated model, or a `results.json`/`manifest.json` on one side only is reported as a difference (exit 1). Checked on a real 5.5 MB GTC: a header/date-only change matches (0.4 s) and a single changed value is reported with its path. **Baseline captured (2026-10, models only).** `tests/snapshots/baseline_2026-10/` holds the `.gtc`/`.gtm` of Ari `2412`, Buerkert `007.001.0042` and Hylok `2248`, generated with GT-SUITE 2026 into a scratch sandbox (the real database is never written), with a `manifest.json` of the inputs; `tests/snapshots/README.md` has the re-capture procedure and `tests/snapshots/capture/` the scripts. Two generations of the same inputs compare MATCH once the real noise is masked: machine paths (masked up to the `NN_Name` layout anchor, plus `--mask` regexes), comment dates, the session `id` on the root of each embedded GTC, and float representation inside `|`-separated tables. Object ids are stable between runs. Mutating a value or removing an object in a real model is caught. **Limits:** the simulation was not run, so there is no `results.json`, and a change affecting only simulated or verified numbers would pass. Compared with the models already in the database (informational), Ari `2412` matches exactly, while Hylok `2248` differs in one `CheckValve` value (`a_id=977733`, `TAU`, the valve lift time: 0.1 regenerated, 0.001 in the existing file, 0.01 in the template). The regenerated 0.1 is what the sheet says (`Valve Lift Time = 0.1 s`, mapped to `TAU` by `MappingCV`) and what nearly every other check valve model carries. Only `2248` and `2249` hold 0.001, both saved in the same minute (2026-09-11 12:32, after the workbook's last edit at 12:11), which looks like a batch edit made after generation. **Regenerating those two with overwrite would silently revert it, so preserve the existing models until the responsible engineer confirms the intended value.** The snapshot baseline records workbook-derived behaviour (what the generator produces from the current workbooks), not approval of the existing models' differing settings.

**Progress reporting from worker threads (2026-10, revised 2026-11-02).** `ProgressReporter.update()` still raises `OperationCancelled` on the worker thread, but the widget updates (and `update_idletasks()`) run on the Tk thread: directly when called there, otherwise posted to the app's `UiQueue` (before 2026-11-02 queued with `root.after(0, ...)` from the worker, which is a Tk call from a non-Tk thread; that path remains the fallback when no queue is given). The Write Results tab no longer reads widgets or shows dialogs from its worker; the other tabs still do (see Open items).


### 2026-09

**Component Creation — the report is complete and consistent (fixed 2026-09-11)**

An end-to-end check of the post-simulation path after the `FlowPDropSimple`
move found three reporting gaps, none specific to it but two newly reachable:

| Gap | Where | Fix |
|---|---|---|
| `relative_error` never assigned when `resolve_comparison()` returned `None` — the `create_excel()` call raised `UnboundLocalError`, swallowed upstream as `Extraction error`, and the component vanished from sheet and popup alike. Newly reachable: a KV filter whose write produced no `ploss_data` now returns `None` there by design. | `process_glx_file()` | `relative_error = None` before the branch, so "no comparison" reaches both as **NOT VERIFIED** |
| A `.err` simulation was painted red in the sheet but never pushed to the popup — `save_result()` was only called from `process_glx_file()`, which the `.err` branch never reaches. | `extracting_data()` | `save_result(..., GENERAL_ERROR)` alongside the `create_excel()` call; `GENERAL_ERROR` is now a constant shared with `create_excel()` |
| The popup rendered `r.get("error") or r.get("status")`, so a genuine `0.0 %` fell through to a missing `status` and showed as blank — the best possible outcome displayed as if nothing had been measured. | `gui/app.py` `show_result_window()` | explicit `is not None` |

Pinned by `TestProcessGlxFileIntegration` (no-comparison and FT_KV-without-`ploss_data` cases) and `TestSimulationErrorReachesThePopup` (sheet and popup agree on GENERAL ERROR).

**What the report compares, per component type — worth keeping straight.** Every sheet's third column is headed `Kvs Relative Error [%]`, and every popup row is one number under `Result`, but the number means different things:

| Component | Comparison | The number is |
|---|---|---|
| `PV`, `SV`, `BV`, `PCV` | `calculate_KVs_Value()` | |Q_sim − Kvs| / Kvs at the imposed 1 bar, unsigned |
| `F`, `FT` (Δp/flow sheet), `CV` | `calculate_KVs_from_pressure_loss()` | deviation of the simulated point from the `Q = Kv·√Δp` fit through the supplier curve, unsigned |
| `H`, `FT` (lift/Kv sheet) | `calculate_dp_deviation()` | **(Δp_sim − 1 bar) / 1 bar, signed** — positive = model more restrictive than the sheet's Kv. Expect a few tenths of a percent either way, from `RHOREF` (998 for `H`, 1000 for `FT_KV`) against water at 20 °C |

The header is written once, when a sheet is first created, so renaming the constant would not relabel existing sheets; it is left as is and the meaning documented here instead.

**Component Creation — hand valves move to `FlowPDropSimple` too**

Hours after the KV filters, `H_Template-GTC.gtc` was rebuilt the same way: the
`Cd-Table` (`FlowCoefficient`) + `Cd-Table_values` (`XYTable`) pair dropped for
a single `CD-Simple` (`FlowPDropSimple`), plus a `Res` (`RLTCreator`), and the
`SignalGenerator-1` and `ActuatorConn` parts removed. The Cd/XYTable route now
has no users at all.

For a hand valve the stake is higher than for a filter, because a hand valve
*can* sit part-open and `FlowPDropSimple` is a single operating point. It costs
nothing in practice: the removed parts were what could have indexed a lift
axis, and every hand-valve sheet in the database is two rows. What it buys is
the same thing it bought the filters — `FlowCoefficient` weighs the Kv against
a `VREFDIA` it can contradict, and that contradiction is what put Landefeld's
valves at 5767 %, 352 % and 218 %.

| Change | Where | Why |
|---|---|---|
| Three predicates collapse to one | `is_kv_driven()`; `uses_cd_table()` and `uses_flow_pdrop_simple()` deleted | Both templates now carry the same object, so the distinction has no referent. It selects the object, the mapping row and the excitation. |
| Cd write branch deleted | `process_pressure_loss_conn()` | `USER1`/`USER2` and the `VREFDIA` write go with it. `H` returns `{"VOLREF": [kv]}` like a filter. |
| Blanket `No Unit` rule deleted | `call_variable_mapping()` | It existed only to stop XY-table ordinates being scaled twice. Removed outright rather than narrowed — it also stripped the `mm` off `"Reference Diameter"`, which needed a re-application at the write site to stay harmless. |
| Rename helper made singular | `rename_reference_object(sheet_name, template_name, base)`; `CD_TABLE_OBJECTS` deleted | One object, one call. `CD-Simple` → `CD-Simple_<PDM>`. |
| Test file renamed | `tests/test_cd_table_rename.py` → `tests/test_reference_object_rename.py` | The old name no longer describes anything in the codebase. |

`calculate_KVs_direct()` still has no callers and is still kept and covered.
`MappingH`'s `ValveReferenceDia` row joins `MappingFilter`'s as dead for the
pressure-loss write; both are left in the workbook.

Every component under `04_Valves/7_HandValves` was built from the old template
and must be regenerated — 18 of them, plus the two KV filters from the earlier
change.

**Component Creation — KV filters move to `FlowPDropSimple`**

An `FT_KV` filter no longer shares the hand valve's write path. Its template
dropped the `Cd-Table` (`FlowCoefficient`) + `Cd-Table_values` (`XYTable`)
pair for a single `FlowPDropSimple` object named `CD-Simple`, and the fully
open Kv goes to its `VOLREF`.

The reason is `VREFDIA`. `FlowCoefficient` reads the Kv against a valve
reference diameter, so a Kv the bore cannot pass has no consistent solution —
the mechanism behind Landefeld's 5767 %. `FlowPDropSimple` has no reference
diameter: it derives the orifice area from `VOLREF` / `DPREF` / `RHOREF`. A
filter has no lift either, so its curve legitimately collapses to one number.

| Change | Where | Why |
|---|---|---|
| Predicate split into three | `uses_cd_table()` (`H` only), `uses_flow_pdrop_simple()` (new), `is_kv_driven()` (new) | `H` and `FT_KV` wrote different objects and shared only the excitation. Collapsed back to `is_kv_driven()` alone hours later, when `H` moved to the same object — see the entry above. |
| New write branch | `process_pressure_loss_conn()` | `VOLREF` in `m^3/h`; no `VREFDIA`, no `USER1`/`USER2`. `DPREF`/`RHOREF` stay with the template — for a Kv they are always 1 bar and 1000 kg/m³. |
| One Kv resolver for both stages | `resolve_reference_kv()` (was `resolve_hand_valve_kv()`) | The value written to `VOLREF` and the value imposed on the standalone inlet now come from one function and one unit constant, so they cannot drift. |
| Rename generalised | `rename_reference_objects(sheet_name, objects)` (was `rename_cd_table_objects()`) | Same PDM-unique-name reasoning, driven by `CD_TABLE_OBJECTS` or `FLOW_PDROP_SIMPLE_OBJECTS`. Made singular again once `H` moved and only one object was left. |
| Comparison keyed on the template | `resolve_comparison(short_name, ploss_data, short_name_resolved)`, threaded through `extracting_data()` and `process_glx_file()` | It used to sniff a `USER2` key out of `ploss_data`; that key is no longer written. An FT_KV with no `ploss_data` is now NOT VERIFIED rather than falling through to the Δp/flow fit. |
| Multi-point Kv tables warn | `warn_if_curve_is_discarded()` | `FlowPDropSimple` is one operating point. Every sheet today is two rows; one that grows a curve should not lose it silently. |
| Object-library listing on a miss | `report_object_library()` | The lookup keys come from the template file, so a miss means the template moved on without the code. One readable log line instead of a bare `None`. |
| No Unit rule narrowed to `H` | `call_variable_mapping()` | A KV filter's mapped values keep the sheet's units. Reaches the geometry: `PipeInletDia`/`PipeOutletDia` now arrive as `mm` rather than bare numbers. Deleted outright hours later with the `H` move. |
| RLT labels unified | `FT_Template-GTC.gtc`, `FT_KV_Template-GTC.gtc` | The filter templates' `Res` (`RLTCreator`) said `PressureLoss_bar` where `H` said `PressureDrop_bar`. One name now, so a single lookup can serve all three. |

`05_Filter/Ari/1990` and `05_Filter/Herose/2065` were built from the old
template and must be regenerated: their `.gtc` has no `FlowPDropSimple` to
write into.

The verification is honest about what it is: with the orifice sized from
`VOLREF` at 1 bar, imposing `VOLREF` and reading 1 bar back is near
tautological. It confirms the write and the solve. Nothing checks that the Kv
is physically deliverable, by decision — `FlowPDropSimple` cannot produce the
nonsense the old object did.

Covered by `tests/test_filter_kv.py` (55 tests) and the FT_KV cases in
`tests/test_reference_object_rename.py`.

**Component Creation — port sizes given as G threads**

Supplier sheets used to name the port size only as `DNxx`. They now also use
G threads (ISO 228 Whitworth pipe thread), so `convert_dn_to_mm()` was
extended. A G size is mapped to its **DN equivalent** and then resolved
through `DN_TO_MM`, so `G 1/2"` and `DN15` can never disagree about a port.

| G size | DN | mm (DIN 2448 bore) |
|---|---|---|
| `G 1/8"` | DN6 | 6 |
| `G 1/4"` | DN8 | 8 |
| `G 3/8"` | DN10 | 13.6 |
| `G 1/2"` | DN15 | 17.3 |
| `G 3/4"` | DN20 | 22.3 |
| `G 1"` | DN25 | 28.5 |
| `G 1 1/4"` | DN32 | 37.2 |
| `G 1 1/2"` | DN40 | 43.1 |
| `G 2"` | DN50 | 54.5 |
| `G 2 1/2"` | DN65 | 70.3 |
| `G 3"` | DN80 | 82.5 |
| `G 4"` | DN100 | 107.1 |

Note the mm column is the **DIN 2448 inner diameter**, not the nominal size:
`G 1/2"` yields **17.3 mm**, not 15 mm. This was a deliberate choice — the G/DN
table asserts the two are the same port, and using the nominal 15 mm would make
the two spellings produce different diameters, a ~33% flow-area difference that
shifts every Kv fit. (`DN2`/`DN6` in `DN_TO_MM` are nominal rather than DIN
bores, so the small sizes agree with the nominal reading anyway.)

| Change | Where | Effect |
|---|---|---|
| G threads accepted | `G_INCH_TO_DN`, `_g_thread_inches()`, `_designation_to_mm()` (new) | `G1/2`, `G 3/4`, `G1`, `G 1 1/2`, `G1-1/2`, `G½`, `G1½`, trailing inch marks, lower case. Unknown sizes (`G 5"`, `G7/16`) return `None` with a warning rather than an interpolated diameter. |
| Two-value cells resolve when they agree | `convert_dn_to_mm()` | The workbooks contain `G 3/4 G3/4` (8x) and `G3/8 G1/2` (8x), plus `DN20/DN25` (12x). `/` is both a fraction bar and a value separator, so cells are **matched** rather than split. Agreeing pairs now resolve (`G 3/4 G3/4` -> 22.3, previously `None`); differing pairs stay `None` but the warning names both sizes. |
| Unit handling covers G | `is_size_designation()` (new), used by `call_variable_mapping()` | A size designation carries no unit. The old check was `startswith("DN")`, so a `G1/2` cell would have fallen through and been assigned a unit. |
| `DN8` left out of `DN_TO_MM` on purpose | — | It occurs 8x in supplier data and `G 1/4"` maps to it. The numeric fallback already gives 8.0 mm; adding the DIN 2448 bore (~9.5 mm) would silently change those cells. Pinned by a test so adding it stays a conscious change. |

Covered by `tests/test_diameter_parsing.py` (99 tests): the G/DN equivalence,
every spelling found in the real workbooks, all 18 existing `DN_TO_MM` results
as a regression guard, and `is_size_designation()`. Five mutations were checked
(remapped G size, dual-value guard removed, fraction expansion off,
`is_size_designation` stubbed, mixed-number handling disabled) - each fails the
suite.


**Component Creation — port sizes given as OD tube sizes**

The threaded half of the port-size definition names the **tube's outer
diameter**, not a nominal size: `OD6` is "Tube 6 x 1.5, EN 10216-5 /
EN ISO 1127 D4-T4". `convert_dn_to_mm()` understood only `DN` and `G`, so
these cells returned `None` with a warning and the pipe diameter was never
set. `OD_TO_MM` adds them, resolving each to the **bore**:

| OD size | Tube | Bore (mm) |
|---|---|---|
| `OD6` | 6 x 1.5 | 3.0 |
| `OD8` | 8 x 1.5 | 5.0 |
| `OD10` | 10 x 2 | 6.0 |
| `OD12` | 12 x 2 | 8.0 |
| `OD15` | 15 x 2 | 11.0 |
| `OD18` | 18 x 2 | 14.0 |
| `OD22` | 22 x 2 | 18.0 |
| `OD28` | 28 x 2.5 | 23.0 |
| ~~`OD32`~~ | 32 x 2 | 28.0 |
| ~~`OD42`~~ | 42 x 2 | 38.0 |

Resolving to the bore rather than the designation's own number is the whole
point: `OD6` as 6.0 mm would overstate the flow area **4x**. The bores are
transcribed from the definition, not computed — the wall thickness does not
follow from the nominal size (1.5 mm up to `OD8`, 2 mm to `OD22`, 2.5 mm at
`OD28`).

The definition's flanged half was checked against `DN_TO_MM` and agrees on
every size it names (`DN20`…`DN300`, each the same `OD - 2 x wall` rule —
`DN20` = 26.9 x 2.30 = 22.3 mm). `DN2`/`DN6`/`DN10`/`DN15`/`DN175` are **not**
in the definition; they stay because supplier sheets use them and because
`G 1/8"`/`G 3/8"`/`G 1/2"` map onto them.

| Change | Where | Effect |
|---|---|---|
| OD sizes accepted | `OD_TO_MM`, the `OD` branch of `_designation_to_mm()`, an `OD` alternative in `_DESIGNATION_RE` | `OD6`, `OD 12`, `OD-22`, `OD12.0`, `OD12,0`, lower case, and two-value cells on the existing "resolve only when they agree" rule |
| **No** numeric fallback for an unlisted OD | `_designation_to_mm()` | `DN8` falls back to reading the nominal as mm; `OD35` must not — that fallback would pass an outer diameter off as a bore, the one mistake this table exists to prevent. Unlisted sizes return `None` and warn `No bore listed for tube size`. |
| Withdrawn sizes still resolve, loudly | `OD_WITHDRAWN` | `OD32`/`OD42` are struck from the definition. They resolve to their bore and print `struck from the port-size definition`: a withdrawn size in a sheet is a data problem, and `None` would leave the model with no diameter at all. Flip them to a hard reject by moving them out of `OD_TO_MM`. |
| Word boundary on the OD pattern | `_DESIGNATION_RE` | `\bOD` — without it, `re.IGNORECASE` + `findall` reads the `od 12` inside `"Rod 12"` as `OD12` → 8.0 mm. `DN`/`G` are left unbounded, exactly as before. |
| Unit handling covers OD | `is_size_designation()` | An OD cell carries no unit either, so it must be tagged `No Unit` rather than have a unit read next to it. |

**Sheets this changes.** `04_Valves/4_CheckValve/Hylok/CV_Hylok.xlsx` is the
only workbook using the spelling today, in the `Nennweite` row that
`PipeInletDia`/`PipeOutletDia` fall back to: sheets `2248` and `2093` hold
`OD6` (now 3.0 mm), `2247` and `2249` hold `OD12` (now 8.0 mm). Previously
both got no diameter at all.

⚠ **Open — the `Reference Diameter` row on these sheets holds the tube OD.**
`VREFDIA` is the Cd reference diameter (`A_eff = Cd · π/4 · VREFDIA²`), i.e. the
valve seat, so it is *expected* to sit **below** the port bore — an audit of all
259 sheets carrying both rows found 229 like that, which is normal. What is not
normal is a reference diameter **wider** than the bore, and all four `CV_Hylok`
OD sheets are exactly that, because the row repeats the tube's outer diameter:

| Sheet | `Nennweite` | Bore | `Reference Diameter` | Its own flow-area row implies |
|---|---|---|---|---|
| `2248` | `OD6` | 3.0 mm | 6 mm | 6.00 mm |
| `2093` | `OD6` | 3.0 mm | 10 mm | 10.00 mm |
| `2247`, `2249` | `OD12` | 8.0 mm | 12 mm | 12.00 mm |

Each sheet is internally consistent with its own reference diameter — the
`Strömungsquerschnitt` row is π/4·ref² — so the OD designation and everything
derived from it disagree as a block. `2093` additionally contradicts *itself*:
`OD6` against a 10 mm reference diameter, where `OD10` would give a 6.0 mm bore
and a 10 mm tube OD. It reads as an `OD10` valve labelled `OD6`. The code now
follows the definition; which of the two rows is wrong is a supplier-data
decision. See the database-wide list in **Open items**.

Covered by `tests/test_diameter_parsing.py` (194 tests): the definition
transcribed as `designation, tube OD, wall, bore` and each row checked twice
(that `bore = OD - 2 x wall`, and that the parser returns that bore), that an
OD never resolves to its own outer diameter, `OD12` vs a bare `DN12` staying
distinct, the missing numeric fallback, both withdrawn sizes warning while
current ones stay silent, the `"Rod 12"` false positive, and the OD spellings
in `CV_Hylok`. Five mutations were checked (OD falling back to the nominal,
the word boundary dropped, withdrawn sizes silent, a bore mistyped as its OD,
the OD alternative removed) — each fails the suite.


**Component Creation — ball-valve sheets label the Cd table by angle**

A PV/SV realized as a ball valve replaces `Max. valve lift` with
`Max. valve angle` *and* labels the Cd table's abscissa `Valve angle` instead
of `Valve Lift`. Only the first substitution was understood; the second lost
the `THETA` breakpoints while still writing `CD11`/`CD22`, leaving the Cd curve
indexed on the template's default angles. Surfaced on the first switch valve to
take this path (Gemüe SV `2297`).

| Change | Where | Effect |
|---|---|---|
| Both spellings map to `THETA` | `MappingValve` row `ValveAngleCoefficient` (workbook, **not** code) | `Valve Lift,Valve angle,Forward CD,Reverse CD` → `THETA,THETA,CD11,CD22`. Uses the existing pairwise zip: a label absent from the sheet is skipped, so whichever spelling is present fills the key. Norgren PV `007.001.0156` (degrees under the old `Valve Lift` label) is unaffected — verified, still 19 points. |

Covered by `tests/test_ball_valve.py` (37 tests): angle-sheet → BV template
routing for both PV and SV, detection agreeing with routing, both abscissa
spellings resolving `THETA`, columns staying index-aligned, an unknown spelling
still yielding no `THETA` (so the tests are not vacuous), the skip-and-continue
mechanism itself, and `process_ball_valve()`'s writes including the PDM rename
that `calculate_KVs_Value()` depends on. Six mutations checked, all six fail
the suite — including reverting the mapping row in the fixture.

**Follow-on, same day — the `Gain` equation now reads the sheet's angle.** The
four ball-valve equations ended in a literal `90` while `process_ball_valve()`
wrote the sheet's own `"Max. valve angle"` to `THRANG`; a new
`resolve_ball_valve_angle()` reads that row for the equation too, falling back
to 90 when a sheet resolves no `ValveAngle` (genuine standalone `BV`). A no-op
for every component in the database — all of them are 90 — and formatted with
`:g` so integral angles still render as `=open*90`. `process_switch()`'s
matching literal `90` was replaced in the same way, so the ball-valve travel
rate is `angle / time` — the rate and the commanded angle have to describe the
same valve. Seventeen tests added; seven mutations checked, all caught.

**Component Creation — "Only new PDM numbers" build mode**

The "General" radio group gained a third exclusive option. The database has
two generations of PDM number, and this builds only the current one.

| Change | Where | Effect |
|---|---|---|
| Third radio | `ComponentTab._OVERWRITE_MODES` (new class attribute) | `StringVar` over a label/value table instead of the old two-way `BooleanVar`; the value reaches `run_model_generation()` verbatim. Default unchanged (Overwrite ALL). |
| Scope vs overwrite split | `in_overwrite_scope()`, `overwrites_existing()`, `is_new_pdm()` (new) | `"new"` narrows *which* sheets are built and still overwrites the ones it does — two questions, two functions, so they cannot be conflated. |
| Save sites unified | `creating_gtc_model()`, `process_gtm_model()`, `creating_model_sequence()` | All three ask `overwrites_existing()`; an unknown mode now behaves like "only missing" instead of writing nothing. |
| Sheet filtering extracted | `sheets_to_build()` (new) | Applies both filters in workbook order with a logged reason per skip. Extracted because a filter inlined in `creating_model_sequence()` cannot be tested without GT-SUITE — the gap that let the keyword bug survive. |

Covered by `tests/test_overwrite_modes.py` (62 tests): the dot rule against
real sheet names from both generations, which modes overwrite, scope and
overwrite as independent questions, both filters together including workbook
order and the skip reasons, and four tests that the tab's modes, labels and
default agree with the core's. Ten mutations checked, all ten fail the suite —
including the two that delete a filter from the loop, which the pre-extraction
suite could not see.

**Component Creation — per-component Cd table names**

Both Cd templates name their objects `Cd-Table` / `Cd-Table_values`, so every
generated component carried the same names. `rename_cd_table_object()` (new)
renames the FlowCoefficient to `Cd-Table_<PDM>` as the last step of the Cd
write, for hand valves and KV filters alike.

Only that object is renamed: GT re-points references itself, so `PLOSSREF`
follows and `FLOWCOEF` keeps naming `Cd-Table_values`, which is unchanged.
That is safe because external sub-assemblies keep their own object namespace -
importing two hand valves into one GTM left the parent's object library
untouched at 10 entries, with the sub-assemblies as templates `H_2412` /
`H_2429`. Verified end to end against real GT for an H and an FT_KV component.

Covered by `tests/test_cd_table_rename.py` (14 tests; the file is now
`tests/test_reference_object_rename.py`): the rename itself,
lookups following the new name, the values table keeping its own, dotted PDMs
verbatim, a missing or un-renameable object logged rather than raised, both
component types through the write path, the values still landing (the ordering
constraint), and the Δp/flow route left alone. Five mutations checked.

**Component Creation — KV filters verified by imposed flow too**

`FT_KV_StandAlone.gtm` gained a `BoundaryFlow` inlet (same shape as the hand
valve's: part `Inlet`, object `Inlet`, `FLOW` active in `m^3/h`), so filters
with a lift/Kv sheet are now verified the same way hand valves are.

| Change | Where | Effect |
|---|---|---|
| One predicate for "Kv-driven" | `process_boundary_flow()` guard | `if not uses_cd_table(ctx)` replaces `if ctx.short_name != "H"` - true for H always and for an FT with a lift/Kv sheet. |
| Comparison follows | `resolve_comparison()` | FT + `USER2` -> `calculate_dp_deviation` instead of `calculate_KVs_direct`. |

A classic `FT` is untouched twice over: its `BoundaryPressure` inlet's object
is not named `Inlet`, so the dispatcher never reaches the flow write, and with
no `USER2` in ploss_data it still routes to the Δp/flow fit. Code only - the
template was adopted separately.

Nothing routes to `calculate_KVs_direct()` after this. It is kept and kept
covered, since it is the right comparison for a pressure-imposing standalone.

**Component Creation — SV ball-valve signal driven by a constant angle**

`2_SwitchValves/BV_StandAlone.gtm` had its opening-time tables deleted and now
drives the valve from a constant written into the SignalGenerator's `NAMXYT`,
which is a "Constant or Dependency Reference Object" and accepts either an
object name or a number.

| Change | Where | Effect |
|---|---|---|
| Branch on the model | `has_opening_time_tables()` (new) | Tables present -> the NC/NO table name as before; absent -> the full-stroke angle as a number. `SGNLTYPE` is *not* the discriminator: both styles report `constant_or_reference`. |
| Constant angle | `process_signal_generator()` | Writes `resolve_ball_valve_angle(ctx)` - the sheet's "Max. valve angle", falling back to 90. |

Only the `.gtm` template changed; the GTC and `process_math_equation()` are
untouched. Covered by `TestSignalGeneratorConstant` in
`tests/test_valve_logic.py` plus the updated table-driven class, including a
regression guard that a template which still has its tables keeps using them.
Five mutations checked, all five fail the suite.

**Component Creation — hand valves verified by imposed flow**

The hand-valve check compared the simulated flow at 1 bar against the sheet's
Kv. Substituting a valve's own law `Q = Kv*sqrt(dp)` into that comparison
cancels the Kv entirely and leaves `|1 - sqrt(dp)|` — so the number measured
only how far the valve's own pressure drop landed from 1 bar, not whether the
Kv was right. The standalone imposes 1 bar across the whole assembly and the
valve gets only the share its resistance commands, so the error grew with Kv
relative to line size: inverting the 2026-09 run gives 0.909 bar behind the
"good" 4.7 % and 0.016 bar behind the "bad" 87.2 %.

The standalone template now has a `BoundaryFlow` inlet, so it runs the other
way round: impose the Kv as a flow, measure the drop it produces across the
valve, and that must be 1 bar.

| Change | Where | Effect |
|---|---|---|
| Impose the Kv | `process_boundary_flow()` (new), dispatched on object name `Inlet` | Writes the fully-open Kv to the inlet's `FLOW` attribute in `m^3/h`. `COMP` is the fluid Composition, not a flow rate. |
| Kv reaches the GTM stage | `ctx.ploss_data` in `process_gtm_model()` | Same pattern as the existing `ctx.gtc_file`; falls back to re-reading the sheet. |
| New comparison | `calculate_dp_deviation()` (new), `prefix_comparison["H"]` | `((dp - 1 bar) / 1 bar) * 100`, signed. Reads `Average Pressure Drop Between Adjacent Volumes` across the valve part, so the pipes no longer enter the number. |
| Result-part lookup | `find_result_part()` (new) | Tries `PDM`, `PDM!PDM`, `*!PDM`. On a real GLX the part is flat `2412` and `2412!2412` matches nothing — the form every other comparison assumes. |
| Signed errors coloured by magnitude | `create_excel()` | First comparison that can return a negative; a bare `> 5` rendered -22 % as a clean pass. |

Every GT detail was read from the live session before it was written: the
`Inlet` part's template is `BoundaryFlow`, `FLOW` is "Volumetric Flow Rate" in
`m^3/h` and is the active radio, `COMP` holds `'Water'`, `'m^3/h'` is a valid
unit name, and the GLX part naming and plot name came off
`Ari/2412/01_Standalone/H_2412.glx` — whose 1.0729 bar is the +7.29 % case
pinned in the tests.

`FT_KV` filters keep `calculate_KVs_direct()`: they share the Cd/XYTable write
but their standalone still imposes pressure. Converting them needs
`FT_KV_StandAlone.gtm` changed to a `BoundaryFlow` inlet first.

Covered by `tests/test_hand_valve_dp.py` (37 tests): the `FLOW` write with its
unit and list form, `COMP` left alone, the fully-open Kv, the ploss_data ->
sheet fallback, the `short_name` guard, the part-name fallback chain and its
order, the signed deviation including negatives and unit conversion, every
NOT VERIFIED path, and that the colouring uses magnitude.

**Component Creation — supplier units in the pressure-loss fit**

The reported symptom was "the error explodes every time it extrapolates". The
cause was one line in `calculate_KVs_from_pressure_loss()`: `dp_val / 1000.0`
with an `# assume mbar` comment. 88 of the 91 `F`/`FT`/`CV` sheets are mbar,
two are `Pa` and one is `bar`; for those the Δp axis was 100x / 1000x off,
which mis-scaled `k` by √s **and** pushed the simulated Δp outside the fitted
range — the exploding error and the extrapolation warning were two faces of
the same mistake. Extrapolation itself is harmless with the exponent pinned
at 0.5.

| Change | Where | Effect |
|---|---|---|
| Δp unit read from the sheet | `resolve_excel_dp_unit()` (new) | The Excel label comes from the mapping row the write used, paired by GT key (`DP_GT_KEYS`), not by position. |
| Conversion centralised | `convert_pressure_to_bar()` (existing) | Handles mbar/bar/Pa already. An unknown unit now reports NOT VERIFIED instead of a guessed number; a missing unit cell still falls back to mbar with a warning. |
| Mapping-sheet selection extracted | `mapping_sheet_for()` (new) | Shared by the write and the unit read-back, so they cannot diverge. |

Measured on the real workbooks: k 2706.9 → 27069.4 and 2636.6 → 26365.9 (Pa),
15791.96 → 499.39 (bar), mbar unchanged to four decimals. The three affected
components will report different — correct — errors on their next run.

**The flow column had the same bug** and it was the bigger one: no conversion
at all, so `L/min` (10 sheets) read as m3/h reported 94.0 % on components that
were fine, and `L/h` (1 sheet) 99.9 %. That was the 80-100 % cluster in the QA
sheet, matched sheet by sheet against the reported numbers.
`convert_flow_to_m3h()` gained L/min and L/h; `resolve_excel_dp_unit()` became
`resolve_excel_column_unit(..., gt_keys, default)` and is called once per
column. Thirteen components in total will report corrected errors next run.

`np.mean()` over the simulated traces, flagged as a possible second cause, is
**not** one: the standalone runs are steady-state, so it equals `values[0]`.
Left as-is and recorded.

Covered by `tests/test_pressure_loss_fit.py` (30 tests), whose central
property is unit-independence: one physical curve written in any combination
of those units must produce the same fit and the same error — including the
sheets that carry both bugs at once. Plus the NOT VERIFIED paths for an
unknown unit in either column, the no-op guards for m3/h and mbar, `CV`'s own
GT keys, the converter factors, and two tests that extrapolating a correct
component reports ~0 % error — the fact that makes an exploding error while
extrapolating a reliable unit-scale symptom. Ten mutations checked, all ten
fail the suite.

**Component Creation — the non-data sheet list never fully worked**

`creating_model_sequence()`'s inline `invalid_keywords` list had three entries
written without commas between them, so Python concatenated the literals into
one unmatchable `'DataExstractedDataUebersicht'`; and those same three were
capitalised while the sheet name is lower-cased before comparison, so they
could not have matched even with the commas. Two mistakes, each of which
would have been enough on its own, and neither raising anything.

| Change | Where | Effect |
|---|---|---|
| Keyword list fixed and lifted out | `NON_DATA_SHEET_KEYWORDS` (new, module level) | One entry per line, all lower-case, all comma-terminated. |
| Predicate extracted | `is_data_sheet()` (new) | The call site in `creating_model_sequence()` is one line. Extraction is what makes it testable at all — that function needs a live GT-SUITE session to reach, which is why the bug survived. |

Effect on the database: old and new behaviour diffed across all 387 reachable
sheets, **4 change status** — `DATA` and `Uebersicht` (`5_SafetyValve/Ari`),
`Uebersicht` (`5_SafetyValve/Niezgodka`), `DataExstracted_RITAG`
(`4_CheckValve/RITAG`). Each had been built as a component on every run, with
a `NOT VERIFIED` row in the QA sheet. Those artifacts are still on disk.

Covered by `tests/test_sheet_selection.py` (44 tests): every known exception
against the real sheet name it exists for, case and whitespace handling, a
direct guard that no keyword is capitalised (the second defect), the three
formerly-concatenated names (the first), all nine real PDM sheet spellings
still counting as data, the six non-numeric names that are still built by
design, and the substring consequence — `"data"` is broad enough that a sheet
named `003.020.0024_data` would be skipped, pinned so that is a choice rather
than a surprise.

**Component Creation — filters accept a lift/Kv sheet (`FT_KV`)**

Supplier data for a filter can now arrive in either of two shapes, and the
shape selects the templates, the write and the comparison.

| Change | Where | Effect |
|---|---|---|
| Data-shape detector | `sheet_has_kv_table()` (new) | True when a `"Valve lift in fraction"` table *and* a Kv table both resolve. The single source for all three decisions below, so routing and writing cannot disagree. |
| Template routing | `resolve_short_name()` | `FT` → `"FT_KV"` for a lift/Kv sheet, so `find_templates()` opens `FT_KV_Template-GTC.gtc` / `FT_KV_StandAlone.gtm`. Identity stays `FT` — files remain `FT_<PDM>`. |
| Cd path generalised | `uses_cd_table()` (new), used in `process_pressure_loss_conn()` ×3 and `call_variable_mapping()` | The three `ctx.short_name == "H"` tests (object, mapping, write) and the `No Unit` rule now serve `H` **and** an `FT` with a Kv sheet. The mapping-*sheet* selection is untouched: `FT` still reads `MappingFilter`. |
| Comparison routing | `resolve_comparison()` (new) | `calculate_KVs_direct` when `ploss_data` carries `USER2` (only the Cd write produces it), otherwise the `prefix_comparison` default. No new arguments threaded through `extracting_data()`. |
| Mapping rows | `MappingFilter` (workbook, **not** code) | `ValveFlowRate` = `Valve lift in fraction,KV,Kv` → `USER1,USER2,USER2` — filter sheets head the column `KV`, hand-valve sheets `Kv`; plus `ValveReferenceDia` → `VREFDIA`. |

Before this, such a sheet was built from the plain `FT` template with
`FlowRateFilter` resolving to `{}` — nothing written, the template's default Δp
table kept, and NOT VERIFIED reported. Verified on the real workbooks: Ari
`1990` and Herose `2065` now resolve `USER1`/`USER2` and `VREFDIA`, while Ari
`003.037.0013` still writes `FLOWF_VFR`/`DPRP` and is still fitted.

Covered by `tests/test_filter_kv.py` (41 tests): detection including both Kv
spellings and three guards that a third spelling, a lone column or an empty
table are *not* detected; routing both ways and for other component types;
the Cd write and a regression guard on the Δp write; and the comparison
dispatch across every component type. Nine mutations checked, all nine fail
the suite.

**Component Creation — hand valves (`H`) documented and pinned**

No behaviour change: `H` was already fully implemented, but it was undocumented
and untested, and its implementation is spread across `short_name` branches
inside functions that exist for other component types — so nothing recorded
that it existed, and nothing would have caught it breaking.

| Where | What it does for `H` |
|---|---|
| `component_type_path("7")` / `ComponentTab._COMPONENT_MAP["7"]` | `04_Valves/7_HandValves`, short name `H`. Off by default in the GUI (only PV/SV/PCV are pre-ticked). |
| `call_variable_mapping()` | selects the `MappingH` sheet; tags every `H` value `No Unit` (XY-table ordinates are raw numbers) |
| `process_pressure_loss_conn()` | three `H` branches: use the `XYTable` `Cd-Table_values` instead of a `FlowPDropTableRef`, read `ValveFlowRate`, write `USER1`/`USER2` plus `VREFDIA` on the `FlowCoefficient` `Cd-Table` |
| `prefix_comparison["H"]` | `calculate_KVs_direct()` — compares simulated flow at Δp = 1 bar against the last Kv in the table, with no curve fit |

Now covered by `tests/test_hand_valve.py` (47 tests): routing, `MappingH`
selection, the unit-stripping rule and the `mm` that survives it, the paired
lift/Kv columns, the XYTable write and its failure modes, and every
`calculate_KVs_direct()` path including the Δp ≠ 1 bar warning. Twelve
mutations were checked; eleven fail the suite. The twelfth
(`VLift is None or Kv is None` → `and`) does not, because the float coercion
below it raises first — recorded in `tests/README.md` so the survivor is not
misread as a gap.

Two things found while documenting, **both left as-is**: the `PipeDia` → `D1`
row in `MappingH` is dead (nothing requests `"PipeDia"`), and
`process_pipe_outlet()` reads `doc_gtm` during the GTC pass — see the flagged
issue in Tab 1.

### 2026-08

**Component Creation — valve behaviour**

| Change | Where | Effect |
|---|---|---|
| SV-lift `NO`/`NC` equations un-swapped | `process_math_equation()` | **The reported bug.** The SV-lift branch had the two formulas the wrong way round (confirmed on Gemüe SV `2283`, a known-NC valve, which came out behaving normally-open). Now matches the convention the other three branches already used. |
| `SignalGenerator` `NAMXYT` set per NO/NC | `process_signal_generator()` (new) | Was hardcoded to `ValveOpeningTime-NC` in every GTM template and never touched by code, so every standalone simulation used the "starts closed" signal — wrong results for real NO valves. |
| NO/NC read refactored (**not** a bug fix) | `resolve_normally_open_close()` (new) | Removes reliance on a `'nan'`-key accident in `call_variable_mapping()` and adds case/whitespace normalisation plus NO/NC validation the old inline code lacked. An earlier revision of this document wrongly called the old lookup "dead"; see the correction in Tab 1. |
| Opening/closing time → travel rate | `process_switch()` | Replaces a fixed `*0.993/5` constant with `full stroke / time`: max lift [mm] for lift-based, 90° for ball-valve-realized. Unit cleared to `No Unit` since the value is now a rate. Applied **only** when a `Limiter` is connected; with a `FirstOrderFilter` the raw time is passed through. |
| Ball-valve detection shared | `is_ball_valve_component()` (new) | Extracted from `process_math_equation()`; now also used by `process_switch()`. |

**GT session / license lifecycle** — the headline of this batch: 3 of 5 tools leaked a license seat.

| Tool | Before | After |
|---|---|---|
| Version Update | Opened a session and **never closed it** — no `app.close()` in the module, no `try/finally`. Every run leaked a seat, on the *same port 25333* Component Creation uses. Plus `doc.close()` sat after `save_as()` in one `try`, so every failed file left another document open. | `_close_gt_session()` in a `finally`; per-file `doc.close()` in its own `finally`. Verified on success / `save_as` failure / cancellation. |
| Piping Automation | Opened a session **and three documents**, closed none of them — no `.close()` anywhere in `automation_core.py`, `orchestrator.py`, or `piping_tab.py`, and nothing to inherit from `PipingAutomation`. | `HeadlessPipingAutomation.close()` (new) + `try/finally` in `run_automation()`. Reads attrs via `self.__dict__` — `getattr()` is unsafe here because `__getattr__` imports `PipingAutomation` on every miss and can raise `ModuleNotFoundError` instead of `AttributeError`. |
| Component Creation, Write Results | Already correct (fixed 2026-07) | Unchanged. |

**Cancellation**

| Change | Effect |
|---|---|
| `OperationCancelled` added (`toolbox/progress.py`) | A `RuntimeError` subclass, so every existing handler behaves identically — but cancellation is now distinguishable from a genuine failure. |
| `extracting_data()` re-raises it | Its blanket `except Exception` was **swallowing cancellations** (the Postprocess `progress_callback` fires inside that `try`), so Cancel was discarded and the run continued to the next component. |
| Tabs show "Cancelled", not an error | Component Creation, Write Results, Version Update. |
| Write Results reports per component | Was 3–6 callbacks for the *entire* pipeline, so Cancel could hang for a whole phase. |

**Performance — memoised Excel reads (`toolbox/excel_cache.py`, new)**

Measured on the reference machine: `VariableMapping.xlsx` cost **31 ms** per read and was re-read from disk on **every** `call_variable_mapping()` call, which runs **12–13× per PV/SV/BV component** (derived by mapping each template's parts through `process_functions`). A supplier PDM sheet cost **16 ms** and was read **4×** per component — `resolve_short_name()`, `creating_gtc_model()`, `process_gtm_model()`, `calculate_KVs_Value()` — three of which were pure waste.

`read_sheet()` / `read_mapping()` memoise on `(path, sheet, header, mtime_ns, size)`. Measured end to end on the real workbooks with the real call pattern: **227 ms saved per component** — 20 simulated components dropped from 5.28 s to 0.04 s (2 disk reads instead of ~340; 79 cache hits). That's ~1.9 min over 500 components, ~4.8 min over the full 1270-file database. `run_model_generation()` calls `excel_cache.clear()` so each run starts cold.

Three properties are load-bearing and each is pinned by a mutation-checked test:

- **`header` is part of the key** — `calculate_KVs_Value()` reads `header=None` while every other caller uses `header=0`. Same sheet, different shape; collapsing them would feed a mis-shaped frame into the Kv comparison and produce wrong numbers with no exception.
- **Reads return a `.copy()`** — `get_excel_single()` and `get_attribute_value_and_unit()` reassign `df.columns`, so a shared frame would leak mutations between callers. A copy costs 0.05 ms vs 16 ms to re-read.
- **The mtime/size stamp** — the GUI is long-lived, so editing a workbook and re-running without restarting must pick the change up. Entries differing only by stamp are evicted, so the cache can't grow while a file is edited repeatedly.

**Write Results — same cache, bigger win.** `attach_templates()` parses a template file once per **component**, but components share templates by *type*: on the real PID list, **332 components resolve to only 26 distinct template files**, so ~90% of the reads were redundant. Each of the three parameter parsers (`_read_parameters_from_operatingpoints`, `_read_parameters_from_he_sides`, `_read_template_parameters_legacy`) opened the workbook again per component.

`read_sheet()` gained an `engine` parameter (part of the key — `write_results` pins `engine="openpyxl"` while `component_creation` lets pandas infer, and two engines can parse a sheet differently; it is only *passed* when given, so inference is preserved). A memoised `sheet_names()` was added so sheet-existence checks don't cost a `pd.ExcelFile()` open each time.

Measured on the real workbooks: `load_components_and_templates()` went from **2657 ms → 540 ms (4.9×)**, with `pd.read_excel` calls dropping **282 → 26** and `pd.ExcelFile` **281 → 24**. That is per Write Results *run*, and it is startup latency the user waits through before any progress appears. Equivalence was verified against the original uncached implementations across all 26 real templates — **78 comparisons, 0 mismatches** — plus byte-identical PID and piping frames, and an unchanged 275 templates-with-parameters attached.

One behavioural rewrite was needed: `_read_template_parameters_legacy()` relied on `pd.read_excel()` *raising* for each missing sheet to try the next candidate. A raise stores nothing, so that miss path would have hit the disk on every component. It now checks the memoised sheet list up front — same outcome, no exception per attempt, and repeated misses are free (pinned by a test asserting zero reads).

`run_pipeline()` calls `excel_cache.clear()` at the start, like `run_model_generation()`.

**Deliberately not cached:** `template_populator.py`'s `load_workbook(template_xlsx)`. That opens a template **for writing** — every component must populate its own fresh copy, so caching it would be actively wrong.

**Environment** — `.venv` populated: `pandas`, `openpyxl`, `pyyaml`, `pywin32`, `pytest`, and `py4j==0.10.9.7` (pinned to the gateway jar in `%GTIHOME%\v2026\GTsuite\ext\libs\`). `pyyaml`/`pywin32` were missing entirely — the Piping tab would have failed on import.

**QA reporting** — an unverifiable component is now written as `"NOT VERIFIED"` on a grey row instead of being coerced to a white `0.00 %` pass. See the *"NOT VERIFIED" result state* entry under Tab 1.

**Tests** — a hermetic pytest suite was added (`tests/`, 115 tests). See §8 *Running the tests*.

**Also fixed:** the `Generate Models` / `Run Simulation` checkboxes, which built an `options` dict that `run_model_generation()` accepted and then never read — the full pipeline always ran regardless of what was checked.

### 2026-07

Documented inline: GT-ISE/GT-POST session lifecycle (Component Creation, Write Results), Kv fit exponent fixed at 0.5, ball-valve template routing, valve-opening equation cases, broken HE/Reactor/Pump populator imports, per-component error isolation, Version Update deletion-order and error-swallowing, sensor `range()` `TypeError`, YAML `cap` documentation corrections.

### Open items

| Item | Where | Note |
|---|---|---|
| `Reference Diameter` wider than the port bore (13 sheets) | supplier workbooks | `VREFDIA` is the Cd seat reference, so `ref < bore` is normal (229 of 259 sheets). These 13 have `ref > bore`, which no valve geometry explains: `SV_Gemue` `2297` (`DN10` vs 45 mm), `CV_WITT` `007.001.0122` (`DN32` vs 65 mm), `CV_Hylok` `2093`/`2247`/`2248`/`2249` (OD row repeats the tube OD), `PV_Nogren` `007.001.0156` (`DN16` vs 22 mm), `H_Nieruf` `003.020.0182` in both `H_Nieruf.xlsx` and `HS-Nieruf.xlsx` (10 vs 12 mm), `PCV_SG` `003.020.0197`/`0199`/`0202` (`DN10` vs 14 mm — the DIN bore is 13.6), and `SV_Buerkert` `007.001.0049`, which was the fractional-`DN` truncation (fixed 2026-10) rather than a data error. Every one is internally consistent with its own reference diameter, so the port-size row is the likelier culprit. A separate case: `BV_SchubertUndSalzer` `[TestRigExhFlap]` has `ref = 125 mm` but its own `Strömungsquerschnitt` of 710 mm² implies 30.07 mm — the only sheet that contradicts its own area row. |
| `PipeDia` → `D1` row in `MappingH` is dead | `MappingH` sheet | Nothing requests `"PipeDia"`; the pipe parts ask for `PipeInletDia`/`PipeOutletDia` and fall back to `"Nennweite"`. Harmless, but misleading when reading the sheet. |
| GUI "POST Port" field is inert | `run_model_generation()` | It passes `port=port_post` **and** `from_application=ise_app` to `get_instance()`, and the API ignores the port in that case (it warns). GT-POST is an adapter onto the ISE session, not a second process, so the field changes nothing. Either drop it from the tab or stop passing the argument. |
| `process_gain()` overwrites manual `Gain` | `process_gain()` | Overwrites a hand-set template value on every regeneration. |
| Cracking Pressure unused | `process_check_valve()` | Present in supplier sheets, absent from `MappingCV`, referenced nowhere in code. |
| SolidWorks PDM sub-classification | `BuildGTModelFromSolidWorks.py` | Pre-existing: checks `Name2.split(".")[1]` instead of the parsed `pdm_no`. |
| `run_full()` is dead code | `PipingOrchestrator` | Combined mode is dispatched in `piping_tab.py` instead. |
| Piping cancellation | Build / Automation phases | Can't be interrupted mid-phase; would require threading callbacks through frozen GT-SUITE API call sites. |
| `do_comparison` unused | `run_model_generation()` | No GUI toggle; always `True`. |
| PID export script | `controller_parameter_creation/PID_Controller-Parameter_v02.py` | Not repaired: waits for an explicit controller-to-parameter table from the owner. Still loads GT from a hardcoded `v2025`. |
| Model labels the result interpreter does not read | `PipeDiams` model | `RX_HE_801` cold species `O2g`/`N2g`; `Inlet-MixtureCO2_molefrac` (no `_`) on `RX_CR_601`/`RX_CR_602`. Needs a label fix in the model or an owner rule. Some datasets also carry another signal's unit (e.g. `MassFlowOut2_kgh` in bar); their values are withheld as unit mismatches. |
| WD/WS mixture column empty | generic populator | The WD and WS templates have a mixture column the generic populator does not fill. |
| Guaranteed ownership of a launched GT-ISE | `_start_ise()` | The wait-for-port retry is a mitigation; `get_instance()` can still launch a second instance on a failed handshake, and an instance launched inside a call that raises cannot be closed from here. Needs the gateway launched and owned by this code (see Tab 1), validated on a GT-SUITE machine. |
| Delete Files default selects every extension, `.gtsub` included | `delete_tab.py` | A confirmation now lists the counts, but the default itself is unchanged until the operator says whether pre-selecting `.gtsub` is intended. |
| Snapshot baseline has no simulation results | `tests/snapshots/` | See the 2026-10 changelog entry. |
| A redirected run outside the GUI needs `PYTHONUTF8=1` | `run_model_generation()` prints | `gui_runner.py` switches stdout/stderr to UTF-8 since 2026-12-11; a script calling the core directly with redirected output still needs `PYTHONUTF8=1`. |
| WD hysteresis output `Y2` | `process_hysteresis()`, `MappingWD` | Routing fixed 2026-12-11 (owner: rename in the handler): the handler answers the object `Hysteresis-1` and writes THRES1 = "Threshold close", THRES2 = "Threshold open" as `MappingWD` pairs them. `Y2` stays at the template value because its mapping row points at "Kondensat Nennweite" (a pipe size); needs a real source row. |
| ~~Genuine ball valve drive signal~~ | `process_signal_generator()` | Fixed 2026-12-11 (owner: "recalculate from 100 % to 90°"): PV/BV get 100 % (NC) or 0 % (NO); the Gain equation `=open/100*angle` gives the stroke. |
| F standalone template refers to `FT_Template-GTC.gtc` | `15_Sensor/1_MassFlowSensor/F_StandAlone.gtm` | Accepted by the owner (2026-12-11): the sensor is a filter-type pressure loss. The model carries an embedded copy, and the reference is re-pointed to the generated compound before saving. |
| Supplier data refused by the table check | `CV_Gestra.xlsx` 2250 and 4736 (flow 411.3 at 200 mbar, likely 41.13); `CV_Nieruf.xlsx` CheckValveFromAirSupplyModule, DN25Intermediate and `FT_Schwer.xlsx` Archive-003.037.0002 (unmapped header labels); `F_Bosch.xlsx` 2285 (no rows) | These components are reported as ERROR and not saved until the sheets are fixed. |

---

*Last updated: 2026-12-11*
