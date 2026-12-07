# ======================================================================
# BLOCK A â€” FINAL DYNAMIC VALVE-POPULATOR
# Base Imports, Valve Constants, Prefix Logic, Core Helpers
# ======================================================================

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

# We import the same global config as HE-populator
from write_results.Pipeline.Population.sheet_helpers import (canonical_columns, header_text_columns, label_rows, norm_label)
from write_results.Pipeline.Population.pressure import gauge_if_absolute, to_barg
from write_results.Pipeline.config import (
    PROJECT,
    PID_REVISION,
    PID_NUMBER,
    FLUID_CODE_MAP,
)

# ======================================================================
# VALVE TYPE DEFINITIONS (PRESERVED FROM ORIGINAL FUNCTIONALITY)
# ======================================================================

# All non-feedback valve types that must write templates
VALVE_TYPES = {
    "BV", "CV", "RV", "PV", "SV", "VV", "PC", "TV"
}

# Prefixes representing feedback-only valves â†’ DO NOT WRITE TEMPLATE!
FEEDBACK_VALVE_PREFIXES = {
    "OPV", "OTV", "OBV", "OSV"
}

# Original output signals (these come from GLX/cases)
VALVE_RESULT_NAMES = [
    "MassFlow_kgh",
    "TemperatureInlet_C",
    "PressureInlet_bar",
    "PressureOutlet_bar",
    "PressureDrop_bar",          # may be missing â†’ must be computed
    "DensityInlet_kgm3",
    "VolumeFlow_m3h",
]

# Map GLX-signal â†’ Template Header (dynamic refinement through excel_io)
VALVE_RESULT_TO_LABEL = {
    "MassFlow_kgh":           "Mass flow [kg/h]",
    "TemperatureInlet_C":     "Fluid inlet temperature [°C]",
    "PressureInlet_bar":      "Pressure at inlet [barg]",
    "PressureOutlet_bar":     "Pressure at outlet [barg]",
    "PressureDrop_bar":       "Pressure drop [bar]",
    "DensityInlet_kgm3":      "Fluid density at inlet [kg/m3]",
    "VolumeFlow_m3h":         "Volume flow [m3/h]",
}

# ======================================================================
# BASIC HELPERS (Shared Core Logic)
# ======================================================================
POSITION_FEEDBACK_UNRESOLVED = "unresolved"


def position_feedback_text(has_feedback: bool) -> str:
    """`Yes` where a feedback is established; otherwise `unresolved`, NEVER `No`.

    No source for the pairing of a valve with its feedback has been decided (register D-WR-6),
    and "no feedback found" is not "established that there is none": the owner ruled that an
    unknown association must not be shown as No. `No` will be written only where the absence
    is established, once a source exists.
    """
    return "Yes" if has_feedback else POSITION_FEEDBACK_UNRESOLVED


def extract_prefix(component_name: str) -> str:
    """
    Extract the valve prefix (e.g. BV, CV, RV, PV, SV, VV, PC, TV, OPV, OTV, OBV, OSV)
    from the component name.

    Examples:
        "BV_201"  -> "BV"
        "CV_FT02" -> "CV"
        "OPV_33"  -> "OPV"
        "RV"      -> "RV"

    Fully preserves original valve_populator behavior.
    """
    if not component_name:
        return ""

    name = component_name.upper()

    # Always split at first underscore if present
    if "_" in name:
        return name.split("_", 1)[0]

    # No underscore? Then the entire string is the prefix
    return name

def valve_prefix(meta: Dict[str, Any], component_long: str) -> str:
    """The valve's type: the component list's own type when the orchestrator
    supplied it (`meta["component_type"]`, e.g. "PV"), otherwise the text before the
    first underscore of the long name.

    The long-name parse is the fallback only. With the current naming
    (`<unit>_<sub-unit>_<type>_<number>`, e.g. AS_AX_PV_201) it yields the
    functional-unit code ("AS"), so on its own it recognises no valve at all and
    the populator returns without writing anything.
    """
    return str((meta or {}).get("component_type") or "").strip().upper() or extract_prefix(component_long)


