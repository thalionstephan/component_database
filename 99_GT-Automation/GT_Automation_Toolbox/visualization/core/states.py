# -*- coding: utf-8 -*-
"""State events from state-machine signals (measurement MainState/SubState/StepState or GT)."""
from __future__ import annotations

import logging
from typing import Dict, List, Optional

import numpy as np

from .catalog import GT_SIM_STATE_NAME

logger = logging.getLogger(__name__)

StateEvent = Dict[str, object]   # {"Name", "Start Time", "End Time", "Duration"}


def _event(name: str, start: float, end: float) -> StateEvent:
    return {"Name": name, "Start Time": float(start), "End Time": float(end),
            "Duration": float(end - start)}


def _sample_at(time: np.ndarray, values: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Value in force at each time `at` (last sample at or before it; the first before any)."""
    idx = np.clip(np.searchsorted(time, at, side="right") - 1, 0, len(time) - 1)
    return values[idx]


def state_events(main: Optional[tuple], sub: Optional[tuple] = None,
                 step: Optional[tuple] = None) -> List[StateEvent]:
    """Rows "main/sub/step" between every change of any of the given state signals.

    Each argument is ``(time, values)`` or None. Port of `analyze_state_transitions`
    with these fixes: a missing Sub/Step signal counts as "0" (the old tool crashed),
    the signals are aligned by time instead of by sample index (so they may have
    different time bases), all signals present are used (the old tool needed MainState), and the last
    state runs to the end of the recording (the old
    tool dropped it).
    """
    present = [s for s in (main, sub, step) if s is not None and len(s[0]) > 0]
    if not present:
        return []
    # Union of all time bases, so a change of any signal gets its own time stamp.
    base = np.unique(np.concatenate([np.asarray(s[0], dtype=float) for s in present]))

    def aligned(sig):
        if sig is None or len(sig[0]) == 0:
            return None
        return _sample_at(np.asarray(sig[0], dtype=float), np.asarray(sig[1], dtype=float), base)

    cols = [aligned(main), aligned(sub), aligned(step)]
    change = np.zeros(len(base), dtype=bool)
    change[0] = True
    for col in cols:
        if col is not None:
            change[1:] |= np.diff(col) != 0
    idx = np.flatnonzero(change)
    ends = list(idx[1:]) + [len(base) - 1]

    def txt(col, i):
        return "0" if col is None or not np.isfinite(col[i]) else str(int(col[i]))

    events = []
    for i, e in zip(idx, ends):
        if base[e] <= base[i]:
            continue          # a single trailing sample: no duration
        events.append(_event("/".join(txt(c, i) for c in cols), base[i], base[e]))
    return events


def gt_state_events(time, values) -> List[StateEvent]:
    """State rows of a GT `state_machine` series (port of `process_gt_states`).

    Names come from `GT_SIM_STATE_NAME`; an unknown value is "Unknown State <v>". The
    last state runs to the end of the series (the old tool dropped it).
    """
    t = np.asarray(time, dtype=float)
    v = np.asarray(values)
    if t.size == 0:
        return []
    change = np.zeros(t.size, dtype=bool)
    change[0] = True
    change[1:] = np.diff(v) != 0
    idx = np.flatnonzero(change)
    ends = list(idx[1:]) + [t.size - 1]
    out = []
    for i, e in zip(idx, ends):
        if t[e] <= t[i]:
            continue
        val = v[i]
        key = int(val) if float(val).is_integer() else val
        out.append(_event(GT_SIM_STATE_NAME.get(key, f"Unknown State {key}"), t[i], t[e]))
    return out


def numbered_state_events(time, values, table) -> List[StateEvent]:
    """State rows of an `activevent` series, named by the state list `table`
    (`toolbox.gt_dat.StateTable`): ``"12 Wait"``. Same change detection and last-state-to-end
    rule as `gt_state_events`; a NaN sample breaks a run and is never a state of its own."""
    t = np.asarray(time, dtype=float)
    v = np.asarray(values, dtype=float)
    n = min(t.size, v.size)
    t, v = t[:n], v[:n]
    if n == 0:
        return []
    change = np.zeros(n, dtype=bool)
    change[0] = True
    change[1:] = np.diff(v) != 0
    idx = np.flatnonzero(change)
    ends = list(idx[1:]) + [n - 1]
    out = []
    for i, e in zip(idx, ends):
        if t[e] <= t[i] or not np.isfinite(v[i]):
            continue
        out.append(_event(table.label(v[i]), t[i], t[e]))
    return out
