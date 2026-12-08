# -*- coding: utf-8 -*-
"""
sqlite_res_extractor.py
-----------------------
The `Res-*` result block read from the GLX database instead of GT-POST (WP-9, step S2).
Produces the structure `glx_res_extractor.extract_res_results()` produces today, so the
populators stay unchanged. No GT-SUITE / licence is needed; this module imports nothing
from GT.

    extract_res_results_sqlite(db=, parts=, ...)  same return shape as extract_res_results
    run_extraction_sqlite(db, components, ...)    mirrors glx_runner.run_extraction
    build_block(part, long, entries, ...)         the label/position/species/unit/param
                                                  logic on ready-made entries (used by S3)
    map_case_label(x, case_map)                   case number -> label (soc.py first)

Mapping decisions (verified in the real PipeDiams database, 2026-12-07)
  * The "Main" datasets of a `Res-` part are the rows of `tblgprlt_name_overrides` for it:
    plot label = `override_rlt_description` (GT-POST's dataset parent), dataset short name
    = `rlt_short_name`, unit = `unit_name(override_rlt_unitid)`; values are the part's
    `tblcaserlt` rows of that short name, already in the label's unit (no conversion).
    Dataset order = short-name order (`userrlt01`, `02`, ...), which decides "first wins".
  * `dataset.name` (for whitelist/blacklist and the `sigNN` key) is the plot label, as
    GT-POST shows it.
  * `fail_position` / `position_feedback` are GT part attributes the database does not
    hold: they are left out of the meta, exactly as when the attribute is absent.
  * Valve geometry: the valve's connection case results `dia1` (upstream) / `dia2`
    (downstream), last case in case order. WP-4 precise matching (a deliberate deviation
    from the GT path, whose similarity scores attach another valve's geometry): the valve
    key is tokens 2-4 of the long name (`RE_RX_PV_101` -> `RX_PV_101`); the connection is
    the ONE `.dat` valve-template item whose last `%` segment holds the key as a whole
    token, or whose name starts with `<long>%`; and the database must hold dia1/dia2 for
    it. Zero or several candidates -> no valve meta, and the valve is listed with the
    reason in the result's `valve_not_found` (a top-level key next to `data`; `data` is
    unchanged). Geometry is attached by the valve's own long name; `_match_valve_key`
    is not used.

The helper tables below are copies of those in glx_res_extractor.py (which imports GT at
module level and so cannot be imported here); the tests compare them with the originals.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from write_results.Pipeline import soc
from write_results.Pipeline.Population.units import unit_problem
from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key
from write_results.Pipeline.Results_Extraction.glx_sqlite import unit_name
from write_results.Pipeline.Results_Extraction.valve_matching import (
    VALVE_DIAG, VALVE_GROUP_ALIASES, VALVE_GROUP_BY_TOKEN, _extract_valve_id,
)

logger = logging.getLogger(__name__)

_DEG_C = "°C"

# ---------------------------------------------------------------------------
# Copies of glx_res_extractor helpers (kept identical; a test compares them)
# ---------------------------------------------------------------------------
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

_def_tok_re = re.compile(r"_([A-Za-z0-9/\^]+)$")

_SPECIES_SET = {"H2Og", "CO2", "CO", "O2", "N2", "H2Ol", "MeOHl", "MeOHg", "CH4",
                "CoolantWaterGlycol5050"}
_SPECIES_RE = re.compile(
    r'_(H2Og|CO2|CO|O2|N2|H2Ol|MeOHl|MeOHg|CH4|CoolantWaterGlycol5050)_', re.IGNORECASE)
_MOLEFRAC_TOKENS = ("molefrac", "mole_fraction", "molefra", "molfrac", "molfraction")
_NO_UNIT = ("no unit", "not unit", "none", "unitless", "-")


def _now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def _source_meta(source_file) -> Dict[str, str]:
    if not source_file:
        return {}
    return {"source_file": Path(str(source_file)).name, "source_path": str(source_file)}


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


def _param_from_unit(unit: Optional[str]) -> Optional[str]:
    return PARAM_BY_UNIT.get((unit or '').lower())


# ---------------------------------------------------------------------------
# Case labels
# ---------------------------------------------------------------------------
def map_case_label(x, case_map: Dict[int, str]) -> str:
    """Case number -> label, the semantics of `map_case_label` in extract_res_results:
    the state-of-charge numbers named by soc.extraction_label come first, then the case
    map, else the plain text is kept. `case_map` is case number -> label (`db.cases()`)."""
    s = str(x).strip()
    try:
        i = int(round(float(s)))
    except Exception:
        return s
    label = soc.extraction_label(i)
    if label:
        return label
    if s.isdigit() and int(s) in case_map:
        return case_map[int(s)]
    if i in case_map:
        return case_map[i]
    return s


# ---------------------------------------------------------------------------
# The block
# ---------------------------------------------------------------------------
# An entry is one GT-POST dataset: (plot label, unit text, {case label: value}).
Entry = Tuple[str, str, Dict[str, Any]]


def build_block(part_name: str, long_name: str, entries: Iterable[Entry], *,
                source_file: Optional[str], resolved_via: str,
                group: str = "RLTCreator", folder: str = "Main",
                valve_data_all: Optional[Dict[str, Any]] = None,
                whitelist: Optional[List[str]] = None,
                blacklist: Optional[List[str]] = None) -> Dict[str, Any]:
    """`{"cases": ..., "meta": ...}` for one part from its datasets, with exactly the
    label-only position, species, unit-check and parameter logic of extract_res_results.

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
        # By the valve's own long name only (WP-4 precise matching, see the docstring).
        if valve_data_all.get(long_name):
            meta["valve"] = valve_data_all[long_name]
        elif VALVE_DIAG:
            logger.warning(f"[VALVE] No valve attach for long='{long_name}'. "
                           f"Keys available: {list(valve_data_all.keys())}")

    ordered: List[str] = []
    seen = set()
    for label, _unit, _values in entries:
        if not label:
            continue
        if label not in seen:
            seen.add(label)
            ordered.append(label)
    meta["plot_labels"] = ordered

    wl = [s.lower() for s in (whitelist or [])]
    bl = [s.lower() for s in (blacklist or [])]
    positions_seen: set = set()

    for idx, (plot_label, unit_text, values) in enumerate(entries):
        plot_label = plot_label or ""
        ds_short = (_norm_key(plot_label).split() or [""])[0]
        if wl and ds_short not in wl:
            continue
        if bl and ds_short in bl:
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
            else:
                species_pos = "Inlet_Mixture"
            for case_key, y_i in zip(case_keys, y_vals):
                bucket = block["cases"].setdefault(str(case_key).strip(), {})
                sp_map = bucket.setdefault("species", {}).setdefault(species_pos, {})
                try:
                    sp_map[species] = float(y_i) if y_i is not None else None
                except Exception:
                    sp_map[species] = y_i
            # As in the original, `positions` is only refreshed by non-species datasets.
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
            if key not in pmap:
                pmap[key] = {"value": y_i, "unit": unit, "signal": plot_label}

        meta["positions"] = sorted(positions_seen)

    return block


