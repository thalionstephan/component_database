"""Prepare, run and read back GT-SUITE simulations of the 2032 blower test bench.

The original test model (01_StandAlone/2032.gtm) is never modified. Every run works on a
copy in ``03_Python/runs/<run_name>/`` whose Case Setup (and optionally Run Setup and a few
objects) is rewritten through the GT-ISE Python API. Results are read from the .glx with the
GT-POST API attached to the same headless session.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))   # 03_Python: blower2032 + scripts
from blower2032.paths import MODEL_DIR, RUNS_DIR  # noqa: E402
BLOWER = "HydrogenRecirculationBlower"  # part name of the compound in the GTM


@dataclass
class RunSpec:
    name: str
    cases: List[Dict[str, Any]]                       # parameter name -> value, per case
    labels: Optional[List[str]] = None
    run_setup: Dict[str, Any] = field(default_factory=dict)   # attribute -> value
    edit: Optional[Callable] = None                   # edit(doc, units) before saving
    gtm: Path = MODEL_DIR / "01_StandAlone" / "2032.gtm"
    gtc: Optional[Path] = None                        # compound to point the ARB object at
    timeout_s: float = 4 * 3600


def _set_param(param, case, value):
    param.set_value(case, str(value))


def setv(attr_value, value, unit=None):
    """AttributeValue.set_value takes a list (vectors); wrap scalars and strings."""
    if not isinstance(value, (list, tuple)):
        value = [value]
    attr_value.set_value(list(value), unit)


def prepare(app, spec: RunSpec) -> Path:
    run_dir = RUNS_DIR / spec.name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    dst = run_dir / f"{spec.name}.gtm"
    shutil.copy2(spec.gtm, dst)
    doc = app.documents.open_document(str(dst))
    try:
        units = app.gtt.units
        if spec.gtc is not None:
            arb = doc.objects.get_object("2032", "ARB")
            setv(arb.attribute_values["SBASFILE"], f"<{spec.gtc}>")
        cs = doc.case_setup
        rc = cs.run_cases
        while len(rc) < len(spec.cases):
            rc.append_case()
        while len(rc) > len(spec.cases):
            rc.delete_case(len(rc) - 1)
        params = cs.parameters
        for i, case in enumerate(spec.cases):
            run_case = rc[i]
            run_case.is_on = True
            if spec.labels:
                run_case.label = spec.labels[i][:60]
            for pname, val in case.items():
                if pname not in params:
                    raise KeyError(f"Case Setup has no parameter {pname!r}; "
                                   f"available: {list(params.keys())}")
                _set_param(params[pname], run_case, val)
        if spec.run_setup:
            rs = doc.run_setup
            for k, v in spec.run_setup.items():
                setv(rs.attribute_values[k], v)
        if spec.edit:
            spec.edit(doc, units)
        doc.save()
    finally:
        doc.close()
    return dst


def run(app, gtm: Path, timeout_s: float, log=print) -> Dict[str, Any]:
    """Run a prepared model and wait for its .glx. Returns status information."""
    stem = gtm.with_suffix("")
    for ext in (".dat", ".out", ".glx", ".err", ".wrn", ".sim"):
        p = Path(str(stem) + ext)
        if p.exists():
            p.unlink()
    doc = app.documents.open_document(str(gtm))
    t0 = time.time()
    try:
        app.simulations.run_simulation(doc, p="off", m="off", g="off", q="off",
                                       implicitConflict="keep", SAObjectConflict="keep",
                                       doe="off")
        out = Path(str(stem) + ".out")
        err = Path(str(stem) + ".err")
        last_note = 0.0
        while True:
            if err.exists() and not out.exists():
                time.sleep(5)
                if not out.exists():
                    txt = err.read_text(errors="replace")
                    return dict(ok=False, reason="licence" if "LICENSE" in txt.upper() else "error file written",
                                err=txt[-4000:], elapsed=time.time() - t0)
            if out.exists():
                tail = out.read_text(errors="replace")[-6000:]
                if "GLX generated successfully" in tail:
                    return dict(ok=True, elapsed=time.time() - t0, out=out)
                if "END OF RUN" in tail:
                    # the solver stopped without a .glx: licence or input error
                    time.sleep(5)
                    tail = out.read_text(errors="replace")[-6000:]
                    if "GLX generated successfully" in tail:
                        return dict(ok=True, elapsed=time.time() - t0, out=out)
                    if "LICENSE" in tail.upper():
                        return dict(ok=False, reason="licence", out=out, elapsed=time.time() - t0,
                                    err=tail[-1500:])
                    if Path(str(stem) + ".glx").exists():
                        return dict(ok=True, elapsed=time.time() - t0, out=out, note="glx without success line")
                    return dict(ok=False, reason="solver stopped without results", out=out,
                                elapsed=time.time() - t0, err=tail[-3000:])
            if time.time() - t0 > timeout_s:
                return dict(ok=False, reason=f"timeout after {timeout_s:.0f} s", elapsed=time.time() - t0)
            if time.time() - last_note > 300:
                last_note = time.time()
                log(f"  ... {gtm.name} running {time.time() - t0:.0f} s")
            time.sleep(3)
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass


# ----------------------------------------------------------------------------- results
def _unit_name(ds) -> str:
    try:
        return ds.data._wrapper.getUnit("Y").getName()
    except Exception:  # noqa: BLE001
        return ""


def read_case_rlts(post_app, glx: Path, wanted: Dict[str, tuple]) -> Dict[str, Any]:
    """wanted: key -> (template, part, rlt_name). Returns {key: {'unit':u, 'values':{case:v}}}
    plus 'cases' (case number -> label)."""
    doc = post_app.documents.open_document(str(glx))
    try:
        res: Dict[str, Any] = {"cases": {}}
        for c in doc.cases:
            try:
                res["cases"][int(c.case_number)] = c.case_label
            except Exception:  # noqa: BLE001
                pass
        rl = doc.get_case_rlts()
        for key, (tmpl, part, rlt) in wanted.items():
            entry = {"unit": "", "values": {}}
            try:
                t = rl.get_template(tmpl)
                p = t.get_part(part) if t is not None else None
                found = None
                if p is not None:
                    for grp in p.children:
                        for r in grp.children:
                            if r.entity_name == rlt:
                                found = r
                                break
                        if found:
                            break
                if found is not None and found.children:
                    ds = found.children[0]
                    d = ds.data
                    entry["unit"] = _unit_name(ds)
                    entry["values"] = {int(x): float(y) for x, y in zip(d.X, d.Y)}
                else:
                    entry["missing"] = True
            except Exception as exc:  # noqa: BLE001
                entry["error"] = str(exc)
            res[key] = entry
        return res
    finally:
        doc.close()


def read_time_plots_all(post_app, glx: Path, case: int, parts) -> Dict[str, Any]:
    """All time plots of the given parts for one case: {"part :: plot": {t, y, unit}}.
    Which plots exist depends on each part's plot settings in the model."""
    doc = post_app.documents.open_document(str(glx))
    try:
        plots = doc.get_plots(case)
        out: Dict[str, Any] = {}
        for tmpl in plots.children or []:
            for part in tmpl.children or []:
                if part.entity_name not in parts:
                    continue
                for plot in part.children or []:
                    for ds in plot.children or []:
                        try:
                            d = ds.data
                            out[f"{part.entity_name} :: {plot.entity_name} :: {ds.entity_name}"] = {
                                "t": [float(x) for x in d.X], "y": [float(y) for y in d.Y],
                                "unit": _unit_name(ds)}
                        except Exception:  # noqa: BLE001 - non-XY datasets are skipped
                            pass
        return out
    finally:
        doc.close()
