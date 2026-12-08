# -*- coding: utf-8 -*-
"""
sqlite_pipe_extractor.py
------------------------
The pipe-table values read from the GLX database instead of GT-POST (WP-9, step S4).
Same result as `glx_res_pipe_extractor.extract_pipe_results`:

    {"pipes": {pipe: {"Temperature BoL", "Pressure BoL", "Massflow BoL", "Max Temperature",
                      "Max Pressure", "Max Massflow", "Diameter", "DN"}}}

Sources (owner rulings 2026-12-08: no `Res-` part, no interpolation; values come from the
pipe's own part in the database, as the sensor values do - see `sensor_values`):
  * "... BoL" = the case labelled `BoL_100` (no other case is ever taken; a missing label
    leaves the values None and is noted). Pipe-like part (PipeRound, CatalystBrick):
    mass flow = mean(favl, favr) kg/h; temperature (degC), pressure (bar) at the INLET end
    (`l` when the case-averaged mean flow is >= 0, else `r`). FlowSplit*: pav/tav, no flow.
  * "Max ..." = the largest value in the TIME traces of the same quantities over all cases,
    each case filtered on its own (owner rule D-WR-5): samples before `ignore_first_s` are
    ignored, a maximum must be held for `min_hold_s` (sliding-window minimum, then the
    maximum). Every excluded peak is appended to `notes`.
  * the diameter is the pipe part's case result `dp_il` (mm) at the last case. The part is
    the one whose name equals the pipe (case-insensitive), else the single part whose name
    ends with it (a `Res-` part is never a candidate); more than one candidate = none is
    taken and the reason is appended to `notes`.

Pure stdlib; no GT.
"""
from __future__ import annotations

import logging
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from write_results.Pipeline.config import PIPE_MAX_IGNORE_FIRST_S, PIPE_MAX_MIN_HOLD_S
from write_results.Pipeline.Results_Extraction.sensor_topology import _parse, _read_text
from write_results.Pipeline.Results_Extraction.sensor_values import (
    PV, _Ctx, _Series, _case_labels, make_pv, part_kind, pv_case_value, pv_series,
)

logger = logging.getLogger(__name__)

DIAMETER_RESULT = "dp_il"
BOL_LABEL = "BoL_100"
_EPS = 1e-9

# store key -> (quantity of `sensor_values._QTY`, label used in notes)
_BOL = {"Temperature BoL": "t", "Pressure BoL": "p", "Massflow BoL": "f"}
_MAX = {"Max Temperature": "t", "Max Pressure": "p", "Max Massflow": "f"}
_QTY_NAME = {"t": "Temperature", "p": "Pressure", "f": "Massflow"}


def map_dn(d_mm):
    """Nominal diameter closest to the measured outer diameter (copy of
    `glx_res_pipe_extractor.map_dn`, which cannot be imported without GT-SUITE)."""
    if d_mm is None:
        return None
    dn_table = {
        15: 17.3, 20: 26.9, 25: 33.7, 32: 42.4,
        40: 48.3, 50: 60.3, 65: 76.1, 80: 82.5,
        100: 114.3, 125: 131.7, 150: 168.3, 200: 219.1,
    }
    return min(dn_table.keys(), key=lambda dn: abs(dn_table[dn] - d_mm))


def _last_value(per_case: Dict[int, Any], case_order: List[int]) -> Optional[float]:
    """The value of the last case (in case order) that has one."""
    for number in reversed(case_order):
        entry = per_case.get(number)
        if entry is not None and entry[0] is not None:
            return entry[0]
    return None


def _find_pipe_part(pipe: str, parts: List[str], notes: Optional[List[str]]) -> Optional[str]:
    low = pipe.lower()
    exact = [p for p in parts if p.lower() == low]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        if notes is not None:
            notes.append(f"pipe {pipe}: {len(exact)} parts match the name exactly "
                         f"({', '.join(sorted(exact)[:3])}): diameter not read")
        return None
    ends = [p for p in parts if p.lower().endswith(low) and not p.lower().startswith("res-")]
    if len(ends) == 1:
        return ends[0]
    if len(ends) > 1 and notes is not None:
        notes.append(f"pipe {pipe}: {len(ends)} parts end with the name "
                     f"({', '.join(sorted(ends)[:3])}): diameter not read")
    return None


