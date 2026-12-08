# -*- coding: utf-8 -*-
"""Export traces to .xlsx / .csv: one sheet, a time column and one column per trace.

Port of the intent of `export_selected` (old tool: one sheet per signal, `xlsxwriter`,
50-sheet limit). One sheet is easier to plot from; traces with different time bases
share the union of their times, empty where a trace has no sample.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, Sequence

import pandas as pd

from .signals import Trace

logger = logging.getLogger(__name__)

_XLSX_MAX_ROWS = 1_048_575      # data rows below the header


def to_frame(traces: Sequence[Trace]) -> pd.DataFrame:
    """Frame indexed by 'Time [s]' with one column per trace (labels made unique)."""
    cols: Dict[str, pd.Series] = {}
    for tr in traces:
        label = tr.label
        base, k = label, 2
        while label in cols:
            label, k = f"{base} #{k}", k + 1
        s = pd.Series(tr.values, index=tr.time)
        cols[label] = s[~s.index.duplicated(keep="last")]     # repeated time stamps: last wins
    frame = pd.concat(cols, axis=1).sort_index() if cols else pd.DataFrame()
    frame.index.name = "Time [s]"
    return frame


def export_traces(traces: Sequence[Trace], path) -> Path:
    """Write `.xlsx` or `.csv` (by suffix); returns the path. ValueError for other suffixes
    or for more rows than a sheet holds."""
    path = Path(path)
    frame = to_frame(traces).reset_index()
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        if len(frame) > _XLSX_MAX_ROWS:
            raise ValueError(f"{len(frame)} rows do not fit one Excel sheet; downsample or use .csv")
        frame.to_excel(path, sheet_name="Data", index=False, engine="openpyxl")
    elif suffix == ".csv":
        frame.to_csv(path, index=False)
    else:
        raise ValueError(f"unsupported export format {path.suffix!r} (use .xlsx or .csv)")
    logger.info("exported %d traces, %d rows to %s", len(traces), len(frame), path)
    return path
