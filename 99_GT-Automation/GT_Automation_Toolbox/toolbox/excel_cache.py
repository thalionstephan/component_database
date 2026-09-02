"""
Memoised Excel reads shared by the toolbox backends.

Why this exists (measured 2026-08 on the reference machine):

  * `VariableMapping.xlsx` cost **31.3 ms** per read and was re-read on *every*
    `call_variable_mapping()` call — 12–13 times per PV/SV/BV component, i.e.
    ~0.4 s of redundant disk I/O per component.
  * A supplier PDM sheet cost **15.8 ms** and was read **4×** per component
    (`resolve_short_name`, `creating_gtc_model`, `process_gtm_model`,
    `calculate_KVs_Value`) — 3 of those reads were pure waste.

`DataFrame.copy()` costs 0.05 ms, ~341× less than re-reading, so cached sheets
are handed out as copies and callers keep their existing freedom to mutate.

Two details that are easy to get wrong:

1. **`header` is part of the cache key.** `calculate_KVs_Value()` reads with
   `header=None` while every other caller uses the default `header=0`. Same
   workbook, same sheet, *different shape* — collapsing them would silently
   feed a mis-shaped frame into the Kv comparison.
2. **The key includes the file's mtime and size**, so editing a workbook and
   re-running without restarting the GUI still picks the change up. Entries
   that differ only by that stamp are evicted, so the cache cannot grow as a
   file is edited repeatedly.

Thread safety: the GUI serialises tools via `App._running`, so only one worker
thread reads these at a time. `clear()` is called at the start of a run.
"""
from __future__ import annotations

import logging
import os

import pandas as pd

logger = logging.getLogger(__name__)

# key -> DataFrame            (path, sheet, header, engine, stamp)
_SHEET_CACHE: dict = {}
# key -> {python_var: (excel_label, gt_short_name)}   (path, sheet, stamp)
_MAPPING_CACHE: dict = {}
# key -> tuple[str, ...]      (path, engine, stamp)
_SHEETNAME_CACHE: dict = {}

_STATS = {"hits": 0, "misses": 0}


def _stamp(path):
    """(mtime_ns, size), or None if the file can't be stat'ed."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


def _evict_stale(cache, key, identity_len):
    """
    Drop entries that match `key` on everything except the trailing stamp.

    Keeps the cache from growing an entry per save while someone edits a
    workbook during a long-lived GUI session.
    """
    identity = key[:identity_len]
    for existing in [k for k in cache if k[:identity_len] == identity and k != key]:
        del cache[existing]


def read_sheet(path, sheet_name, header=0, engine=None):
    """
    Read one worksheet, memoised. Returns a fresh copy on every call, so the
    caller may mutate it (several callers reassign `df.columns`).

    `engine` is passed through only when given, so pandas' own engine inference
    is preserved for callers that don't specify one — and it is part of the
    cache key, since two engines can disagree on how a sheet parses.
    """
    key = (str(path), sheet_name, header, engine, _stamp(path))

    frame = _SHEET_CACHE.get(key)
    if frame is None:
        _evict_stale(_SHEET_CACHE, key, 4)
        kwargs = {"engine": engine} if engine is not None else {}
        frame = pd.read_excel(path, sheet_name=sheet_name, header=header, **kwargs)
        _SHEET_CACHE[key] = frame
        _STATS["misses"] += 1
        logger.debug("excel_cache MISS %s!%s (header=%s)", path, sheet_name, header)
    else:
        _STATS["hits"] += 1

    return frame.copy()


def sheet_names(path, engine=None):
    """
    Memoised worksheet-name list, as a tuple.

    Exists so callers can test sheet existence without paying for a
    `pd.ExcelFile(...)` open each time — `attach_templates()` did that once per
    component even though components share templates.
    """
    key = (str(path), engine, _stamp(path))

    names = _SHEETNAME_CACHE.get(key)
    if names is None:
        _evict_stale(_SHEETNAME_CACHE, key, 2)
        kwargs = {"engine": engine} if engine is not None else {}
        names = tuple(pd.ExcelFile(path, **kwargs).sheet_names)
        _SHEETNAME_CACHE[key] = names
        _STATS["misses"] += 1
    else:
        _STATS["hits"] += 1

    return names


def read_mapping(path, sheet_name):
    """
    Return `{Variable in Python Script: (Variable Name in Excel Data,
    Short Name in GT)}` for one sheet of the variable-mapping workbook.

    A shallow copy is returned so a caller mutating the dict can't poison the
    cache. Note the values are whatever pandas produced — in particular a blank
    'Short Name in GT' is `float('nan')`, **not** `None`; callers must test with
    `pd.isna()` rather than `is None` (see the correction in DOCUMENTATION.md).
    """
    key = (str(path), sheet_name, _stamp(path))

    mapping = _MAPPING_CACHE.get(key)
    if mapping is None:
        _evict_stale(_MAPPING_CACHE, key, 2)
        frame = read_sheet(path, sheet_name)
        mapping = {
            row["Variable in Python Script"]:
            (row["Variable Name in Excel Data"], row["Short Name in GT"])
            for _, row in frame.iterrows()
        }
        _MAPPING_CACHE[key] = mapping

    return dict(mapping)


def clear():
    """Drop everything. Call at the start of a run so it begins cold."""
    _SHEET_CACHE.clear()
    _MAPPING_CACHE.clear()
    _SHEETNAME_CACHE.clear()
    _STATS.update(hits=0, misses=0)


def stats():
    """{'hits': n, 'misses': n} since the last clear() — for run summaries."""
    return dict(_STATS)
