# -*- coding: utf-8 -*-
"""
valve_matching.py
-------------------
STRICT valve CD-Geometry matching, split out of glx_res_extractor.py
(2026-07) — this is a self-contained concern (matching a valve's long
name against candidate parts in the OrificeConn/PressureLossConn/
CheckValve/ReliefValve case-rlt groups and reading upstream/downstream
diameter + pressure-loss-coefficient off them) with only two external
dependencies (_norm_key, logger-style diagnostics), so it was already
delimited by its own comments in the original file. Every function body
below is copied verbatim — no logic changes, only relocation.
"""
from __future__ import annotations
import os
import re
import logging
from typing import Any, Dict, List, Optional, Tuple

from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key, _dataset_unit

logger = logging.getLogger(__name__)

VALVE_DIAG = os.environ.get('VALVE_DIAG','0') == '1'


def _dataset_last_value(ds):
    # Fallback attempts to extract last Y value or scalar
    try:
        if hasattr(ds, 'get_data'):
            d = ds.get_data()
            if isinstance(d, (list, tuple)) and d:
                return d[-1]
            if d is not None:
                return d
    except Exception:
        pass
    data = getattr(ds, 'data', None)
    if data is not None:
        y = getattr(data, 'Y', None)
        if y is not None:
            try:
                return (y[-1] if hasattr(y, '__len__') and len(y) > 0 else list(y)[-1])
            except Exception:
                pass
        v = getattr(data, 'value', None)
        if v is not None:
            return v
    return None


# ========= Valve extraction (STRICT) =========
VALVE_GROUP_BY_TOKEN = {
    "SV": "OrificeConn",
    "PV": "OrificeConn",
    "BV": "PressureLossConn",
    "CV": "CheckValve",
    "RV": "ReliefValve",
}
VALVE_GROUP_ALIASES = {
    "ReliefValve": {"ReliefeValve"},
    "PressureLossConn": {"PressureLossCon"},
}
VALVE_TOKEN_RE = re.compile(r"([SPCBR]V)(?:[_\- ]?(\d+))?", re.IGNORECASE)
STRICT_PARENT_NAMES = {
    'adjacent upstream diameter': 'upstream_diameter',
    'adjacent downstream diameter': 'downstream_diameter',
}
STRICT_FOLDER_NAME_NORM = 'cd geometry'  # normalized 'Cd - Geometry'

def _extract_valve_id(name: str) -> Tuple[Optional[str], Optional[str]]:
    if not name:
        return (None, None)
    m = VALVE_TOKEN_RE.search(name)
    if m:
        return (m.group(1).upper(), (m.group(2) or None))
    upper = (name or "").upper()
    for t in ("SV","PV","BV","CV","RV"):
        if t in upper:
            return (t, None)
    return (None, None)

NAME_MATCH_THRESHOLD = 0.78

def _name_similarity_with_id(target_name: str, cand_name: str) -> float:
    t_tok, t_num = _extract_valve_id(target_name)
    c_tok, c_num = _extract_valve_id(cand_name)
    tn = _norm_key(target_name)
    cn = _norm_key(cand_name)
    if tn == cn:
        return 1.0
    score = 0.0
    if t_tok and c_tok and (t_tok == c_tok) and t_num and c_num and (t_num == c_num):
        return 0.99
    if t_tok and c_tok and (t_tok == c_tok):
        score = max(score, 0.85 if (tn in cn or cn in tn) else 0.78)
    if tn in cn or cn in tn:
        score = max(score, 0.72)
    if tn.startswith(cn) or cn.startswith(tn):
        score = max(score, 0.74)
    la, lb = len(tn), len(cn)
    if la and lb:
        # Levenshtein-like similarity (cheap DP)
        dp = list(range(lb + 1))
        for i in range(1, la + 1):
            prev, dp[0] = dp[0], i
            for j in range(1, lb + 1):
                cost = 0 if tn[i-1] == cn[j-1] else 1
                dp[j], prev = min(dp[j] + 1, dp[j-1] + 1, prev + cost), dp[j]
        dist = dp[lb]
        lev = max(0.0, 1.0 - dist / float(max(la, lb)))
        score = max(score, 0.60 * lev)
    return min(1.0, score)

# --------- STRICT folder helpers ---------
def _get_folder_case_insensitive(part, target_norm: str):
    try:
        for f in part.get_all_folders() or []:
            name = (getattr(f,'entity_name',None) or getattr(f,'name',None) or '').strip()
            cand = _norm_key(name).replace(' - ',' ').replace('-',' ').replace('_',' ')
            if cand == target_norm:
                return f
    except Exception:
        pass
    return None

