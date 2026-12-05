"""Accuracy report of the 2032 blower model -> output/results_<model>/report.html and summary.csv.

Works with whatever is in the results folder (RES, set by cli_runner.py):
* always: the offline analysis of the model data (reference_data.json, no GT needed) and the
  results already stored in 01_StandAlone/2032.glx (read with glx_reader, no GT licence);
* when present: the simulation suites written by cli_runner.py (<suite>.json).
"""
from __future__ import annotations

import base64
import csv
import html
import io
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from . import glx_reader
from . import suites as S
from .gas import FLOWCHART_GAS, enthalpy, isentropic_outlet_T, mixture_props, outlet_T_from_efficiency

from .paths import BENCH_GLX, MODEL_DIR, results_dir

MODEL_LABEL = "orig"     # "r1"/"r2": the suites ran on 2032-R1/-R2 (set by cli_runner.py)
RES = results_dir(MODEL_LABEL)
MECHEFF_FAN = 0.96 * 0.94          # FanSpecs 'Pierburg' MECHEFF
GAS = FLOWCHART_GAS

# ------------------------------------------------------------------------------ helpers
def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _img(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    _plt().close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>'


def _f(v, nd=3):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "–"
    if isinstance(v, (int, float)):
        return f"{v:.{nd}f}"
    return html.escape(str(v))


def _table(headers: List[str], rows: List[List], nd=3) -> str:
    h = "".join(f"<th>{html.escape(x)}</th>" for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{_f(c, nd) if not isinstance(c, str) else c}</td>" for c in r)
                   + "</tr>" for r in rows)
    return f"<table><tr>{h}</tr>{body}</table>"


SUMMARY: List[Dict] = []


def _sum(suite, case, label, qty, sim, ref, unit=""):
    err = None
    if unit == "°C":                       # temperatures: absolute difference in K
        err = (sim - ref) if sim is not None and ref is not None else None
    elif sim is not None and ref not in (None, 0):
        err = (sim - ref) / abs(ref)
    SUMMARY.append(dict(suite=suite, case=case, label=label, quantity=qty, unit=unit,
                        sim=sim, ref=ref, rel_error=err))
    return err


# ------------------------------------------------------------------------ model emulators
class HeatTable:
    """Emulates the MultiDScatterData 'HeatInput' lookup (3 nearest points, normalised)."""

    def __init__(self, heat: Dict):
        self.m = np.asarray(heat["mdot"], float)
        self.dp = np.asarray(heat["dp"], float)
        self.q = np.asarray(heat["q"], float)
        self.sm = self.m.max() - self.m.min()
        self.sd = self.dp.max() - self.dp.min()
        self.mode = "idw"

    def _nn(self, m, dp, k=3):
        d = np.hypot((self.m - m) / self.sm, (self.dp - dp) / self.sd)
        idx = np.argsort(d)[:k]
        return idx, d[idx]

    def __call__(self, m, dp):
        idx, d = self._nn(m, dp)
        if self.mode == "mean" or d.min() < 1e-12:
            return float(self.q[idx[0]]) if d.min() < 1e-12 else float(self.q[idx].mean())
        w = 1.0 / d
        return float((w * self.q[idx]).sum() / w.sum())

    def spread(self, m, dp, radius=0.02):
        """Range of tabulated Q within a normalised radius: how ambiguous Q(mdot, dP) is."""
        d = np.hypot((self.m - m) / self.sm, (self.dp - dp) / self.sd)
        sel = self.q[d <= radius]
        return (float(sel.min()), float(sel.max()), int(sel.size)) if sel.size else (None, None, 0)


class PowerMap:
    """Emulates the electrical-power lookup: per (density, speed) table P_el(dP, mdot) with
    linear interpolation on a triangulation; linear between the bracketing densities/speeds."""

    def __init__(self, points: List[Dict]):
        from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
        self.tabs = {}
        groups: Dict[tuple, list] = {}
        for p in points:
            groups.setdefault((p["rho"], p["speed"]), []).append(p)
        for k, pts in groups.items():
            xy = np.array([[p["dp"] / 6e4, p["mdot"] / 0.017] for p in pts])
            z = np.array([p["p_el"] for p in pts])
            self.tabs[k] = (LinearNDInterpolator(xy, z), NearestNDInterpolator(xy, z))
        self.rhos = sorted({k[0] for k in self.tabs})
        self.speeds = sorted({k[1] for k in self.tabs})

    def _tab(self, rho, n, dp, m):
        lin, near = self.tabs[(rho, n)]
        v = float(lin(dp / 6e4, m / 0.017))
        return v if not math.isnan(v) else float(near(dp / 6e4, m / 0.017))

    @staticmethod
    def _bracket(vals, x):
        x = min(max(x, vals[0]), vals[-1])
        for a, b in zip(vals, vals[1:]):
            if a <= x <= b:
                return a, b, (x - a) / (b - a) if b > a else 0.0
        return vals[-1], vals[-1], 0.0

    def __call__(self, rho, n, dp, m):
        r0, r1, fr = self._bracket(self.rhos, rho)
        n0, n1, fn = self._bracket(self.speeds, n)
        def at(r):
            return (1 - fn) * self._tab(r, n0, dp, m) + fn * self._tab(r, n1, dp, m)
        return (1 - fr) * at(r0) + fr * at(r1)


# ------------------------------------------------------------------------ offline analysis
def section_map_data(ref: Dict) -> str:
    out = ["<h2>2 Offline analysis of the model data (no GT needed)</h2>"]
    pts = [p for p in ref["points"] if p.get("eff") is not None]
    # 2.1 correction used to build the FanMaps
    rows = []
    for rho in (0.3, 0.5, 0.7):
        sel = [p for p in pts if p["rho"] == rho]
        if not sel:
            continue
        p_in = float(np.median([p["p_in"] for p in sel]))
        T = float(np.median([p["T_in"] for p in sel]))
        R = mixture_props(GAS, T)["R"]
        n_f = float(np.median([p["map_rpm"] / p["speed"] for p in sel]))
        m_f = float(np.median([p["map_mdot_corr"] / p["mdot"] for p in sel if p["mdot"] > 0]))
        n_exp = math.sqrt(287.0 * 298.0 / (R * T))
        m_exp = math.sqrt(R * T / (287.0 * 298.0)) * 1e5 / p_in
        rows.append([f"{rho}", p_in / 1e5, n_f, n_exp, m_f, m_exp])
    out.append("<h3>2.1 How the FanMap objects were corrected</h3>"
               "<p>The XYZ tables of the power lookup hold the measured points in real units. "
               "The FanMaps Map3/4/5 hold the same points as corrected speed and corrected mass "
               "flow. Comparing the two shows which correction was used to build the maps: a "
               "compressible correction with the real gas constant of the H2-80 gas "
               "(R = 1154 J/kg K) at 80 °C, referred to 1 bar / 298 K / R = 287.</p>")
    out.append(_table(["map ρ [kg/m³]", "p_in [bar]", "N_corr/N in map", "expected √(R_ref T_ref / R T)",
                       "ṁ_corr/ṁ in map", "expected"], rows))
    out.append("<p><b>Consequence.</b> The map speed lines run from 1370 to 11430 corrected rpm "
               "(3000–25000 rpm real). GT corrects with the reference R of the map ('def' = 287), "
               "not with the anode gas: in the stored bench results it reports a corrected speed of "
               "22 915 rpm for 24 978 rpm (factor √(298/T_in) only). The lookup is therefore done "
               "about 2× above the measured speed lines, in the region that GT extrapolates up to "
               "RPMMAX = 30 000. The FanMaps should be rebuilt with the correction GT applies, or the "
               "map reference conditions set to the gas the map was measured with. "
               "Section 3 shows what this does at the measured bench points.</p>")
    # 2.2 efficiency definition
    rows = []
    for rho in (0.3, 0.5, 0.7):
        sel = [p for p in ref["points"] if p["rho"] == rho and p["eff"] and p["eff"] > 0.02
               and p["mdot"] > 5e-4 and p["p_el"] > 0]
        r = []
        for p in sel:
            T2s = isentropic_outlet_T(GAS, p["T_in"], p["pr"])
            P_is = p["mdot"] * (enthalpy(GAS, T2s) - enthalpy(GAS, p["T_in"]))
            r.append(P_is / p["p_el"] / p["eff"])
        if r:
            rows.append([f"{rho}", len(r), float(np.median(r)), float(np.percentile(r, 10)),
                         float(np.percentile(r, 90))])
    out.append("<h3>2.2 Efficiency in the maps compared with the electrical power</h3>"
               "<p>Ratio (P_is / P_el) / η_map per measured point, with P_is calculated from ṁ, "
               "PR and T_in using the GT caloric data of the H2-80 gas. A ratio of 1 would mean "
               "η_map = P_is / P_el (electrical → isentropic). A ratio of "
               f"{MECHEFF_FAN:.3f} would mean η_map = P_is / (MECHEFF·P_el).</p>")
    out.append(_table(["ρ", "points", "median", "p10", "p90"], rows))
    out.append(f"<p>The median is about {MECHEFF_FAN:.2f}: the map efficiency appears to have been derived as "
               "P_is / (0.9024·P_el), with 0.9024 the MECHEFF of the FanSpecs. In the simulation, however, P_el "
               "comes from a separate lookup and is not tied to the Fan template power, so the share of P_el "
               "that does not reach the gas is not a fixed 9.8 %: see the power-accounting check in the "
               "steady_map section and finding F4.</p>")
    return "\n".join(out)


def section_bench(ref: Dict, heat: HeatTable, pmap: PowerMap) -> str:
    out = ["<h2>3 Stored results of the test bench (01_StandAlone/2032.glx)</h2>"]
    if not BENCH_GLX.exists():
        return out[0] + "<p>01_StandAlone/2032.glx not found.</p>"
    r = glx_reader.read_case_rlts(BENCH_GLX, glx_reader.FAN_CASE_RLTS_DB)  # original bench: Fan names
    mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(BENCH_GLX.stat().st_mtime))
    out.append(f"<p>Results written {mtime}, read straight from the GLX database. They come from an "
               "earlier state of the compound, in which the speed request entered the compound in rpm. "
               "The current compound multiplies the request by 220, so the same bench would now "
               "ask for 220× the speed (see finding F1). The values still show how the template, the "
               "power lookup and the heat path behave.</p>")
    # Q emulation check: choose the variant that reproduces GT
    best = None
    for mode in ("idw", "mean"):
        heat.mode = mode
        err = [abs(heat(r["mdot"][c], r["dp_signal"][c]) - r["Q_table"][c]) for c in r["Q_table"]]
        if best is None or max(err) < best[1]:
            best = (mode, max(err))
    heat.mode = best[0]
    rows, rows2 = [], []
    for i, m in enumerate(S.GTM_POINTS):
        c = i + 1
        g = lambda k: r.get(k, {}).get(c)  # noqa: E731
        lab = f"C{i} {m['speed']} rpm"
        mdot_ref = m["mdot_kgh"] / 3600
        pr_sim = g("p_out_fan") / g("p_in_fan")
        T_port = g("T_outlet_port") - 273.15
        rows.append([lab, g("speed"), g("mdot") * 3600, m["mdot_kgh"], pr_sim, m["pr"],
                     g("T_out_fan") - 273.15, T_port, m["T_out"], g("eff") * 100, g("map_pos")])
        if m.get("exclude"):
            rows[-1][0] = lab + " (excluded)"
        else:
            _sum("bench_glx", c, lab, "mass flow", g("mdot") * 3600, m["mdot_kgh"] or None, "kg/h")
            _sum("bench_glx", c, lab, "pressure ratio", pr_sim, m["pr"])
            _sum("bench_glx", c, lab, "outlet T (compound outlet)", T_port, m["T_out"], "°C")
        # power lookup with the correct dP, heat, energy balance
        rho, dp, md = g("rho_sensed"), g("dp_signal"), g("mdot")
        p_ok = pmap(rho, g("speed"), dp, md)
        q_ok = heat(md, dp)
        lo, hi, n = heat.spread(md, dp)
        cp = g("cp_gas")
        T_in = m["T_in"]
        T_est = (T_in + (p_ok - q_ok) / (mdot_ref * cp)) if mdot_ref > 0 else None
        rows2.append([lab, dp, g("dp_lookup_in"), g("P_el"), p_ok, g("P_total"), g("P_fluid"),
                      g("Q_table"), q_ok, f"{_f(lo, 0)}–{_f(hi, 0)} ({n})",
                      g("P_fluid") - g("Q_table"), T_est, m["T_out"]])
    out.append("<h3>3.1 Results against the measured targets in the bench Case Setup</h3>")
    out.append(_table(["case", "fan speed [rpm]", "ṁ sim [kg/h]", "ṁ target [kg/h]", "PR sim (fan)",
                       "PR target", "T fan outlet [°C]", "T compound outlet [°C]", "T_out target [°C]",
                       "η sim [%]", "map (blade pos.)"], rows, 3))
    out.append("<p>C0 (25 000 rpm) matches the mass flow within 1 % and C2 gives 9.1 instead of 8.6 kg/h. "
               "C4 (10 000 rpm) gives 5.5 instead of 18.0 kg/h, but its target contradicts the supplier's "
               "measured map lines (about 5–9 kg/h at that speed and ΔP), so C4 is left out of the "
               "accuracy statistics. In C1 and C3 the target flow is 0; "
               "the model delivers 4.7 and 0.9 kg/h there. The fan also has to overcome the hoses and "
               "orifices of the bench and the compound, so its PR is slightly above the "
               "boundary-to-boundary target PR. With the correct P_el the energy estimate in 3.2 "
               "gives 93.4 / 75.6 / 78.2 °C for C0 / C2 / C4 against 91.0 / 72.1 / 75.3 °C measured, "
               "i.e. 2.4–3.5 K high (the estimate ignores heat loss through the hose wall). In C3 the compound outlet is at −47 °C: the heat table removes "
               "162 W from 0.24 g/s of gas (finding F5).</p>")
    out.append("<h3>3.2 Power lookup, heat to the coolant and energy balance</h3>"
               f"<p>Q emulation: 3 nearest points, normalised by the data range, {best[0]} average; "
               f"largest deviation from GT's own value at these points {best[1]:.2f} W. "
               "'P_el correct' interpolates the XYZ tables at the real ΔP. "
               "T_out estimate = T_in + (P_el − Q)/(ṁ_target·cp), i.e. all electrical power except "
               "Q into the gas, at the measured flow.</p>")
    out.append(_table(["case", "ΔP signal [Pa]", "ΔP seen by lookup [Pa]", "P_el model [W]",
                       "P_el correct [W]", "fan P_total [W]", "fan P_fluid [W]", "Q model [W]",
                       "Q emulated [W]", "Q range near point [W] (n)", "net to gas P_fluid−Q [W]",
                       "T_out estimate [°C]", "T_out target [°C]"], rows2, 1))
    out.append("<p><b>Power lookup unit error (F2).</b> The link from <i>deltaP-Blower</i> to input 3 of "
               "<i>Lookup-BlowerElectricPower</i> is declared in mbar (unit 285), but the MathEquation "
               "gives Pa. The lookup receives 100× the pressure rise (1.15 MPa instead of 11.5 kPa in C0) "
               "and evaluates the XYZ tables far outside their range (0–59 kPa). The output "
               "<i>PowerConsumption</i> is therefore extrapolated and does not match the measured map. "
               "The heat lookup is not affected: its inputs are 'ign' and get the Pa value.</p>")
    return "\n".join(out)


