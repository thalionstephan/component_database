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
| `test_result_reporting.py` | The three QA-sheet outcomes stay distinct — `GENERAL ERROR` / `NOT VERIFIED` / numeric — in both `create_excel()` branches, plus `save_result()` and the `process_glx_file()` call site |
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
