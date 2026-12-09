
# -*- coding: utf-8 -*-
"""
GLX Res-* extractor (GT-POST API; species, label-only position logic)
- Keeps existing behavior for pressure/temperature/flows/density and valve attach.
- Species extraction from plot labels like `Hot_Mixture_H2Og_molefrac`.
- **Changed**: Position/side extraction is **label-only**. We never infer from dataset name,
  never default to "Inlet", and never alternate for pressure. Output combinations are:
    - Hot-Inlet / Cold-Outlet / Hot-Outlet
    - Hot / Cold
    - Inlet / Outlet
    - "" (empty) when neither is present
"""
from __future__ import annotations
import os, sys, re, json
import logging

from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone

# --- split out 2026-07: generic dataset/name helpers + valve CD-Geometry matching ---
from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key, _dataset_unit
from write_results.Pipeline.Results_Extraction.valve_matching import (
    VALVE_DIAG, get_valve_data_strict_ci, _match_valve_key,
)

logger = logging.getLogger(__name__)

from write_results.Pipeline.Population.units import unit_problem
from toolbox.glx_db import last_token_after_underscore as _last_token_after_underscore
from toolbox.glx_db import map_case_label as _map_case_label

# ---------- helpers ----------
# The unit/species tables and helpers live in result_interpreter (one shared
# interpretation for both backends); re-exported here for callers of this module.
from write_results.Pipeline.Results_Extraction.result_interpreter import (  # noqa: E402
    build_block, _now, _source_meta, _UNIT_SUFFIX_MAP, PARAM_BY_UNIT, _param_from_unit,
    _infer_unit_from_signal_name, _infer_unit_from_label, _infer_unit_from_labels,
)

PRESSURE_ORDER = ("Inlet","Outlet")  # kept for compatibility, not used for alternation anymore