def section_heat(heat: HeatTable, ref: Dict) -> str:
    plt = _plt()
    out = ["<h2>4 Heat to the coolant: how it is calculated</h2>",
           "<p>The heat is not calculated physically. <i>HeatTransfereCoolant</i> looks up Q in the "
           "scatter table <i>HeatInput</i> (3328 points; inputs ṁ [kg/s] and ΔP = Pout − Pin [Pa], "
           "3-point normalised averaging). The same Q is added to the coolant volume "
           "<i>HeatAddition-1</i> (0.5 L) and, through Gain −1, taken from the gas volume "
           "<i>HeatAddition-1-1</i> (0.1 L) downstream of the fan. Neither the gas nor the coolant "
           "temperature, the coolant flow, the speed or the density enters Q.</p>"]
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    sc = ax[0].scatter(heat.m * 3600, heat.q, c=heat.dp / 100, s=4, cmap="viridis")
    fig.colorbar(sc, ax=ax[0], label="ΔP [mbar]")
    ax[0].set_xlabel("ṁ [kg/h]"); ax[0].set_ylabel("Q to coolant [W]"); ax[0].grid(alpha=.3)
    ax[0].set_title("HeatInput table")
    # Q against P_el of the matching measured points
    pts = [p for p in ref["points"] if p["p_el"] > 0]
    pm = PowerMap(ref["points"])
    qx, qy, col = [], [], []
    for p in pts[::3]:
        qx.append(p["p_el"]); qy.append(heat(p["mdot"], p["dp"])); col.append(p["rho"])
    sc2 = ax[1].scatter(qx, qy, c=col, s=5, cmap="plasma")
    ax[1].plot([0, max(qx)], [0, max(qx)], "k--", lw=.8, label="Q = P_el")
    fig.colorbar(sc2, ax=ax[1], label="map ρ [kg/m³]")
    ax[1].set_xlabel("P_el of measured point [W]"); ax[1].set_ylabel("Q from HeatInput at same ṁ, ΔP [W]")
    ax[1].grid(alpha=.3); ax[1].legend(); ax[1].set_title("Q against electrical power")
    out.append(_img(fig))
    zero = heat.q[heat.m <= 1e-6]
    out.append(f"<p>At zero flow the table gives up to {zero.max():.0f} W (median {np.median(zero):.0f} W). Without "
               "flow all electrical power becomes heat in the machine, so this is physically plausible as "
               "heat into the coolant. In the model, however, the same Q is taken out of the gas volume, "
               "while the template adds only P_fluid (small at zero flow) to the gas. At small ṁ the gas is "
               "therefore cooled far below the coolant temperature (−47 °C in bench case C3). The "
               "dissipation should be booked as Q_coolant = f(P_el, …) without removing it from the gas. Because the three map densities and all speeds "
               "share one (ṁ, ΔP) plane, points of different operating states lie next to each "
               "other with different Q: the 'Q range' column in 3.2 shows the spread.</p>"
               "<p><b>Energy balance.</b> Gas: + P_fluid (= 0.9024·P_el by the efficiency definition) "
               "− Q. Coolant: + Q. Lost: 0.098·P_el, plus the driveline loss that GT books as "
               "P_total − P_fluid. The shaft object ShaftTurbo adds its own MECHEFF 0.94 friction "
               "(about 74 W in C0), which is counted a second time because the FanSpecs MECHEFF "
               "already contains the factor 0.94.</p>")
    return "\n".join(out)


