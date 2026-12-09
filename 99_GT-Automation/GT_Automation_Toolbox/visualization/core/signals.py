# -*- coding: utf-8 -*-
"""The plain `Trace` data object and the numeric operations on it.

Ported from the old tool: `downsample_signal` (v3), `apply_moving_average` and
`apply_pt1_filter` (v4b), and the time-range mask of `compare_and_plot_data`. All
functions return new `Trace` objects; inputs are never modified.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Trace:
    """One signal over time. `source` is "measurement", "gt" (or "derived" for a difference)."""
    name: str
    time: np.ndarray
    values: np.ndarray
    unit: str = ""
    source: str = "measurement"
    case: str = ""

    def __post_init__(self) -> None:
        self.time = np.asarray(self.time, dtype=float)
        self.values = np.asarray(self.values, dtype=float)
        if self.time.shape != self.values.shape:
            raise ValueError(f"{self.name}: time has {self.time.size} points, values {self.values.size}")

    def __len__(self) -> int:
        return int(self.time.size)

    @property
    def label(self) -> str:
        """Unique-ish text for legends and export columns: 'GT: name [case] [unit]'."""
        prefix = {"gt": "GT: ", "measurement": "MDF: "}.get(self.source, "")
        case = f" [{self.case}]" if self.case else ""
        unit = f" [{self.unit}]" if self.unit else ""
        return f"{prefix}{self.name}{case}{unit}"


def slice_time(trace: Trace, start: Optional[float] = None, end: Optional[float] = None) -> Trace:
    """Samples with start <= t <= end (inclusive, like the old mask); None = open end."""
    mask = np.ones(trace.time.shape, dtype=bool)
    if start is not None:
        mask &= trace.time >= start
    if end is not None:
        mask &= trace.time <= end
    return replace(trace, time=trace.time[mask], values=trace.values[mask])


def downsample(trace: Trace, max_points: int = 10000) -> Trace:
    """Keep every n-th sample so that at most `max_points` remain (plot speed only).

    The old tool used `len // max_points` as the stride, which leaves up to twice the
    limit; the ceiling is used here so the limit holds.
    """
    if max_points < 1:
        raise ValueError("max_points must be >= 1")
    n = len(trace)
    if n <= max_points:
        return trace
    step = -(-n // max_points)
    return replace(trace, time=trace.time[::step], values=trace.values[::step])


def _dt(time: np.ndarray) -> float:
    """Typical sample spacing (median: robust against a few gaps)."""
    return float(np.median(np.diff(time)))


def moving_average(trace: Trace, window_s: float) -> Trace:
    """Centred moving average over `window_s` seconds.

    Differs from the old `np.convolve(mode='same')` in two ways, both defects there:
    the average at the ends divides by the samples actually in the window (the old one
    padded zeros, so the ends sagged towards 0), and the window is made odd so it is
    centred (no half-sample shift).
    """
    if window_s <= 0:
        raise ValueError("window_s must be > 0")
    if len(trace) < 2:
        return trace
    dt = _dt(trace.time)
    if not dt > 0:
        return trace
    size = max(1, int(round(window_s / dt)))
    if size % 2 == 0:
        size += 1
    half = size // 2
    n = len(trace)
    x = np.asarray(trace.values, float)
    bad = ~np.isfinite(x)
    csum = np.concatenate(([0.0], np.cumsum(np.where(bad, 0.0, x))))
    cbad = np.concatenate(([0], np.cumsum(bad)))
    idx = np.arange(n)
    lo = np.maximum(idx - half, 0)
    hi = np.minimum(idx + half + 1, n)          # exclusive; clipped, so any window size gives n values
    out = (csum[hi] - csum[lo]) / (hi - lo)
    # A NaN (or inf) inside a window makes that output NaN, as the old convolve did.
    out[(cbad[hi] - cbad[lo]) > 0] = np.nan
    return replace(trace, values=out)


def pt1(trace: Trace, tau_s: float) -> Trace:
    """First-order lag, y[i] = a*x[i] + (1-a)*y[i-1], a = dt/(tau+dt), y[0] = x[0].

    `dt` is the actual step of each sample (the old tool used the mean step, which is
    identical for uniform sampling).
    """
    if tau_s < 0:
        raise ValueError("tau_s must be >= 0")
    n = len(trace)
    if n < 2:
        return trace
    dt = np.diff(trace.time)
    alpha = dt / (tau_s + dt)
    x = trace.values
    y = np.empty(n)
    y[0] = x[0]
    for i in range(1, n):
        y[i] = alpha[i - 1] * x[i] + (1.0 - alpha[i - 1]) * y[i - 1]
    return replace(trace, values=y)


def shift(trace: Trace, offset_s: float) -> Trace:
    """Move the time axis by `offset_s` (e.g. to align a GT run with the measurement)."""
    return replace(trace, time=trace.time + float(offset_s))
