from __future__ import annotations

import logging
import os
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook

# Your modular populators:
from write_results.Pipeline.Population.simple_component_populator import populate_simple_component
from write_results.Pipeline.Population.reactor_populator import populate_reactor
from write_results.Pipeline.Population.pump_populator import populate_pump, is_pump
from write_results.Pipeline.Population.valve_populator import populate_valve
from write_results.Pipeline.Population.sensor_populator import populate_sensor
from write_results.Pipeline.Population.he_populator import is_he_component, populate_he
from write_results.Pipeline.Population.reactor_populator import is_reactor
from write_results.Pipeline.Population.heater_populator import populate_heater, is_heater
from write_results.Pipeline.Population.sheet_helpers import header_key, write_label_values
from write_results.Pipeline.Population.units import header_problem
from write_results.Pipeline import soc
from write_results.Pipeline.Population.compressor_populator import populate_compressor, is_compressor

logger = logging.getLogger(__name__)


def dbg(msg: str):
    logger.debug(msg)


# ===============================================================
# Diagnostics flag
# ===============================================================
def _diag_enabled(explicit: Optional[bool]) -> bool:
    if explicit is not None:
        return bool(explicit)
    return os.environ.get("POPULATOR_DIAG", "1") in ("1", "true", "True")


# ===============================================================
# Canonical mapping (unchanged)
# ===============================================================
VAR_TO_LABEL: Dict[str, str] = {
    "fluid inlet temperature": "TemperatureInlet_C",
    "temperature inlet": "TemperatureInlet_C",

    "pressure at inlet": "PressureInlet_bar",
    "pressure inlet": "PressureInlet_bar",

    "fluid density at inlet": "DensityInlet_kgm3",
    "density inlet": "DensityInlet_kgm3",

    "pressure at outlet": "PressureOutlet_bar",
    "pressure outlet": "PressureOutlet_bar",

    "volume flow": "VolumeFlow_m3h",
    "mass flow": "MassFlow_kgh",

    "temperature": "Temperature_C",
    "temp": "Temperature_C",
    "pressure": "Pressure_bar",

    "temperature outlet": "TemperatureOutlet_C",
    "heat": "Heat_W",

    "cp inlet": "cpInlet_JkgK",

    # Wordings of the real heater and compressor templates (WP-2b, read 2026-11-02).
    "temperature at inlet": "TemperatureInlet_C",
    "temperature at outlet": "TemperatureOutlet_C",
    "density at inlet": "DensityInlet_kgm3",
    "cp at inlet": "cpInlet_JkgK",
    "coolant temperature at inlet": "Coolant_TemperatureInlet_C",
    "coolant pressure at inlet": "Coolant_PressureInlet_bar",
    "coolant mass flow": "Coolant_MassFlow_kgh",

    "mixture inlet": "MixtureInlet_molf",
    "mixture outlet": "MixtureOutlet_molf",
    "mixture": "MixtureInlet_molf",

    "pressure drop": "PressureDrop_bar",
    "pressure loss": "PressureLoss_bar",
}

PSEUDO_OK = {
    "MixtureInlet_molf",
    "MixtureOutlet_molf",
    "PressureDrop_bar",
    "PressureLoss_bar",
}


# ===============================================================
# Parse case key
# ===============================================================
def parse_case_label(case_key: str) -> Tuple[str, int]:
    s = str(case_key).strip()
    if "_" not in s:
        return (s, 0)
    state, op_raw = s.split("_", 1)
    op = op_raw.strip().lower()

    if soc.is_soc_label(op_raw):
        # One assignment for everybody (Pipeline/soc.py). Undecided today: the label is
        # returned as a non-number, so no writer can take it for an operating point.
        number = soc.case_number(op_raw)
        return (state, soc.UNASSIGNED if number is None else number)

    try:
        return (state, int(op_raw))
    except Exception:
        digits = "".join([c for c in op_raw if c.isdigit() or c in "+-"])
        return (state, int(digits)) if digits else (state, 0)