# --------------------------------------------------------------------- simulation suites
def _rlt(data: Dict) -> Dict[str, Dict[int, float]]:
    if "rlt_db" in data:
        return {k: {int(c): v for c, v in vals.items()} for k, vals in data["rlt_db"].items() if k != "cases"}
    conv = {"bar": 1e5, "kPa": 1e3, "mbar": 100.0, "kW": 1e3, "%": 0.01, "g/s": 1e-3, "C": None}
    out = {}
    for k, e in data.get("rlt", {}).items():
        if k == "cases" or not isinstance(e, dict):
            continue
        u = e.get("unit", "")
        f = conv.get(u, 1.0)
        out[k] = {int(c): (v + 273.15 if f is None else v * f) for c, v in e.get("values", {}).items()}
    return out


def _line_interp(lines, rho, n, dp, key):
    pts = lines.get((rho, n))
    if not pts:
        return None
    x = np.array([p["dp"] for p in pts]); y = np.array([p[key] for p in pts])
    if dp < x.min() or dp > x.max():
        return None
    return float(np.interp(dp, x, y))


def section_suite(suite: str, data: Dict, ref: Dict) -> str:
    rl = _rlt(data)
    cases = data.get("cases", [])
    g = lambda k, c: rl.get(k, {}).get(c)  # noqa: E731
    out = [f"<h3>{suite}</h3>", f"<p>Run status: {html.escape(json.dumps(data.get('status', {}))[:400])}</p>"]
    lines = S.speed_lines(ref)                      # efficiency references
    lines_all = S.speed_lines(ref, need_eff=False)  # mass-flow and power references
    plt = _plt()
    if suite == "steady_map":
        rows = []
        for i, c in enumerate(cases, 1):
            r = c["ref"]
            dp, md = g("dp_fan", i), g("mdot", i)
            if dp is None or md is None:
                rows.append([c["label"]] + [None] * 10); continue
            m_ref = _line_interp(lines_all, r["rho"], r["speed"], dp, "mdot")
            e_ref = _line_interp(lines, r["rho"], r["speed"], dp, "eff")
            p_ref = _line_interp(lines_all, r["rho"], r["speed"], dp, "p_el")
            T_ref = (outlet_T_from_efficiency(GAS, g("T_in_fan", i), g("pr_fan", i), e_ref) - 273.15
                     if e_ref else None)
            rows.append([c["label"], g("map_pos", i), dp, md * 3600, m_ref * 3600 if m_ref else None, g("eff", i) * 100,
                         e_ref * 100 if e_ref else None, g("T_out_fan", i) - 273.15, T_ref,
                         g("P_el", i), p_ref])
            mp = g('map_pos', i)
            tag = f" (map ρ {r['rho']}, model used {round(mp, 2) if mp is not None else '-'})"
            _sum(suite, i, c["label"], "mass flow at fan dP" + tag, md, m_ref, "kg/s")
            _sum(suite, i, c["label"], "efficiency" + tag, g("eff", i), e_ref)
            _sum(suite, i, c["label"], "fan outlet T" + tag, g("T_out_fan", i) - 273.15, T_ref, "°C")
            _sum(suite, i, c["label"], "electrical power" + tag, g("P_el", i), p_ref, "W")
        out.append("<p>Each simulated point is compared with the measured speed line interpolated at the "
                   "<b>simulated fan ΔP</b>, so pressure losses of the hoses do not count as model error.</p>")
        if MODEL_LABEL in ("r1", "r2"):
            out.append("<p><b>Map selection:</b> the 'map used' column is the blade position the model chose. "
                       "In R1 the density is clamped to 0.3–0.7 and passed on unchanged, so every point runs "
                       "on its own map (0.30 / 0.50 / 0.70, within the 0.1–0.2 % density offset at the "
                       "compound inlet). All three densities test the template and map correction.</p>")
        else:
          out.append("<p><b>Map selection:</b> the 'map used' column is the blade position the model chose. "
                   "Points measured at ρ 0.3 and 0.5 run on the next higher map (0.5 and 0.7), because "
                   "the density at the compound inlet is 0.1–0.2 % above the boundary value and "
                   "DensityToRackPosition gives every density above a map value to the next map (F6). "
                   "Only the ρ 0.7 rows test the template and map correction on the right map.</p>")
        acc = []
        for i in range(1, len(cases) + 1):
            pel, pf, pt, q = g("P_el", i), g("P_fluid", i), g("P_total", i), g("Q_table", i)
            qc = g("Q_coolant", i) if MODEL_LABEL in ("r1", "r2") else None
            if pel and pel > 1 and pf is not None:
                acc.append(((pel - pf) / pel, (pel - pt) / pel if pt is not None else np.nan,
                            (pel - pf - q) / pel if q is not None else np.nan,
                            q / pel if q is not None else np.nan, qc / pel if qc is not None else np.nan))
        if acc:
            a_ = np.array(acc, float)
            pc = lambda col: " / ".join(f"{v * 100:.1f}" for v in np.nanpercentile(a_[:, col], [0, 50, 100]))  # noqa: E731
            if MODEL_LABEL in ("r1", "r2"):
                out.append("<p><b>Power accounting (computed from these runs; min / median / max in % of P_el):</b> "
                           f"(P_el − P_fluid)/P_el = {pc(0)}; (P_el − P_fan,total)/P_el = {pc(1)}. "
                           f"Heat to the coolant in R1 = gas-to-coolant heat (effectiveness model, UA 10.5 W/K) "
                           f"+ fan losses (P_fan,total − P_fluid): Q_gas→coolant/P_el = {pc(3)}, "
                           f"Q_coolant/P_el = {pc(4)}. The gas-to-coolant part is taken from the gas, so it can "
                           "exceed the electrical losses without breaking the energy balance; it is bounded by "
                           "the gas-to-coolant temperature difference.</p>")
            else:
              out.append("<p><b>Power accounting (computed from these runs; min / median / max in % of P_el):</b> "
                       f"(P_el − P_fluid)/P_el = {pc(0)}; (P_el − P_fan,total)/P_el = {pc(1)}; "
                       f"(P_el − P_fluid − Q_coolant)/P_el = {pc(2)}. A negative last value means the heat table "
                       "takes more heat than the losses provide. These runs still contain F3 and F6, so the "
                       "numbers mix several causes.</p>")
        out.append(_table(["case", "map used", "fan ΔP [Pa]", "ṁ sim [kg/h]", "ṁ map [kg/h]", "η sim [%]", "η map [%]",
                           "T_out sim [°C]", "T_out from η map [°C]", "P_el sim [W]", "P_el map [W]"], rows, 2))
        fig, axs = plt.subplots(1, 3, figsize=(15, 4.2), sharey=False)
        for ax, rho in zip(axs, (0.3, 0.5, 0.7)):
            for n in S.MAP_SPEEDS:
                pts = lines.get((rho, n), [])
                if pts:
                    l, = ax.plot([p["mdot"] * 3600 for p in pts], [p["dp"] / 100 for p in pts], lw=1)
                    xs = [g("mdot", i) * 3600 for i, c in enumerate(cases, 1)
                          if c["ref"]["rho"] == rho and c["ref"]["speed"] == n and g("mdot", i) is not None]
                    ys = [g("dp_fan", i) / 100 for i, c in enumerate(cases, 1)
                          if c["ref"]["rho"] == rho and c["ref"]["speed"] == n and g("mdot", i) is not None]
                    ax.plot(xs, ys, "o", color=l.get_color(), label=f"{n}")
            ax.set_title(f"ρ = {rho} kg/m³ (line: map, dots: model)")
            ax.set_xlabel("ṁ [kg/h]"); ax.set_ylabel("ΔP [mbar]"); ax.grid(alpha=.3)
        axs[-1].legend(title="rpm", fontsize=7)
        out.append(_img(fig))
    elif suite == "steady_measured":
        rows = []
        for i, c in enumerate(cases, 1):
            r = c["ref"]
            if g("mdot", i) is None:
                rows.append([c["label"]] + [None] * 6); continue
            pr = g("p_out_fan", i) / g("p_in_fan", i)
            Tp = g("T_outlet_port", i) - 273.15
            excl = S.GTM_POINTS[i - 1].get("exclude") if i <= len(S.GTM_POINTS) else None
            rows.append([c["label"] + (" (excluded)" if excl else ""), g("mdot", i) * 3600, r["mdot"] * 3600,
                         pr, r["pr"], Tp, r["T_out"]])
            if excl:
                continue
            _sum(suite, i, c["label"], "mass flow", g("mdot", i), r["mdot"] or None, "kg/s")
            _sum(suite, i, c["label"], "outlet T", Tp, r["T_out"], "°C")
        out.append(_table(["case", "ṁ sim [kg/h]", "ṁ meas [kg/h]", "PR fan sim", "PR meas (bench)",
                           "T_out sim [°C]", "T_out meas [°C]"], rows, 3))
        for j, pt in enumerate(S.GTM_POINTS):
            if pt.get("exclude"):
                out.append(f"<p><b>C{j} excluded from the accuracy statistics:</b> {pt['exclude']}</p>")
    elif suite == "composition":
        rows = []
        for i in range(1, len(cases), 2):
            a, b = cases[i - 1], cases[i]
            vals = []
            for k in ("mdot", "eff", "T_out_fan", "P_el", "T_outlet_port"):
                va, vb = g(k, i), g(k, i + 1)
                vals += [va, vb]
            rows.append([f"ρ {a['ref']['rho']} N {a['ref']['speed']}"] +
                        [v * 3600 if j < 2 and v is not None else (v * 100 if 2 <= j < 4 and v is not None else
                         (v - 273.15 if j in (4, 5, 8, 9) and v is not None else v)) for j, v in enumerate(vals)])
        dif = []
        for i in range(1, len(cases), 2):
            m0, m1, e0, e1 = g("mdot", i), g("mdot", i + 1), g("eff", i), g("eff", i + 1)
            p0, p1, t0, t1 = g("P_el", i), g("P_el", i + 1), g("T_out_fan", i), g("T_out_fan", i + 1)
            if None not in (m0, m1, e0, e1, p0, p1, t0, t1):
                dif.append((abs(m1 / m0 - 1), abs(e1 / e0 - 1), abs(p1 / p0 - 1), t1 - t0))
        txt = ""
        if dif:
            d_ = np.array(dif)
            txt = (f" Computed H2-60 vs H2-80: ṁ within {d_[:, 0].max() * 100:.2f} %, η within "
                   f"{d_[:, 1].max() * 100:.2f} %, P_el within {d_[:, 2].max() * 100:.2f} % (nearly, not exactly, "
                   f"identical); fan outlet temperature +{d_[:, 3].min():.1f} to +{d_[:, 3].max():.1f} K.")
        out.append("<p>Same inlet density, speed and ΔP, H2-80 against H2-60. With the incompressible option "
                   "the template uses the composition only through the density; the outlet temperature "
                   "changes through cp and R." + txt + " H2-60 flowcharts exist in 98_Data as PDF charts only; "
                   "no numeric H2-60 reference was used.</p>")
        out.append(_table(["point", "ṁ H2-80", "ṁ H2-60", "η H2-80 [%]", "η H2-60 [%]", "T_fan H2-80",
                           "T_fan H2-60", "P_el H2-80", "P_el H2-60", "T_out H2-80", "T_out H2-60"], rows, 2))
    elif suite == "density_sweep":
        rows = [[c["ref"]["rho"], g("rho_sensed", i), g("map_pos", i),
                 (g("mdot", i) or 0) * 3600, (g("eff", i) or 0) * 100, g("P_el", i)]
                for i, c in enumerate(cases, 1)]
        out.append(_table(["ρ set", "ρ sensed", "map used", "ṁ [kg/h]", "η [%]", "P_el [W]"], rows, 3))
        fig, ax = plt.subplots(figsize=(6, 3.6))
        ax.plot([r[0] for r in rows], [r[3] for r in rows], "o-")
        ax.set_xlabel("inlet density [kg/m³]"); ax.set_ylabel("ṁ at 20000 rpm, 100 mbar [kg/h]"); ax.grid(alpha=.3)
        out.append(_img(fig))
    elif suite == "transient":
        tdata = data.get("time", {})
        for i, c in enumerate(cases, 1):
            series = tdata.get(str(i)) or tdata.get(i) or {}
            pick = {k: v for k, v in series.items()
                    if any(s in k.lower() for s in ("speed", "mass flow", "temperature", "power", "heat"))}
            if not pick:
                out.append(f"<p>{html.escape(c['label'])}: no time plots stored.</p>"); continue
            fig, axs = plt.subplots(1, 4, figsize=(18, 3.6))
            for k, v in pick.items():
                kl = k.lower()
                if "efficiency" in kl:
                    continue
                if "speed" in kl:
                    ax, y = axs[0], v["y"]
                elif "mass flow" in kl:
                    ax, y = axs[1], [x * 3600 for x in v["y"]]
                elif "temperature" in kl:
                    ax, y = axs[2], [x - 273.15 for x in v["y"]]
                else:
                    ax, y = axs[3], v["y"]
                ax.plot(v["t"], y, lw=1, label=k.split("::")[-1].strip()[:45])
            for ax, t in zip(axs, ("speed [rpm]", "mass flow [kg/h]", "temperature [°C]", "power / heat [W]")):
                ax.set_title(f"{c['label']}: {t}", fontsize=9); ax.set_xlabel("t [s]"); ax.grid(alpha=.3)
                ax.legend(fontsize=6)
            out.append(_img(fig))
            sp = next((v for k, v in pick.items() if "Pierburg-ARB" in k and "fan speed" in k.lower()), None) or                 next((v for k, v in pick.items() if "Pierburg-ARB" in k and "speed" in k.lower()), None)
            if sp:
                t, y = np.array(sp["t"]), np.array(sp["y"])
                tgt = c["ref"]["target"]
                t_step = c["ref"].get("t_step", 1.0)
                hit = t[y >= 0.9 * tgt]
                t90 = float(hit[0] - t_step) if hit.size else None
                out.append(f"<p>Time from the request step (t = {t_step:g} s) to 90 % of {tgt} rpm: {_f(t90, 2)} s "
                           "(spec D-806038000: 0 → 90 % of max speed in 3 s).</p>")
                SUMMARY.append(dict(suite=suite, case=i, label=c["label"], quantity="t90 speed", unit="s",
                                    sim=t90, ref=3.0 if tgt == 25000 else None, rel_error=None))
    return "\n".join(out)