def get_header_map_for_sheet(ws, helpers) -> Dict[str, int]:
    """
    Wrapper for excel_io helper: helpers["map_horizontal_headers"].

    EXPECTED helper signature:
        helpers["map_horizontal_headers"](worksheet) -> Dict[label, column_index]

    RETURNS:
        { "Mass flow [kg/h]": 12, "Fluid inlet temperature [°C]": 3, ... }
    """
    if helpers is None:
        return {}

    func = helpers.get("map_horizontal_headers")
    if func is None:
        return {}

    # Excel_io helper must return a dict {label: column}
    return header_text_columns(ws)

def resolve_target_row(ws, system_state: str, op_point: str) -> int | None:
    """
    Dynamic row detection (Option 2).
    Finds the row where:
        Column A == system_state
        Column B == op_point
    This works for ANY template structure as long as it stores
    state in column A and operating point in column B.
    """
    for r in range(1, ws.max_row + 1):
        state_val = ws.cell(r, 1).value
        op_val = ws.cell(r, 2).value

        if state_val == system_state and str(op_val).strip() == str(op_point).strip():
            return r

    return None

def is_valve(prefix: str) -> bool:
    """
    Check if the given prefix belongs to a standard valve type.
    Preserves original valve_populator functionality.
    """
    return prefix in {
        "BV", "CV", "RV", "PV", "SV", "VV", "PC", "TV"
    }


def is_feedback_valve(prefix: str) -> bool:
    """
    Check if the given prefix indicates a feedback-only valve.
    (OPV, OTV, OBV, OSV)
    These valves DO NOT get their template written.
    """
    return prefix in {
        "OPV", "OTV", "OBV", "OSV"
    }


# ======================================================================
# BLOCK B â€” Dynamic OperatingPoints Extractor (Valve)
# Fully dynamic, preserves 100% of original valve_populator functionality
# ======================================================================

def extract_valve_operating_points(
    component_obj: Dict[str, Any],
    parse_case_label
) -> Tuple[List[dict], Dict[Tuple[str, str], str], Dict[str, List[float]]]:
    """
    Extract all valve operating point data dynamically from GLX structure.
    
    Returns:
        rows:         list of dictionaries (one per operating point)
        index_map:    mapping (state, op_point) -> case_key
        stats:        dict containing lists for all measurable quantities:
                          temps, press_in, press_out, dens, mfs, vfs, dps
    This function:
        âœ… Preserves ALL original valve functionality
        âœ… Uses dynamic GLX structure (no hardcoded paths)
        âœ… Computes dp if missing (PressureDrop_bar)
        âœ… Routes through parse_case_label (unchanged)
    """

    cases = component_obj.get("cases", {}) or {}
    rows = []
    index_map: Dict[Tuple[str, str], str] = {}

    # Stats containers
    temps = []
    press_in = []
    press_out = []
    dens = []
    mfs = []
    vfs = []
    dps = []

    # ------------------------------------------------------------
    # Loop through each case dynamically
    # ------------------------------------------------------------
    for case_key, position_map in cases.items():

        # Extract BoL/EoL + OperatingPoint via existing helper
        state, op_point = parse_case_label(case_key)
        row = {"State": state, "OperatingPoint": op_point}

        # Look into all positions: Valve has only 1 flow path (Inlet/Outlet)
        for pos_name, pmap in (position_map or {}).items():
            if not isinstance(pmap, dict):
                continue

            for _, entry in pmap.items():
                sig = entry.get("signal")
                val = entry.get("value")

                if sig not in VALVE_RESULT_NAMES:
                    continue

                # Store into row
                row[sig] = val

                # Collect stats
                try:
                    if sig == "TemperatureInlet_C":
                        temps.append(float(val))
                    elif sig == "PressureInlet_bar":
                        press_in.append(float(val))
                    elif sig == "PressureOutlet_bar":
                        press_out.append(float(val))
                    elif sig == "DensityInlet_kgm3":
                        dens.append(float(val))
                    elif sig == "MassFlow_kgh":
                        mfs.append(float(val))
                    elif sig == "VolumeFlow_m3h":
                        vfs.append(float(val))
                    elif sig == "PressureDrop_bar":
                        dps.append(float(val))
                except:
                    pass

        # --------------------------------------------------------
        # dpâ€‘Fallback: If missing but inlet & outlet exist
        # --------------------------------------------------------
        if ("PressureDrop_bar" not in row and
            "PressureInlet_bar" in row and
            "PressureOutlet_bar" in row):
            try:
                row["PressureDrop_bar"] = (
                    float(row["PressureInlet_bar"]) -
                    float(row["PressureOutlet_bar"])
                )
                dps.append(row["PressureDrop_bar"])
            except:
                pass

        # Store row
        rows.append(row)
        index_map[(state, op_point)] = case_key

    # Stats package
    stats = {
        "temps": temps,
        "press_in": press_in,
        "press_out": press_out,
        "densities": dens,
        "massflows": mfs,
        "volflows": vfs,
        "dps": dps,
    }

    return rows, index_map, stats
	
