"""Shape-constrained smoothing of the measured compressor map speed lines (model R2).

Why: GT pre-processes a CompressorMap per speed line and requires "pressure ratios ... monotonically
decreasing with increasing flow rate for each speed line" (GT alert). The supplier lines are measurement
data with scatter of the same size as the signal at low speed (3000 rpm: PR 1.000-1.004, scatter up to
0.007). GT's rebuilt map then gives near-zero or negative efficiency near PR 1 at 3400-6500 rpm, and the
open-bench run-ups blow up thermally (R2 runs 1 and 2, 2026-12-04).

Method (per speed line, measured flow points kept, only PR and efficiency values are replaced):

* Penalized B-splines (P-splines; Eilers & Marx 1996, "Flexible smoothing with B-splines and
  penalties", Statistical Science 11): cubic B-spline basis on equally spaced knots, second-order
  difference penalty on the coefficients.
* Shape constraint for the pressure ratio as in shape-constrained P-splines (Pya & Wood 2015,
  "Shape constrained additive models", Statistics and Computing 25): the coefficients are
  reparameterised as a start value minus cumulative non-negative steps, which makes the fitted
  speed line strictly decreasing in flow (sufficient condition for B-splines). Solved as a bounded
  linear least-squares problem (scipy.optimize.lsq_linear).
* Efficiency: same P-spline, coefficients bounded below by ETA_FLOOR (B-splines are a partition of
  unity, so the fitted efficiency cannot fall below it). No shape constraint beyond smoothness.
  The efficiency is fitted along the smoothed speed line (normalised arc length in corrected flow and
  PR, scaled by the map ranges), not over flow alone: some low-speed lines are almost vertical
  (Map3 4000 rpm: 12 points within 1.60-1.66 g/s), where a fit over flow cannot separate the points.
  The floor matters physically: the efficiency tends to 0 at PR 1 (no isentropic work) while GT
  computes the outlet temperature from the ideal rise divided by the efficiency.
* The smoothing parameter of each fit is chosen by generalised cross-validation (GCV; Craven &
  Wahba 1979) on the unconstrained P-spline, then the constrained fit uses it.

Diagnostics written by the caller: RMS and maximum change per line against the raw data, number of
monotonicity violations before/after, and crossings between neighbouring speed lines.
No point is added and no line is extended: extrapolation stays with GT's own pre-processing.
"""
from __future__ import annotations

import itertools

import numpy as np
from scipy.interpolate import BSpline
from scipy.optimize import lsq_linear

DEGREE = 3
ETA_FLOOR = 0.01
PR_MIN_STEP = 1e-7      # minimum PR drop between neighbouring points (GT rejects flat segments)
LAMBDAS = np.logspace(-4, 4, 33)