def extract_res_results(
    *,
    doc,   # âœ… NEW
    parts: List[str],
    valve_parts_long: Optional[List[str]] = None,
    res_to_long: Optional[Dict[str,str]] = None,
    rlt_whitelist: Optional[List[str]] = None,
    rlt_blacklist: Optional[List[str]] = None,
    group_name: str = 'RLTCreator',
    folder_name: str = 'Main',
    diagnostics_txt: Optional[str] = None,
    dump_all_json: Optional[str] = None,
    dump_all_jsonl: Optional[str] = None,
    source_file: Optional[str] = None,
) -> Dict[str, Any]:



    if doc is None:
        raise RuntimeError(f"Failed to open GLX")

    # ==========================================================
    # âœ… ORIGINAL CODE STARTS HERE (UNCHANGED)
    # ==========================================================

    case_names = [getattr(c,'entity_name') for c in doc.cases]
    case_map = {i+1:nm for i,nm in enumerate(case_names)}

    def to_list(v):
        if v is None: return []
        if isinstance(v,(list,tuple)): return list(v)
        try: return list(v)
        except Exception: return [v]

    def map_case_label(x):
        """Case number -> label; the one rule is `toolbox.glx_db.map_case_label`."""
        return _map_case_label(x, case_map)

    all_case_rlts = doc.get_case_rlts()

    valve_data_all: Dict[str, Any] = {}
    if valve_parts_long:
        uniq = list(dict.fromkeys(valve_parts_long))
        valve_data_all = get_valve_data_strict_ci(all_case_rlts, uniq)

    rlt_creator = None
    for ent in all_case_rlts:
        if getattr(ent,'entity_name','') == group_name:
            rlt_creator = ent; break
    assert rlt_creator is not None, "RLTCreator group not found"

    def name_of(x): return x if isinstance(x,str) else getattr(x,'entity_name')

    # ==========================================================
    # BUILD FAST PART INDEX (ONE TIME!)
    # ==========================================================
    all_parts: Dict[str, Any] = {}

    # root parts
    for p in rlt_creator.get_all_parts():
        all_parts[name_of(p)] = p

    # group parts
    for g in rlt_creator.get_all_groups():
        grp = rlt_creator.get_group(name_of(g))
        try:
            for p in (grp.get_all_parts() or []):
                all_parts[name_of(p)] = p
        except Exception:
            continue

    inner: Dict[str,Any] = {}

    def _merge_cases(dst, src):
        """Merge a rebuilt block into an existing one (a part named twice): like the old
        setdefault logic the first value of a key stays, species are overwritten."""
        for ck, case in src.items():
            dcase = dst.setdefault(ck, {})
            for pos, pmap in case.items():
                if pos == "species":
                    for bucket, sp in pmap.items():
                        dcase.setdefault("species", {}).setdefault(bucket, {}).update(sp)
                else:
                    dpm = dcase.setdefault(pos, {})
                    for k, v in pmap.items():
                        dpm.setdefault(k, v)

    def _build_result_block(part_node, part_name, long_name, resolved_via):
        """
        Populate inner[part_name] with cases/meta parsed from part_node's
        folder_name folder (called once per part, whichever node was resolved).
        The interpretation itself is `result_interpreter.build_block`; this only
        reads the GT-POST datasets into entries.
        """
        main_folder = None
        for f in part_node.get_all_folders():
            if name_of(f).lower() == folder_name.lower():
                main_folder = f; break
        assert main_folder is not None, f"Folder '{folder_name}' not found for part '{part_name}' (resolved via {resolved_via})"

        entries = []
        for ds in main_folder.get_all_datasets():
            ds_name = getattr(ds,'name',None) or name_of(ds)
            parent = getattr(ds,'parent',None)
            plot_label = getattr(parent,'entity_name',None) or getattr(parent,'name',None) or ''
            ds_short = _norm_key(ds_name).split()[0]   # short name from the DATASET name
            ds_data = ds.data
            x_cases = to_list(getattr(ds_data,'X'))
            y_vals  = to_list(getattr(ds_data,'Y'))
            values: Dict[str, Any] = {}
            for x_i, y_i in zip(x_cases, y_vals):
                ck = str(map_case_label(x_i)).strip()
                if ck not in values:                    # first value of a case wins
                    values[ck] = y_i
            entries.append((plot_label, _dataset_unit(ds), values, ds_short))

        new = build_block(part_name, long_name, entries,
                          source_file=source_file, resolved_via=resolved_via,
                          group=group_name, folder=folder_name,
                          valve_data_all=None, whitelist=rlt_whitelist, blacklist=rlt_blacklist)
        block_meta = new["meta"]

        # propagate extra metadata
        if hasattr(part_node, "fail_position"):
            block_meta["fail_position"] = getattr(part_node, "fail_position")
        if hasattr(part_node, "position_feedback"):
            block_meta["position_feedback"] = getattr(part_node, "position_feedback")

        # GT-POST attaches the valve by tolerant key match, not by exact long name.
        if valve_data_all:
            vk = _match_valve_key(long_name, valve_data_all)
            if vk and valve_data_all.get(vk):
                block_meta["valve"] = valve_data_all[vk]
                if VALVE_DIAG:
                    logger.debug(f"[VALVE] Attached valve for long='{long_name}' using key='{vk}'")
            elif VALVE_DIAG:
                logger.warning(f"[VALVE] No valve attach for long='{long_name}'. Keys available: {list(valve_data_all.keys())}")

        block = inner.get(part_name)
        if block is None:
            inner[part_name] = new
            return new
        block["meta"].update(block_meta)
        _merge_cases(block["cases"], new["cases"])
        return block

    for part_name in parts:

        # long_name is already known 1:1 per component (res_to_long is built
        # directly off the component list — short and long names come from
        # the same Component object, so this is a plain lookup, not a
        # name-matching problem).
        long_name = (res_to_long or {}).get(part_name, part_name[4:] if part_name.lower().startswith('res-') else part_name)

        # FAST lookup instead of scanning everything
        part_node = all_parts.get(part_name)
        resolved_via = "top_level"

        if not part_node and long_name:
            # Fallback: this component may be built from an external
            # subassembly (SubAssemblyExternal). Its internal RLTCreator
            # part is named "Res" and appears in the SAME all_parts index
            # (populated above via rlt_creator.get_all_groups()), keyed
            # under the qualified "<long_name>!Res" form instead of the
            # top-level "Res-<short>" convention — a second dict lookup,
            # not a scan.
            part_node = all_parts.get(f"{long_name}!Res")
            resolved_via = "subassembly"

        if not part_node:
            logger.warning(f"[{part_name}] WARNING: not found under RLTCreator/Main (top-level or subassembly)")
            continue

        _build_result_block(part_node, part_name, long_name, resolved_via)

        # optional diagnostics / dumps
        try:
            if diagnostics_txt:
                empties = []
                for p_name, blk in inner.items():
                    cases = (blk or {}).get('cases', {}) or {}
                    has_any = any(isinstance(v, dict) and len(v) > 0 for v in cases.values())
                    if not has_any:
                        empties.append(p_name)
                dxp = Path(diagnostics_txt)
                dxp.parent.mkdir(parents=True, exist_ok=True)
                with dxp.open('w', encoding='utf-8') as f:
                    if not empties:
                        f.write('# All requested parts have some data in cases.')
                    else:
                        f.write('# Parts under RLTCreator/Main with no case data')
                        for r in empties:
                            f.write(r + "")
            if dump_all_json:
                jp = Path(dump_all_json)
                jp.parent.mkdir(parents=True, exist_ok=True)
                with jp.open('w', encoding='utf-8') as f:
                    json.dump({"file": "external_doc", "parts": parts, "data": inner},
                              f, indent=2, ensure_ascii=False)
            if dump_all_jsonl:
                jl = Path(dump_all_jsonl)
                jl.parent.mkdir(parents=True, exist_ok=True)
                with jl.open('w', encoding='utf-8') as f:
                    for p_name, blk in inner.items():
                        labels = (blk.get('meta',{}).get('plot_labels', []) or [])
                        for case_key, pos_map in (blk.get('cases',{}) or {}).items():
                            for pos, pmap in (pos_map or {}).items():
                                for par, d in (pmap or {}).items():
                                    rec = {
                                        'part': p_name,
                                        'case': case_key,
                                        'position': pos,
                                        'parameter': par,
                                        'value': d.get('value'),
                                        'unit': d.get('unit'),
                                        'signal': d.get('signal'),
                                        'labels': labels,
                                    }
                                    json.dump(rec, f, ensure_ascii=False)
                                    f.write('')
        except Exception as _e:
            logger.warning(f"[WARN] dump/diagnostics failed: {_e}")

    return {
                "file": "external_doc",
                "parts": parts,
                "data": inner
            }