# ======================================================================
# BLOCK C â€” Valve Statistics Aggregation
# Builds a structured statistics object for the valve, similar to HE stats.
# 100% functional parity with original valve logic.
# ======================================================================

class ValveStats:
    """
    Container for min/max statistics of all valve-related parameters,
    preserving all functionality from the original valve_populator.
    """

    def __init__(self):
        self.temps: List[float] = []
        self.press_in: List[float] = []     # bara â†’ will convert to barg on output
        self.press_out: List[float] = []    # bara
        self.densities: List[float] = []
        self.massflows: List[float] = []
        self.volflows: List[float] = []
        self.dps: List[float] = []          # bar (raw dp)

    # --- Computed properties -------------------------------------------
    @property
    def t_min(self): return min(self.temps) if self.temps else None
    @property
    def t_max(self): return max(self.temps) if self.temps else None

    @property
    def p_in_min_barg(self):
        if not self.press_in: return None
        return min([to_barg(p) for p in self.press_in])

    @property
    def p_in_max_barg(self):
        if not self.press_in: return None
        return max([to_barg(p) for p in self.press_in])

    @property
    def d_min(self): return min(self.densities) if self.densities else None
    @property
    def d_max(self): return max(self.densities) if self.densities else None

    @property
    def mf_min(self): return min(self.massflows) if self.massflows else None
    @property
    def mf_max(self): return max(self.massflows) if self.massflows else None

    @property
    def vf_min(self): return min(self.volflows) if self.volflows else None
    @property
    def vf_max(self): return max(self.volflows) if self.volflows else None

    @property
    def dp_max_mbar(self):
        """Convert bar â†’ mbar for output."""
        if not self.dps: return None
        return max(self.dps) * 1000.0


# ======================================================================
# BLOCK C FUNCTION â€” Build Stats From Extracted OP Data
# ======================================================================

def compute_valve_statistics(stats_dict: Dict[str, List[float]]) -> ValveStats:
    """
    Take the raw statistical lists produced by extract_valve_operating_points()
    and convert them into a ValveStats object with computed min/max values.
    Fully dynamic, template-independent, identical functionality.
    """

    stats = ValveStats()

    # Raw lists from Block B:
    temps      = stats_dict.get("temps", [])
    press_in   = stats_dict.get("press_in", [])
    press_out  = stats_dict.get("press_out", [])
    dens       = stats_dict.get("densities", [])
    massflows  = stats_dict.get("massflows", [])
    volflows   = stats_dict.get("volflows", [])
    dps_raw    = stats_dict.get("dps", [])

    # Copy into object lists (no transformation here)
    stats.temps      = temps.copy()
    stats.press_in   = press_in.copy()
    stats.press_out  = press_out.copy()
    stats.densities  = dens.copy()
    stats.massflows  = massflows.copy()
    stats.volflows   = volflows.copy()
    stats.dps        = dps_raw.copy()

    return stats
	
# ======================================================================
# BLOCK D â€” Dynamic Triple Builder for Valve GeneralInformation Page
# Builds template-driven (label, value) tuples from ValveStats + Meta
# ======================================================================