# --------- STRICT valve reader ---------
def get_valve_data_strict_ci(case_rlts, valve_parts_long: List[str]) -> Dict[str, Any]:
    valve_data: Dict[str, Any] = {}
    for full_name in (valve_parts_long or []):
        tok, _ = _extract_valve_id(full_name)
        if tok not in ("SV","PV","BV","CV","RV"):
            continue
        part = None
        for root in (case_rlts or []):
            gname = getattr(root, 'entity_name', '') or ''
            if gname not in ({VALVE_GROUP_BY_TOKEN.get(tok)} | VALVE_GROUP_ALIASES.get(VALVE_GROUP_BY_TOKEN.get(tok), set())):
                continue
            if hasattr(root, 'get_part'):
                try:
                    p = root.get_part(full_name)
                    if p is not None:
                        part = p
                        break
                except Exception:
                    pass
            for p in (getattr(root, 'get_all_parts', lambda: [])() or []):
                pname = getattr(p, 'entity_name', None) or getattr(p, 'name', '')
                if _name_similarity_with_id(full_name, pname) >= NAME_MATCH_THRESHOLD:
                    part = p
                    break
            if part:
                break
        if part is None:
            if VALVE_DIAG:
                logger.warning(f"[VALVE] Part not found for {full_name}")
            continue
        folder = _get_folder_case_insensitive(part, STRICT_FOLDER_NAME_NORM)
        if folder is None:
            if VALVE_DIAG:
                try:
                    cand = [(getattr(f,'entity_name',None) or getattr(f,'name',None)) for f in (part.get_all_folders() or [])]
                    logger.warning(f"[VALVE] Folder 'Cd - Geometry' not found for {full_name}. Folders: {cand}")
                except Exception:
                    logger.warning(f"[VALVE] Folder 'Cd - Geometry' not found for {full_name}. No folder list available.")
            continue
        try:
            datasets = list(folder.get_all_datasets() or [])
        except Exception:
            datasets = []
        seen_parents = []
        info = {
            'type': VALVE_GROUP_BY_TOKEN.get(tok, tok).lower(),
            'upstream_diameter': None, 'upstream_diameter_unit': None,
            'downstream_diameter': None, 'downstream_diameter_unit': None,
            'pressure_loss_coefficient': None, 'pressure_loss_coefficient_unit': None,
            'found_rlts': [],
        }
        for ds in (datasets or []):
            parent = getattr(ds, 'parent', None)
            parent_name = (getattr(parent, 'entity_name', None) or getattr(parent, 'name', None) or '').strip()
            pn_norm = _norm_key(parent_name)
            seen_parents.append(parent_name)
            key = STRICT_PARENT_NAMES.get(pn_norm)
            if not key:
                continue
            try:
                val = _dataset_last_value(ds)
                if val is None:
                    continue
                unit = _dataset_unit(ds) or "mm"  # default for diameter datasets if missing
                info[key] = val
                info[f'{key}_unit'] = unit
                info['found_rlts'].append(f"{key}: {parent_name}")
            except Exception:
                continue
        if VALVE_DIAG and not any([info['upstream_diameter'], info['downstream_diameter']]):
            logger.debug(f"[VALVE] No strict parents matched for {full_name}. Parents seen: {seen_parents}")
        if (info['upstream_diameter'] is not None) or (info['downstream_diameter'] is not None):
            valve_data[full_name] = info
    return valve_data

# --------- robust attach: map long_name -> correct valve_data key ---------
def _match_valve_key(long_name, valve_data_all):
    if not valve_data_all:
        return None

    ln = long_name.lower()

    # Extract suffix, e.g. PV_801, RV_001
    parts = ln.split("_")
    if len(parts) >= 2:
        suffix = "_".join(parts[-2:])   # like PV_801
    else:
        suffix = ln

    # 1) Exact match
    for k in valve_data_all:
        if k.lower() == ln:
            return k

    # 2) Suffix match (MAIN FIX)
    for k in valve_data_all:
        if suffix in k.lower():
            return k

    # 3) Partial containment (fallback)
    for k in valve_data_all:
        if ln in k.lower() or k.lower() in ln:
            return k

    # 4) Token-only fallback
    tok, num = _extract_valve_id(long_name)
    if tok:
        for k in valve_data_all:
            if tok.lower() in k.lower():
                return k

    return None
