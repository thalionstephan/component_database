# Pierburg 2032 blower – model revisions and accuracy test

State: 2026-12-04. Nothing is committed yet. The folder is `08_Blower/Pierburg/2032/`.

## 1 Purpose

The component database holds a GT-SUITE compound of the Pierburg 2032 anode recirculation blower
(`02_ExternalSubassembly/2032.gtc`) and a test bench (`01_StandAlone/2032.gtm`). This automation:

1. reads the measured supplier data stored inside the original compound;
2. builds corrected model revisions (R1, R2) by scripted, listed text edits of the GT XML;
3. runs every revision through five test suites in GT-SUITE and validates each run;
4. writes an accuracy report per model.

No GT model file is ever edited by hand. Every change is made by a build script and listed in
`R1_CHANGES.md` / `R2_CHANGES.md`. Rerunning the scripts reproduces the model files byte for byte.

## 2 Models

| model | files | blower template | status |
|---|---|---|---|
| orig | `2032.gtc` (git 4f9a767), `2032.gtm` | Fan + FanMap (raw maps) | reference only: wrong speed gain, dP unit and heat model (report section 1) |
| R1 | `2032-R1.gtc`, `2032-R1.gtm` | Fan + FanMap (raw maps) | fixes of the original; mass flow steps up in stairs at low PR, which gives hard solver steps |
| **R2** | `2032-R2.gtc`, `2032-R2.gtm` | **Compressor + CompressorMap (smoothed maps)** | **recommended**; user decision 2026-12-04 |

**`2032.gtc` is R2.** Since 2026-12-04 the database file `02_ExternalSubassembly/2032.gtc` is
byte-identical to `2032-R2.gtc` (user decision 2026-12-04: 2032 stays R2). When R2 is rebuilt or
changed, copy `2032-R2.gtc` to `2032.gtc` again. The bench
`2032.gtm` references `2032.gtc`, so it now runs R2 as well. The original stays in git (commit
`4f9a767`, SHA-256 `68583d74…`). The scripts that need the raw supplier data use
`paths.original_gtc()`. It returns `2032.gtc` while that file is still the original; otherwise it
extracts the git version to `output/reference/2032_original_4f9a767.gtc`. `cli_runner.py --model orig`
passes this original compound explicitly to the bench copy.

### 2.1 R1: fixes of the original (17 changes, `R1_CHANGES.md`)

- Speed request in rpm (Gain-2 `=22000/100` → 1); dP link unit mbar → Pa.
- FanMap reference values and speed multiplier for the measured gas (H2 80 %, 80 °C).
- Density → map selection that interpolates continuously over ρ 0.3–0.7.
- ShaftTurbo friction efficiency 1 (the map efficiency already contains the drive losses).
- Speed filter τ = 1.30 s, so a step reaches 90 % after 3 s (spec PS-H18-209).
- The controller switch sits before the filter, so shutdown works.
- Heat model gas → coolant as effectiveness model, UA 10.5 W/K; driveline losses go to the coolant.
- Bench coolant 10 L/min (spec PS-H18-117), outlet 60 °C; extra sensors.

### 2.2 R2: Compressor instead of Fan (10 changes, `R2_CHANGES.md`)

Why a Compressor: the GT help (Fan › Fan Solution Method) recommends the Compressor template when
compressibility matters. The measured lines reach PR 1.17–1.20 and a temperature rise of about 105 K.
The maps are already SAE-corrected compressor data (reference 1 bar, 298 K, 287 J/kg K). They therefore
go into CompressorMap objects unchanged, with the default reference values.

- `Pierburg-ARB`: Fan → Compressor (same name, position and links); Rack Position = map selection.
- FanSpecs removed; its drive efficiency 0.96·0.94 moves into the heat equation.
- CompressorMaps `Map3/4/5-smoothed` carry the smoothed maps (section 4). The raw Map3/4/5 are removed.
- RigidConn between shaft and blower removed (a Compressor must link directly to a Shaft).
- Settings: efficiency floor 0.1, maximum extrapolated speed 1.1 × highest corrected speed line,
  radial compressor, mass-flow input, no overblown model. GT extends the speed lines to PR 1 itself;
  there is no hand-made extrapolation (user decision).
