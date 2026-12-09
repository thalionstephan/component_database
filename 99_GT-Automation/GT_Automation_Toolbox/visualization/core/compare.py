# -*- coding: utf-8 -*-
"""Measurement-vs-GT comparison helpers: name pairing, window statistics, difference.

Pairing is only a suggestion: every candidate is returned with a score and a `tied`
flag; the GUI lets the user confirm, nothing is picked automatically.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from toolbox.units import canonical, convert_pressure_to_bar

from .signals import Trace

logger = logging.getLogger(__name__)

_SPLIT = re.compile(r"[^a-z0-9]+")
_TYPES = set("ptfh")


@dataclass(frozen=True)
class PairCandidate:
    measurement: str
    gt: str
    score: float
    subsystem_match: bool
    tied: bool = False      # another candidate shares this score for the same channel or GT sensor


def parse_gt_name(name: str) -> Optional[Tuple[str, str, str, int]]:
    """`PT_AX_P_201` -> (function 'pt', subsystem 'ax', type 'p', number 201); None if not that shape."""
    m = re.match(r"^(?:SN_)?([A-Za-z]{2,4})_([A-Za-z0-9]{2})_([A-Za-z])_(\d+)$", name)
    if not m:
        return None
    f, s, t, n = m.groups()
    return f.lower(), s.lower(), t.lower(), int(n)


def parse_measurement_name(name: str) -> Optional[Tuple[str, int, set]]:
    """(type letter, number, other tokens) from a channel like `..._h1_2_p_201`.

    The type is a single-letter token p/t/f/h directly followed by a numeric token
    (the last such pair wins); None when there is none.
    """
    tokens = [t for t in _SPLIT.split(name.lower()) if t]
    found = None
    for i in range(len(tokens) - 1):
        if tokens[i] in _TYPES and tokens[i + 1].isdigit():
            found = (tokens[i], int(tokens[i + 1]), set(tokens[:i]))
    return found


def suggest_pairs(measurement_names: Iterable[str], gt_names: Iterable[str]) -> List[PairCandidate]:
    """All (channel, GT sensor) pairs with equal type letter and number.

    Score 1.0, plus 0.5 when the GT subsystem code (e.g. 'ax') is also a token of the
    channel name. Sorted by score (high first), then names. Ties are flagged, never resolved.
    """
    gts = [(g, parse_gt_name(g)) for g in gt_names]
    gts = [(g, p) for g, p in gts if p]
    cands: List[PairCandidate] = []
    for m in measurement_names:
        pm = parse_measurement_name(m)
        if not pm:
            continue
        mtype, mnum, mtokens = pm
        for g, (_, sub, gtype, gnum) in gts:
            if gtype == mtype and gnum == mnum:
                match = sub in mtokens
                cands.append(PairCandidate(m, g, 1.5 if match else 1.0, match))
    best_m: Dict[str, float] = {}
    best_g: Dict[str, float] = {}
    count_m: Dict[Tuple[str, float], int] = {}
    count_g: Dict[Tuple[str, float], int] = {}
    for c in cands:
        count_m[(c.measurement, c.score)] = count_m.get((c.measurement, c.score), 0) + 1
        count_g[(c.gt, c.score)] = count_g.get((c.gt, c.score), 0) + 1
        best_m[c.measurement] = max(best_m.get(c.measurement, 0), c.score)
        best_g[c.gt] = max(best_g.get(c.gt, 0), c.score)
    out = []
    for c in cands:
        tied = ((c.score == best_m[c.measurement] and count_m[(c.measurement, c.score)] > 1)
                or (c.score == best_g[c.gt] and count_g[(c.gt, c.score)] > 1))
        out.append(replace(c, tied=tied))
    out.sort(key=lambda c: (-c.score, c.measurement, c.gt))
    return out


def window_stats(trace: Trace, start: Optional[float] = None,
                 end: Optional[float] = None) -> Dict[str, float]:
    """mean/min/max/count of the samples with start <= t <= end (NaN values when none)."""
    t, v = trace.time, trace.values
    mask = np.ones(t.shape, dtype=bool)
    if start is not None:
        mask &= t >= start
    if end is not None:
        mask &= t <= end
    v = v[mask]
    v = v[np.isfinite(v)]
    if v.size == 0:
        return {"mean": float("nan"), "min": float("nan"), "max": float("nan"), "count": 0}
    return {"mean": float(v.mean()), "min": float(v.min()), "max": float(v.max()),
            "count": int(v.size)}


class UnitMismatch(ValueError):
    """The two traces of a difference have different units that cannot be converted."""


# Pressure units that convert via bar. The factor to bar comes from the existing
# `toolbox.units.convert_pressure_to_bar` (mbar, bar, Pa); kPa and MPa, which that
# converter lacks, are expressed through its "Pa" branch. Gauge (barg) and absolute
# (bara) pressure are deliberately NOT here: no helper defines their offset.
_PRESSURE_KEYS = {"mbar": "mbar", "bar": "bar", "Pa": "Pa", "kPa": "Pa", "MPa": "Pa"}
_PRESSURE_PRE = {"kPa": 1e3, "MPa": 1e6}


def _to_bar_factor(key: str) -> float:
    return _PRESSURE_PRE.get(key, 1.0) * convert_pressure_to_bar(1.0, _PRESSURE_KEYS[key])


def _same_quantity_converter(unit_from: str, unit_to: str):
    """Function mapping values in `unit_from` to `unit_to`, or None when no conversion is known.

    Equal canonical spellings: identity. Pressure (mbar/bar/Pa/kPa/MPa): via bar.
    Temperature degC <-> K: the exact offset 273.15 K.
    """
    ka, kb = canonical(unit_to), canonical(unit_from)
    if ka is None or kb is None:
        return (lambda v: v) if unit_to == unit_from else None
    if ka == kb:
        return lambda v: v
    if ka in _PRESSURE_KEYS and kb in _PRESSURE_KEYS:
        f = _to_bar_factor(kb) / _to_bar_factor(ka)
        return lambda v: v * f
    if (ka, kb) == ("degC", "K"):
        return lambda v: v - 273.15
    if (ka, kb) == ("K", "degC"):
        return lambda v: v + 273.15
    return None


def difference(a: Trace, b: Trace) -> Trace:
    """a - b on a's time base, only where b exists (the time overlap; b is linearly interpolated).

    Empty trace when the two do not overlap. Both time axes must be increasing.
    The result unit is a.unit. When both units are given and differ, b is converted into
    a's unit (same canonical spelling: none needed; pressure via bar; degC/K by offset);
    anything else raises `UnitMismatch`, so 100 kPa - 1 bar is 0, never 99. If either unit
    is empty (or a trace is empty) nothing is converted and nothing is raised.
    """
    if len(a) == 0 or len(b) == 0:
        return Trace(f"{a.name} - {b.name}", [], [], a.unit, "derived")
    bvals = b.values
    if a.unit and b.unit and a.unit != b.unit:
        conv = _same_quantity_converter(b.unit, a.unit)
        if conv is None:
            raise UnitMismatch(f"cannot subtract {b.name} [{b.unit}] from {a.name} [{a.unit}]: "
                               "units differ and no conversion is defined")
        bvals = conv(b.values)
    lo, hi = max(a.time[0], b.time[0]), min(a.time[-1], b.time[-1])
    mask = (a.time >= lo) & (a.time <= hi)
    t = a.time[mask]
    return Trace(name=f"{a.name} - {b.name}", time=t,
                 values=a.values[mask] - np.interp(t, b.time, bvals),
                 unit=a.unit, source="derived", case=a.case)