# ------------------------------------------------------------------------------ findings
# The findings below are prose written for one model state. section_findings() checks the hash of the
# model files; if they differ, the report says so, because the prose may no longer apply.
FINDINGS_FOR = {
    "02_ExternalSubassembly/2032.gtc": "68583d7461f2af27bab77e492c5dd667628d70660c5241892871aeb5a7a99d00",
    "01_StandAlone/2032.gtm": "d3d2a8959ddc22181de2cccd09f49ecb4435b14be94ad74d79ca6bba6757136b",
}
FINDINGS_DATE = "2026-12-04 (revised after review the same day)"

FINDINGS = [
    ("F1", "high", "Speed input: bench and compound disagree (confirmed)",
     "The bench passes [EngineSpeed] in rpm (e.g. 24978) to SpeedTarget. The compound filters it and "
     "multiplies it by 220 (Gain-2 = 22000/100), so it expects percent of 22 000 rpm. Run as it is, the "
     "bench asks for 5.5 million rpm; the stored GLX predates the gain. The automation divides the request "
     "by the gain read from the compound, so these runs do NOT validate the bench interface as it stands. "
     "One speed-input convention (rpm) has to be chosen and documented."),
    ("F2", "high", "Electrical-power lookup gets 100x the pressure rise (confirmed, both compound versions)",
     "Link l70061 (deltaP-Blower -> Lookup-BlowerElectricPower input 3) is declared in mbar (285) while the "
     "signal is in Pa, so the lookup sees 100x the real dP. Same in 2032.gtc and 2032-V2027.gtc. All runs "
     "except steady_measured use a patched copy (--fix-dp-unit, link unit Pa); the P_el errors in sections "
     "5/6 apply to that patched copy, not to the original model."),
    ("F3", "high", "Fan maps corrected with the anode gas, GT corrects with the air reference (strongly supported)",
     "The maps hold speed and flow corrected with the H2-80 gas constant (corrected/actual speed 0.458). GT "
     "uses the FanMap reference 'def' (1 bar, 298 K, R 287) and reports a corrected speed of about 0.92 N, "
     "so it reads the maps about 2x above the measured speed lines and extrapolates. The map-flow and "
     "efficiency errors in sections 5/6 combine this with the wrong map selection (F6); they do not isolate "
     "either cause. Which fix (reference conditions or rebuilt maps) resolves it needs an isolated rerun."),
    ("F4", "medium", "Power accounting is inconsistent (not a fixed 9.8 % deficit)",
     "Three power paths exist side by side: (a) the Fan template: P_total = P_fluid + driveline loss, with "
     "driveline loss = 9.76 % of P_total (FanSpecs MECHEFF 0.96 x 0.94); (b) ShaftTurbo MECHEFF 0.94 adds a further "
     "6.4 % of P_total in series; (c) P_el comes from a separate (dP, mdot) lookup per speed line and is not tied "
     "to (a)/(b). The ratio (P_el - P_fluid)/P_el therefore varies widely (computed range in the steady_map "
     "section). FanSpecs and ShaftTurbo both contain a factor 0.94; whether they describe the same "
     "physical loss has to be established from the data source before either is removed."),
    ("F5", "high", "Heat to coolant is a lookup on (mdot, dP) only (confirmed, high priority)",
     "Q ignores gas temperature, coolant temperature and flow, speed, density and stored heat, and the same Q "
     "is taken from the gas and given to the coolant. In the saved results the compound outlet is -47.1 degC "
     "at the low-flow bench point C3 and -215.5 degC in the pressurised stopped-blower transient; in the "
     "steady_map runs Q exceeds P_el - P_fluid at most points. The transient solver log shows "
     "STRONG non-converged steps at the same time and parts (HeatAddition-1-1, Outlet-1). A thermal model "
     "has to respect available energy, temperatures and stored heat."),
    ("F6", "high", "Map selection by density: wrong map at the map densities, and a gap at exactly 0.3",
     "DensityToRackPosition: rho < 0.3 -> 0.3; 0.3 < rho <= 0.5 -> 0.5; else 0.7. The sensed inlet density is "
     "0.1-0.2 % above the set value, so all 24 nominal-0.3 steady_map cases ran on map 0.5 and all 24 "
     "nominal-0.5 cases on map 0.7. Neither condition includes rho = 0.3, so exactly 0.3 selects map 0.7. "
     "Midpoint switching would keep jumps between maps; feeding rho as blade position (template interpolation "
     "between 0.3/0.5/0.7) is worth testing."),
    ("F7", "high", "Speed controller branch and feedback (confirmed)",
     "IfThenElse-1: the second condition (SumTorque<0 && request<=0) is a subset of the first and never "
     "acts. With request <= 0 the measured speed in rpm is fed back through the x220 gain, so a running "
     "blower whose request drops to 0 would be driven to 220x its speed. The transients so far test start-up "
     "only; shutdown and overblown cases are needed before the controller is accepted."),
    ("F8", "medium", "Run-up dynamics and standstill behaviour (measured; classification conditional)",
     "The speed is imposed through a FirstOrderFilter (tau about 0.44 s): every step reaches 90 % of the target in "
     "about 1.07 s; rotor inertia and motor torque play no part. Whether that violates the specification "
     "depends on whether 0 -> 90 % in 3 s is a maximum or the required response. At 0 rpm the power lookup "
     "gives 19 W (extrapolated), the flow is held at exactly 0 (no back-flow through the stopped blower), and "
     "the efficiency sits at its floor of 0.10 during the first 0.3 s."),
    ("F9", "low", "Bench details",
     "CoolantOutlet TEMP = 60 K (should be 60 degC; matters for back-flow). Coolant 25 L/min / 60 degC, spec "
     "10 L/min / 70 degC. Anode-Fluid in the ARB object is fixed to 'Hydrogen' (a case parameter would not "
     "change during a transient either, so this stays). Parameter-name typos (HydrogenPresureOutlet, Coolatn-Fluid)."),
    ("F10", "info", "Source data in 98_Data",
     "The EMTCC-120k compressor workbook/datasheet does not belong to this blower. Flowchart PDFs exist for "
     "H2-80 (rho 0.3/0.5/0.7) and H2-60 (rho 0.5/0.7): H2-60 measurement evidence exists, but only as charts, so "
     "the H2-60 runs are compared with H2-80 runs, not with numbers. The numeric XYZ/FanMap/HeatInput data "
     "live only inside the compound."),
    ("F11", "medium", "Measured power table 07_10000 is a copy of 07_9000",
     "XYZPoints '07_10000' (rho 0.7, 10 000 rpm) holds exactly the same dP, mdot and P_el as '07_9000', in both "
     "compound versions, while FanMap Map5 has a separate 10 000 rpm line. The power lookup at rho 0.7 between "
     "9 000 and 11 000 rpm is therefore wrong, and this line has no efficiency reference."),
    ("A1", "info", "Automation: reference matching revised",
     "The first version paired XYZ points with FanMap points inside a +-5 % speed window by PR only, which "
     "admitted neighbouring speed lines (e.g. 25 000 rpm points got 24 000 rpm efficiencies). The maps store "
     "each speed line with one exact corrected speed and have exactly as many lines as the XYZ tables, so "
     "lines are now paired one-to-one, and points within a line by PR and corrected mdot. 118 efficiency "
     "references changed by more than 0.5 points; 112 former matches are now rejected. mdot and P_el references "
     "(XYZ tables) were not affected. Results now say 'final convergence reached' only; intermediate "
     "non-converged steps are counted per suite (section 5.0)."),
]