- Choke Margin Efficiency (`CHOKEEFF`, attribute 1034845) 0.2 instead of the GT default 0.60 (user
  decision 2026-12-05). The default lies above the map peak efficiency (0.31–0.34), so GT could not
  define a choke line and warned "Choke margin set to -1" every 20 steps. The value only feeds the
  choke margin result (`cmp-choke`), not the map lookup. The supplier lines end at PR 1.005–1.05,
  before choke, so that result is not physically meaningful for this blower.
- Sensors, plots and template table adapted.

## 3 Workflow

Use GT's own Python: `C:\Program Files\GTI\v2026\GTsuite\python\3_12_12\win64\python.exe`. It has numpy,
scipy and matplotlib, and its py4j matches the GT jar. Never pip-install gtisoft.

| step | script | needs | reads | writes |
|---|---|---|---|---|
| 1 | `extract_reference_data.py` | – | original compound | `output/reference/reference_data.json` |
| 2 | `smooth_maps.py` | – | original compound | `output/maps/*` |
| 3 | `build_r1.py` | step 1 | original `2032.gtc`, `2032.gtm` | `2032-R1.gtc/.gtm`, `docs/R1_CHANGES.md` |
| 4 | `build_r2.py` | steps 2, 3 | `2032-R1.gtc/.gtm`, smoothed maps | `2032-R2.gtc/.gtm`, `docs/R2_CHANGES.md` |
| 5 | `cli_runner.py` | GTsuite seat | bench + compound of the model | `output/runs/…`, `output/results_<model>/…` |

Only rerun steps 1–4 when a script changes; the model files they write are under version control
review (list every change). `build_r2.py` checks that the smoothed maps were made from the same raw data.

### 3.1 cli_runner.py options

| option | meaning |
|---|---|
| `--model r2\|r1\|orig` | model to test (default r2) |
| `--suites a,b` | subset of `steady_map, steady_measured, composition, density_sweep, transient` |
| `--local-dist` | queue every suite in GT local distributed; jobs start when a seat is free, then are fetched |
| `--licence-wait <min>` | wait for a free GTsuite seat before each direct solve |
| `--recheck` | no solving: re-validate the runs in `output/runs/` with their stored case plan and rebuild the report |
| `--duration <s>` | simulated time per case |
| `--fix-dp-unit` | orig only: run a copy of the original with the dP link in Pa |
| `--gt 2027` | orig only: use `2032-V2027.gtc` with GT v2027 |

The runner never writes the bench or compound. It writes a copy of the bench per suite with a new Case
Setup, run duration, gas fractions and speed profiles, and starts `GTSUITE.bat -v2026`. Every run is
validated against these checks:
- return code;
- END OF RUN;
- case count;
- final convergence;
- end time reached (transients);
- count of non-converged intermediate steps (OK/WEAK/STRONG);
- GT *ALERTs per case.

## 4 Map smoothing (`smooth_maps.py`)

The raw supplier speed lines are not monotonic at low speed (measurement scatter: 144 / 83 / 50 PR
reversals in Map3/4/5). GT needs the PR to decrease strictly with flow on every line. The raw data also
gave efficiencies near 0 at low speed near PR 1. In R2 runs 1 and 2 that made the open-bench run-ups
blow up thermally.

Method, per speed line:
- shape-constrained P-splines (Eilers & Marx 1996; Pya & Wood 2015) with a cubic B-spline basis and
  a second-difference penalty;
- smoothing parameter chosen by GCV;
- PR strictly decreasing, through cumulative non-negative steps solved as a bounded least-squares
  problem; minimum step 1e-7, written with 12 digits so GT sees no flat segment;