def build_valve_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    valve_stats: ValveStats,
    project: str,
    pid_revision: str,
    pid_number: str,
    fluid_name_map: Dict[str, str] | None,
    fluid_info_by_component_and_case: Dict[str, Dict[str, Any]] | None,
    position_feedback: bool
) -> List[Tuple[str, Any]]:
    """
    Creates the list of (label, value) pairs needed for the
    GeneralInformation sheet of valve templates.

    This block dynamically builds the semantic content.
    Block E/G will write these values into the template.
    """

    triples: List[Tuple[str, Any]] = []

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "") or meta.get("component", "")
    prefix = valve_prefix(meta, comp_long)

    # ------------------------------------------------------------
    # Project / Revision / Component Identity
    # ------------------------------------------------------------
    triples.append(("Project", project))
    triples.append(("P&ID Revision", pid_revision))
    triples.append(("P&ID Number", pid_number))

    # ------------------------------------------------------------
    # Fluid Name Resolution (fully preserved)
    # ------------------------------------------------------------
    fluid_name = "-"
    if fluid_name_map:
        for key, val in fluid_name_map.items():
            if comp_long in key:
                fluid_name = val
                break
    triples.append(("Fluid", fluid_name))

    # ------------------------------------------------------------
    # Fluid Composition (preserved original logic)
    # ------------------------------------------------------------
    composition = ""
    comp_info = (fluid_info_by_component_and_case or {}).get(comp_long, {})

    # Prefer case with "100" in name
    for ck, entry in comp_info.items():
        if "100" in ck and entry.get("composition"):
            composition = entry.get("composition")
            break

    # Fallback: any composition
    if not composition:
        for entry in comp_info.values():
            if entry.get("composition"):
                composition = entry.get("composition")
                break

    triples.append(("Fluid composition", composition or (fluid_name + ": 100")))

    # ------------------------------------------------------------
    # Temperatures
    # ------------------------------------------------------------
    if valve_stats.temps:
        triples.append(("Fluid inlet min temperature", valve_stats.t_min))
        triples.append(("Fluid inlet max temperature", valve_stats.t_max))

    # ------------------------------------------------------------
    # Pressures (bara â†’ barg)
    # ------------------------------------------------------------
    if valve_stats.press_in:
        triples.append(("Fluid inlet min pressure", valve_stats.p_in_min_barg))
        triples.append(("Fluid inlet max pressure", valve_stats.p_in_max_barg))

    # ------------------------------------------------------------
    # Density
    # ------------------------------------------------------------
    if valve_stats.densities:
        triples.append(("Fluid min density", valve_stats.d_min))
        triples.append(("Fluid max density", valve_stats.d_max))

    # ------------------------------------------------------------
    # Mass flow
    # ------------------------------------------------------------
    if valve_stats.massflows:
        triples.append(("Fluid min mass flow", valve_stats.mf_min))
        triples.append(("Fluid max mass flow", valve_stats.mf_max))

    # ------------------------------------------------------------
    # Volume flow
    # ------------------------------------------------------------
    if valve_stats.volflows:
        triples.append(("Fluid min volume flow", valve_stats.vf_min))
        triples.append(("Fluid max volume flow", valve_stats.vf_max))

    # ------------------------------------------------------------
    # Pressure drop
    # ------------------------------------------------------------
    if valve_stats.dp_max_mbar is not None:
        triples.append(("Fluid max pressure drop", valve_stats.dp_max_mbar))

    # ------------------------------------------------------------
    # Position Feedback (must preserve original behavior)
    # ------------------------------------------------------------
    triples.append(("Position Feedback", position_feedback_text(position_feedback)))

    # ------------------------------------------------------------
    # Designation (unchanged logic)
    # ------------------------------------------------------------
    triples.append(("Designation", f"{fluid_name} {prefix}"))

    return triples
	
# ======================================================================
# BLOCK E â€” Dynamic OperatingPoints Writer (Valve)
# Writes all OP rows using excel_io header mapping, fully dynamic.
# ======================================================================

