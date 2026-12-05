"""Run the test suites WITHOUT the GT Python API: rewrite a copy of the bench .gtm as XML text and
start the solver from the command line. Needs one GTsuite seat, no GTautomation seat.

    "C:\\Program Files\\GTI\\v2026\\GTsuite\\python\\3_12_12\\win64\\python.exe" cli_runner.py
    ...  cli_runner.py --suites steady_measured --duration 300
    ...  cli_runner.py --fix-dp-unit          # patched compound copy (power-lookup unit, finding F2)

What is changed in the run copy (output/runs/cli_<suite>_<tag>/<name>.gtm; the original is never written):
* the <cases> block: one case per test point; parameters not set by the suite keep the values of
  case 1 of the bench (Discretization, coolant initial state, ...);
* the simulation duration of RunSetup (attribute 962670, default 1000 s) if --duration is given;
* for the composition suite: the fractions of the FluidMixture 'Hydrogen' (one run per gas,
  because the boundary, the initial state and the ARB object all point at 'Hydrogen');
* with --fix-dp-unit: the compound path (SBASFILE) points at a patched copy of the compound.

* for the transient suite: ProfileTransient objects (speed request profiles) and their template entry.
Results are read from the .glx database (glx_reader) and saved as output/results_<model>/<suite>.json.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from blower2032 import glx_reader
from blower2032 import suites as S
from blower2032.gt_cli import licence_status, patched_compound, speed_scale_from_gtc, wait_for_licence
from blower2032.gt_session import gtihome
from blower2032.paths import DEFAULT_MODEL, MODELS, RUNS_DIR, bench_gtm, compound_gtc, results_dir

RESULTS = results_dir(DEFAULT_MODEL)
BENCH = bench_gtm(DEFAULT_MODEL)
CLI_SUITES = ("steady_measured", "steady_map", "composition", "density_sweep", "transient")
PROFILE_TEMPLATE_ID = "320"   # ProfileTransient (GT template database resrc/gtise2026_db.gtt)


def _profile_xml(oid: int, name: str, t, y) -> str:
    """ProfileTransient object, attribute ids as in GT v2026 (explicit Time / Y Data arrays)."""
    tt = "|".join(f"{v:g}" for v in t)
    yy = "|".join(f"{v:.6g}" for v in y)
    return f"""        <object id="o{oid}" name="{name}" t_id="{PROFILE_TEMPLATE_ID}">
            <value>
                <va a_id="3114" text="h574" unitID="0"/>
                <va a_id="3115" text="def" unitID="36"/>
                <va a_id="3116" text="def" unitID="0"/>
                <va a_id="3117" text="def" unitID="0"/>
                <va a_id="3118" text="def" unitID="0"/>
                <va a_id="3119" text="h575" unitID="0"/>
                <va a_id="3120" text="off" unitID="0"/>
                <va a_id="3122" unitID="36"><![CDATA[{tt}]]></va>
                <va a_id="3123" unitID="0"><![CDATA[{yy}]]></va>
                <va a_id="965902" text="ign" unitID="0"/>
                <va a_id="965903" text="on" unitID="0"/>
                <va a_id="965910" text="ign" unitID="0"/>
                <va a_id="965911" text="ign" unitID="0"/>
                <va a_id="1022908" on="true" text="" unitID="0"/>
                <va a_id="1022909" text="" unitID="0"/>
                <va a_id="1022910" text="" unitID="36"/>
                <va a_id="1022911" text="" unitID="0"/>
            </value>
        </object>