- efficiency smoothed along the arc length of the line, bounded to 0.01–1;
- flow values, row order and point count unchanged.

Result:
- PR reversals: 144 / 83 / 50 → 0.
- Largest PR change: 0.0049 / 0.0024 / 0.0018.
- Largest efficiency change: 0.07 / 0.05 / 0.04.
- One crossing of neighbouring lines is left in Map3 (lines around 4000 and 5000 rpm).

Per-line tables: `output/maps/SMOOTHING.md`. Plots: `output/maps/Map*_smoothing.png`.

## 5 Test suites (`blower2032/suites.py`)

| suite | cases | what it checks |
|---|---|---|
| `steady_map` | 72 | ρ 0.3/0.5/0.7 × 6 speed lines × 4 points: mass flow, efficiency, outlet T, P_el against the supplier line at the simulated dP |
| `steady_measured` | 5 | the 5 measured bench points (target ṁ, PR, T_out); point C4 is excluded from the statistics (its 17.97 kg/h contradicts the supplier maps; user decision) |
| `composition` | 12 | H2-80 against H2-60 at the same density, speed and dP |
| `density_sweep` | 11 | map selection between and at ρ = 0.3/0.5/0.7 |
| `transient` | 7 | steps 0 → 10k/17k/25k rpm, 3 s ramp, step against 150 mbar, shutdown, overblown; t90 and plausibility |

The anode gas stays hard-coded in the compound, because a case parameter cannot change during a
transient (user decision). The speed input is always rpm.

## 6 Results of R2 (run 5, 2026-12-05, `output/results_r2/report.html`)

Run 5 is the current R2 (raw maps removed, Choke Margin Efficiency 0.2). Its results equal run 4
(2026-12-04) within 2.4·10⁻⁷ relative; the transient end values are identical.

- **Validity.** All suites are valid and the transients are physical: outlet ≤ 94 °C, Q ≤ 510 W, t90 = 3.05 s.
- **Solver steps.** The only STRONG non-converged steps are 17, in transient case 4 at 1.3–1.5 s, below the 3000 rpm line.
- **Largest error against the supplier map** (at ρ 0.3 / 0.5 / 0.7):

  | quantity | error |
  |---|---|
  | mass flow | 14 / 17 / 10 % |
  | efficiency | 14 / 16 / 13 % |
  | fan outlet T | 3.4 / 2.7 / 1.7 K |
  | P_el | ≤ 6 % |

- **Bench points, compound outlet temperature** (simulated − measured):

  | point | flow | outlet error | UA that would match exactly |
  |---|---|---|---|
  | C0, 25 000 rpm | 42 kg/h | +1.3 K | 12.8 W/K |
  | C2, 11 000 rpm | 8.6 kg/h | −1.1 K | 9.5 W/K |
  | C1, 4000 rpm | 0 (measured) | +12.1 K | none |
  | C3, 9000 rpm | 0 (measured) | +9.1 K | none |

  With UA = 10.5 W/K the two points with flow are within ±1.3 K. The zero-flow points cannot be
  matched by any gas → coolant heat transfer: C1 measured 49.7 °C, below the 60 °C coolant. The
  coolant or ambient conditions of those measurements were therefore not the assumed 60 °C, and
  they are not recorded. They cause the mean outlet bias of about +5 K.

Remaining GT alerts:
- "Efficiency extrapolation to lower speeds will not be done";
- "imposed speed beyond extrapolated speed range" (cause not found yet).

Run 5 has no monotonicity alert and no "Choke margin set to -1" warning in any suite.

### 6.1 R1 (Fan) versus R2 (Compressor)

Full comparison: [COMPARISON_FAN_VS_COMPRESSOR.md](COMPARISON_FAN_VS_COMPRESSOR.md). In short: R2 cuts
the largest map error in mass flow from 117 % to 17 % and in efficiency from 66 % to 16 %, and the
STRONG transient solver steps from 128 to 17. At the bench points and in the transients both agree
within about 1 %.

### 6.2 Operating limits