def write_valve_operating_points(
    ws,
    *,
    rows: List[dict],                # extracted OP rows from Block B
    index_map: Dict[Tuple[str,str], str],
    helpers,
):
    """
    Writes all valve operating point values into the OperatingPoints sheet.

    Requirements:
        âœ… NO fixed columns
        âœ… NO fixed row numbers
        âœ… Uses excel_io helpers['map_horizontal_headers']
        âœ… Rows located dynamically via (State, OperatingPoint)
        âœ… Handles barg conversion automatically
        âœ… Preserves ALL original valve functionality

    'rows' structure (example):
        {
          "State": "BoL",
          "OperatingPoint": "10",
          "MassFlow_kgh": 200,
          "TemperatureInlet_C": 55,
          "PressureInlet_bar": 1.95,
          ...
        }
    """

    # ------------------------------------------------------------
    # 1. Dynamic column mapping from template header row
    # ------------------------------------------------------------
    header_map = get_header_map_for_sheet(ws, helpers)

    # ------------------------------------------------------------
    # 2. Write each OP row into template
    # ------------------------------------------------------------
    for entry in rows:
        state = entry["State"]
        op    = entry["OperatingPoint"]

        # Find template row dynamically â†’ Option 2 logic
        row_index = resolve_target_row(ws, state, op)
        if row_index is None:
            # this operating point does not exist in template
            continue

        # Iterate through the GLX signals in the row
        for sig, value in entry.items():
            # skip non-GLX fields
            if sig in ("State", "OperatingPoint"):
                continue

            # Find the template-label mapped to this GLX-signal
            if sig not in VALVE_RESULT_TO_LABEL:
                continue

            label = VALVE_RESULT_TO_LABEL[sig]

            # Only write if template contains this header
            if label not in header_map:
                continue

            col_index = header_map[label]

            # Convert absolute â†’ barg where applicable
            if sig in ("PressureInlet_bar", "PressureOutlet_bar"):
                value = gauge_if_absolute(sig, value)

            # Write into template cell
            ws.cell(row=row_index, column=col_index).value = value

    # Finished writing OP rows
    return
	
# ======================================================================
# BLOCK F â€” Dynamic GeneralInformation Triple Builder (Valve)
# Builds semantic (label, value) pairs. No template logic here.
# All writing happens in BLOCK G.
# ======================================================================

