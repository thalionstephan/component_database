# Pierburg 2032 – Fan model (R1) versus Compressor model (R2)

State: 2026-12-04. Both models ran the same five test suites in GT-SUITE v2026, with the same bench,
heat model (UA 10.5 W/K), speed filter and gas (H2 80 %). Source data: `output/results_r1/` and
`output/results_r2/` (`summary.csv`, `run_log.txt`, `transient.json`, `report.html`).

**Decision (user, 2026-12-04): R2, the Compressor, is the blower model.** `2032.gtc` holds R2.

## 1 Summary

| | R1 – Fan + FanMap | R2 – Compressor + CompressorMap |
|---|---|---|
| maps | raw supplier lines | the same lines after shape-constrained smoothing (`smooth_maps.py`) |
| below the lowest measured PR | GT clamps the lookup → mass flow rises in steps with speed | GT extends every speed line to PR 1 itself, smoothly |
| compressibility | not modelled (Fan: incompressible) | modelled (PR up to 1.2, ΔT up to about 105 K) |
| all suites valid (final convergence) | yes | yes |
| STRONG non-converged steps, transient | **128** (cases 2, 3, 4) | **17** (case 4 only, below 3000 rpm) |
| STRONG steps, steady map | 2 (case 53) + "flow limited to Ma = 1" alert | 0 |
| mean / max mass-flow error against map | 5.6 % / **117 %** | 2.7 % / **17 %** |
| mean / max efficiency error | 4.6 % / 66 % | 3.2 % / 16 % |
| mean / max fan outlet T error | 1.2 K / 6.0 K | 0.6 K / 3.4 K |
| electrical power error | ≤ 6.2 % | ≤ 5.9 % |
| bench points C0 / C2, compound outlet | +1.7 K / −1.1 K | +1.3 K / −1.1 K |
| t90 of a speed step | 3.05 s | 3.05 s |
| GT monotonicity alerts on the maps | yes (raw maps) | none |

R2 is more accurate everywhere on the map, runs with far fewer hard solver steps and is the template
GT recommends when compressibility matters. In normal operation (flow, power, outlet temperature at
the bench points and in the transients) the two models agree within about 1 %.

## 2 Accuracy against the supplier maps (`steady_map`, 68 points)

Each point is a supplier XYZ point at ρ 0.3 / 0.5 / 0.7 kg/m³ and 6 speed lines. The model runs at the
measured speed and dP; the result is compared with the supplier value.

Largest absolute error per density (ρ 0.3 / 0.5 / 0.7):

| quantity | R1 | R2 |
|---|---|---|
| mass flow | 45 / 117 / 12 % | 14 / 17 / 10 % |
| efficiency | 42 / 66 / 17 % | 14 / 16 / 13 % |
| fan outlet T | 4.9 / 6.0 / 3.5 K | 3.4 / 2.7 / 1.7 K |
| electrical power | 2.4 / 6.2 / 4.0 % | 2.8 / 5.9 / 4.1 % |

Mean absolute mass-flow error per density: R1 3.8 / 10.4 / 1.9 %, R2 3.1 / 3.0 / 1.9 %.

Points outside the tolerance (mass flow or efficiency > 10 %, outlet T > 2 K):

| quantity | R1 | R2 |
|---|---|---|
| mass flow | 9 | 3 |
| efficiency | 9 | 6 |
| fan outlet T | 14 | 3 |

The largest errors in both models sit on the 6000 rpm line, the lowest speed tested, where the raw
data scatters most. R1's 117 % is at ρ 0.5, 6000 rpm, dP 2242 Pa, where the Fan reads the
unsmoothed, non-monotonic raw line. The R2 errors are measured against the raw
points while R2 uses the smoothed lines; part of the remaining R2 error is therefore the smoothing
itself (largest PR change 0.005, largest efficiency change 0.07, see `output/maps/SMOOTHING.md`).

## 3 Measured bench points (`steady_measured`)

Compound outlet temperature, simulated − measured (C4 excluded, user decision):

| point | measured | R1 | R2 |
|---|---|---|---|
| C0, 24 978 rpm, 42.3 kg/h | 91.0 °C | +1.7 K | +1.3 K |
| C2, 10 991 rpm, 8.6 kg/h | 72.1 °C | −1.1 K | −1.1 K |
| C1, 4 000 rpm, no flow | 49.7 °C | +13.2 K | +12.1 K |
| C3, 9 000 rpm, no flow | 62.1 °C | −2.1 K | +9.1 K |