def _sha(path: Path) -> Optional[str]:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def section_findings() -> str:
    out = [f"<h2>1 Findings</h2><p>Written {FINDINGS_DATE} for the model files below. "
           "The findings are text, not computed; the numbers in sections 2-6 are computed.</p>"]
    stale = [rel for rel, sha in FINDINGS_FOR.items() if _sha(MODEL_DIR / rel) != sha]
    if stale:
        out.append("<div class='warn'><b>The model has changed since these findings were written</b> "
                   f"({', '.join(stale)}). Check every finding against the current model before relying on it.</div>")
    rows = [[f, sev, f"<b>{html.escape(t)}</b><br>{html.escape(d)}"] for f, sev, t, d in FINDINGS]
    return "\n".join(out) + _table(["id", "severity", "finding"], rows)


def section_validation(status: Dict) -> str:
    rows = []
    for suite, st in status.items():
        for v in st.get("validation") or []:
            if not v:
                continue
            nc = v.get("nonconv_total", {})
            rows.append([suite, "yes" if v.get("valid") else "NO", len(v.get("per_case", {})),
                         nc.get("OK", 0), nc.get("WEAK", 0), nc.get("STRONG", 0),
                         ", ".join(map(str, v.get("strong_cases", []))) or "-",
                         "<br>".join(html.escape(a[:160]) for a in v.get("alerts", [])) or "-"])
    if not rows:
        return "<p>No run validation stored (run cli_runner.py, or cli_runner.py --recheck).</p>"
    return ("<h3>5.0 Run validation</h3><p>Checks: solver end of run, case count, final convergence flag, "
            "and for transients the simulated end time. All cases reaching final convergence does not mean "
            "the solution was converged at every step: the counts are the intermediate time steps the "
            "solver reported as not converged (OK / WEAK / STRONG severity as GT defines them).</p>" +
            _table(["suite", "valid", "cases", "non-conv OK", "WEAK", "STRONG", "cases with STRONG", "alerts"], rows, 0))


