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

The label/position/species/unit/param logic lives in `result_interpreter.py` (shared, no GT
import) and is re-exported here under the old names.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from toolbox.gt_dat import last_segment
from write_results.Pipeline.Population.units import unit_problem
from write_results.Pipeline.Results_Extraction.glx_dataset_helpers import _norm_key
from toolbox.glx_db import last_token_after_underscore as _last_token_after_underscore
from toolbox.glx_db import map_case_label   # noqa: F401  (re-exported: one rule, in glx_db)
from write_results.Pipeline.Results_Extraction.glx_sqlite import unit_name
from write_results.Pipeline.Results_Extraction.valve_matching import (
    VALVE_DIAG, VALVE_GROUP_ALIASES, VALVE_GROUP_BY_TOKEN, _extract_valve_id,
)

logger = logging.getLogger(__name__)

_DEG_C = "°C"

# ---------------------------------------------------------------------------
# The shared interpreter (result_interpreter.py); re-exported under the old names
# ---------------------------------------------------------------------------
from write_results.Pipeline.Results_Extraction.result_interpreter import (   # noqa: E402,F401
    Entry, build_block, fluid_info_for, fluid_info_from_block,
    PARAM_BY_UNIT, _UNIT_SUFFIX_MAP, _SPECIES_SET, _SPECIES_RE, _MOLEFRAC_TOKENS, _NO_UNIT,
    _DEG_C, _now, _source_meta, _infer_unit_from_signal_name, _infer_unit_from_label,
    _infer_unit_from_labels, _param_from_unit,
)

# Case labels: `map_case_label` (imported above) is the one rule, in toolbox/glx_db.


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
        if name.startswith(long_name + "%") or rx.search(last_segment(name)):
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