def build_valve_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    valve_stats: ValveStats,
    project: str,
    pid_revision: str,
    pid_number: str,
    fluid_name_map: Dict[str, str] | None,
    fluid_info_by_component_and_case: Dict[str, Dict[str, Any]] | None,
    position_feedback: bool
) -> List[Tuple[str, Any]]:

    triples: List[Tuple[str, Any]] = []

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "") or meta.get("component", "")
    prefix = valve_prefix(meta, comp_long)

    # ------------------------------------------------------------
    # 1) Project / Identity (unchanged functionality)
    # ------------------------------------------------------------
    triples.append(("Project", project))
    triples.append(("P&ID Revision", pid_revision))
    triples.append(("P&ID Number", pid_number))

    # ------------------------------------------------------------
    # 2) Fluid Name (identisch zu ursprÃ¼nglicher Logik)
    # ------------------------------------------------------------
    fluid_name = "-"
    if fluid_name_map:
        for key, val in fluid_name_map.items():
            # Falls Komponentennamen matchen â†’ Fluid zuordnen
            if comp_long in key:
                fluid_name = val
                break

    triples.append(("Fluid", fluid_name))

    # ------------------------------------------------------------
    # 3) Fluid composition (bestehende FunktionalitÃ¤t 1:1 Ã¼bernommen)
    # ------------------------------------------------------------
    composition = ""
    comp_info = (fluid_info_by_component_and_case or {}).get(comp_long, {})

    # prefer Case with '100' in name
    for ck, entry in comp_info.items():
        if "100" in ck and entry.get("composition"):
            composition = entry["composition"]
            break

    # fallback
    if not composition:
        for entry in comp_info.values():
            if entry.get("composition"):
                composition = entry["composition"]
                break

    if not composition:
        composition = f"{fluid_name}: 100"

    triples.append(("Fluid composition", composition))

    # ------------------------------------------------------------
    # 4) Temperatures
    # ------------------------------------------------------------
    if valve_stats.temps:
        triples.append(("Fluid inlet min temperature", valve_stats.t_min))
        triples.append(("Fluid inlet max temperature", valve_stats.t_max))

    # ------------------------------------------------------------
    # 5) Pressure (bara â†’ barg)
    # ------------------------------------------------------------
    if valve_stats.press_in:
        triples.append(("Fluid inlet min pressure", valve_stats.p_in_min_barg))
        triples.append(("Fluid inlet max pressure", valve_stats.p_in_max_barg))

    # ------------------------------------------------------------
    # 6) Density
    # ------------------------------------------------------------
    if valve_stats.densities:
        triples.append(("Fluid min density", valve_stats.d_min))
        triples.append(("Fluid max density", valve_stats.d_max))

    # ------------------------------------------------------------
    # 7) Mass flow
    # ------------------------------------------------------------
    if valve_stats.massflows:
        triples.append(("Fluid min mass flow", valve_stats.mf_min))
        triples.append(("Fluid max mass flow", valve_stats.mf_max))

    # ------------------------------------------------------------
    # 8) Volume flow
    # ------------------------------------------------------------
    if valve_stats.volflows:
        triples.append(("Fluid min volume flow", valve_stats.vf_min))
        triples.append(("Fluid max volume flow", valve_stats.vf_max))

    # ------------------------------------------------------------
    # 9) Pressure drop (bar â†’ mbar)
    # ------------------------------------------------------------
    if valve_stats.dp_max_mbar is not None:
        triples.append(("Fluid max pressure drop", valve_stats.dp_max_mbar))

    # ------------------------------------------------------------
    # 10) Position Feedback (OPV / OTV / OBV / OSV)
    # ------------------------------------------------------------
    triples.append(("Position Feedback", position_feedback_text(position_feedback)))

    # ------------------------------------------------------------
    # 11) Designation (unchanged behaviour)
    # ------------------------------------------------------------
    triples.append(("Designation", f"{fluid_name} {prefix}"))

    return triples
	
# ======================================================================
# BLOCK G â€” Dynamic GeneralInformation Writer (Valve)
# Writes (label, value) triples into the GeneralInformation sheet
# using dynamic template header mapping (excel_io helpers).
# ======================================================================

def write_valve_general_information(
    ws_info,
    triples: List[Tuple[str, Any]],
    helpers
):
    """
    Writes general information for a valve into the GeneralInformation sheet.

    Template rules:
      â€¢ Writes only fields that appear in the actual template
      â€¢ Resolves template row from excel_io header mapping
      â€¢ Always writes into column 2 (value column)
      â€¢ No hardcoding of row numbers or ordering
    """

    # ------------------------------------------------------------
    # 1) Dynamic header mapping for GeneralInformation sheet
    # ------------------------------------------------------------
    header_map = label_rows(ws_info)

    if not header_map:
        # If template has no recognized headers, nothing can be written
        return

    # ------------------------------------------------------------
    # 2) Write each provided triple into its matching template row
    # ------------------------------------------------------------
    for label, value in triples:
        label = norm_label(label)          # label_rows() keys are normalised
        if label not in header_map:
            # Template does not define this field â†’ skip
            continue

        row_index = header_map[label]

        # Always write into column 2 per HE/Valve template convention
        ws_info.cell(row=row_index, column=2).value = value

    # Finished GeneralInformation write
    return
	
# ======================================================================
# BLOCK H â€” Main Orchestrator (populate_valve)
# Combines Blocks Aâ€“G into a complete dynamic valve populator pipeline.
# ======================================================================