def _basis(x: np.ndarray, n: int):
    nseg = int(min(10, max(3, n // 3)))
    lo, hi = x.min(), x.max()
    dx = (hi - lo) / nseg
    knots = lo + dx * np.arange(-DEGREE, nseg + DEGREE + 1)
    B = BSpline.design_matrix(np.clip(x, lo, hi - 1e-12 * (hi - lo)), knots, DEGREE).toarray()
    nb = B.shape[1]
    D = np.diff(np.eye(nb), 2, axis=0)
    return B, D


def _gcv_lambda(B, D, y):
    best = None
    for lam in LAMBDAS:
        A = B.T @ B + lam * D.T @ D
        H = B @ np.linalg.solve(A, B.T)
        r = y - H @ y
        edf = np.trace(H)
        n = len(y)
        if n - edf <= 0.5:
            continue
        g = n * float(r @ r) / (n - edf) ** 2
        if best is None or g < best[0]:
            best = (g, lam, edf)
    return best[1], best[2]


def smooth_line_pr(x, pr):
    """Strictly decreasing P-spline of PR-1 over flow. Returns fitted PR, lambda, edf."""
    x, y = np.asarray(x, float), np.asarray(pr, float) - 1.0
    scale = max(np.ptp(y), 1e-9)
    ys = (y - y.mean()) / scale
    B, D = _basis(x, len(x))
    lam, edf = _gcv_lambda(B, D, ys)
    nb = B.shape[1]
    # alpha_j = c - sum_{k<=j} beta_k, beta_k >= eps  ->  T @ [c, beta_1..beta_{nb-1}]
    T = np.zeros((nb, nb))
    T[:, 0] = 1.0
    for j in range(1, nb):
        T[j:, j] = -1.0
    A = np.vstack([B @ T, np.sqrt(lam) * D @ T])
    b = np.concatenate([ys, np.zeros(D.shape[0])])
    eps = 1e-6
    lb = np.r_[-np.inf, np.full(nb - 1, eps)]
    sol = lsq_linear(A, b, bounds=(lb, np.full(nb, np.inf)), method="bvls")
    fit = B @ (T @ sol.x) * scale + y.mean()
    for i in range(1, len(fit)):            # strict decrease at the data points, step >= PR_MIN_STEP
        fit[i] = min(fit[i], fit[i - 1] - PR_MIN_STEP)
    return fit + 1.0, lam, edf


def smooth_line_eff(x, eff):
    x, y = np.asarray(x, float), np.asarray(eff, float)
    B, D = _basis(x, len(x))
    lam, edf = _gcv_lambda(B, D, y)
    nb = B.shape[1]
    A = np.vstack([B, np.sqrt(lam) * D])
    b = np.concatenate([y, np.zeros(D.shape[0])])
    sol = lsq_linear(A, b, bounds=(np.full(nb, ETA_FLOOR), np.full(nb, 1.0)), method="bvls")
    return B @ sol.x, lam, edf


def _violations(x, pr):
    o = np.argsort(x)
    return int(np.sum(np.diff(np.asarray(pr)[o]) > 0))


def smooth_map(rpm, mdot, pr, eff):
    """Smooth every speed line of one map. Returns (pr_new, eff_new, per-line stats).
    Row order and flow values are unchanged."""
    rpm, mdot, pr, eff = (np.asarray(v, float) for v in (rpm, mdot, pr, eff))
    pr_new, eff_new = pr.copy(), eff.copy()
    stats = []
    start = 0
    for n, grp in itertools.groupby(rpm):
        cnt = len(list(grp))
        idx = np.arange(start, start + cnt)
        start += cnt
        o = idx[np.argsort(mdot[idx])]
        p_fit, lam_p, edf_p = smooth_line_pr(mdot[o], pr[o])
        ds = np.hypot(np.diff(mdot[o]) / np.ptp(mdot), np.diff(p_fit) / np.ptp(pr))
        s = np.concatenate([[0.0], np.cumsum(np.maximum(ds, 1e-9))])   # arc length along the line
        e_fit, lam_e, edf_e = smooth_line_eff(s, eff[o])
        pr_new[o], eff_new[o] = p_fit, e_fit
        dp = p_fit - pr[o]
        de = e_fit - eff[o]
        stats.append(dict(speed_corr=n, points=cnt,
                          pr_violations_before=_violations(mdot[o], pr[o]),
                          pr_violations_after=_violations(mdot[o], p_fit),
                          pr_rms_change=float(np.sqrt(np.mean(dp ** 2))), pr_max_change=float(np.max(np.abs(dp))),
                          pr_range=float(np.ptp(pr[o])),
                          eff_rms_change=float(np.sqrt(np.mean(de ** 2))), eff_max_change=float(np.max(np.abs(de))),
                          lam_pr=float(lam_p), edf_pr=float(edf_p), lam_eff=float(lam_e), edf_eff=float(edf_e)))
    return pr_new, eff_new, stats


def line_crossings(rpm, mdot, pr):
    """Number of speed-line pairs (neighbours) where the higher speed has a lower PR somewhere in the
    common flow range (checked on 50 points by linear interpolation)."""
    rpm, mdot, pr = (np.asarray(v, float) for v in (rpm, mdot, pr))
    lines = []
    for n in sorted(set(rpm)):
        m = rpm == n
        o = np.argsort(mdot[m])
        lines.append((n, mdot[m][o], pr[m][o]))
    bad = []
    for (n0, x0, p0), (n1, x1, p1) in zip(lines, lines[1:]):
        lo, hi = max(x0.min(), x1.min()), min(x0.max(), x1.max())
        if hi <= lo:
            continue
        xs = np.linspace(lo, hi, 50)
        if np.any(np.interp(xs, x1, p1) < np.interp(xs, x0, p0) - 1e-9):
            bad.append((n0, n1))
    return bad


# ----------------------------------------------------------------------------- command line
from blower2032.paths import MAPS_DIR, SMOOTHED_JSON, original_gtc  # noqa: E402

MAP_NAMES = ("Map3", "Map4", "Map5")          # rho 0.3 / 0.5 / 0.7


def main(argv=None):
    """Read the raw maps from the compound, write the smoothed maps the GT model takes.

    Output in --out (default 03_Python/output/maps/):
      2032_compressor_maps_smoothed.json  arrays per map (read by build_r2.py), statistics, method
      <map>_smoothed.csv                  speed, mass flow, PR raw/smoothed, efficiency raw/smoothed
      <map>_smoothing.png                 raw points and smoothed lines, every speed line
      SMOOTHING.md                        per-line changes and checks
    """
    import argparse
    import csv
    import json
    import time
    from pathlib import Path

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from blower2032.gtc_reader import GtcText, FANMAP_EFF, FANMAP_MFR, FANMAP_PR, FANMAP_RPM

    ap = argparse.ArgumentParser(description=main.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gtc", default=str(original_gtc()),
                    help="compound with the raw supplier maps Map3/Map4/Map5 (only read)")
    ap.add_argument("--out", default=str(MAPS_DIR))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    g = GtcText(Path(a.gtc))
    result = dict(source=str(a.gtc), created=time.strftime("%Y-%m-%d %H:%M"), method=__doc__.strip(),
                  eta_floor=ETA_FLOOR, maps={})
    md = ["# Smoothed compressor maps (2032)", "",
          f"Source: `{a.gtc}` (raw supplier data, unchanged). Created {result['created']} by "
          "`03_Python/smooth_maps.py`.", "",
          "Method: shape-constrained P-splines per speed line (Eilers & Marx 1996; Pya & Wood 2015), "
          "pressure ratio strictly decreasing with flow, efficiency smooth and >= "
          f"{ETA_FLOOR}, smoothing parameter by GCV. Flow values and row order unchanged; no point added.", ""]
    for name in MAP_NAMES:
        arr = g.arrays(name)
        rpm, mdot, pr, eff = arr[FANMAP_RPM], arr[FANMAP_MFR], arr[FANMAP_PR], arr[FANMAP_EFF]
        pr_s, eff_s, stats = smooth_map(rpm, mdot, pr, eff)
        cross_raw, cross_s = line_crossings(rpm, mdot, pr), line_crossings(rpm, mdot, pr_s)
        result["maps"][name] = dict(speed_corr=list(rpm), mdot_corr=list(mdot), pr=[float(v) for v in pr_s],
                                    eff=[float(v) for v in eff_s], pr_raw=list(pr), eff_raw=list(eff),
                                    lines=stats, crossings_raw=cross_raw, crossings_smoothed=cross_s)
        with open(out / f"{name}_smoothed.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["speed_corr_rpm", "mdot_corr_kg_s", "pr_raw", "pr_smoothed", "eff_raw", "eff_smoothed"])
            w.writerows(zip(rpm, mdot, pr, pr_s, eff, eff_s))
        # plots
        speeds = sorted(set(rpm))
        fig, axs = plt.subplots(1, 2, figsize=(15, 6))
        cmap = plt.get_cmap("viridis")
        for k, n in enumerate(speeds):
            m = np.asarray(rpm) == n
            o = np.argsort(np.asarray(mdot)[m])
            x = np.asarray(mdot)[m][o] * 1e3
            c = cmap(k / max(len(speeds) - 1, 1))
            axs[0].plot(x, np.asarray(pr)[m][o], ".", color=c, ms=3)
            axs[0].plot(x, np.asarray(pr_s)[m][o], "-", color=c, lw=1)
            axs[1].plot(x, np.asarray(eff)[m][o], ".", color=c, ms=3)
            axs[1].plot(x, np.asarray(eff_s)[m][o], "-", color=c, lw=1)
        axs[0].set(xlabel="corrected mass flow [g/s]", ylabel="pressure ratio [-]",
                   title=f"{name}: points raw, lines smoothed")
        axs[1].set(xlabel="corrected mass flow [g/s]", ylabel="isentropic efficiency [-]", title=name)
        for ax in axs:
            ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(out / f"{name}_smoothing.png", dpi=130)
        plt.close(fig)
        vb = sum(s["pr_violations_before"] for s in stats)
        va_ = sum(s["pr_violations_after"] for s in stats)
        md += [f"## {name}", "",
               f"{len(rpm)} points, {len(stats)} speed lines. PR reversals {vb} -> {va_}. "
               f"Crossing neighbour lines: raw {len(cross_raw)}, smoothed {len(cross_s)}.", "",
               "| speed (actual rpm, approx.) | points | PR reversals before/after | PR range | PR change rms / max | "
               "efficiency change rms / max |", "|---|---|---|---|---|---|"]
        for s in stats:
            md.append(f"| {s['speed_corr'] / 0.4577:.0f} | {s['points']} | {s['pr_violations_before']}/"
                      f"{s['pr_violations_after']} | {s['pr_range']:.4f} | {s['pr_rms_change']:.5f} / "
                      f"{s['pr_max_change']:.5f} | {s['eff_rms_change']:.4f} / {s['eff_max_change']:.4f} |")
        md.append("")
        print(f"{name}: PR reversals {vb} -> {va_}; crossings {len(cross_raw)} -> {len(cross_s)}; "
              f"max PR change {max(s['pr_max_change'] for s in stats):.4f}, "
              f"max eff change {max(s['eff_max_change'] for s in stats):.4f}")
    (out / SMOOTHED_JSON.name).write_text(json.dumps(result, indent=1), encoding="utf-8")
    (out / "SMOOTHING.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"-> {out / SMOOTHED_JSON.name}")


if __name__ == "__main__":
    import sys
    sys.exit(main())