# ---------------------------------------------------------------------------
# Valve geometry from the database
# ---------------------------------------------------------------------------
# `.dat` valve templates: the case-result groups of GT-POST (VALVE_GROUP_BY_TOKEN) with
# their aliases, plus the check-valve and multi-port connections of the `.dat`.
_VALVE_TEMPLATES = (set(VALVE_GROUP_BY_TOKEN.values())
                    | {a for al in VALVE_GROUP_ALIASES.values() for a in al}
                    | {"ValveCheckSimpleConn", "ValveMultiPort"})


def valve_key(long_name: str) -> Optional[str]:
    """Tokens 2-4 of the long name (`RE_RX_PV_101` -> `RX_PV_101`), None if too short."""
    toks = (long_name or "").split("_")
    return "_".join(toks[1:4]) if len(toks) >= 4 else None


def find_valve_connection(long_name: str, dat_items: Dict[str, Tuple[str, str, str, str]]
                          ) -> Tuple[Optional[str], str]:
    """`(database part id, "")` when exactly one `.dat` valve item belongs to the valve,
    else `(None, reason)`. Candidates: valve-template items whose last `%` segment
    contains the valve key as a whole token (`(^|[_\\-%])key($|[_\\-])`), or whose
    name starts with `<long_name>%`. Several candidates are never resolved by guessing."""
    key = valve_key(long_name)
    if key is None:
        return None, f"no connection named {long_name}: the name has no unit_sub_type_number form"
    rx = re.compile(r"(^|[_\-%])" + re.escape(key) + r"($|[_\-])")
    found = set()
    for template, name, *_ in dat_items.values():
        if template not in _VALVE_TEMPLATES or not name:
            continue
        if name.startswith(long_name + "%") or rx.search(name.rpartition("%")[2]):
            found.add(name)
    if len(found) == 1:
        return next(iter(found)), ""
    if not found:
        return None, f"no connection named {key} in the .dat"
    return None, f"ambiguous: {sorted(found)}"


