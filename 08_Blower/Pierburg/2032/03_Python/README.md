# 03_Python – Pierburg 2032 blower: model build and accuracy test

Python automation for the hydrogen recirculation blower Pierburg 2032. It builds the model revisions
R1 and R2 from the original GT files by scripted, listed XML edits. It runs them in the test bench and
reports their accuracy against the supplier data.

**Recommended model: R2** (`02_ExternalSubassembly/2032-R2.gtc`, bench `01_StandAlone/2032-R2.gtm`).
It uses a map-based Compressor with smoothed supplier maps. The database file `2032.gtc` holds the
same content (user decision 2026-12-04); the original is kept in git, commit `4f9a767`. Full documentation:
[docs/DOCUMENTATION.md](docs/DOCUMENTATION.md). Fan (R1) versus Compressor (R2):
[docs/COMPARISON_FAN_VS_COMPRESSOR.md](docs/COMPARISON_FAN_VS_COMPRESSOR.md).

## Quick start

Always use the Python that ships with GT-SUITE. Its py4j matches the GT jar; never pip-install gtisoft.

```
set PY="C:\Program Files\GTI\v2026\GTsuite\python\3_12_12\win64\python.exe"
cd 03_Python

%PY% extract_reference_data.py      # 1  supplier points  -> output/reference/reference_data.json
%PY% smooth_maps.py                 # 2  smoothed maps    -> output/maps/
%PY% build_r1.py                    # 3  R1 model         -> 2032-R1.gtc/.gtm, docs/R1_CHANGES.md
%PY% build_r2.py                    # 4  R2 model         -> 2032-R2.gtc/.gtm, docs/R2_CHANGES.md
%PY% cli_runner.py --local-dist     # 5  run all suites on R2, report -> output/results_r2/report.html
%PY% cli_runner.py --recheck        #    re-validate existing runs and rebuild the report (no solving)
```

Steps 1–4 need no GT licence. Step 5 needs a GTsuite seat. With `--local-dist` the jobs are queued and
start by themselves when a seat is free. Use `--model r1` or `--model orig` to test the other models.

## Layout

```
03_Python/
├── README.md                  this file
├── extract_reference_data.py  step 1: measured points from the original compound
├── smooth_maps.py             step 2: shape-constrained smoothing of the supplier maps
├── build_r1.py                step 3: build revision R1 (Fan model, fixes)
├── build_r2.py                step 4: build revision R2 (Compressor model, smoothed maps)
├── cli_runner.py              step 5: run the test suites with GTSUITE.bat, validate, report
├── blower2032/                library used by the scripts (paths, gas, readers, suites, report)
├── docs/                      DOCUMENTATION.md, COMPARISON_FAN_VS_COMPRESSOR.md,
│                              R1_CHANGES.md, R2_CHANGES.md (generated)
├── legacy/                    earlier GT-API scripts (not needed for the workflow)
└── output/                    everything generated: not tracked in git, no backup
    ├── reference/             reference_data.json, original compound extracted from git
    ├── maps/                  smoothed maps (JSON/CSV/PNG) and SMOOTHING.md
    ├── results_r2/            suite results, run log, report.html (R2, recommended)
    ├── results_r1/            same for R1
    ├── results_orig/          same for the original model
    └── runs/                  GT run copies (.gtm/.glx/.out) per suite and model
```

All paths are defined in one place: [blower2032/paths.py](blower2032/paths.py).