# ===============================================================
# Map horizontal OP headers
#   (NOTE: Populators will NOT call this directly; helpers wraps it)
# ===============================================================
def map_horizontal_headers(ws, plot_labels: List[str], *, diag=False, issues=None):
    """{column: canonical label} for the headers that name a signal in `plot_labels`.

    A header whose unit does not fit the signal (`cp inlet [W/(mK)]` for a specific heat,
    `[bara]` for a gauge pressure) is NOT matched: no value is written under it, and the
    reason is appended to `issues` when the caller keeps one.
    """
    if diag:
        dbg("Scanning OP header row...")

    col_map = {}
    pl_set = set(plot_labels or [])
    c = 3
    max_c = ws.max_column or 100

    while c <= max_c:
        hdr = ws.cell(row=1, column=c).value
        if hdr is None or str(hdr).strip() == "":
            c += 1
            continue

        h_norm = header_key(hdr)
        mapped = VAR_TO_LABEL.get(h_norm)
        chosen = None

        if mapped and (mapped in pl_set or mapped in PSEUDO_OK):
            problem = header_problem(mapped, hdr)
            if problem:
                if issues is not None:
                    issues.append("unit|" + problem)
                c += 1
                continue
            chosen = mapped

        elif isinstance(hdr, str) and hdr.strip() in pl_set:
            chosen = hdr.strip()

        else:
            chosen = None

        if diag:
            if chosen:
                dbg(f"Header col {c}: '{hdr}' -> {chosen}")
            else:
                dbg(f"Header col {c}: '{hdr}' -> NO MATCH")

        if chosen:
            col_map[c] = chosen

        c += 1

    return col_map


# ===============================================================
# Mixture formatter
# ===============================================================
def format_mixture_str(
    comp_long: str,
    case_key: Optional[str],
    where: str,
    fluid_info_by_component_and_case: Optional[Dict[str, Dict[str, Any]]],
    *,
    basis_default="mole",
    round_to=3,
    min_cutoff=0.0,
) -> str:

    info = fluid_info_by_component_and_case or {}

    if not comp_long or comp_long not in info or not case_key:
        dbg(f"Mixture FORMAT: No mixture info for '{comp_long}' case '{case_key}'")
        return ""

    entry = (info.get(comp_long) or {}).get(case_key, {}) or {}
    pre = entry.get("composition")

    if isinstance(pre, str) and pre.strip():
        dbg(f"Mixture FORMAT: Using preformatted mixture string for {comp_long}/{case_key}")
        return pre.strip()

    key = f"composition_{where}"
    compo = entry.get(key) or entry.get("composition") or {}

    if isinstance(compo, str):
        return compo.strip()

    if not isinstance(compo, dict) or not compo:
        dbg(f"Mixture FORMAT: Empty mixture dictionary for {comp_long}/{case_key}")
        return ""

    items = []
    for sp, val in compo.items():
        try:
            fv = float(val)
        except Exception:
            continue
        if fv < min_cutoff:
            continue
        items.append((sp, fv))

    if not items:
        return ""

    items.sort(key=lambda t: (-t[1], t[0]))

    def fmt(v: float):
        try:
            return f"{round(v, round_to):.{round_to}f}"
        except Exception:
            return str(v)

    return "; ".join(f"{sp}:{fmt(v)}" for sp, v in items)