def valve_data_from_db(db, valve_parts_long: Iterable[str],
                       dat_items: Optional[Dict[str, Tuple[str, str, str, str]]],
                       not_found: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """`valve_data_all` keyed by long name, from `dia1`/`dia2`; valves it cannot resolve
    are appended to `not_found` as {"valve", "reason"}."""
    valve_data: Dict[str, Any] = {}
    if not dat_items:
        return valve_data
    case_numbers = sorted(db.cases())
    last_case = case_numbers[-1] if case_numbers else None

    def miss(name, reason):
        logger.info(f"[VALVE] {name}: {reason}")
        if not_found is not None:
            not_found.append({"valve": name, "reason": reason})

    for full_name in dict.fromkeys(valve_parts_long or []):
        token, _ = _extract_valve_id(full_name)
        if token not in VALVE_GROUP_BY_TOKEN:
            continue
        part, reason = find_valve_connection(full_name, dat_items)
        if part is None:
            miss(full_name, reason)
            continue
        res = db.case_results([part], ["dia1", "dia2"]).get(part, {})
        if not res.get("dia1") and not res.get("dia2"):
            miss(full_name, f"no dia1/dia2 for {part}")
            continue
        info = {
            'type': VALVE_GROUP_BY_TOKEN.get(token, token).lower(),
            'upstream_diameter': None, 'upstream_diameter_unit': None,
            'downstream_diameter': None, 'downstream_diameter_unit': None,
            'pressure_loss_coefficient': None, 'pressure_loss_coefficient_unit': None,
            'found_rlts': [],
        }
        for rlt, key, parent in (("dia1", "upstream_diameter", "Adjacent Upstream Diameter"),
                                 ("dia2", "downstream_diameter", "Adjacent Downstream Diameter")):
            hit = res.get(rlt, {}).get(last_case)
            if hit is None or hit[0] is None:
                continue
            info[key] = hit[0]
            info[f'{key}_unit'] = unit_name(hit[1]) or "mm"
            info['found_rlts'].append(f"{key}: {parent}")
        if info['upstream_diameter'] is not None or info['downstream_diameter'] is not None:
            valve_data[full_name] = info
        else:
            miss(full_name, f"no dia1/dia2 value in the last case for {part}")
    return valve_data


# ---------------------------------------------------------------------------
# From the database
# ---------------------------------------------------------------------------
def entries_from_db(db, part_id: str, case_map: Dict[int, str]) -> List[Entry]:
    """The datasets of a `Res-` part: one entry per `tblgprlt_name_overrides` row, in
    short-name order, with the part's case values keyed by mapped case label."""
    labels = db.rlt_labels([part_id]).get(part_id, {})
    shorts = sorted(labels)
    values = db.case_results([part_id], shorts).get(part_id, {}) if shorts else {}
    out: List[Entry] = []
    for short in shorts:
        desc, unit_id = labels[short]
        per_case = values.get(short, {})
        mapped: Dict[str, Any] = {}
        for number in sorted(per_case):
            mapped[map_case_label(number, case_map)] = per_case[number][0]
        out.append((desc or "", unit_name(unit_id), mapped))
    return out


def _part_exists(db, part_id: str) -> bool:
    return bool(db.rlt_labels([part_id]).get(part_id)) or db.has_part(part_id)


def extract_res_results_sqlite(*, db, parts: List[str],
                               valve_parts_long: Optional[List[str]] = None,
                               res_to_long: Optional[Dict[str, str]] = None,
                               source_file: Optional[str] = None,
                               dat_path=None) -> Dict[str, Any]:
    """Same keys, shape and values as `extract_res_results` (see the module docstring)."""
    if db is None:
        raise RuntimeError("Failed to open GLX")
    case_map = db.cases()

    valve_data_all: Dict[str, Any] = {}
    valve_not_found: List[Dict[str, str]] = []
    if valve_parts_long and dat_path:
        from write_results.Pipeline.Results_Extraction.sensor_topology import read_dat_items
        valve_data_all = valve_data_from_db(db, valve_parts_long, read_dat_items(dat_path),
                                            valve_not_found)
    elif valve_parts_long:
        logger.warning("[VALVE] no .dat given: valve geometry is not read")

    inner: Dict[str, Any] = {}
    res_problems: List[Dict[str, Any]] = []
    for part_name in parts:
        long_name = (res_to_long or {}).get(
            part_name, part_name[4:] if part_name.lower().startswith('res-') else part_name)

        part_id, resolved_via = None, "top_level"
        # Candidates: the exact top-level part, or a part of an external subassembly
        # (`inst%Res-x`, nested `a%b%Res-x`) whose last `%` segment is the name.
        candidates = [part_name] if _part_exists(db, part_name) else []
        candidates += [p for p in db.parts_ending_with(part_name) if p != part_name]
        if len(candidates) > 1:
            reason = f"ambiguous: {candidates}"
            logger.warning(f"[{part_name}] WARNING: Res block withheld, {reason}")
            res_problems.append({"part": part_name, "reason": reason,
                                 "candidates": list(candidates)})
            continue
        if candidates:
            part_id = candidates[0]
            if part_id != part_name:
                resolved_via = "subassembly_instance"
        elif long_name:
            part_id, resolved_via = f"{long_name}!Res", "subassembly"
            if not _part_exists(db, part_id):
                part_id = None
        if part_id is None:
            logger.warning(f"[{part_name}] WARNING: not found under RLTCreator/Main "
                           f"(top-level or subassembly)")
            continue

        inner[part_name] = build_block(
            part_name, long_name, entries_from_db(db, part_id, case_map),
            source_file=source_file, resolved_via=resolved_via,
            valve_data_all=valve_data_all)
        inner[part_name]["meta"]["res_part"] = part_id

    return {"file": "external_doc", "parts": parts, "data": inner,
            "valve_not_found": valve_not_found, "res_problems": res_problems}


VALVE_TYPES = ("PV", "SV", "BV", "CV", "RV")


def _valve_type(component) -> str:
    """The component's normalised type (`component_type`, else the P&ID raw type)."""
    t = getattr(component, "component_type", None)
    if not t:
        from write_results.Pipeline.Results_Extraction.excel_io import normalize_type
        t = normalize_type((getattr(component, "extra", None) or {}).get("raw_type", ""))
    return str(t).upper()


def run_extraction_sqlite(db, components, source_file=None, dat_path=None,
                          valve_not_found=None, res_problems=None) -> Dict[str, Any]:
    """The `data` dict `glx_runner.run_extraction` returns, read from the database.

    `valve_not_found`, if a list, receives the {"valve", "reason"} entries of valves whose
    geometry could not be resolved. `res_problems`, if a list, receives {"part", "reason",
    "candidates"} for `Res-` blocks withheld because several parts matched."""
    from write_results.Pipeline.Results_Extraction.glx_runner import _collect_parts

    parts, valve_long, res_to_long = _collect_parts(components)
    # Only real valves are looked up: the component type (excel_io normalised type,
    # OPV -> O) is PV/SV/BV/CV/RV. `_collect_parts` lists every long name, and a feedback
    # `..._OPV_501` merely contains "PV" (the original token search takes it for a valve).
    real = {(c.name or "").strip() for c in components if _valve_type(c) in VALVE_TYPES}
    valve_long = [v for v in valve_long if v in real]
    result = extract_res_results_sqlite(
        db=db, parts=parts, valve_parts_long=valve_long, res_to_long=res_to_long,
        source_file=source_file, dat_path=dat_path)
    if valve_not_found is not None:
        valve_not_found.extend(result.get("valve_not_found", []))
    if res_problems is not None:
        res_problems.extend(result.get("res_problems", []))
    return result.get("data", {})
