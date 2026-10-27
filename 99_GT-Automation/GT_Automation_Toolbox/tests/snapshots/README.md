# Model snapshots

Baselines for checking that a refactor of component creation changes nothing a
model *means*. Compared with `toolbox/model_snapshot.py`; see its docstring and
`DOCUMENTATION.md` (Real-output snapshots).

## `baseline_2026-10/` - what it is, and what it is not

**It records what the current generator produces from the current workbooks
(workbook-derived behaviour). It is not an approval of the models already in the
database.** Where they differ (Hylok `2248`/`2249`, see below), the existing
models are to be preserved until the responsible engineer confirms the intended
value; do not regenerate them with overwrite in the meantime.

Models only: `.gtc`/`.gtm` for Ari hand valve `2412`, Buerkert proportional valve
`007.001.0042` and Hylok check valve `2248`, generated with GT-SUITE 2026 from the
supplier workbooks and templates fingerprinted in `manifest.json`.

**The simulation was not run, so there is no `results.json` yet.** A refactor
that only changed numbers produced by the simulation or the verification would
pass this comparison. Add `results.json` (flat `{name: number}`) and re-capture
when a simulation can be run.

Validation of the baseline itself:
- Two independent generations of the same inputs compare **MATCH**. The only
  run-to-run differences were machine paths, the debug header, comment dates,
  the session `id` on the root of each embedded GTC, and float representation
  in `|` tables - all handled by the comparator. Object ids (`o60001`) are
  stable. The embedded GTC copies are compared as models, not ignored.
- Mutating one value or removing one object in a real model is caught, and so
  is replacing an embedded model's contents.
- Compared with the models already in the database (informational): Ari `2412`
  matches exactly. Buerkert `007.001.0042` differed only by float representation
  in tables (now tolerated). Hylok `2248` differs in one `CheckValve` value
  (`a_id=977733`, `TAU`, valve lift time): 0.1 regenerated, 0.001 in the existing
  file, 0.01 in the template. 0.1 is what the sheet says (`Valve Lift Time = 0.1 s`,
  `MappingCV` -> `TAU`) and what nearly every other check valve model has; only
  `2248` and `2249` hold 0.001, both saved in the same minute (2026-09-11 12:32,
  after the workbook's last edit), which looks like a batch edit after
  generation. Regenerating them with overwrite would revert it.

## Re-capture and compare

```powershell
$env:PYTHONUTF8 = "1"
python tests/snapshots/capture/build_sandbox.py  <scratch>\new
python tests/snapshots/capture/run_generation.py <scratch>\new <scratch>\new_cwd
python -m toolbox.model_snapshot manifest <scratch>\new\manifest.json --gt-version 2026 <the same input files as the baseline manifest>
python -m toolbox.model_snapshot compare tests/snapshots/baseline_2026-10 <scratch>\new
```

`<scratch>\new` must be new or empty (or an earlier sandbox); `build_sandbox.py`
refuses anything else, above all the component database, and deletes only a
directory carrying its marker file.

Exit status 0 match, 1 differences, 2 cannot compare (missing directory, baseline
without models). A model missing from the new capture, an extra generated model,
or a `results.json`/`manifest.json` on one side only is a difference, never a
match. A differing manifest is reported too, since changed inputs explain a model
difference. Needs GT-SUITE and a licence seat; uses private ports 25433/25435
(see the safety note in `run_generation.py`).

`manifest.json` is git-ignored by the whitelist; add it with `git add -f`.