"""


def _cases_xml(template_items, cases):
    out = ["    <cases>"]
    for case in cases:
        items = dict(template_items)
        items.update({k: str(v) for k, v in case.items()})
        out.append("        <case>")
        for k in sorted(items, key=str.lower):
            out.append(f'            <item parameter="{html.escape(k, quote=True)}" '
                       f'text="{html.escape(items[k], quote=True)}"/>')
        out.append("        </case>")
    out.append("    </cases>")
    return "\n".join(out)


def build_gtm(dst: Path, cases, duration=None, gas=None, gtc: Path | None = None,
              profiles: dict | None = None) -> Path:
    txt = BENCH.read_text(encoding="latin-1")
    if profiles:
        if f'<tt id="{PROFILE_TEMPLATE_ID}"/>' not in txt:
            txt = txt.replace("<template_table>", f'<template_table>\n        <tt id="{PROFILE_TEMPLATE_ID}"/>', 1)
        oid = max(int(x) for x in re.findall(r'<object [^>]*id="o(\d+)"', txt)) + 1
        objs = "".join(_profile_xml(oid + k, name, t, y) for k, (name, (t, y)) in enumerate(profiles.items()))
        txt = txt.replace("    </object_table>", objs + "    </object_table>", 1)
    m = re.search(r"    <cases>\n(.*?)\n    </cases>", txt, re.S)
    if not m:
        raise RuntimeError("no <cases> block in the bench model")
    first = re.search(r"<case>(.*?)</case>", m.group(1), re.S).group(1)
    template = {html.unescape(a): html.unescape(b)
                for a, b in re.findall(r'<item parameter="([^"]*)" text="([^"]*)"/>', first)}
    unknown = {k for c in cases for k in c} - set(template)
    if unknown:
        raise KeyError(f"parameters not in the bench Case Setup: {sorted(unknown)}")
    txt = txt[:m.start()] + _cases_xml(template, cases) + txt[m.end():]
    if duration is not None:
        txt, n = re.subn(r'(<va a_id="962670" on="true" text=")[^"]*(" unitID="36"/>)',
                         rf"\g<1>{duration:g}\g<2>", txt, count=1)
        if n != 1:
            raise RuntimeError("RunSetup duration attribute not found")
    if gas is not None:
        blk = re.search(r'<object id="[^"]+" name="Hydrogen" t_id="91">.*?</object>', txt, re.S)
        species = re.search(r'<va a_id="1120" unitID="0"><!\[CDATA\[([^\]]*)\]\]>', blk.group(0)).group(1).split("|")
        frac = "|".join(f"{gas[s]:.6g}" for s in species)
        new_blk = re.sub(r'(<va a_id="1121" unitID="265"><!\[CDATA\[)[^\]]*(\]\]>)', rf"\g<1>{frac}\g<2>",
                         blk.group(0), count=1)
        txt = txt.replace(blk.group(0), new_blk, 1)
    if gtc is not None:
        txt, n = re.subn(r'(<va a_id="3079" on="true" text="&lt;)[^&]*2032[^&]*\.gtc(&gt;")',
                         lambda mm: mm.group(1) + str(gtc) + mm.group(2), txt, count=1)
        if n != 1:
            raise RuntimeError("compound reference (SBASFILE) not found")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(txt, encoding="latin-1")
    return dst


_CASE_START = re.compile(r"Start of Case\s+(\d+)\s")
_LEVEL = re.compile(r"Non-converged steps = \d+\s+Level=\s*(\w+)")
_ALERT = re.compile(r"^\*ALERT:(.*(?:\n {4,}\S.*)*)", re.M)


def solver_diagnostics(out_path: Path) -> dict:
    """Per case: counts of intermediate non-converged steps by severity and the *ALERT texts.

    GT writes one 'Non-converged steps = n  Level= OK|WEAK|STRONG' line per reported step, and
    one '*ALERT:' block per issue it says 'should be corrected - likely to produce inaccurate results'.
    """
    if not out_path.exists():
        return {}
    txt = out_path.read_text(errors="replace")
    starts = [(int(m.group(1)), m.start()) for m in _CASE_START.finditer(txt)]
    out = {}
    for k, (case, pos) in enumerate(starts):
        end = starts[k + 1][1] if k + 1 < len(starts) else len(txt)
        seg = txt[pos:end]
        lv = {"OK": 0, "WEAK": 0, "STRONG": 0}
        for m in _LEVEL.finditer(seg):
            lv[m.group(1).upper()] = lv.get(m.group(1).upper(), 0) + 1
        alerts = sorted({" ".join(a.split()) for a in _ALERT.findall(seg)
                         if "wall reaction force" not in a and "Start of" not in a
                         and "check FlowCircuit plots" not in a})   # per-step detail; counted via Level=
        out[case] = dict(nonconv=lv, alerts=alerts)
    out["end_of_run"] = "END OF RUN" in txt
    return out


def validate_run(gtm: Path, n_expected: int, duration_s: float | None, rc) -> dict:
    """Checks beyond 'a .glx exists': return code, case count, simulated end time, final convergence."""
    problems = []
    if rc not in (0, None):
        problems.append(f"solver return code {rc}")
    diag = solver_diagnostics(gtm.with_suffix(".out"))
    if not diag.get("end_of_run"):
        problems.append("no END OF RUN in .out")
    glx = gtm.with_suffix(".glx")
    per_case = {}
    if glx.exists():
        r = glx_reader.read_case_rlts(glx, {k: glx_reader.CASE_RLTS_DB[k] for k in ("converged", "sim_time")})
        cases = sorted(set(r["sim_time"]) | set(r["converged"]))
        if len(cases) != n_expected:
            problems.append(f"{len(cases)} cases in .glx, expected {n_expected}")
        for c in range(1, n_expected + 1):
            t_end, conv = r["sim_time"].get(c), r["converged"].get(c)
            d = diag.get(c, {})
            per_case[c] = dict(t_end=t_end, converged=conv, nonconv=d.get("nonconv"), alerts=d.get("alerts", []))
            if t_end is None:
                problems.append(f"case {c}: no result")
            elif duration_s and t_end < 0.99 * duration_s:
                problems.append(f"case {c}: stopped at {t_end:g} s of {duration_s:g} s")
            # steady runs must reach GT's steady-state criterion; a fixed-length transient only has
            # to reach its end time (the criterion is not meaningful while the rotor still coasts down)
            if not duration_s and conv is not None and conv < 0.5:
                problems.append(f"case {c}: not converged at the end")
    else:
        problems.append("no .glx")
    tot = {"OK": 0, "WEAK": 0, "STRONG": 0}
    for v in per_case.values():
        for k, n in (v.get("nonconv") or {}).items():
            tot[k] = tot.get(k, 0) + n
    return dict(valid=not problems, problems=problems, nonconv_total=tot,
                strong_cases=[c for c, v in per_case.items() if (v.get("nonconv") or {}).get("STRONG")],
                alerts=sorted({a for v in per_case.values() for a in v["alerts"]}), per_case=per_case)


def run_solver(gtm: Path, gt: str, timeout_s: float, log) -> dict:
    for ext in (".dat", ".out", ".glx", ".err", ".wrn"):
        p = gtm.with_suffix(ext)
        if p.exists():
            p.unlink()
    cmd = [str(gtihome() / "bin" / "GTSUITE.bat"), f"-v{gt}", "-q:off", "-g:off", "-m:off", gtm.name]
    log(f"  solver: {' '.join(cmd)} (cwd {gtm.parent})")
    t0 = time.time()
    with open(gtm.parent / "solver_console.txt", "w", encoding="utf-8", errors="replace") as con:
        try:
            rc = subprocess.run(cmd, cwd=gtm.parent, stdout=con, stderr=subprocess.STDOUT,
                                timeout=timeout_s).returncode
        except subprocess.TimeoutExpired:
            return dict(ok=False, reason=f"timeout after {timeout_s:.0f} s", elapsed=time.time() - t0)
    el = time.time() - t0
    glx = gtm.with_suffix(".glx")
    out = gtm.with_suffix(".out")
    tail = out.read_text(errors="replace")[-3000:] if out.exists() else ""
    console = (gtm.parent / "solver_console.txt").read_text(errors="replace")[-3000:]
    if glx.exists():
        return dict(ok=True, rc=rc, elapsed=el)
    reason = "licence" if "LICENSE" in (tail + console).upper() else "solver stopped without .glx"
    return dict(ok=False, rc=rc, reason=reason, elapsed=el, out_tail=tail[-1500:], console_tail=console[-1500:])


def _clear_outputs(gtm: Path):
    for ext in (".dat", ".out", ".glx", ".err", ".wrn"):
        p = gtm.with_suffix(ext)
        if p.exists():
            p.unlink()


def local_submit(gtm: Path, gt: str, log) -> dict:
    """Queue the model in GT local distributed: it starts as soon as a GTsuite seat is free."""
    _clear_outputs(gtm)
    cmd = [str(gtihome() / "bin" / "GTSUITE.bat"), f"-v{gt}", "-localdistrib:submit", gtm.name]
    r = subprocess.run(cmd, cwd=gtm.parent, capture_output=True, text=True, errors="replace")
    out = r.stdout + r.stderr
    (gtm.parent / "submit_console.txt").write_text(out, encoding="utf-8")
    m = re.search(r"as job #(\w+)", out)
    ok = r.returncode == 0 and "submitted successfully" in out
    log(f"  local distributed submit: {'job #' + m.group(1) if m else 'FAILED'} (rc {r.returncode})")
    return dict(ok=ok, job=m.group(1) if m else None, rc=r.returncode, console_tail=out[-1500:])


def local_fetch(gtm: Path, gt: str, timeout_s: float, log) -> dict:
    """Wait for the queued job and copy its results next to the model (blocks until done)."""
    t0 = time.time()
    cmd = [str(gtihome() / "bin" / "GTSUITE.bat"), f"-v{gt}", "-localdistrib:fetch", gtm.name]
    try:
        r = subprocess.run(cmd, cwd=gtm.parent, capture_output=True, text=True, errors="replace",
                           timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return dict(ok=False, reason=f"fetch timeout after {timeout_s:.0f} s", elapsed=time.time() - t0)
    out = r.stdout + r.stderr
    (gtm.parent / "fetch_console.txt").write_text(out, encoding="utf-8")
    glx = gtm.with_suffix(".glx")
    if glx.exists():
        return dict(ok=True, rc=0, elapsed=time.time() - t0, fetch_rc=r.returncode)
    reason = "licence" if "LICENSE" in out.upper() else f"fetch rc {r.returncode}, no .glx"
    return dict(ok=False, rc=None, reason=reason, elapsed=time.time() - t0, console_tail=out[-1500:])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="2026", choices=["2026", "2027"])
    ap.add_argument("--suites", default=",".join(CLI_SUITES))
    ap.add_argument("--duration", type=float, default=None, help="simulated time per case [s]")
    ap.add_argument("--fix-dp-unit", action="store_true")
    ap.add_argument("--model", default=DEFAULT_MODEL, choices=MODELS,
                    help="r2 (default, recommended): 2032-R2 with a Compressor and smoothed maps; "
                         "r1: 2032-R1 with the Fan; orig: 2032.gtm/2032.gtc. Results go to output/results_<model>/")
    ap.add_argument("--timeout-h", type=float, default=8.0)
    ap.add_argument("--local-dist", action="store_true",
                    help="queue every suite in GT local distributed first, then fetch the results; "
                         "jobs start by themselves when GTsuite seats become free")
    ap.add_argument("--licence-wait", type=float, default=0.0,
                    help="minutes to wait for a free GTsuite seat before each solve (0: do not wait)")
    ap.add_argument("--recheck", action="store_true",
                    help="do not solve: re-validate the existing runs in output/runs/ and rebuild the report")
    a = ap.parse_args(argv)
    global BENCH, RESULTS
    BENCH = bench_gtm(a.model)
    RESULTS = results_dir(a.model)
    if a.model in ("r1", "r2"):
        a.fix_dp_unit = False
    if a.model == "r2":
        glx_reader.use_compressor()
    RESULTS.mkdir(parents=True, exist_ok=True)

    def log(msg):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [cli] {msg}"
        print(line, flush=True)
        with open(RESULTS / "run_log.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    if a.model in ("r1", "r2"):
        gtc = compound_gtc(a.model)
        run_gtc = gtc
        tag = f"{a.model}_v{a.gt}"
    else:
        gtc = compound_gtc("orig", a.gt)
        run_gtc = gtc   # explicit: the bench 2032.gtm references 2032.gtc, which now holds R2
        if a.fix_dp_unit:
            run_gtc = patched_compound(gtc, a.gt, log)
        tag = f"v{a.gt}" + ("_dpfix" if a.fix_dp_unit else "")
    scale = speed_scale_from_gtc(gtc)
    log(f"speed gain {scale:g}; compound {run_gtc or 'as referenced by the bench'}")
    ref = S.load_reference()
    status_path = RESULTS / "run_status.json"
    status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.exists() else {}
    phases = ["submit", "fetch"] if (a.local_dist and not a.recheck) else ["run"]
    submitted: dict = {}
    for phase in phases:
        for suite in [s.strip() for s in a.suites.split(",") if s.strip()]:
            if suite not in CLI_SUITES:
                log(f"{suite}: not available without the API, skipped")
                continue
            if a.recheck:
                # re-validate what was run: the plan stored with the results, not a fresh plan
                prev = RESULTS / f"{suite}.json"
                if not prev.exists():
                    log(f"{suite}: no {RESULTS.name}/{suite}.json to recheck, skipped")
                    continue
                cases = [S.Case(label=c["label"], speed_rpm=c["speed"], p_in_bar=c["p_in"], p_out_bar=c["p_out"],
                                T_in_C=c["T_in"], gas=c.get("gas") or "H2-80", ref=c.get("ref", {}))
                         for c in json.loads(prev.read_text(encoding="utf-8"))["cases"]]
                if suite == "composition":   # stored as pairs; runs were per gas in plan order
                    cases = cases[0::2] + cases[1::2]
            else:
                cases = S.build(suite, ref)
            groups = ([("H2-80", [c for c in cases if c.gas == "H2-80"]), ("H2-60", [c for c in cases if c.gas == "H2-60"])]
                      if suite == "composition" else [(None, cases)])
            rlt_all = {}
            time_all = {}
            sts = []
            ordered = []
            for gas, cs in groups:
                name = f"cli_{suite}{'_' + gas if gas else ''}_{tag}"
                params = []
                for c in cs:
                    p = S.to_case_params(c, scale)
                    p["Init_Hydrogen_Fluid"] = "Hydrogen"
                    params.append(p)
                dur = S.TRANSIENT_DURATION_S if suite == "transient" else a.duration
                gtm = RUNS_DIR / name / f"{name}.gtm"
                if not a.recheck and phase != "fetch":
                    gtm = build_gtm(gtm, params, dur,
                                S.GASES[gas] if gas else None, run_gtc,
                                profiles=S.profiles(scale) if suite == "transient" else None)
                if phase == "submit":
                    submitted[str(gtm)] = local_submit(gtm, a.gt, log)
                    continue
                st = ("not checked (recheck)" if a.recheck else "queued in local distributed") if (a.recheck or phase != "run") else licence_status("GTsuite")
                log(f"[{suite}{' ' + gas if gas else ''}] {len(cs)} cases -> {gtm.name}; GTsuite seats {st}")
                if a.recheck:
                    glx = gtm.with_suffix(".glx")
                    res = dict(ok=glx.exists(), rc=None, elapsed=0.0, recheck=True,
                               reason="" if glx.exists() else "no existing run")
                elif phase == "fetch":
                    sub = submitted.get(str(gtm), {})
                    res = (local_fetch(gtm, a.gt, a.timeout_h * 3600, log) if sub.get("ok")
                           else dict(ok=False, rc=None, elapsed=0.0, reason="local distributed submit failed",
                                     console_tail=sub.get("console_tail", "")))
                else:
                    if a.licence_wait > 0 and not wait_for_licence("GTsuite", a.licence_wait, log):
                        res = dict(ok=False, rc=None, elapsed=0.0,
                                   reason=f"no free GTsuite seat within {a.licence_wait:g} min")
                    else:
                        res = run_solver(gtm, a.gt, a.timeout_h * 3600, log)
                validated = False
                if res["ok"]:
                    validated = True
                    v = validate_run(gtm, len(cs), dur if suite == "transient" else None, res.get("rc"))
                    res["validation"] = v
                    if not v["valid"]:
                        res["ok"] = False
                        res["reason"] = "; ".join(v["problems"])
                    log(f"  validation: {'OK' if v['valid'] else 'FAILED ' + res['reason']}; intermediate "
                        f"non-converged steps {v['nonconv_total']}, cases with STRONG steps {v['strong_cases']}")
                    for al in v["alerts"]:
                        log(f"  ALERT: {al}")
                log(f"[{suite}] status {dict((k, v) for k, v in res.items() if not k.endswith('tail') and k != 'validation')}")
                if not res["ok"]:
                    log(f"  out tail: {res.get('out_tail', '')[-600:]}\n  console tail: {res.get('console_tail', '')[-600:]}")
                sts.append(res)
                if validated:   # keep the results even if a case failed validation (status says so)
                    r = glx_reader.read_case_rlts(gtm.with_suffix(".glx"))
                    off = len(ordered)
                    for k, v in r.items():
                        if k == "cases":
                            continue
                        rlt_all.setdefault(k, {}).update({off + int(cn): val for cn, val in v.items()})
                    if suite == "transient":
                        ts = glx_reader.read_time_series(gtm.with_suffix(".glx"))
                        time_all.update({off + int(cn): v for cn, v in ts.items()})
                ordered += cs
            if phase == "submit":
                continue
            # composition: report expects pairs (H2-80, H2-60) per point; reorder rows accordingly
            if suite == "composition":
                n80 = len(groups[0][1])
                perm = []
                for i in range(n80):
                    perm += [i + 1, n80 + i + 1]
                rlt_all = {k: {j + 1: v.get(src) for j, src in enumerate(perm) if v.get(src) is not None}
                           for k, v in rlt_all.items()}
                ordered = [ordered[src - 1] for src in perm]
            ok = all(s["ok"] for s in sts)
            status[suite] = dict(ok=ok, runner="cli", gt=a.gt, dp_fix=a.fix_dp_unit,
                                 elapsed=sum(s.get("elapsed", 0) for s in sts),
                                 reason="; ".join(s.get("reason", "") for s in sts if not s["ok"]),
                                 validation=[s.get("validation") for s in sts])
            if rlt_all:
                data = dict(rlt_db=rlt_all, status=status[suite], gt=a.gt, speed_scale=scale,
                            cases=[dict(label=c.label, speed=c.speed_rpm, p_in=c.p_in_bar, p_out=c.p_out_bar,
                                        T_in=c.T_in_C, gas=c.gas, ref=c.ref) for c in ordered])
                if time_all:
                    data["time"] = time_all
                (RESULTS / f"{suite}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
                log(f"[{suite}] results -> {RESULTS.name}/{suite}.json")
            status_path.write_text(json.dumps(status, indent=1), encoding="utf-8")
    from blower2032 import report
    report.RES = RESULTS
    report.MODEL_LABEL = a.model
    log(f"report -> {report.build()}")
    return 0 if all(v.get("ok") for v in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