def populate_valve(
    *,
    wb,
    component_obj: Dict[str, Any],
    project: str,
    pid_revision: str,
    pid_number: str,
    helpers,
    var_to_label,
    diag=False,
    fluid_name_map=None,
    fluid_info_by_component_and_case=None,
    feedback_registry=None,
):
    """
    FINAL ENTRY POINT â€” fully dynamic, modular, no-hardcode valve populator.

    This orchestrator performs:

      1) Prefix detection & feedback handling (old logic preserved)
      2) Dynamic OP extraction (Block B)
      3) Valve statistics generation (Block C)
      4) Build GI triples (Block D)
      5) Write OperatingPoints sheet (Block E)
      6) Write GeneralInformation sheet (Block G)

    All template positions come from excel_io helpers.
    All data is 100% dynamic from GLX structure.
    """

    # ------------------------------------------------------------
    # 0. Identify component type (prefix)
    # ------------------------------------------------------------
    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "") or meta.get("component", "")
    prefix = valve_prefix(meta, comp_long)

    # ------------------------------------------------------------
    # 1. FEEDBACK VALVES â€” DO NOT WRITE TEMPLATE
    # ------------------------------------------------------------
    if is_feedback_valve(prefix):
        suffix = comp_long.split("_", 1)[1] if "_" in comp_long else None
        if suffix and feedback_registry is not None:
            # These mark main valves that have feedback signals
            feedback_registry[f"PV_{suffix}"] = True
            feedback_registry[f"TV_{suffix}"] = True
            feedback_registry[f"BV_{suffix}"] = True
        return  # No template writing

    # ------------------------------------------------------------
    # 2. NON-VALVES â€” Skip
    # ------------------------------------------------------------
    if not is_valve(prefix):
        return

    # ------------------------------------------------------------
    # 3. Check if template sheets exist
    # ------------------------------------------------------------
    if "OperatingPoints" not in wb.sheetnames:
        if diag:
            logger.warning("Template sheet 'OperatingPoints' missing.")
        return

    # GeneralInformation may have different names in older templates
    gi_sheet = None
    for name in ("GeneralInformation", "General", "Info"):
        if name in wb.sheetnames:
            gi_sheet = wb[name]
            break
    if gi_sheet is None:
        if diag:
            logger.warning("No GeneralInformation sheet found.")
        return

    ws_op = wb["OperatingPoints"]

    # ------------------------------------------------------------
    # 4. Extract operating points (Block B)
    # ------------------------------------------------------------
    rows, index_map, stats_raw = extract_valve_operating_points(
        component_obj,
        helpers["parse_case_label"]
    )

    # ------------------------------------------------------------
    # 5. Compute valve statistics (Block C)
    # ------------------------------------------------------------
    valve_stats = compute_valve_statistics(stats_raw)

    # ------------------------------------------------------------
    # 6. Determine if position feedback was detected earlier
    # ------------------------------------------------------------
    position_feedback = False
    if feedback_registry and comp_long in feedback_registry:
        position_feedback = True

    # ------------------------------------------------------------
    # 7. Build GI triples (Block D)
    # ------------------------------------------------------------
    gi_triples = build_valve_general_info_triples(
        component_obj=component_obj,
        valve_stats=valve_stats,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fluid_name_map=fluid_name_map,
        fluid_info_by_component_and_case=fluid_info_by_component_and_case,
        position_feedback=position_feedback,
    )

    # ------------------------------------------------------------
    # 8. Write OP sheet (Block E)
    # ------------------------------------------------------------
    write_valve_operating_points(
        ws_op,
        rows=rows,
        index_map=index_map,
        helpers=helpers,
    )

    # ------------------------------------------------------------
    # 9. Write GeneralInformation (Block G)
    # ------------------------------------------------------------
    write_valve_general_information(
        ws_info=gi_sheet,
        triples=gi_triples,
        helpers=helpers,
    )

    # An unresolved association is reported, not left to look like an answer.
    if not position_feedback and "position feedback" in label_rows(gi_sheet):
        ((helpers or {}).get("issues") or {}).setdefault("list", []).append(
            "unresolved|Position Feedback is written as 'unresolved': no source for the pairing "
            "of a valve with its feedback is decided (register D-WR-6)")

    # ------------------------------------------------------------
    # 10. Done
    # ------------------------------------------------------------
    if diag:
        logger.info("Finished: %s", comp_long)

    return