# ===============================================================
# Mixture column writer (heater, compressor, heat exchanger)
# ===============================================================
def write_mixture_columns(ws, case_by_state_op, comp_long, where, fluid_info) -> int:
    """Write the composition string of every case into the sheet's mixture column(s).

    One rule for the heater, compressor, heat exchanger and reactor: the column is found by
    its header text (case- and space-insensitive "mixture", row 1, columns 3 onwards), the
    row by (State, OperatingPoint) through the shared row index, the text is
    `format_mixture_str(comp_long, case_key, where, fluid_info)`. A case without a
    composition leaves its cell untouched. `case_by_state_op`: {(state, op): case_key}.
    Returns the number of cells written."""
    import re
    from write_results.Pipeline.Population.sheet_helpers import op_row, op_row_index

    cols = [c for c in range(3, (ws.max_column or 0) + 1)
            if "mixture" in re.sub(r"\s+", " ", str(ws.cell(row=1, column=c).value or "")).lower()]
    if not cols:
        return 0
    index = op_row_index(ws)
    written = 0
    for (state, op), case_key in case_by_state_op.items():
        r = op_row(index, state, op)
        if r is None:
            continue
        text = format_mixture_str(comp_long, case_key, where, fluid_info)
        if not text:
            continue
        for c in cols:
            ws.cell(row=r, column=c).value = text
            written += 1
    return written


# ===============================================================
# First page writer
# ===============================================================
def write_first_page(ws, triples: List[Tuple[str, Any, str]], *, diag=False):
    """The first-page writer the populators share through `helpers`: see
    `sheet_helpers.write_label_values`."""
    if diag:
        dbg(f"Writing first-page {len(triples)} entries")
    write_label_values(ws, triples)


# ===============================================================
# PUBLIC API
# ===============================================================

VALVE_FEEDBACK_REGISTRY = {}


