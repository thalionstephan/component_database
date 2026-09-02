# -*- coding: utf-8 -*-
"""
glx_dataset_helpers.py
-----------------------
Small, generic GT-POST dataset/name helpers shared by glx_res_extractor.py
and valve_matching.py. Split out of glx_res_extractor.py (2026-07) purely
for readability — these two functions are copied verbatim, unchanged.
"""
from __future__ import annotations
import re
from typing import Optional


def _norm_key(s: str) -> str:
    s = (s or '').strip().lower()
    s = re.sub(r"[^a-z0-9_\-\s]", " ", s)
    s = s.replace('_',' ').replace('-',' ')
    s = re.sub(r"\s+", " ", s).strip()
    if s.startswith('res '):
        s = s[4:].strip()
    return s


def _dataset_unit(ds) -> Optional[str]:
    # Prefer GT dataset unit; sanitize 'No Unit' etc.
    try:
        y_unit = getattr(ds, 'y_unit', None)
        if y_unit is not None:
            nm = getattr(y_unit, 'unit_name', None)
            if nm: return nm
        for cand in ('unit','units','unit_name'):
            u = getattr(ds, cand, None)
            if isinstance(u, str) and u.strip(): return u
        if hasattr(ds, 'get_unit'):
            try:
                u = ds.get_unit()
                if u: return u
            except Exception:
                pass
        data = getattr(ds, 'data', None)
        if data is not None:
            dyu = getattr(data, 'y_unit', None)
            if dyu is not None:
                nm = getattr(dyu, 'unit_name', None)
                if nm: return nm
            for cand in ('unit_name','unit'):
                u = getattr(data, cand, None)
                if isinstance(u, str) and u.strip(): return u
        props = getattr(ds, 'properties', None)
        if isinstance(props, dict):
            for k in ('y_unit','unit','units'):
                u = props.get(k)
                if isinstance(u, str) and u.strip(): return u
    except Exception:
        pass
    return None
