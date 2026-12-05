"""Test-case definitions for the 2032 blower model test (no GT-SUITE needed to build them).

Suites
------
steady_map       Operating points taken from the measured map (rho 0.3/0.5/0.7, 6 speed lines,
                 4 points per line). Boundary: p_in, T_in, composition, p_out = p_in + dP, speed.
steady_measured  The 5 measured points already in the test bench (01_StandAlone/2032.gtm) with
                 target mass flow, pressure ratio and outlet temperature.
composition      Same speed / inlet density / dP with the H2-60 gas of the H2=60 flowcharts
                 (60.1 % H2, 39.8 % N2, 0.1 % H2O) next to the H2-80 gas the maps were built with.
density_sweep    Fixed speed and dP, inlet density 0.25..0.75 kg/m3: shows how the
                 density -> map ("blade position") selection behaves between and at the map
                 densities.
transient        Run-ups from 0 rpm: steps of the speed request to 10000/17000/25000 rpm and a
                 3 s linear ramp to 25000 rpm (open outlet), plus a step against 150 mbar.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .gas import FLOWCHART_GAS, density, mixture_props, outlet_T_from_efficiency

from .paths import REFERENCE_JSON as REF_FILE

GAS_H2_80 = dict(FLOWCHART_GAS)                                   # model object "Hydrogen"
GAS_H2_60 = {"h2-vap": 0.601, "n2-vap": 0.398, "h2o-vap": 0.001}  # H2=60 flowcharts
MIX_OBJECT = {"H2-80": "Hydrogen", "H2-60": "Hydrogen_H2-60"}
GASES = {"H2-80": GAS_H2_80, "H2-60": GAS_H2_60}

T_IN_C = 80.0
MAP_SPEEDS = (6000, 10000, 14000, 18000, 22000, 25000)
MAP_FRACTIONS = (0.2, 0.4, 0.6, 0.8)


@dataclass
class Case:
    label: str
    speed_rpm: float
    p_in_bar: float
    p_out_bar: float
    T_in_C: float = T_IN_C
    gas: str = "H2-80"
    ref: Dict = field(default_factory=dict)     # reference values for the comparison
    profile: Optional[str] = None               # transient: name of a ProfileTransient object
    time_step: float = 0.1


def load_reference() -> Dict:
    return json.loads(REF_FILE.read_text(encoding="utf-8"))


def speed_lines(ref: Dict, need_eff: bool = True) -> Dict[tuple, List[Dict]]:
    """(rho, speed) -> measured points sorted by dP (rising).

    need_eff=True: only points matched to a FanMap efficiency (efficiency and temperature references).
    need_eff=False: all XYZ points (mass-flow and electrical-power references), except tables that
    are a copy of another speed line (finding F11)."""
    lines: Dict[tuple, List[Dict]] = {}
    for p in ref["points"]:
        if p["mdot"] <= 0 or p["dp"] <= 0 or p.get("table_duplicate_of"):
            continue
        if need_eff and p["eff"] is None:
            continue
        lines.setdefault((p["rho"], p["speed"]), []).append(p)
    for k in lines:
        lines[k].sort(key=lambda r: r["dp"])
    return lines


def p_in_for_density(rho: float, gas: Dict, T_C: float = T_IN_C) -> float:
    T = T_C + 273.15
    return rho * mixture_props(gas, T)["R"] * T / 1e5  # bar


# ----------------------------------------------------------------------------------- suites
def steady_map(ref: Dict) -> List[Case]:
    cases = []
    lines = speed_lines(ref)
    for rho in (0.3, 0.5, 0.7):
        for n in MAP_SPEEDS:
            pts = [p for p in lines.get((rho, n), []) if p["mdot"] > 5e-4 and p["eff"] > 0.02]
            if len(pts) < 4:
                continue
            dp_lo, dp_hi = pts[0]["dp"], pts[-1]["dp"]
            used = set()
            for f in MAP_FRACTIONS:
                target = dp_lo + f * (dp_hi - dp_lo)
                i = min((i for i in range(len(pts)) if i not in used),
                        key=lambda i: abs(pts[i]["dp"] - target))
                used.add(i)
                p = pts[i]
                T1 = p["T_in"]
                cases.append(Case(
                    label=f"map rho{rho} N{n} dP{p['dp']:.0f}Pa",
                    speed_rpm=n, p_in_bar=p["p_in"] / 1e5, p_out_bar=(p["p_in"] + p["dp"]) / 1e5,
                    ref=dict(kind="map", rho=rho, speed=n, dp=p["dp"], pr=p["pr"], mdot=p["mdot"],
                             eff=p["eff"], p_el=p["p_el"],
                             T_out_eff=outlet_T_from_efficiency(GAS_H2_80, T1, p["pr"], p["eff"]) - 273.15)))
    return cases


# measured points in 01_StandAlone/2032.gtm Case Setup (speed rpm, p_in, p_out, T_in, targets)
GTM_POINTS = [
    dict(speed=24978, p_in=2.031, p_out=2.138, T_in=81.0, mdot_kgh=42.29, pr=1.053, T_out=91.0),
    dict(speed=4000, p_in=2.036, p_out=2.043, T_in=71.4, mdot_kgh=0.0, pr=1.002, T_out=49.7),
    dict(speed=10991, p_in=1.216, p_out=1.238, T_in=80.7, mdot_kgh=8.56, pr=1.018, T_out=72.1),
    dict(speed=9000, p_in=1.657, p_out=1.751, T_in=67.5, mdot_kgh=0.0, pr=1.057, T_out=62.1),
    dict(speed=9990, p_in=1.655, p_out=1.706, T_in=80.5, mdot_kgh=17.97, pr=1.031, T_out=75.3,
         exclude="17.97 kg/h at dP 5100 Pa contradicts the supplier's measured map lines (about "
                 "5-9 kg/h at 10000 rpm, rho 0.3-0.5); source of the bench values not traceable. "
                 "Left out of all accuracy statistics (user decision 2026-12-04)."),
]


def steady_measured() -> List[Case]:
    out = []
    for i, m in enumerate(GTM_POINTS):
        out.append(Case(label=f"gtm C{i} N{m['speed']}", speed_rpm=m["speed"], p_in_bar=m["p_in"],
                        p_out_bar=m["p_out"], T_in_C=m["T_in"],
                        ref=dict(kind="measured", mdot=m["mdot_kgh"] / 3600.0, pr=m["pr"],
                                 T_out=m["T_out"], rho=density(GAS_H2_80, m["p_in"] * 1e5, m["T_in"] + 273.15),
                                 speed=m["speed"], dp=(m["p_out"] - m["p_in"]) * 1e5)))
    return out


def composition(ref: Dict) -> List[Case]:
    out = []
    lines = speed_lines(ref)
    for rho in (0.5, 0.7):
        for n in (15000, 20000, 25000):
            pts = [p for p in lines.get((rho, n), []) if p["mdot"] > 5e-4]
            if not pts:
                continue
            p = pts[len(pts) // 2]
            for gas in ("H2-80", "H2-60"):
                p_in = p_in_for_density(rho, GASES[gas])
                out.append(Case(label=f"comp {gas} rho{rho} N{n}", speed_rpm=n, p_in_bar=p_in,
                                p_out_bar=p_in + p["dp"] / 1e5, gas=gas,
                                ref=dict(kind="composition", rho=rho, speed=n, dp=p["dp"],
                                         mdot_h2_80=p["mdot"], eff_h2_80=p["eff"], gas=gas)))
    return out


def density_sweep() -> List[Case]:
    out = []
    for rho in (0.25, 0.29, 0.30, 0.31, 0.40, 0.49, 0.50, 0.51, 0.60, 0.70, 0.75):
        p_in = p_in_for_density(rho, GAS_H2_80)
        out.append(Case(label=f"sweep rho{rho:.2f}", speed_rpm=20000, p_in_bar=p_in,
                        p_out_bar=p_in + 0.10, ref=dict(kind="sweep", rho=rho, dp=1e4, speed=20000)))
    return out


TRANSIENT_DURATION_S = 15.0
SHUTDOWN_T_S = 8.0


def transient() -> List[Case]:
    p_in = p_in_for_density(0.5, GAS_H2_80)
    out = []
    for n in (10000, 17000, 25000):
        out.append(Case(label=f"step 0->{n} open", speed_rpm=n, p_in_bar=p_in, p_out_bar=p_in,
                        profile=f"Step_{n}", time_step=0.01, ref=dict(kind="transient", target=n, dp=0.0)))
    out.append(Case(label="ramp 3s 0->25000 open", speed_rpm=25000, p_in_bar=p_in, p_out_bar=p_in,
                    profile="Ramp_25000", time_step=0.01, ref=dict(kind="transient", target=25000, dp=0.0)))
    out.append(Case(label="step 0->25000 dP150mbar", speed_rpm=25000, p_in_bar=p_in,
                    p_out_bar=p_in + 0.150, profile="Step_25000", time_step=0.01,
                    ref=dict(kind="transient", target=25000, dp=15000.0)))
    # added after review: shutdown and overblown operation
    out.append(Case(label="run-up 25000, request 0 at 8 s, dP150mbar (shutdown)", speed_rpm=25000, p_in_bar=p_in,
                    p_out_bar=p_in + 0.150, profile="Off_25000", time_step=0.01,
                    ref=dict(kind="transient", target=25000, dp=15000.0, t_off=SHUTDOWN_T_S)))
    out.append(Case(label="run-up 15000, request 0 at 8 s, dP -50mbar (overblown)", speed_rpm=15000, p_in_bar=p_in,
                    p_out_bar=p_in - 0.050, profile="Off_15000", time_step=0.01,
                    ref=dict(kind="transient", target=15000, dp=-5000.0, t_off=SHUTDOWN_T_S)))
    return out


def profiles(speed_scale: float) -> Dict[str, tuple]:
    """ProfileTransient objects (time [s], speed request in the compound's SpeedTarget unit)."""
    pr = {}
    for n in (10000, 17000, 25000):
        pr[f"Step_{n}"] = ([0.0, 1.0, 1.001, TRANSIENT_DURATION_S], [0.0, 0.0, n / speed_scale, n / speed_scale])
    pr["Ramp_25000"] = ([0.0, 1.0, 4.0, TRANSIENT_DURATION_S], [0.0, 0.0, 25000 / speed_scale, 25000 / speed_scale])
    for n in (25000, 15000):
        v = n / speed_scale
        pr[f"Off_{n}"] = ([0.0, 1.0, 1.001, SHUTDOWN_T_S, SHUTDOWN_T_S + 0.001, TRANSIENT_DURATION_S],
                          [0.0, 0.0, v, v, 0.0, 0.0])
    return pr


ALL_SUITES = ("steady_map", "steady_measured", "composition", "density_sweep", "transient")


def build(suite: str, ref: Optional[Dict] = None) -> List[Case]:
    ref = ref or load_reference()
    return {"steady_map": lambda: steady_map(ref), "steady_measured": steady_measured,
            "composition": lambda: composition(ref), "density_sweep": density_sweep,
            "transient": transient}[suite]()


def to_case_params(c: Case, speed_scale: float) -> Dict[str, object]:
    """Case Setup parameter values of the test bench GTM for one case."""
    ref = c.ref
    eng = c.profile if c.profile else round(c.speed_rpm / speed_scale, 6)
    return {
        "EngineSpeed": eng,
        "HydrogenPressure": round(c.p_in_bar, 6),
        "HydrogenPresureOutlet": round(c.p_out_bar, 6),
        "HydrogenTemperature": c.T_in_C,
        "Init_Hydrogen_Fluid": MIX_OBJECT[c.gas],
        "TimeStep": c.time_step,
        "MassFlowTarget": round(ref.get("mdot", 0.0) * 3600, 4) if "mdot" in ref else 0,
        "PressureRatioTarget": round(ref.get("pr", c.p_out_bar / c.p_in_bar), 5),
        "OutletTemperatureTarget": round(ref.get("T_out", ref.get("T_out_eff", 0.0)), 2),
    }