# ---------------------------------------------------------------------------------- build
CSS = """body{font-family:Segoe UI,Arial,sans-serif;max-width:1400px;margin:20px auto;color:#222}
table{border-collapse:collapse;margin:8px 0 16px;font-size:13px}td,th{border:1px solid #ccc;padding:3px 7px;
text-align:right;vertical-align:top}td:first-child,th{text-align:left}th{background:#f0f0f0}
td:nth-child(3){text-align:left}h2{border-bottom:2px solid #446;padding-bottom:3px;margin-top:32px}
.warn{background:#fff3cd;border:1px solid #e0c060;padding:8px}img{max-width:100%}"""


def build() -> Path:
    SUMMARY.clear()
    ref = S.load_reference()
    heat = HeatTable(ref["heat"])
    pmap = PowerMap(ref["points"])
    status = {}
    sp = RES / "run_status.json"
    if sp.exists():
        status = json.loads(sp.read_text(encoding="utf-8"))
    parts = [f"<html><head><meta charset='utf-8'><title>2032 blower model accuracy</title><style>{CSS}</style>"
             "</head><body>",
             "<h1>Pierburg 2032 anode recirculation blower: model check and accuracy</h1>",
             f"<p>Generated {time.strftime('%Y-%m-%d %H:%M')} by 03_Python/report.py.</p>"]
    if MODEL_LABEL == "r2":
        parts.append("<div class='warn'><b>Model under test: revision R2</b> (01_StandAlone/2032-R2.gtm with "
                     "02_ExternalSubassembly/2032-R2.gtc): R1 with the Fan replaced by a map-based Compressor "
                     "using the smoothed supplier maps (03_Python/docs/R2_CHANGES.md). Sections 5 and 6 are R2 results; "
                     "sections 1 and 3 refer to the original model. 'Map used' is the compressor rack position; "
                     "the fan pressure rise is p_out - p_in of the compressor.</div>")
    elif MODEL_LABEL in ("r1", "r2"):
        parts.append("<div class='warn'><b>Model under test: revision R1</b> (01_StandAlone/2032-R1.gtm with "
                     "02_ExternalSubassembly/2032-R1.gtc; every change is listed in 03_Python/docs/R1_CHANGES.md). "
                     "Sections 5 and 6 are R1 results. Section 1 lists the findings on the original model and "
                     "section 3 the results stored in the original 01_StandAlone/2032.glx; both are kept for "
                     "reference. In R1, 'heat to coolant' (Q_table) is the gas-to-coolant heat of the new heat "
                     "equation, and Q_coolant adds the fan driveline loss.</div>")
    suite_files = {s: RES / f"{s}.json" for s in S.ALL_SUITES}
    have = {s: p for s, p in suite_files.items() if p.exists()}
    if not have:
        log = (RES / "run_log.txt").read_text(encoding="utf-8", errors="replace") if (RES / "run_log.txt").exists() else ""
        last = "\n".join(l for l in log.splitlines()[-12:])
        parts.append("<div class='warn'><b>No simulation results yet.</b> The suites in section 5 have not "
                     "run. Sections 1–4 come from the model data and from the results already stored in "
                     "01_StandAlone/2032.glx. Run <code>cli_runner.py</code> to add the simulations. "
                     f"Last log lines:<pre>{html.escape(last)}</pre></div>")
    parts.append(section_findings())
    parts.append(section_map_data(ref))
    parts.append(section_bench(ref, heat, pmap))
    parts.append(section_heat(heat, ref))
    parts.append("<h2>5 Simulation suites</h2>")
    parts.append(section_validation(status))
    for s in S.ALL_SUITES:
        if s in have:
            try:
                parts.append(section_suite(s, json.loads(have[s].read_text(encoding="utf-8")), ref))
            except Exception as exc:  # noqa: BLE001
                parts.append(f"<h3>{s}</h3><p>could not evaluate: {html.escape(repr(exc))}</p>")
        else:
            parts.append(f"<h3>{s}</h3><p>not run (case plan: {RES.name}/plan_{s}.csv)</p>")
    # accuracy summary
    if SUMMARY:
        agg: Dict[tuple, list] = {}
        for r in SUMMARY:
            if r["rel_error"] is not None:
                agg.setdefault((r["suite"], r["quantity"], r["unit"] == "°C"), []).append(r["rel_error"])
        rows = []
        for (s, q, is_t), v in agg.items():
            a = np.abs(v); f = 1.0 if is_t else 100.0
            rows.append([s, q, len(v), "K" if is_t else "%", float(np.mean(v)) * f, float(np.mean(a)) * f,
                         float(np.max(a)) * f])
        parts.append("<h2>6 Accuracy summary</h2>" +
                     _table(["source", "quantity", "n", "unit", "mean error (bias)", "mean |error|", "max |error|"],
                            rows, 1) +
                     "<p>Temperatures: absolute difference in K; other quantities: relative error in %. "
                     "Points with a reference of 0 (zero-flow bench cases) are left out of the mass-flow rows.</p>")
    parts.append("</body></html>")
    out = RES / "report.html"
    out.write_text("\n".join(parts), encoding="utf-8")
    with open(RES / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["suite", "case", "label", "quantity", "unit", "sim", "ref", "rel_error"],
                           delimiter=";")
        w.writeheader(); w.writerows(SUMMARY)
    return out


if __name__ == "__main__":
    print(build())
