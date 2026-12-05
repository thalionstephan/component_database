"""Automated accuracy test of the Pierburg 2032 anode recirculation blower model.

Usage (from this folder; use the Python shipped with the GT version, see gt_session.py):

    "C:\\Program Files\\GTI\\v2026\\GTsuite\\python\\3_12_12\\win64\\python.exe" run_blower_tests.py
    ...  run_blower_tests.py --suites steady_map,transient
    ...  run_blower_tests.py --plan-only          # write the case tables, no GT needed
    ...  run_blower_tests.py --report-only        # rebuild the report from saved results

Steps
1. reference data from the compound (extract_reference_data.py) if not present,
2. case tables per suite (suites.py) -> results/plan_<suite>.csv,
3. per suite: copy 01_StandAlone/2032.gtm to runs/<suite>/, rewrite its Case Setup through the
   GT-ISE API (plus the H2-60 mixture and the transient speed profiles), run it headless,
   read the RLTs / time plots from the .glx -> results/<suite>.json,
4. report (report.py) -> results/report.html and results/summary.csv.

Licences: one GTautomation seat is held for the whole session and one GTsuite seat per run.
Before starting, and when a run fails with "ALL LICENSES IN USE", the script waits for a free
seat (``--licence-wait`` minutes, default 0 = do not wait) instead of failing at once.
The original models are never written.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))   # 03_Python: blower2032 + scripts
from blower2032 import suites as S  # noqa: E402
from blower2032.gt_session import MODEL_DIR, gt_application, gtihome, post_from  # noqa: E402
from blower2032.paths import RUNS_DIR, results_dir  # noqa: E402

RESULTS = results_dir("orig")
B = "HydrogenRecirculationBlower"

CASE_RLTS = {
    "speed": ("Fan", f"{B}!Pierburg-ARB", "Average Speed"),
    "mdot": ("Fan", f"{B}!Pierburg-ARB", "Average Mass Flow Rate"),
    "p_in_fan": ("Fan", f"{B}!Pierburg-ARB", "Average Inlet Pressure"),
    "p_out_fan": ("Fan", f"{B}!Pierburg-ARB", "Average Outlet Pressure"),
    "dp_fan": ("Fan", f"{B}!Pierburg-ARB", "Massflow-Averaged Pressure Rise"),
    "T_in_fan": ("Fan", f"{B}!Pierburg-ARB", "Average Inlet Temperature"),
    "T_out_fan": ("Fan", f"{B}!Pierburg-ARB", "Average Outlet Temperature"),
    "eff": ("Fan", f"{B}!Pierburg-ARB", "Average Isentropic Efficiency"),
    "P_total": ("Fan", f"{B}!Pierburg-ARB", "Average Total Power (Fluid + Driveline)"),
    "P_fluid": ("Fan", f"{B}!Pierburg-ARB", "Average Total Power (Fluid)"),
    "P_theo": ("Fan", f"{B}!Pierburg-ARB", "Average Theoretical Power (Fluid)"),
    "N_corr": ("Fan", f"{B}!Pierburg-ARB", "Average Corrected Speed"),
    "mdot_corr": ("Fan", f"{B}!Pierburg-ARB", "Average Corrected Mass Flow Rate"),
    "blade": ("Fan", f"{B}!Pierburg-ARB", "Normalized Fan Blade Position"),
    "pr_map": ("Fan", f"{B}!Pierburg-ARB", "Massflow-Averaged Map Pressure Ratio"),
    "frac_above_speed": ("Fan", f"{B}!Pierburg-ARB", "Fraction Above Normalized Speed 1.0"),
    "rho_sensed": ("IfThenElse", f"{B}!DensityToRackPosition", "Density"),
    "map_pos": ("IfThenElse", f"{B}!DensityToRackPosition", "Position"),
    "speed_req": ("IfThenElse", f"{B}!IfThenElse-1-1", "EngineSpeedRequest"),
    "speed_cmd": ("IfThenElse", f"{B}!IfThenElse-1-1", "EngineSpeed"),
    "speed_branch": ("IfThenElse", f"{B}!IfThenElse-1-1", "Active Action"),
    "T_gas_cooled": ("HeatAddition", f"{B}!HeatAddition-1-1", "Average Temperature"),
    "Q_gas_out": ("HeatAddition", f"{B}!HeatAddition-1-1", "Combined Energy Rate Out of Fluid"),
    "cp_gas": ("HeatAddition", f"{B}!HeatAddition-1-1", "Mass Averaged Specific Heat"),
    "RZ_gas": ("HeatAddition", f"{B}!HeatAddition-1-1", "Gas Constant * Compressibility Factor"),
    "Q_cool_out": ("HeatAddition", f"{B}!HeatAddition-1", "Combined Energy Rate Out of Fluid"),
    "dT_cool": ("HeatAddition", f"{B}!HeatAddition-1", "Temperature Difference"),
    "T_cool": ("HeatAddition", f"{B}!HeatAddition-1", "Average Temperature"),
    "mdot_cool": ("HeatAddition", f"{B}!HeatAddition-1", "Average Mass Flow Rate"),
    "T_outlet_port": ("OrificeConn", "13", "Average Throat Temperature"),
    "rho_boundary": ("BoundaryPressure", "Hydrogen", "Average Density"),
    "steady_flow1": ("FlowCircuit", "Flow 1 (Column 1)", "Steady Convergence (0=no 1=yes 2=NA)"),
    "nonconv_steps": ("FlowCircuit", "Flow 1 (Column 1)", "Number of Non-Converged Timesteps"),
}

# parts whose time plots are collected in the transient suite
TRANSIENT_PARTS = (f"{B}!Pierburg-ARB", f"{B}!HeatAddition-1-1", f"{B}!HeatAddition-1",
                   f"{B}!IfThenElse-1-1", f"{B}!ElEngineDelay", f"{B}!ShaftTurbo-1", "13")


# ------------------------------------------------------------------------------- licences
def licence_status(feature: str):
    """(issued, in_use) for a FlexLM feature, or None if lmstat is unavailable."""
    exe = gtihome() / "bin" / "gtlmutil.bat"
    try:
        out = subprocess.run([str(exe), "lmstat", "-a", "-f", feature], capture_output=True,
                             text=True, timeout=60).stdout
    except Exception:  # noqa: BLE001
        return None
    m = re.search(rf"Users of {feature}:\s*\(Total of (\d+) licenses? issued;\s*Total of (\d+) licenses? in use", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def wait_for_licence(feature: str, wait_min: float, log) -> bool:
    t0 = time.time()
    while True:
        st = licence_status(feature)
        if st is None or st[1] < st[0]:
            return True
        if (time.time() - t0) / 60 >= wait_min:
            log(f"licence {feature}: {st[1]} of {st[0]} in use, gave up after {wait_min:.0f} min")
            return False
        log(f"licence {feature}: all {st[0]} in use, waiting ...")
        time.sleep(120)


# ------------------------------------------------------------------------------- helpers
def speed_scale_from_gtc(gtc: Path) -> float:
    """Gain between the compound input 'SpeedTarget' and the imposed speed (object Gain-2)."""
    root = ET.parse(gtc).getroot()
    for o in root.iter("object"):
        if o.get("name") == "Gain-2":
            for va in o.iter("va"):
                txt = (va.get("text") or va.text or "").strip()
                expr = txt.lstrip("=")
                if expr and re.fullmatch(r"[0-9.+\-*/ ()eE]+", expr):
                    return float(eval(expr, {"__builtins__": {}}))  # noqa: S307 - digits only
    return 1.0


def write_plan(suite: str, cases, scale: float):
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"plan_{suite}.csv"
    rows = []
    for i, c in enumerate(cases, 1):
        row = dict(case=i, label=c.label, speed_rpm=c.speed_rpm, gas=c.gas)
        row.update(S.to_case_params(c, scale))
        row.update({f"ref_{k}": v for k, v in c.ref.items()})
        rows.append(row)
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, delimiter=";")
        w.writeheader()
        w.writerows(rows)
    return path


def make_edit(suite: str, cases, scale: float, log):
    """Model edits applied to the run copy before saving (objects the cases refer to)."""
    from gt_runner import setv

    def edit(doc, units):
        # H2-60 mixture: copy of the 'Hydrogen' FluidMixture with the H2=60 flowchart fractions
        if any(c.gas == "H2-60" for c in cases):
            src = doc.objects.get_object("FluidMixture", "Hydrogen")
            new = doc.objects.create_object_copy(src, S.MIX_OBJECT["H2-60"])
            names = [new.attribute_values["FLBASIC"].get_value(0, i)
                     for i in range(new.attribute_values["FLBASIC"].number_columns)]
            fr = [S.GAS_H2_60[n] for n in names]
            setv(new.attribute_values["FMI"], fr)
            log(f"  created FluidMixture {new.object_name}: {dict(zip(names, fr))}")
        # transient speed requests as ProfileTransient objects (unit of SpeedTarget)
        if suite == "transient":
            for name, (t, y) in S.profiles(scale).items():
                obj = doc.objects.create_object("ProfileTransient", name)
                av = obj.attribute_values
                keys = list(av.keys())
                tkey = next((k for k in keys if av[k].long_name.strip().lower() == "time"), None)
                ykey = next((k for k in keys if av[k].long_name.strip().lower().startswith("y data")
                             and "file" not in av[k].long_name.lower()), None)
                if tkey is None or ykey is None:
                    raise RuntimeError(f"ProfileTransient attributes not found: "
                                       f"{[(k, av[k].long_name) for k in keys]}")
                setv(av[tkey], t)
                setv(av[ykey], y)
            log(f"  created ProfileTransient objects {list(S.profiles(scale))}")
    return edit


def collect(post, glx: Path, suite: str, n_cases: int, log):
    from blower2032 import glx_reader
    res = {"rlt_db": glx_reader.read_case_rlts(glx)}   # SQLite read: short RLT names, SI units
    try:
        res["rlt"] = read_rlts(post, glx)               # GT-POST API read (long names)
    except Exception as exc:  # noqa: BLE001
        log(f"  GT-POST case RLT read failed ({exc}); using the SQLite read only")
    if suite == "transient":
        from gt_runner import read_time_plots_all
        res["time"] = {}
        for case in range(1, n_cases + 1):
            try:
                res["time"][case] = read_time_plots_all(post, glx, case, TRANSIENT_PARTS)
            except Exception as exc:  # noqa: BLE001
                log(f"  time plots case {case}: {exc}")
    return res


def read_rlts(post, glx):
    from gt_runner import read_case_rlts
    return read_case_rlts(post, glx, CASE_RLTS)


def patched_compound(gtc: Path, gt: str, log) -> Path:
    """Copy of the compound with link l70061 (deltaP-Blower -> Lookup-BlowerElectricPower
    input 3) declared in Pa. In the source the link carries unit 285 (mbar), so the Pa value
    of the MathEquation is read as mbar and the lookup gets 100x the real pressure rise."""
    txt = gtc.read_text(encoding="latin-1")
    m = re.search(r'<link [^>]*id="l70061"[^>]*>', txt)
    if not m or 'unitEnd="285"' not in m.group(0):
        raise RuntimeError("link l70061 with unitEnd=285 not found; check the compound by hand")
    fixed = m.group(0).replace('unitEnd="285"', 'unitEnd="23"')
    out = RUNS_DIR / f"compound_dp_fix_v{gt}" / gtc.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt.replace(m.group(0), fixed, 1), encoding="latin-1")
    log(f"patched compound copy -> {out} (l70061 unitEnd 285 -> 23)")
    return out


# ------------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="2026", choices=["2026", "2027"],
                    help="GT version; 2026 runs 2032.gtc as referenced by the test bench, "
                         "2027 points the bench at 2032-V2027.gtc")
    ap.add_argument("--suites", default=",".join(S.ALL_SUITES))
    ap.add_argument("--plan-only", action="store_true", help="write case tables only (no GT)")
    ap.add_argument("--report-only", action="store_true", help="rebuild the report from results/")
    ap.add_argument("--licence-wait", type=float, default=0.0, help="minutes to wait for a free seat")
    ap.add_argument("--fix-dp-unit", action="store_true",
                    help="run a patched COPY of the compound in which the deltaP -> power-lookup link "
                         "is declared in Pa instead of mbar (the source .gtc is not changed)")
    ap.add_argument("--steady-max-time", type=float, default=300.0,
                    help="cap of the simulated time per steady case [s] (bench default 1000 s)")
    a = ap.parse_args(argv)

    log_path = RESULTS / "run_log.txt"
    RESULTS.mkdir(parents=True, exist_ok=True)

    def log(msg):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    if a.report_only:
        from blower2032 import report
        log(f"report -> {report.build()}")
        return 0

    gtc = MODEL_DIR / "02_ExternalSubassembly" / ("2032.gtc" if a.gt == "2026" else "2032-V2027.gtc")
    scale = speed_scale_from_gtc(gtc)
    run_gtc = gtc if a.gt == "2027" else None
    if a.fix_dp_unit:
        run_gtc = patched_compound(gtc, a.gt, log)
    log(f"compound {gtc.name}: SpeedTarget -> speed gain {scale:g} (speed request = rpm / {scale:g})")

    if not S.REF_FILE.exists():
        if a.plan_only:
            log("reference data missing; run extract_reference_data.py first (needs GT)")
            return 2
        import extract_reference_data
        extract_reference_data.main(["--gt", a.gt])
    ref = S.load_reference()

    suites = [s.strip() for s in a.suites.split(",") if s.strip()]
    plans = {s: S.build(s, ref) for s in suites}
    for s, cases in plans.items():
        log(f"suite {s}: {len(cases)} cases -> {write_plan(s, cases, scale)}")
    if a.plan_only:
        return 0

    from gt_runner import RunSpec, prepare, run

    if not wait_for_licence("GTautomation", a.licence_wait, log):
        log("STOP: no GTautomation seat (needed for the GT API).")
        return 3
    status = {}
    with gt_application(a.gt) as app:
        post = post_from(app)
        for s, cases in plans.items():
            run_setup = ({"DURATN2": S.TRANSIENT_DURATION_S, "CONVACTIVE": "off"} if s == "transient"
                         else {"DURATN2": a.steady_max_time})
            spec = RunSpec(name=f"{s}_v{a.gt}", labels=[c.label for c in cases],
                           cases=[S.to_case_params(c, scale) for c in cases], run_setup=run_setup,
                           edit=make_edit(s, cases, scale, log),
                           gtc=run_gtc)
            log(f"[{s}] preparing {len(cases)} cases")
            gtm = prepare(app, spec)
            for attempt in range(1, 4):
                if not wait_for_licence("GTsuite", a.licence_wait, log):
                    st = dict(ok=False, reason="no free GTsuite licence")
                    break
                log(f"[{s}] running {gtm.name} (attempt {attempt})")
                st = run(app, gtm, spec.timeout_s, log)
                if st.get("ok") or st.get("reason") != "licence":
                    break
            log(f"[{s}] status: { {k: v for k, v in st.items() if k != 'err'} }")
            status[s] = {k: (str(v) if isinstance(v, Path) else v) for k, v in st.items()}
            glx = gtm.with_suffix(".glx")
            if glx.exists():
                try:
                    data = collect(post, glx, s, len(cases), log)
                    data.update(cases=[dict(label=c.label, speed=c.speed_rpm, p_in=c.p_in_bar,
                                            p_out=c.p_out_bar, T_in=c.T_in_C, gas=c.gas, ref=c.ref)
                                       for c in cases], status=status[s], gt=a.gt, speed_scale=scale)
                    (RESULTS / f"{s}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
                    log(f"[{s}] results -> results/{s}.json")
                except Exception as exc:  # noqa: BLE001
                    log(f"[{s}] reading results failed: {exc}")
    (RESULTS / "run_status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    from blower2032 import report
    log(f"report -> {report.build()}")
    return 0 if all(v.get("ok") for v in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