- **Maximum speed 25 000 rpm.** It is the highest measured speed line (maps, spec flowcharts, bench
  point C0 at 24 978 rpm). The spec gives no rpm value; it only refers to "max. speed" (PS-H18-209:
  90 % in 3 s; PS-H18-319: 75 % above 115 °C electronics temperature).
- The compound has no speed limiter; the bench imposes the requested speed. User decision 2026-12-04:
  no limiter needed. GT extrapolates the maps up to about 27 500 rpm (1.1 ×), only so cold gas is not
  clipped; that is not an allowed operating range.
- The 75 % electronics-temperature derating is not modelled (the compound has no electronics
  temperature).

## 7 Open points

1. Heat model: a flow-dependent correlation UA = C·ṁ^n would match C0 and C2 exactly, with n ≈ 0.19.
   With only these two points it has no data left for validation; it needs bench measurements at more
   flows with the coolant temperature recorded. Decision pending.
2. Coolant inlet temperature: the spec says nominal 70 °C (PS-H18-117) and nominal 60 °C
   (PS-H18-192). Bench and heat model use 60 °C. To be clarified with Pierburg.
3. Find the cause of the "imposed speed beyond extrapolated speed range" alert.
4. `build_r2.py` does not copy `2032-R2.gtc` to `2032.gtc`; do it by hand after a rebuild.
5. Proposals in R1 not yet confirmed by the user:
   - FanMap reference values and speed multiplier;
   - heat model UA 10.5 W/K;
   - ShaftTurbo efficiency 1;
   - filter τ 1.30 s;
   - controller switch before the filter.

## 8 Code structure

| module | purpose |
|---|---|
| `blower2032/paths.py` | every path; `original_gtc()`, `bench_gtm(model)`, `compound_gtc(model)`, `results_dir(model)` |
| `blower2032/gas.py` | ideal-gas H2/N2/H2O properties (GT enthalpy polynomials), isentropic outlet T |
| `blower2032/gtc_reader.py` | read named data arrays from a .gtc/.gtm |
| `blower2032/gtc_edit.py` | exact, checked XML edits (`sub1`, `obj_block`, `set_va`, `edit_object`, `max_id`) |
| `blower2032/glx_reader.py` | case results and time plots from a `.glx` (zip + SQLite), no licence; `use_compressor()` maps the Fan result names to the Compressor |
| `blower2032/gt_session.py` | locate the GT installation; start a headless GT-ISE (legacy API) |
| `blower2032/gt_cli.py` | licence status and waiting, speed gain from the compound, dP-unit patch of the original |
| `blower2032/suites.py` | case tables of the five suites, bench points, speed profiles |
| `blower2032/report.py` | `report.html` and `summary.csv` |
| `legacy/` | `run_blower_tests.py`, `gt_runner.py`, `inspect_model.py`: the first GT-API based runner and model dump; replaced by `cli_runner.py`, kept working for reference |

Rules for GT XML edits learned while building R1, written down in `gtc_edit.py`:
- no square brackets in attribute text;
- advance `next_obj`/`next_part`/`next_misc` past new ids;
- keep `on="true"`.

### Reading the report

- Section 1 (findings) is fixed text for the model files whose SHA-256 is in `report.py`
  (`FINDINGS_FOR`). If such a file changes, the report shows a warning. Sections 2–6 are computed.
- Efficiency and temperature references use only points matched to a map efficiency. Mass-flow and
  power references use all XYZ points except tables that copy another line (07_10000 = 07_9000).
- "Valid" (section 5.0) means every case reached final convergence. Intermediate non-converged steps
  are listed separately.

## 9 Data and git

Only GT source and Python are tracked (repository policy). Tracked or to be tracked:
- the `.gtc`/`.gtm` files;
- the `.py` files;
- the Markdown docs.

`output/` holds generated data on the local disk only, with no backup:
- `runs/` takes about 520 MB;

Everything in `output/` can be regenerated with the workflow above (runs need GT seats).