# ---------------------------------------------------------------------------
# The held maximum (owner rule D-WR-5)
# ---------------------------------------------------------------------------
def held_maximum(time: List[float], values: List[float], *, ignore_first_s: float,
                 min_hold_s: float) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """(filtered max, raw max, time of the raw max) of one trace, ignoring t < ignore_first_s.

    Filtered max = max over start times t of min(values from t up to the first sample at or
    after t + min_hold_s): the value is held, sample after sample, for at least `min_hold_s`.
    A start time whose window would run past the end of the trace is not valid. A value of
    None means there is nothing to report (no samples / no valid window)."""
    t, y = [], []
    for ti, vi in zip(time, values):
        if ti >= ignore_first_s - _EPS and vi == vi:
            t.append(ti)
            y.append(vi)
    if not t:
        return None, None, None
    raw = max(y)
    raw_t = t[y.index(raw)]
    best: Optional[float] = None
    window: deque = deque()          # indices with increasing values: front = window minimum
    j = -1                           # last index pushed
    n = len(t)
    end = 0
    for i in range(n):
        end = max(end, i)
        while end < n and t[end] < t[i] + min_hold_s - _EPS:
            end += 1
        if end >= n:
            break                    # the window would run past the data
        while j < end:
            j += 1
            while window and y[window[-1]] >= y[j]:
                window.pop()
            window.append(j)
        while window[0] < i:
            window.popleft()
        m = y[window[0]]
        if best is None or m > best:
            best = m
    return best, raw, raw_t


# ---------------------------------------------------------------------------
# What kind of part a pipe is
# ---------------------------------------------------------------------------
def _templates(dat_path, notes: Optional[List[str]]) -> Dict[str, str]:
    """Part name -> template from the .dat ({} without one)."""
    if not dat_path:
        return {}
    try:
        items, _ = _parse(_read_text(Path(dat_path)))
    except (OSError, TypeError, ValueError) as exc:
        if notes is not None:
            notes.append(f"pipe table: .dat not readable ({type(exc).__name__}: {exc}); "
                         f"part types assumed from the results")
        return {}
    return {it.name: it.template for it in items.values() if not it.from_id and it.name}


def _fmt(x: Optional[float]) -> str:
    return "None" if x is None else f"{x:.6g}"


def extract_pipe_results_sqlite(*, db, pipes, notes: Optional[List[str]] = None,
                                dat_path=None,
                                max_min_hold_s: float = PIPE_MAX_MIN_HOLD_S,
                                max_ignore_first_s: float = PIPE_MAX_IGNORE_FIRST_S
                                ) -> Dict[str, Any]:
    if db is None:
        raise RuntimeError("Failed to open GLX")
    pipes = list(pipes)
    cases = db.cases()
    case_order = sorted(cases)
    all_parts = db.parts_like("*")
    labels = _case_labels(db)
    note = notes.append if notes is not None else (lambda _m: None)

    pipe_parts = {}
    for p in pipes:
        before = len(notes) if notes is not None else 0
        pipe_parts[p] = _find_pipe_part(p, all_parts, notes)
        if pipe_parts[p] is None and notes is not None and len(notes) == before:
            notes.append(f"pipe {p}: no part of that name in the database: nothing read")
    wanted = sorted({p for p in pipe_parts.values() if p})
    diameters = db.case_results(wanted, [DIAMETER_RESULT]) if wanted else {}
    # Every result a pipe-like or single-volume part is read from, in one query.
    values = db.case_results(wanted, ["favl", "favr", "pavl", "pavr", "tavl", "tavr",
                                      "pav", "tav", "tempavg", "tav1"]) if wanted else {}
    templates = _templates(dat_path, notes)

    bol_cases = [n for n in case_order if labels.get(n) == BOL_LABEL]
    bol: Optional[int] = bol_cases[0] if len(bol_cases) == 1 else None
    if not bol_cases:
        note(f"pipe table: no case labelled {BOL_LABEL}: the BoL values are not filled")
    elif len(bol_cases) > 1:
        note(f"pipe table: {len(bol_cases)} cases are labelled {BOL_LABEL}: the BoL values "
             f"are not filled")

    ser = _Series(db, labels)
    out: Dict[str, Any] = {}
    for pipe in pipes:
        store = {
            "Temperature BoL": None, "Pressure BoL": None, "Massflow BoL": None,
            "Max Temperature": None, "Max Pressure": None, "Max Massflow": None,
            "Diameter": None, "DN": None,
        }
        part = pipe_parts[pipe]
        if part is None:
            logger.debug("NO PIPE PART FOUND for %s", pipe)
        else:
            template = templates.get(part, "")
            kind = part_kind(template) if template else None
            if template and kind in (None, "conn"):
                note(f"pipe {pipe}: part {part} is a {template}, which has no readable "
                     f"pipe results: BoL and Max values not filled")
                kind = None
            elif not template:
                # No type known: a part with favl is a pipe, one with pav/tav a single volume.
                have = values.get(part, {})
                kind = "pipe" if "favl" in have else ("split" if "pav" in have else None)
                if kind is None:
                    note(f"pipe {pipe}: part {part} has no pipe results: BoL and Max values "
                         f"not filled")
            if kind is not None:
                _fill(store, pipe, part, kind, template, values, bol, labels, ser, cases,
                      max_ignore_first_s, max_min_hold_s, note)
        d_mm = _last_value(diameters.get(part, {}).get(DIAMETER_RESULT, {}), case_order) if part else None
        store["Diameter"] = d_mm
        store["DN"] = map_dn(d_mm)
        out[pipe] = store
    return {"pipes": out}