def populate_templates_from_memory(
    *,
    data_map: Dict[str, Any],
    template_xlsx: str,
    out_dir: str,
    project: str,
    pid_revision: str,
    pid_number: str,
    fail_positions_map: Optional[Dict[str, str]] = None,
    fluid_name_map: Optional[Dict[str, str]] = None,
    fluid_info_by_component_and_case: Optional[Dict[str, Dict[str, Any]]] = None,
    designation_map: Optional[Dict[str, str]] = None,
    fluid_code_map_override: Optional[Dict[str, str]] = None,
    type_map_override: Optional[Dict[str, str]] = None,
    diag: Optional[bool] = True,
    issues: Optional[List[Tuple[str, str]]] = None,
) -> Dict[str, str]:

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    _diag = _diag_enabled(diag)

    dbg("-----------------------------------------------------------")
    dbg(f"POPULATE TEMPLATE: {template_xlsx}")
    dbg("-----------------------------------------------------------")

    if not Path(template_xlsx).exists():
        dbg(f"!!! TEMPLATE FILE NOT FOUND: {template_xlsx}")
        traceback.print_stack()
        raise FileNotFoundError(f"Template file not found: {template_xlsx}")

    # Unit problems met while populating ONE component: (component, reason) pairs go to
    # `issues` for the caller to report. The list in `current` is the component being
    # populated; the helpers below append to it.
    current = {"list": []}

    helpers = {
        "issues": current,
    
        # ✅ FIX: match populator contract exactly
        "map_horizontal_headers": (
            lambda ws, labels, *, diag=False:
                map_horizontal_headers(ws, labels, diag=diag, issues=current["list"])
        ),
    
        "parse_case_label": parse_case_label,
        "format_mixture_str": format_mixture_str,
        "write_mixture_columns": write_mixture_columns,
        "write_first_page": write_first_page,
    }

    out_paths = {}

    for comp_key, comp_obj in data_map.items():

        meta = comp_obj.get("meta") or {}
        comp_long = str(meta.get("component_long") or comp_key).strip()

        current["list"] = []
        dbg(f"\n===== COMPONENT BEGIN: {comp_long} =====")
        dbg(f"Template: {template_xlsx}")

        try:
            wb = load_workbook(template_xlsx)
        except Exception:
            dbg("!!! FAILED TO OPEN TEMPLATE !!!")
            traceback.print_exc()
            raise

        names = [ws.title for ws in wb.worksheets]
        dbg(f"Sheets in workbook: {names}")

        # -----------------------------
        # TYPE DETECTION
        # -----------------------------

        # The component's TYPE decides the populator. The orchestrator puts the type
        # from the component list into meta ("component_type": PV, PU, HE, O, ...).
        # Name substrings are only the fallback for a caller that supplies none: they
        # misfire ("CO" is in every component of functional unit CO and in OCO, "PU" is
        # in OPU), which is why the type is used whenever it is known.
        ctype = str(meta.get("component_type") or "").strip().upper()
        name_short = str(meta.get("name_short") or "").strip().upper()
        legacy_prefix = name_short.split("_")[0] if "_" in name_short else name_short
        prefix = ctype or legacy_prefix

        if ctype:
            is_he = ctype == "HE"
            is_rx = ctype == "CR"
            is_co = ctype == "CO"
            is_ht = ctype == "HT"
            is_pu = ctype == "PU"
        else:
            is_he = is_he_component(comp_obj)
            is_rx = (not is_he) and is_reactor(comp_obj)
            is_co = (not is_he) and (not is_rx) and is_compressor(comp_obj)
            is_ht = (not is_he) and (not is_rx) and (not is_co) and is_heater(comp_obj)
            is_pu = (not is_he) and (not is_rx) and (not is_co) and (not is_ht) and is_pump(comp_obj)

        # Sensors
        sensor_prefixes = ("FT", "T", "P", "H", "G", "S", "B", "L")
        is_sensor = prefix in sensor_prefixes

        # Valves
        is_valve = prefix in ("BV", "CV", "RV", "PV", "SV", "VV", "PC", "TV")

        # Feedback components resolve to type "O" (excel_io.normalize_type) and are
        # filled from O.xlsx by the generic populator (decision D-WR-2). The raw
        # prefixes only matter for a caller that supplies no type.
        is_feedback_valve = prefix in ("OPV", "OTV", "OBV")

        # -----------------------------
        # DISPATCH
        # -----------------------------
        if is_he:
            dbg("[TPL] Dispatch -> HE populator")
            # populate_he() derives everything it needs from component_obj/wb —
            # it doesn't take project/pid_revision/pid_number/fluid_info_by_component_and_case.
            populate_he(
                wb=wb,
                component_obj=comp_obj,
                helpers=helpers,
                var_to_label=VAR_TO_LABEL,
                diag=_diag,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )

        elif is_rx:
            dbg("[TPL] Dispatch -> Reactor populator")
            populate_reactor(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                var_to_label=VAR_TO_LABEL,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )
            
        
        elif is_ht:
            dbg("[TPL] Dispatch -> Heater populator")
            populate_heater(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )
            
        
        elif is_co:
            dbg("[TPL] Dispatch -> Compressor populator")
            populate_compressor(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )


            
        elif is_pu:
            dbg("[TPL] Dispatch -> Pump populator")
            populate_pump(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                diag=_diag,
                fluid_name_map=fluid_name_map,
            )


        elif is_valve or is_feedback_valve:
            dbg("[TPL] Dispatch -> Valve populator")
            populate_valve(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                var_to_label=VAR_TO_LABEL,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
                feedback_registry=VALVE_FEEDBACK_REGISTRY,
            )

        elif is_sensor:
            dbg("[TPL] Dispatch -> Sensor populator")
            populate_sensor(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                var_to_label=VAR_TO_LABEL,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )

        else:
            dbg("[TPL] Dispatch -> Simple component populator")
            populate_simple_component(
                wb=wb,
                component_obj=comp_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                helpers=helpers,
                var_to_label=VAR_TO_LABEL,
                diag=_diag,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            )

        # -----------------------------
        # SAVE OUTPUT FILE
        # -----------------------------
        out_path = Path(out_dir) / f"{comp_long}.xlsx"

        try:
            wb.save(str(out_path))
            dbg(f"→ SAVED OUTPUT FILE: {out_path}")
        except Exception:
            dbg("!!! FAILED TO WRITE OUTPUT EXCEL !!!")
            traceback.print_exc()
            raise

        out_paths[comp_key] = str(out_path)
        if issues is not None:
            issues.extend((comp_long, problem) for problem in dict.fromkeys(current["list"]))

    dbg("ALL COMPONENTS DONE.")
    return out_paths