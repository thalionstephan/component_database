"""Build the reference data set for the 2032 blower test from the data inside the compound.

Why from the compound: the numeric ARB measurement data is not in 98_Data. The PDF flowcharts
there (H2-80 at rho 0.3/0.5/0.7 and H2-60 at rho 0.5/0.7) are charts only, so the H2-60
measurements exist as evidence but not as numbers. The compound carries the Pierburg
B-sample measurements (H2-80) twice:

* ``XYZPoints`` objects ``<rho>_<speed>`` (rho 03/05/07 = 0.3/0.5/0.7 kg/m3, speed 3000..25000 rpm):
  X = pressure rise [Pa], Y = mass flow [kg/s] (actual), Z = electrical power [W];
* ``FanMap`` objects ``Map3/Map4/Map5``: corrected speed, corrected mass flow, pressure ratio,
  isentropic efficiency for the same measurement points.

Matching (revised 2026-12-04 after review): every FanMap stores each speed line with one exact
corrected-speed value, and each map has exactly as many such values as there are XYZ speed
lines (23). The lines are paired one-to-one by rank, so a point is never matched to a
neighbouring speed line. Within a line, the measured point and the map point are paired by
pressure ratio ``PR = 1 + dP / p_in`` (``p_in = rho * R_mix * T_in``, flowchart gas H2 80 /
N2 19.9 / H2O 0.1 vol-%, 80 degC) and by corrected mass flow ``k_m * mdot``. ``k_m`` is the
corrected/actual mass-flow ratio of the map, which is constant per map. The pairing is done
globally by lowest cost (not in point order). A pair is accepted only if the PR differs by
less than 2e-3 and the corrected mass flow by less than 3 % (or 2e-5 kg/s near zero flow).

Reads the .gtc XML directly: no GT licence or API needed.
Output: ``output/reference/reference_data.json`` (one record per measured point) plus a summary.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from blower2032.gas import FLOWCHART_GAS, mixture_props
from blower2032.gtc_reader import (GtcText, FANMAP_EFF, FANMAP_MFR, FANMAP_PR, FANMAP_RPM, XYZ_X, XYZ_Y,
                                  XYZ_Z, SCATTER_DEP, SCATTER_IND1, SCATTER_IND2)

from blower2032.paths import REFERENCE_JSON, original_gtc

DENSITIES = {"03": 0.3, "05": 0.5, "07": 0.7}
MAP_OF_RHO = {0.3: "Map3", 0.5: "Map4", 0.7: "Map5"}
T_IN_K = 273.15 + 80.0
PR_TOL = 2e-3
MDOT_TOL_REL, MDOT_TOL_ABS = 0.03, 2e-5


def _first_pass_k_m(lines, groups, pts, p_in):
    """Corrected/actual mass-flow ratio of a map from a PR-only match on flowing points."""
    ratios = []
    for (dps, mfs, _), g in zip(lines, groups):
        cand = [p for p in pts if p[0] == g]
        for dp, mf in zip(dps, mfs):
            if mf > 1e-3:
                b = min(cand, key=lambda p: abs(p[2] - (1.0 + dp / p_in)))
                ratios.append(b[1] / mf)
    return statistics.median(ratios)


def extract(gtc: GtcText):
    gas = mixture_props(FLOWCHART_GAS, T_IN_K)
    records, match_stats, map_info = [], [], {}
    for code, rho in DENSITIES.items():
        p_in = rho * gas["R"] * T_IN_K  # Pa
        fm = gtc.arrays(MAP_OF_RHO[rho])
        pts = list(zip(fm[FANMAP_RPM], fm[FANMAP_MFR], fm[FANMAP_PR], fm[FANMAP_EFF]))
        groups = sorted(set(fm[FANMAP_RPM]))
        speeds, lines = [], []
        for speed in range(3000, 25001, 1000):
            xyz = gtc.arrays(f"{code}_{speed}")
            if xyz:
                speeds.append(speed)
                lines.append((xyz[XYZ_X], xyz[XYZ_Y], xyz[XYZ_Z]))
        if len(groups) != len(speeds):
            raise RuntimeError(f"{MAP_OF_RHO[rho]}: {len(groups)} map speed lines but "
                               f"{len(speeds)} XYZ speed lines; rank pairing is not valid")
        dup = {}
        for i, s1 in enumerate(speeds):
            for s0 in speeds[:i]:
                if lines[i] == lines[speeds.index(s0)]:
                    dup[s1] = s0
        k_m = _first_pass_k_m(lines, groups, pts, p_in)
        map_info[str(rho)] = dict(map=MAP_OF_RHO[rho], k_m=k_m, duplicate_tables=dup,
                                  speed_ratio=statistics.median(g / s for g, s in zip(groups, speeds)))
        for speed, (dps, mfs, pels), g in zip(speeds, lines, groups):
            cand = [p for p in pts if p[0] == g]
            meas = [(1.0 + dp / p_in, mf) for dp, mf in zip(dps, mfs)]
            # all candidate pairs within tolerance, cheapest first
            pairs = []
            for i, (pr_x, mf) in enumerate(meas):
                for j, p in enumerate(cand):
                    e_pr = abs(p[2] - pr_x)
                    e_m = abs(p[1] - k_m * mf)
                    tol_m = max(MDOT_TOL_REL * k_m * mf, MDOT_TOL_ABS * k_m)
                    if e_pr < PR_TOL and e_m < tol_m:
                        pairs.append((e_pr / PR_TOL + e_m / tol_m, i, j, e_pr, e_m / max(k_m * mf, 1e-12)))
            pairs.sort()
            got_i, got_j, best = set(), set(), {}
            for cost, i, j, e_pr, e_m in pairs:
                if i in got_i or j in got_j:
                    continue
                got_i.add(i); got_j.add(j)
                best[i] = (j, e_pr, e_m)
            for i, (dp, mf, pel) in enumerate(zip(dps, mfs, pels)):
                rec = dict(rho=rho, speed=speed, p_in=p_in, T_in=T_IN_K, dp=dp, pr=meas[i][0],
                           mdot=mf, p_el=pel, eff=None, map_rpm=g, map_mdot_corr=None,
                           match_err_pr=None, match_err_mdot=None,
                           table_duplicate_of=dup.get(speed))
                if i in best:
                    j, e_pr, e_m = best[i]
                    p = cand[j]
                    rec.update(eff=p[3], map_mdot_corr=p[1], match_err_pr=e_pr, match_err_mdot=e_m,
                               pr_map=p[2])
                records.append(rec)
            match_stats.append((rho, speed, len(dps), len(cand), len(best)))
    heat = gtc.arrays("HeatInput")
    heat_tab = dict(mdot=heat[SCATTER_IND1], dp=heat[SCATTER_IND2], q=heat[SCATTER_DEP])
    return records, match_stats, heat_tab, gas, map_info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gtc", default=str(original_gtc()))
    ap.add_argument("--out", default=str(REFERENCE_JSON))
    a = ap.parse_args(argv)
    records, stats, heat, gas, info = extract(GtcText(Path(a.gtc)))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(source=a.gtc, gas=gas, matching="exact speed line, PR + corrected mdot",
                                   map_info=info, points=records, match=stats, heat=heat),
                              indent=1), encoding="utf-8")
    matched = sum(1 for r in records if r["eff"] is not None)
    print(f"{len(records)} measured points, {matched} matched to a FanMap efficiency -> {out}")
    for rho, i in info.items():
        print(f"rho={rho}: {i['map']} corrected/actual speed {i['speed_ratio']:.4f}, mass flow k_m {i['k_m']:.4f}")
    for s in stats:
        if s[2] != s[4]:
            print(f"  rho {s[0]} N {s[1]}: {s[2]} measured, {s[3]} map points, {s[4]} matched")


if __name__ == "__main__":
    sys.exit(main())