Mass flow: C0 −2.0 % (R1) / −1.6 % (R2); C2 +6.8 % / +7.4 %.

- With flow the two models agree within 0.4 K.
- C1 and C3 have no flow. No gas → coolant model can match them: C1 measured 49.7 °C, below the
  60 °C coolant, so the measurement conditions were not the assumed ones and are not recorded.
- At C3 (closed outlet) R1 still pushes 0.3 g/s through the closed bench, because of the clamped
  lookup; R2 gives zero flow, as expected for a closed outlet. R1's −2.1 K at C3 is closer to the
  measurement only because of that wrong flow; with zero flow (R2) the outlet temperature depends only
  on the unrecorded measurement conditions, as at C1.

The suite `bench_glx` reads the results stored in the original `2032.glx`. They are the same for R1
and R2 and are not a test of either model (for example its C3 value of −47 °C comes from the
original heat model).

## 4 Transients (`transient`, 7 cases)

End values after the run-up (case → R1 / R2):

| case | mass flow g/s | fan outlet T °C | Q to coolant W | P_el W |
|---|---|---|---|---|
| step 0 → 10 000 rpm, open | 5.80 / 5.82 | 80.9 / 80.8 | 176 / 175 | 107 / 107 |
| step 0 → 17 000 rpm, open | 8.83 / 8.90 | 81.9 / 81.9 | 204 / 204 | 359 / 359 |
| step 0 → 25 000 rpm, open | 13.2 / 13.0 | 84.0 / 83.9 | 250 / 249 | 1044 / 1044 |
| step 0 → 25 000 rpm, 150 mbar | 10.5 / 10.6 | 104.5 / 103.8 | 519 / 510 | 1128 / 1121 |
| shutdown from 25 000 rpm | 0.02 / 0.00 | 154.6 / 155.1 | 8.9 / 0.0 | 20 / 19 |
| overblown, 15 000 rpm, −50 mbar | 8.68 / 7.81 | 79.5 / 79.6 | 175 / 172 | 258 / 258 |

- t90 of every speed step is 3.05 s in both (spec PS-H18-209: 3 s); the 3 s ramp reaches 90 % at
  4.82 s in both. The speed is imposed, so it does not depend on the blower template.
- **Solver:** R1 has 128 STRONG and 93 WEAK non-converged steps in cases 2, 3 and 4. They sit at the
  outlet pipe and coincide with the mass-flow steps of the clamped Fan lookup. R2 has 17 STRONG steps,
  only in case 4 at 1.3–1.5 s, near standstill below the 3000 rpm line.
- After shutdown R2 brings the flow and the heat to the coolant to zero; R1 keeps a small residual
  flow (0.02 g/s) through the clamped lookup.
- In the overblown case the flows differ by 10 %. Neither model has an overblown map; the speed is
  frozen and the result is outside the measured range in both.

## 5 Other suites

- `composition` (H2-80 against H2-60 at the same density, speed and dP): valid in both, no
  non-converged steps.
- `density_sweep` (map selection between and at ρ 0.3/0.5/0.7): valid in both, no non-converged
  steps.

## 6 Model differences (what was changed from R1 to R2)

Full list: `R2_CHANGES.md` (10 changes, all scripted in `build_r2.py`).

- `Pierburg-ARB`: Fan → Compressor, same name, position and links; Rack Position = map selection.
- FanSpecs removed; the drive efficiency 0.96 · 0.94 moved into the heat equation.
- CompressorMaps `Map3/4/5-smoothed`; the raw maps removed (raw data stays in git 4f9a767).
- RigidConn between shaft and blower removed (a Compressor must link directly to the shaft).
- Choke Margin Efficiency 0.2 (2026-12-05; the default 0.60 is above the map peak and gave
  "Choke margin set to -1" warnings; it only affects the choke margin result).
- Efficiency floor 0.1, maximum extrapolated speed 1.1 × the highest corrected line (about
  27 500 rpm at 80 °C inlet, only so cold gas is not clipped), radial compressor, mass-flow input,
  no overblown model.

## 7 Limits that apply to both

- Maximum speed: 25 000 rpm, the highest measured line. The spec gives no rpm value. There is no
  speed limiter in the compound (user: not needed, 2026-12-04).
- Below 6000 rpm and below the lowest measured PR the result is GT's extrapolation, not data.
- Heat model: constant UA 10.5 W/K, checked at two flowing points only (C0, C2).
- Coolant inlet: the spec says 70 °C (PS-H18-117) and 60 °C (PS-H18-192); the model uses 60 °C.