def _pvs(part: str, kind: str, template: str) -> Dict[str, Optional[PV]]:
    tmpl = template or {"pipe": "PipeRound", "split": "FlowSplitGeneral"}[kind]
    return {q: make_pv(part, tmpl, q) for q in _QTY_NAME}


def _fill(store, pipe, part, kind, template, values, bol, labels, ser, cases,
          ignore_first_s, min_hold_s, note) -> None:
    pvs = _pvs(part, kind, template)
    for q, pv in pvs.items():
        if pv is None:
            note(f"pipe {pipe}: {_QTY_NAME[q]} is not available for part {part} "
                 f"({template or kind}): BoL and Max left empty")
    problems: set = set()       # (kind, detail), noted once per pipe
    # BoL: the values of the BoL_100 case, read from the part itself.
    if bol is not None:
        ctx = _Ctx(labels)
        for key, q in _BOL.items():
            if pvs[q] is not None:
                store[key] = pv_case_value(values, pvs[q], bol, ctx)
        problems.update(ctx.flags)
        for p_, name, uid in sorted(ctx.bad):
            note(f"pipe {pipe}: {p_}.{name} has database unit id {uid}: value omitted")
    # Max: the held maximum of the time traces, each case on its own.
    for key, q in _MAX.items():
        pv = pvs[q]
        if pv is None:
            continue
        best: Optional[float] = None
        seen = False
        for n in sorted(cases):
            got = pv_series(ser, pv, n, problems)
            if got is None:
                continue
            seen = True
            kept, raw, raw_t = held_maximum(got[0], got[1], ignore_first_s=ignore_first_s,
                                            min_hold_s=min_hold_s)
            if raw is None:
                continue
            if kept is None or raw > kept + _EPS * max(1.0, abs(raw)):
                note(f"excluded peak: {pipe} {_QTY_NAME[q]} case {labels.get(n, n)} "
                     f"t={_fmt(raw_t)}s raw={_fmt(raw)} kept={_fmt(kept)}")
            if kept is not None and (best is None or kept > best):
                best = kept
        store[key] = best
        if not seen:
            note(f"pipe {pipe}: no time series of {_QTY_NAME[q]} for part {part}: {key} not filled")
        elif best is None:
            note(f"pipe {pipe}: {key} not filled: no value held for {min_hold_s} s after "
                 f"{ignore_first_s} s in any case")
    for kind_, detail in sorted(problems):
        note(f"{kind_}: {detail}")
