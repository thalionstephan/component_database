
# -*- coding: utf-8 -*-
"""
GLX Res-* extractor (v2026 + species, label-only position logic)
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

# --- GT bootstrap ---
GTIHOME = os.environ.get("GTIHOME")
if not GTIHOME:
    raise EnvironmentError("GTIHOME must be set for GT-POST API access.")
JAR_PATH = os.path.join(GTIHOME, "v2026", "GTsuite", "ext", "gtsuite.jar")
if JAR_PATH not in sys.path:
    sys.path.append(JAR_PATH)
from gtisoft.core.application import Application  # type: ignore

# --- split out 2026-07: generic dataset/name helpers + valve CD-Geometry matching ---
from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key, _dataset_unit
from write_results.Pipeline.Results_Extraction.valve_matching import (
    VALVE_DIAG, get_valve_data_strict_ci, _match_valve_key,
)

logger = logging.getLogger(__name__)

from write_results.Pipeline.Population.units import unit_problem
from write_results.Pipeline import soc

# ---------- helpers ----------
def _source_meta(source_file):
    """meta entries naming the GLX file a block came from; empty when unknown."""
    if not source_file:
        return {}
    return {"source_file": Path(str(source_file)).name, "source_path": str(source_file)}

def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')

_UNIT_SUFFIX_MAP = {
    'w':'W','kw':'kW','mw':'MW',
    'c':'°C','degc':'°C','°c':'°C','k':'K',
    'kgh':'kg/h','kg_h':'kg/h','kgs':'kg/s','kg_s':'kg/s',
    'kgm3':'kg/m^3','kg/m3':'kg/m^3',
    'm3h':'m^3/h','m3/h':'m^3/h','m3s':'m^3/s','m3/s':'m^3/s',
    'bar':'bar','mbar':'mbar','pa':'Pa','kpa':'kPa','mpa':'MPa',
    'jkgk': 'J/(kgK)',
    'j/(kgk)': 'J/(kgK)',
    'kjkgk': 'kJ/(kgK)',
    'j/kg-k': 'J/(kgK)',
}

# extract last underscore token and map through suffix map
_def_tok_re = re.compile(r"_([A-Za-z0-9/\^]+)$")

def _last_token_after_underscore(text: Optional[str]) -> Optional[str]:
    if not text or '_' not in text:
        return None
    m = _def_tok_re.search(text.strip())
    if m:
        return m.group(1)
    return text.rsplit('_', 1)[-1].strip()

def _infer_unit_from_signal_name(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    tok = _last_token_after_underscore(s)
    if not tok:
        return None
    return _UNIT_SUFFIX_MAP.get(tok.lower())

def _infer_unit_from_label(label: Optional[str]) -> Optional[str]:
    tok = _last_token_after_underscore(label)
    if not tok:
        return None
    return _UNIT_SUFFIX_MAP.get(tok.lower()) or tok

def _infer_unit_from_labels(labels: List[str]) -> Optional[str]:
    for lbl in (labels or []):
        tok = _last_token_after_underscore(lbl)
        if not tok:
            continue
        u = _UNIT_SUFFIX_MAP.get(tok.strip().lower())
        if u:
            return u
    return None

def _position_from_label(label: Optional[str]) -> Optional[str]:
    """Return only the hydraulic position (Inlet/Outlet) from *label only*."""
    if not label:
        return None
    n = _norm_key(label)
    if "inlet" in n:
        return "Inlet"
    if "outlet" in n:
        return "Outlet"
    return None

PARAM_BY_UNIT = {
    'w':'heat','kw':'heat','mw':'heat',
    'bar':'pressure','pa':'pressure','kpa':'pressure','mpa':'pressure',
    '°c':'temperature','c':'temperature','k':'temperature',
    'kg/h':'mass','kg/s':'mass',
    'm^3/h':'volumetric','m^3/s':'volumetric',
    'kg/m^3':'density',
    'j/(kgk)': 'specific_heat',
    'j/kgk': 'specific_heat',
    'j/kg·k': 'specific_heat',
    'kj/(kgk)': 'specific_heat',
    'j/kg-k': 'specific_heat',
}

def _param_from_unit(unit: Optional[str]) -> Optional[str]:
    return PARAM_BY_UNIT.get((unit or '').lower())

PRESSURE_ORDER = ("Inlet","Outlet")  # kept for compatibility, not used for alternation anymore

# ---------- core ----------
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
        """
        Enhanced case label mapping:
        -1 / -2 -> named by write_results/Pipeline/soc.py (undecided today)
        Everything else remains unchanged.
        """

        s = str(x).strip()

        # Try standard numeric case
        try:
            f = float(s)
            i = int(round(f))
        except:
            return s  # leave unchanged if something weird

        # State-of-charge cases are named by the one assignment in Pipeline/soc.py, which is
        # undecided today: nothing is guessed, the plain number is kept.
        label = soc.extraction_label(i)
        if label:
            return label

        # Default: numeric map or numeric case label
        if s.isdigit() and int(s) in case_map:
            return case_map[int(s)]

        # If it's a numeric float that rounds to a known case:
        if i in case_map:
            return case_map[i]

        return s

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
    wl = [s.lower() for s in (rlt_whitelist or [])]
    bl = [s.lower() for s in (rlt_blacklist or [])]

    def _build_result_block(part_node, part_name, long_name, resolved_via):
        """
        Populate inner[part_name] with cases/meta parsed from part_node's
        folder_name folder. Called once per part_name in `parts`, with
        whichever part_node was resolved (top-level or subassembly) by the
        caller — the logic below doesn't care which path found it.

        This is a straight extraction of what used to be the body of the
        `for part_name in parts:` loop (everything after the part_node/
        long_name resolution) — no logic changes, only given a name.
        """
        main_folder = None
        for f in part_node.get_all_folders():
            if name_of(f).lower() == folder_name.lower():
                main_folder = f; break
        assert main_folder is not None, f"Folder '{folder_name}' not found for part '{part_name}' (resolved via {resolved_via})"

        datasets = list(main_folder.get_all_datasets())

        block = inner.setdefault(part_name, {"cases":{}, "meta":{}})
        block_meta = block["meta"]
        block_meta.update({
            "created": _now(),
            # A file name and path, never the GT document object: meta is written into
            # workbooks and merged between files, so it must hold plain strings.
            **_source_meta(source_file),
            "group": group_name,
            "folder": folder_name,
            "component": part_name,
            "component_long": long_name,
            "resolved_via": resolved_via,
            "plot_labels": [],
            "plots": {},
            "valve": {},
            "positions": [],
        })

        # propagate extra metadata
        if hasattr(part_node, "fail_position"):
            block_meta["fail_position"] = getattr(part_node, "fail_position")

        if hasattr(part_node, "position_feedback"):
            block_meta["position_feedback"] = getattr(part_node, "position_feedback")

        if valve_data_all:
            vk = _match_valve_key(long_name, valve_data_all)
            if vk and valve_data_all.get(vk):
                block_meta["valve"] = valve_data_all[vk]
                if VALVE_DIAG:
                    logger.debug(f"[VALVE] Attached valve for long='{long_name}' using key='{vk}'")
            elif VALVE_DIAG:
                logger.warning(f"[VALVE] No valve attach for long='{long_name}'. Keys available: {list(valve_data_all.keys())}")

        # Ordered plot labels (parents)
        ordered_labels: List[str] = []
        seen = set()
        for ds in datasets:
            parent = getattr(ds,'parent',None)
            lbl = getattr(parent,'entity_name',None) or getattr(parent,'name',None) or ''
            if not lbl: continue
            if lbl not in seen:
                seen.add(lbl); ordered_labels.append(lbl)
        block_meta['plot_labels'] = ordered_labels

        positions_seen: set[str] = set()
        pressure_seen: Dict[str,int] = {}

        # --- SPECIES helpers (local constants) ---
        _SPECIES_SET = {"H2Og", "CO2", "CO", "O2", "N2", "H2Ol", "MeOHl", "MeOHg", "CH4", "CoolantWaterGlycol5050"}
        _SPECIES_RE = re.compile(r'_(H2Og|CO2|CO|O2|N2|H2Ol|MeOHl|MeOHg|CH4|CoolantWaterGlycol5050)_', re.IGNORECASE)
        _MOLEFRAC_TOKENS = ("molefrac", "mole_fraction", "molefra", "molfrac", "molfraction")

        for idx, ds in enumerate(datasets):
            ds_name = getattr(ds,'name',None) or name_of(ds)
            parent = getattr(ds,'parent',None)
            plot_label = getattr(parent,'entity_name',None) or getattr(parent,'name',None) or ''

            ds_short = _norm_key(ds_name).split()[0]
            if wl and ds_short not in wl:
                continue
            if bl and ds_short in bl:
                continue

            ds_data = ds.data
            x_cases = to_list(getattr(ds_data,'X'))
            y_vals  = to_list(getattr(ds_data,'Y'))

            # Units: GT dataset unit (sanitized) OR derive from plot labels ONLY
            raw_unit = _dataset_unit(ds)
            if raw_unit and str(raw_unit).strip().lower() in ("no unit","not unit","none","unitless","-"):
                raw_unit = ""
            unit = (raw_unit or _infer_unit_from_signal_name(plot_label)
                    or _infer_unit_from_label(plot_label)
                    or _infer_unit_from_labels(block_meta['plot_labels'])
                    or "")

            # --- Build position from plot_label ONLY ---
            label_lower = (plot_label or '').lower()
            side_tok = 'Hot' if 'hot' in label_lower else ('Cold' if 'cold' in label_lower else '')
            pos_tok  = 'Inlet' if 'inlet' in label_lower else ('Outlet' if 'outlet' in label_lower else '')
            if side_tok and pos_tok:
                position = f'{side_tok}-{pos_tok}'
            elif side_tok:
                position = side_tok
            elif pos_tok:
                position = pos_tok
            else:
                position = ''
            if position:
                positions_seen.add(position)

            # ====== SPECIES extraction ======
            m = _SPECIES_RE.search(plot_label or "")
            is_molefrac = any(label_lower.endswith(tok) or f"_{tok}" in label_lower for tok in _MOLEFRAC_TOKENS)
            if m and is_molefrac:
                # Canonical species
                species_token = m.group(1)
                species = next((s for s in _SPECIES_SET if s.lower() == species_token.lower()), species_token)
                # Position bucket: Hot_Mixture / Cold_Mixture / Inlet_Mixture
                if "hot" in label_lower:
                    species_pos = "Hot_Mixture"
                elif "cold" in label_lower:
                    species_pos = "Cold_Mixture"
                elif "inlet" in label_lower:
                    species_pos = "Inlet_Mixture"
                else:
                    species_pos = "Inlet_Mixture"
                # Write values per case
                for x_i, y_i in zip(x_cases, y_vals):
                    case_key = str(map_case_label(x_i)).strip()
                    case_bucket = block['cases'].setdefault(case_key, {})
                    sp_all = case_bucket.setdefault('species', {})
                    sp_map = sp_all.setdefault(species_pos, {})
                    try:
                        sp_map[species] = float(y_i) if y_i is not None else None
                    except Exception:
                        sp_map[species] = y_i
                # Skip generic parameter route for this dataset
                continue
            # ====== END SPECIES extraction ======

            param_key = _param_from_unit(unit)

            # The unit the dataset is in has to be the one its plot name implies
            # (`PressureInlet_bar` in bar). If not, the values are withheld and the
            # mismatch recorded; a conversion belongs to WP-4, not to a guess here.
            unit_problem_text = unit_problem(plot_label, unit) if raw_unit else None
            if unit_problem_text:
                issues = block_meta.setdefault("unit_issues", [])
                if unit_problem_text not in issues:
                    issues.append(unit_problem_text)
                y_vals = [None] * len(y_vals)

            for x_i, y_i in zip(x_cases, y_vals):
                case_key_raw = map_case_label(x_i)
                case_key = str(case_key_raw).strip()
                case_bucket = block['cases'].setdefault(case_key, {})

                # label-only: do not alternate for pressure
                _base_pos = pos_tok  # may be ''
                position_eff = (f"{side_tok}-{_base_pos}" if side_tok and _base_pos else (side_tok or _base_pos or ''))
                if not position_eff:
                    position_eff = ''

                pmap = case_bucket.setdefault(position_eff, {})
                key = param_key or (ds_short or f"sig{idx:02d}")
                if key not in pmap:
                    pmap[key] = {"value": y_i, "unit": unit, "signal": plot_label}

            block_meta['positions'] = sorted(positions_seen)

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
