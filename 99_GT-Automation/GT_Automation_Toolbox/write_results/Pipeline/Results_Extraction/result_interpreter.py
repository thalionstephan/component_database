# -*- coding: utf-8 -*-
"""
result_interpreter.py
---------------------
The ONE shared interpretation of Write Results datasets: turns ready-made entries
(plot label, unit, values per case) into the `{"cases": ..., "meta": ...}` block the
populators read. No GT-SUITE / gtisoft import; both result backends feed it.

    Entry                          (label, unit, {case: value}[, short])
    build_block(part, long, entries, ...)   the label/position/species/unit/param logic
    fluid_info_from_block(block)   {case: {"composition_inlet": {sp: frac}, ...}}
    fluid_info_for(data_map)       {component_long: fluid_info_from_block(block)}

Signal identity (I-6 / I-19). Within one case and position the FIRST signal of a
quantity keeps the quantity key (`pressure`, `temperature`, ... : compatibility with
readers such as the heat-exchanger populator). Every later DISTINCT signal label is kept
under its own label as key (`PressureDrop_bar`); if that key is taken, `#2`, `#3` are
appended. The same label seen twice keeps the first. Nothing is dropped.

Species (I-20). `Hot_` / `Cold_` / `Outlet_` mole fractions go to `Hot_Mixture` /
`Cold_Mixture` / `Outlet_Mixture`, everything else to `Inlet_Mixture`. `H2` is a species;
the regex needs the trailing `_`, so `H2Og` / `H2Ol` are not read as `H2`.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from toolbox.glx_db import last_token_after_underscore as _last_token_after_underscore
from write_results.Pipeline.Population.units import unit_problem
from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key
from write_results.Pipeline.Results_Extraction.valve_matching import VALVE_DIAG

logger = logging.getLogger(__name__)

_DEG_C = "°C"

_UNIT_SUFFIX_MAP = {
    'w': 'W', 'kw': 'kW', 'mw': 'MW',
    'c': _DEG_C, 'degc': _DEG_C, '°c': _DEG_C, 'k': 'K',
    'kgh': 'kg/h', 'kg_h': 'kg/h', 'kgs': 'kg/s', 'kg_s': 'kg/s',
    'kgm3': 'kg/m^3', 'kg/m3': 'kg/m^3',
    'm3h': 'm^3/h', 'm3/h': 'm^3/h', 'm3s': 'm^3/s', 'm3/s': 'm^3/s',
    'bar': 'bar', 'mbar': 'mbar', 'pa': 'Pa', 'kpa': 'kPa', 'mpa': 'MPa',
    'jkgk': 'J/(kgK)',
    'j/(kgk)': 'J/(kgK)',
    'kjkgk': 'kJ/(kgK)',
    'j/kg-k': 'J/(kgK)',
}

PARAM_BY_UNIT = {
    'w': 'heat', 'kw': 'heat', 'mw': 'heat',
    'bar': 'pressure', 'pa': 'pressure', 'kpa': 'pressure', 'mpa': 'pressure',
    '°c': 'temperature', 'c': 'temperature', 'k': 'temperature',
    'kg/h': 'mass', 'kg/s': 'mass',
    'm^3/h': 'volumetric', 'm^3/s': 'volumetric',
    'kg/m^3': 'density',
    'j/(kgk)': 'specific_heat',
    'j/kgk': 'specific_heat',
    'j/kg·k': 'specific_heat',
    'kj/(kgk)': 'specific_heat',
    'j/kg-k': 'specific_heat',
}

_SPECIES_SET = {"H2Og", "CO2", "CO", "O2", "N2", "H2Ol", "MeOHl", "MeOHg", "CH4",
                "CoolantWaterGlycol5050", "H2"}
_SPECIES_RE = re.compile(
    r'_(H2Og|CO2|CO|O2|N2|H2Ol|MeOHl|MeOHg|CH4|CoolantWaterGlycol5050|H2)_', re.IGNORECASE)
_MOLEFRAC_TOKENS = ("molefrac", "mole_fraction", "molefra", "molfrac", "molfraction")
_NO_UNIT = ("no unit", "not unit", "none", "unitless", "-")


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _source_meta(source_file) -> Dict[str, str]:
    if not source_file:
        return {}
    return {"source_file": Path(str(source_file)).name, "source_path": str(source_file)}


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


def _param_from_unit(unit: Optional[str]) -> Optional[str]:
    return PARAM_BY_UNIT.get((unit or '').lower())


# ---------------------------------------------------------------------------
# The block
# ---------------------------------------------------------------------------
# An entry is one dataset: (plot label, unit text, {case label: value}) with an optional
# 4th element `short`, the dataset short name used for the whitelist/blacklist and the
# fallback key. A 3-tuple derives it from the label.
Entry = Tuple[Any, ...]


def _store_signal(pmap: Dict[str, Any], key: str, label: str, record: Dict[str, Any]) -> None:
    """The signal-identity rule (see the module docstring)."""
    if key not in pmap:
        pmap[key] = record
        return
    if any(isinstance(e, dict) and e.get("signal") == label for e in pmap.values()):
        return                                   # the same label again: first wins
    alt = label
    n = 2
    while alt in pmap:
        alt = f"{label}#{n}"
        n += 1
    pmap[alt] = record


def build_block(part_name: str, long_name: str, entries: Iterable[Entry], *,
                source_file: Optional[str], resolved_via: str,
                group: str = "RLTCreator", folder: str = "Main",
                valve_data_all: Optional[Dict[str, Any]] = None,
                whitelist: Optional[List[str]] = None,
                blacklist: Optional[List[str]] = None) -> Dict[str, Any]:
    """`{"cases": ..., "meta": ...}` for one part from its datasets, with the label-only
    position, species, unit-check and parameter logic of extract_res_results (plus the
    signal-identity and species-bucket rules in the module docstring).

    `entries` are in dataset order; the case keys are final labels (already mapped).
    `valve_data_all` is the output of `valve_data_from_db` (attached like the original).
    """
    entries = list(entries)
    block: Dict[str, Any] = {"cases": {}, "meta": {}}
    meta = block["meta"]
    meta.update({
        "created": _now(),
        **_source_meta(source_file),
        "group": group,
        "folder": folder,
        "component": part_name,
        "component_long": long_name,
        "resolved_via": resolved_via,
        "plot_labels": [],
        "plots": {},
        "valve": {},
        "positions": [],
    })

    if valve_data_all:
        # By the valve's own long name only (WP-4 precise matching).
        if valve_data_all.get(long_name):
            meta["valve"] = valve_data_all[long_name]
        elif VALVE_DIAG:
            logger.warning(f"[VALVE] No valve attach for long='{long_name}'. "
                           f"Keys available: {list(valve_data_all.keys())}")

    ordered: List[str] = []
    seen = set()
    for entry in entries:
        label = entry[0]
        if not label:
            continue
        if label not in seen:
            seen.add(label)
            ordered.append(label)
    meta["plot_labels"] = ordered

    wl = [s.lower() for s in (whitelist or [])]
    bl = [s.lower() for s in (blacklist or [])]
    positions_seen: set = set()

    for idx, entry in enumerate(entries):
        plot_label, unit_text, values = entry[0], entry[1], entry[2]
        plot_label = plot_label or ""
        explicit_short = entry[3] if len(entry) > 3 else None
        ds_short = (str(explicit_short) if explicit_short
                    else (_norm_key(plot_label).split() or [""])[0])
        ds_short_cmp = ds_short.lower() if explicit_short else ds_short
        if wl and ds_short_cmp not in wl:
            continue
        if bl and ds_short_cmp in bl:
            continue

        case_keys = list(values.keys())
        y_vals = [values[k] for k in case_keys]

        raw_unit = unit_text
        if raw_unit and str(raw_unit).strip().lower() in _NO_UNIT:
            raw_unit = ""
        unit = (raw_unit or _infer_unit_from_signal_name(plot_label)
                or _infer_unit_from_label(plot_label)
                or _infer_unit_from_labels(meta["plot_labels"])
                or "")

        # Position from the plot label ONLY.
        label_lower = plot_label.lower()
        side_tok = 'Hot' if 'hot' in label_lower else ('Cold' if 'cold' in label_lower else '')
        pos_tok = 'Inlet' if 'inlet' in label_lower else ('Outlet' if 'outlet' in label_lower else '')
        if side_tok and pos_tok:
            position = f'{side_tok}-{pos_tok}'
        else:
            position = side_tok or pos_tok or ''
        if position:
            positions_seen.add(position)

        # Species datasets (`Hot_Mixture_H2Og_molefrac`).
        m = _SPECIES_RE.search(plot_label)
        is_molefrac = any(label_lower.endswith(tok) or f"_{tok}" in label_lower
                          for tok in _MOLEFRAC_TOKENS)
        if m and is_molefrac:
            species_token = m.group(1)
            species = next((s for s in _SPECIES_SET if s.lower() == species_token.lower()),
                           species_token)
            if "hot" in label_lower:
                species_pos = "Hot_Mixture"
            elif "cold" in label_lower:
                species_pos = "Cold_Mixture"
            elif "outlet" in label_lower:
                species_pos = "Outlet_Mixture"
            else:
                species_pos = "Inlet_Mixture"
            for case_key, y_i in zip(case_keys, y_vals):
                bucket = block["cases"].setdefault(str(case_key).strip(), {})
                sp_map = bucket.setdefault("species", {}).setdefault(species_pos, {})
                try:
                    sp_map[species] = float(y_i) if y_i is not None else None
                except Exception:
                    sp_map[species] = y_i
            # `positions` is only refreshed by non-species datasets.
            continue

        param_key = _param_from_unit(unit)

        problem = unit_problem(plot_label, unit) if raw_unit else None
        if problem:
            issues = meta.setdefault("unit_issues", [])
            if problem not in issues:
                issues.append(problem)
            y_vals = [None] * len(y_vals)

        for case_key, y_i in zip(case_keys, y_vals):
            bucket = block["cases"].setdefault(str(case_key).strip(), {})
            pmap = bucket.setdefault(position, {})
            key = param_key or (ds_short or f"sig{idx:02d}")
            _store_signal(pmap, key, plot_label,
                          {"value": y_i, "unit": unit, "signal": plot_label})

        meta["positions"] = sorted(positions_seen)

    return block


# ---------------------------------------------------------------------------
# Fluid information (the shape template_populator.format_mixture_str reads)
# ---------------------------------------------------------------------------
_BUCKET_TO_WHERE = (("Inlet_Mixture", "inlet"), ("Outlet_Mixture", "outlet"),
                    ("Hot_Mixture", "hot"), ("Cold_Mixture", "cold"))


def fluid_info_from_block(block: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """`{case_key: {"composition_inlet": {species: fraction}, "composition_outlet": ...,
    "composition_hot": ..., "composition_cold": ...}}`; only non-empty keys, only cases
    that hold species."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for case_key, case in ((block or {}).get("cases") or {}).items():
        species = (case or {}).get("species") or {}
        info: Dict[str, Dict[str, Any]] = {}
        for bucket, where in _BUCKET_TO_WHERE:
            compo = species.get(bucket)
            if compo:
                info[f"composition_{where}"] = dict(compo)
        if info:
            out[case_key] = info
    return out


def fluid_info_for(data_map: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Dict[str, Any]]]]:
    """`{component_long: fluid_info_from_block(block)}` for a result `data` map (the
    long name from `block["meta"]["component_long"]`, else the map key)."""
    out: Dict[str, Any] = {}
    for key, block in (data_map or {}).items():
        meta = (block or {}).get("meta") or {}
        long_name = str(meta.get("component_long") or key).strip()
        out[long_name] = fluid_info_from_block(block)
    return out
