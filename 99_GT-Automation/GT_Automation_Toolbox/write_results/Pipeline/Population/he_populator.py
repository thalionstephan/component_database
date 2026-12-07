# ======================================================================
# BLOCK A â€” FINAL DYNAMIC HE-POPULATOR
# Base Imports, Constants, Helper Definitions
# ======================================================================

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

# Import configuration (boiling tables, offsets, fluid codes, etc.)
from write_results.Pipeline.Population.sheet_helpers import (canonical_columns, header_key, header_text_columns, label_rows, norm_label)
from write_results.Pipeline.Population.pressure import to_bara, to_barg
from write_results.Pipeline.config import (
    BOILING_TABLE_WATER,
    BOILING_TABLE_METHANOL,
    WORST_CASE_TEMP_OFFSET,
    WORST_CASE_PRESSURE_OFFSET,
    FLUID_CODE_MAP,
    PROJECT,
    PID_REVISION,
    PID_NUMBER,
    GLX_FILE_BoL,
    GLX_FILE_EoL,
)

# ======================================================================
# BASIC HELPER FUNCTIONS (Used Globally)
# ======================================================================

def is_he_component(component_obj: Dict[str, Any]) -> bool:
    meta = component_obj.get("meta", {}) or {}

    name_short = str(meta.get("name_short", "")).upper()
    component_long = str(meta.get("component_long", "")).upper()

    return ("HE" in name_short) or ("HE" in component_long)


def interp_linear(table: Dict[float, float], p_abs: float) -> float:
    """
    Linearly interpolate boiling temperature from a pressureâ†¦temp table.
    Pressure is always abs (bar abs).
    """
    keys = sorted(table.keys())
    if not keys:
        return None

    # below lowest key
    if p_abs <= keys[0]:
        return table[keys[0]]

    # above highest key
    if p_abs >= keys[-1]:
        return table[keys[-1]]

    # interpolate
    for p1, p2 in zip(keys, keys[1:]):
        if p1 <= p_abs <= p2:
            t1 = table[p1]
            t2 = table[p2]
            # linear interpolation
            return t1 + (t2 - t1) * ((p_abs - p1) / (p2 - p1))

    # fallback (should never happen)
    return table[keys[-1]]


def detect_phase_transition(fluid: str, t_in: float, t_out: float, p_abs: float) -> Tuple[str, str]:
    """
    Detect evaporation/condensation transitions for Water/Methanol only.
    Returns:
        ("Yes", "liquid-gaseous") or
        ("Yes", "gaseous-liquid") or
        ("No", "n/a")
    """
    fluid_l = fluid.lower()
    if fluid_l not in ("water", "methanol"):
        return ("No", "n/a")

    table = BOILING_TABLE_WATER if fluid_l == "water" else BOILING_TABLE_METHANOL
    t_boil = interp_linear(table, p_abs)

    if t_boil is None:
        return ("No", "n/a")

    # evaporation
    if t_in < t_boil < t_out:
        return ("Yes", "liquid-gaseous")

    # condensation
    if t_out < t_boil < t_in:
        return ("Yes", "gaseous-liquid")

    return ("No", "n/a")


def find_row_by_state_and_op(ws, system_state: str, op: str) -> int | None:
    """
    Template-dynamic row-finder. Option 2:
    Search entire sheet for the row where column A = state and column B = op.
    """
    for r in range(1, ws.max_row + 1):
        s = ws.cell(r, 1).value
        o = ws.cell(r, 2).value
        if s == system_state and str(o).strip() == str(op).strip():
            return r
    return None


# ======================================================================
# END OF BLOCK A
# Next: BLOCK B (Dynamic Header Mapping Interfaces)
# ======================================================================

# ======================================================================
# BLOCK B â€” Dynamic Header Mapping Interfaces
# Uses excel_io mapping helpers to map template headers to column indices
# ======================================================================

def get_header_map_for_sheet(ws, helpers) -> Dict[str, int]:
    """
    Wraps helpers['map_horizontal_headers'] for this worksheet.

    The helper function from excel_io is expected to:
      â†’ scan the header row of the given worksheet
      â†’ return:  { "Header Name": column_index, ... }

    This wrapper ensures:
      â†’ consistent type handling
      â†’ graceful fallback if helper missing
    """
    if helpers and "map_horizontal_headers" in helpers:
        return header_text_columns(ws)
    return {}  # fallback (should not happen in proper orchestrator usage)


def resolve_target_column(header_map: Dict[str, int], label: str) -> int | None:
    """
    Given a dynamic template header map and a logical label,
    return the column index inside Excel.
    If the label is not found, return None.
    """
    return header_map.get(label)


def resolve_target_row(ws, system_state: str, operating_point: str) -> int | None:
    """
    Template-driven row finder (Option 2):
    Find the row where:
        column A == system_state (e.g. "BoL", "EoL")
        column B == operating_point (e.g. "10", "20")
    """
    for r in range(1, ws.max_row + 1):
        s = ws.cell(r, 1).value
        op = ws.cell(r, 2).value
        if s == system_state and str(op).strip() == str(operating_point).strip():
            return r
    return None


# ======================================================================
# EXPLANATION:
# - Your HE-populator will NEVER scan template headers again.
# - excel_io provides: helpers["map_horizontal_headers"]
# - Block B simply wraps those helpers so all later blocks
#   only call these wrappers and remain fully dynamic.
#
# Next: BLOCK C (OperatingPoints Data Extraction / Hot + Cold)
# ======================================================================

# ======================================================================
# BLOCK C â€” Extract OperatingPoints (Hot + Cold), Fully Dynamic
# ======================================================================

def extract_op_data(component_obj: Dict[str, Any]) -> Tuple[List[dict], List[dict]]:
    """
    Extract dynamic operating points from the GLX structure.
    Returns:
        hot_ops:  List[dict]
        cold_ops: List[dict]

    Each entry is guaranteed to contain:
      - System state
      - Operating point
      - All measurable quantities from GLX (inlet/outlet T, p, density, cp, massflow)
      - Pressure drop computed dynamically
    """

    hot_rows = []
    cold_rows = []

    cases = component_obj.get("cases", {}) or {}

    for case_key, case_data in cases.items():

        # ------------------------------------------------------------
        # 1. Dynamische Erkennung von (Systemzustand, OperatingPoint)
        # ------------------------------------------------------------
        if "_" in case_key:
            system_state, op_point = case_key.split("_", 1)
        else:
            system_state, op_point = case_key, ""

        # ------------------------------------------------------------
        # 2. Extraktion Hot-Side
        # ------------------------------------------------------------
        hi = case_data.get("Hot-Inlet", {})
        ho = case_data.get("Hot-Outlet", {})
        h  = case_data.get("Hot", {})

        # Each Hot row is a dict (template-independent)
        hot_entry = {
            "System state": system_state,
            "Operating point": op_point,
            "Temperature inlet [°C]": hi.get("temperature", {}).get("value"),
            "Temperature outlet [°C]": ho.get("temperature", {}).get("value"),
            "Heat [W]": h.get("heat", {}).get("value"),
            "Pressure inlet [barg]": to_barg(hi.get("pressure", {}).get("value")),
            "Pressure outlet [barg]": to_barg(ho.get("pressure", {}).get("value")),
            "Density inlet [kg/m3]": hi.get("density", {}).get("value"),
            "cp inlet [J/(kgK)]": hi.get("specific_heat", {}).get("value"),
            "Mass flow [kg/h]": h.get("mass", {}).get("value"),
        }

        # dp (Hot)
        pi = hot_entry["Pressure inlet [barg]"]
        po = hot_entry["Pressure outlet [barg]"]
        hot_entry["Pressure drop [bar]"] = (pi - po) if (pi is not None and po is not None) else None

        hot_rows.append(hot_entry)

        # ------------------------------------------------------------
        # 3. Extraktion Cold-Side
        # ------------------------------------------------------------
        ci = case_data.get("Cold-Inlet", {})
        co = case_data.get("Cold-Outlet", {})
        c  = case_data.get("Cold", {})

        cold_entry = {
            "System state": system_state,
            "Operating point": op_point,
            "Temperature inlet [°C]": ci.get("temperature", {}).get("value"),
            "Temperature outlet [°C]": co.get("temperature", {}).get("value"),
            "Heat [W]": c.get("heat", {}).get("value"),
            "Pressure inlet [barg]": to_barg(ci.get("pressure", {}).get("value")),
            "Pressure outlet [barg]": to_barg(co.get("pressure", {}).get("value")),
            "Density inlet [kg/m3]": ci.get("density", {}).get("value"),
            "cp inlet [J/(kgK)]": ci.get("specific_heat", {}).get("value"),
            "Mass flow [kg/h]": c.get("mass", {}).get("value"),
        }

        # dp (Cold)
        pi = cold_entry["Pressure inlet [barg]"]
        po = cold_entry["Pressure outlet [barg]"]
        cold_entry["Pressure drop [bar]"] = (pi - po) if (pi is not None and po is not None) else None

        cold_rows.append(cold_entry)

    return hot_rows, cold_rows


# ======================================================================
# END OF BLOCK C
# Next: BLOCK D (Statistical Aggregation + GeneralInfo Data Extraction)
# ======================================================================

# ======================================================================
# BLOCK D â€” Statistical Aggregation & GeneralInformation Data Extraction
# ======================================================================

class HEFluidStats:
    """
    Clean container for Hot/Cold data statistics.
    Everything needed for GeneralInformation page.
    """

    def __init__(self, fluid_name: str):
        # Identifikation
        self.fluid_name = fluid_name

        # Temperature (°C)
        self.t_in_vals: List[float] = []

        # Pressure (barg)
        self.p_in_vals: List[float] = []

        # Density (kg/m3)
        self.density_vals: List[float] = []

        # Massflow (kg/h)
        self.massflow_vals: List[float] = []

        # Pressure drop (mbar!)
        self.dp_vals_mbar: List[float] = []

        # Phase Transition
        self.phase_transition = ("No", "n/a")  # (Yes/No, aggregate-state)

        # Worstâ€‘case results
        self.wc_t_min = None
        self.wc_t_max = None
        self.wc_p_min = None
        self.wc_p_max = None

    # ------------- Computed properties --------------------------------

    @property
    def t_min(self):
        return min(self.t_in_vals) if self.t_in_vals else None

    @property
    def t_max(self):
        return max(self.t_in_vals) if self.t_in_vals else None

    @property
    def p_min(self):
        return min(self.p_in_vals) if self.p_in_vals else None

    @property
    def p_max(self):
        return max(self.p_in_vals) if self.p_in_vals else None

    @property
    def d_min(self):
        return min(self.density_vals) if self.density_vals else None

    @property
    def d_max(self):
        return max(self.density_vals) if self.density_vals else None

    @property
    def mf_min(self):
        return min(self.massflow_vals) if self.massflow_vals else None

    @property
    def mf_max(self):
        return max(self.massflow_vals) if self.massflow_vals else None

    @property
    def dp_max(self):
        return max(self.dp_vals_mbar) if self.dp_vals_mbar else None


# ----------------------------------------------------------------------
# Create statistics for Hot and Cold sides
# ----------------------------------------------------------------------

def compute_he_statistics(
    hot_rows: List[dict],
    cold_rows: List[dict],
    fluid_hot_name: str,
    fluid_cold_name: str
) -> Tuple[HEFluidStats, HEFluidStats]:
    """
    Build statistical HE results for GeneralInformation page.
    """

    hot_stats = HEFluidStats(fluid_hot_name)
    cold_stats = HEFluidStats(fluid_cold_name)

    # -----------------------------
    # Populate HOT side stats
    # -----------------------------
    for row in hot_rows:
        t = row.get("Temperature inlet [°C]")
        if t is not None:
            hot_stats.t_in_vals.append(t)

        p = row.get("Pressure inlet [barg]")
        if p is not None:
            hot_stats.p_in_vals.append(p)

        rho = row.get("Density inlet [kg/m3]")
        if rho is not None:
            hot_stats.density_vals.append(rho)

        mf = row.get("Mass flow [kg/h]")
        if mf is not None:
            hot_stats.massflow_vals.append(mf)

        dp = row.get("Pressure drop [bar]")
        if dp is not None:
            hot_stats.dp_vals_mbar.append(dp * 1000.0)

    # -----------------------------
    # Populate COLD side stats
    # -----------------------------
    for row in cold_rows:
        t = row.get("Temperature inlet [°C]")
        if t is not None:
            cold_stats.t_in_vals.append(t)

        p = row.get("Pressure inlet [barg]")
        if p is not None:
            cold_stats.p_in_vals.append(p)

        rho = row.get("Density inlet [kg/m3]")
        if rho is not None:
            cold_stats.density_vals.append(rho)

        mf = row.get("Mass flow [kg/h]")
        if mf is not None:
            cold_stats.massflow_vals.append(mf)

        dp = row.get("Pressure drop [bar]")
        if dp is not None:
            cold_stats.dp_vals_mbar.append(dp * 1000.0)

    # ---------------------------------------------------------------
    # Phase Transition (Hot + Cold) â€” using min/max and max pressure
    # ---------------------------------------------------------------
    if hot_stats.t_in_vals and hot_stats.p_in_vals:
        t_min = hot_stats.t_min
        t_max = hot_stats.t_max
        p_abs = max(to_bara(p) for p in hot_stats.p_in_vals)
        hot_stats.phase_transition = detect_phase_transition(
            hot_stats.fluid_name, t_min, t_max, p_abs
        )

    if cold_stats.t_in_vals and cold_stats.p_in_vals:
        t_min = cold_stats.t_min
        t_max = cold_stats.t_max
        p_abs = max(to_bara(p) for p in cold_stats.p_in_vals)
        cold_stats.phase_transition = detect_phase_transition(
            cold_stats.fluid_name, t_min, t_max, p_abs
        )

    # ---------------------------------------------------------------
    # Worstâ€‘Case values (Â±30°C, Â±3 bar)
    # ---------------------------------------------------------------

    # HOT
    if hot_stats.t_in_vals:
        hot_stats.wc_t_min = hot_stats.t_min - WORST_CASE_TEMP_OFFSET
        hot_stats.wc_t_max = hot_stats.t_max + WORST_CASE_TEMP_OFFSET
    if hot_stats.p_in_vals:
        hot_stats.wc_p_min = hot_stats.p_min - WORST_CASE_PRESSURE_OFFSET
        hot_stats.wc_p_max = hot_stats.p_max + WORST_CASE_PRESSURE_OFFSET

    # COLD
    if cold_stats.t_in_vals:
        cold_stats.wc_t_min = cold_stats.t_min - WORST_CASE_TEMP_OFFSET
        cold_stats.wc_t_max = cold_stats.t_max + WORST_CASE_TEMP_OFFSET
    if cold_stats.p_in_vals:
        cold_stats.wc_p_min = cold_stats.p_min - WORST_CASE_PRESSURE_OFFSET
        cold_stats.wc_p_max = cold_stats.p_max + WORST_CASE_PRESSURE_OFFSET

    return hot_stats, cold_stats


# ======================================================================
# END OF BLOCK D
# Next: BLOCK E (OperatingPoints Writer Hot/Cold, fully dynamic)
# ======================================================================

# ======================================================================
# BLOCK E â€” Dynamic OperatingPoints Writer (Hot + Cold)
# Template-driven Writer using excel_io header mapping
# ======================================================================

def _report_unfilled_same_quantity(ws, rows, helpers):
    """A header that names a quantity the HE writes but whose text differs from the one the
    populator writes under (`cp inlet [W/(mK)]` against `cp inlet [J/(kgK)]`) gets no value;
    that is reported instead of left silent (WP-2b: the unit has to fit before a value is
    written, and a conductivity unit is not a specific heat)."""
    if not rows:
        return
    written = {header_key(k): k for k in rows[0] if k not in ("System state", "Operating point")}
    sink = (helpers or {}).get("issues") or {}
    for text in header_text_columns(ws):
        if text not in rows[0] and header_key(text) in written:
            sink.setdefault("list", []).append(
                f"unit|'{text}' names the quantity the heat exchanger writes as "
                f"'{written[header_key(text)]}' but its unit differs; no value is written")


def write_operating_points(
    ws_hot,
    ws_cold,
    hot_rows: List[dict],
    cold_rows: List[dict],
    helpers
):
    """
    Writes all dynamic operating point data for HotSide and ColdSide.
    Requirements:
      â€¢ NO static columns (all from template via helpers)
      â€¢ NO assumptions about header names other than taken from template
      â€¢ NO assumptions about row order (Option 2 dynamic row detection)

    hot_rows / cold_rows come directly from BLOCK C.
    """

    # ------------------------------------------------------------
    # 1. Header mapping via excel_io helpers
    # ------------------------------------------------------------
    map_hot = get_header_map_for_sheet(ws_hot, helpers)
    map_cold = get_header_map_for_sheet(ws_cold, helpers)

    _report_unfilled_same_quantity(ws_hot, hot_rows, helpers)
    _report_unfilled_same_quantity(ws_cold, cold_rows, helpers)

    # ------------------------------------------------------------
    # 2. Write HOT-SIDE operating points
    # ------------------------------------------------------------
    for entry in hot_rows:
        system_state = entry["System state"]
        op_point     = entry["Operating point"]

        row_index = resolve_target_row(ws_hot, system_state, op_point)
        if row_index is None:
            # Skip: template does not define such row
            continue

        # Write all OP fields dynamically
        for label, value in entry.items():
            if label in map_hot:
                col = map_hot[label]
                ws_hot.cell(row=row_index, column=col).value = value

    # ------------------------------------------------------------
    # 3. Write COLD-SIDE operating points
    # ------------------------------------------------------------
    for entry in cold_rows:
        system_state = entry["System state"]
        op_point     = entry["Operating point"]

        row_index = resolve_target_row(ws_cold, system_state, op_point)
        if row_index is None:
            continue

        for label, value in entry.items():
            if label in map_cold:
                col = map_cold[label]
                ws_cold.cell(row=row_index, column=col).value = value

    # Finished â€” OP sheets fully written
    return
    
    # ======================================================================
# BLOCK F â€” Dynamic GeneralInformation Triple Builder
# Creates a dynamic, template-driven list of (label, value) pairs
# ======================================================================

def build_general_info_triples(
    component_obj: Dict[str, Any],
    hot_stats: HEFluidStats,
    cold_stats: HEFluidStats,
    fluid_hot_name: str,
    fluid_cold_name: str,
    project: str | None = None,
    pid_revision: str | None = None,
    pid_number: str | None = None,
) -> List[Tuple[str, Any]]:
    """
    Builds a dynamic list of (excel_label, value) required for the
    GeneralInformation sheet.

    IMPORTANT:
      â€¢ No static positions â€” only labels
      â€¢ Template decides if a label exists
      â€¢ Populator decides what value belongs to which label
      â€¢ Excel writing happens in Block G
    """

    triples = []

    meta = component_obj.get("meta", {}) or {}
    component_long = meta.get("component_long") or meta.get("component") or ""

    # ------------------------------------------------------------------
    # Project / Revision / Component Identity
    # ------------------------------------------------------------------
    triples.append(("Date of file creation", datetime.today().strftime("%Y-%m-%d")))
    # The identity of THIS run, like every other populator: the project, revision and
    # P&ID number the caller passed, and the files the results were read from. The config
    # constants are only the fallback for a caller that passes nothing (WP-2b: they used
    # to be written unconditionally, so a run for another project carried the settings
    # file's name, revision and result file).
    sources = meta.get("source_files") or ([meta["source_file"]] if meta.get("source_file") else [])
    files = [Path(str(f)).stem for f in sources] or [
        Path(str(f)).stem for f in (GLX_FILE_BoL, GLX_FILE_EoL) if f]
    triples.append(("Simulation file name", ", ".join(files)))
    triples.append(("Project", PROJECT if project is None else project))
    triples.append(("P&ID Revision", PID_REVISION if pid_revision is None else pid_revision))
    triples.append(("P&ID Number", component_long if pid_number is None else pid_number))
    triples.append(("Designation", f"Heat Exchanger – {fluid_hot_name}"))

    # ------------------------------------------------------------------
    # Fluid 1 (Hot)
    # ------------------------------------------------------------------
    triples.append(("Fluid 1", fluid_hot_name))
    # Composition cannot be extracted from GLX mixture here â†’ filled later if needed
    triples.append(("Fluid 1 composition", "-"))

    triples.append(("Fluid 1 min density", hot_stats.d_min))
    triples.append(("Fluid 1 max density", hot_stats.d_max))
    triples.append(("Fluid 1 phase transition", hot_stats.phase_transition[0]))
    triples.append(("Fluid 1 aggregate state", hot_stats.phase_transition[1]))
    triples.append(("Fluid 1 inlet min temperature", hot_stats.t_min))
    triples.append(("Fluid 1 inlet max temperature", hot_stats.t_max))
    triples.append(("Fluid 1 inlet min pressure", hot_stats.p_min))
    triples.append(("Fluid 1 inlet max pressure", hot_stats.p_max))
    triples.append(("Fluid 1 max pressure drop", hot_stats.dp_max))
    triples.append(("Fluid 1 min mass flow", hot_stats.mf_min))
    triples.append(("Fluid 1 max mass flow", hot_stats.mf_max))

    # Worst Case for Fluid 1
    triples.append(("Fluid 1 inlet min worst case temperature", hot_stats.wc_t_min))
    triples.append(("Fluid 1 inlet max worst case temperature", hot_stats.wc_t_max))
    triples.append(("Fluid 1 inlet min worst case pressure", hot_stats.wc_p_min))
    triples.append(("Fluid 1 inlet max worst case pressure", hot_stats.wc_p_max))

    # ------------------------------------------------------------------
    # Fluid 2 (Cold)
    # ------------------------------------------------------------------
    triples.append(("Fluid 2", fluid_cold_name))
    triples.append(("Fluid 2 composition", "-"))

    triples.append(("Fluid 2 min density", cold_stats.d_min))
    triples.append(("Fluid 2 max density", cold_stats.d_max))
    triples.append(("Fluid 2 phase transition", cold_stats.phase_transition[0]))
    triples.append(("Fluid 2 aggregate state", cold_stats.phase_transition[1]))
    triples.append(("Fluid 2 inlet min temperature", cold_stats.t_min))
    triples.append(("Fluid 2 inlet max temperature", cold_stats.t_max))
    triples.append(("Fluid 2 inlet min pressure", cold_stats.p_min))
    triples.append(("Fluid 2 inlet max pressure", cold_stats.p_max))
    triples.append(("Fluid 2 max pressure drop", cold_stats.dp_max))
    triples.append(("Fluid 2 min mass flow", cold_stats.mf_min))
    triples.append(("Fluid 2 max mass flow", cold_stats.mf_max))

    # Worst Case for Fluid 2
    triples.append(("Fluid 2 inlet min worst case temperature", cold_stats.wc_t_min))
    triples.append(("Fluid 2 inlet max worst case temperature", cold_stats.wc_t_max))
    triples.append(("Fluid 2 inlet min worst case pressure", cold_stats.wc_p_min))
    triples.append(("Fluid 2 inlet max worst case pressure", cold_stats.wc_p_max))

    # Done
    return triples


# ======================================================================
# BLOCK G â€” Dynamic GeneralInformation Writer
# Writes (label, value) triples into the GeneralInformation sheet
# using template header mapping from excel_io.
# ======================================================================

def write_general_information(
    ws_info,
    triples: List[Tuple[str, Any]],
    helpers
):
    """
    Writes all GeneralInformation values using:
      - dynamic triples from Block F
      - dynamic header-column map from excel_io helpers

    IMPORTANT:
      â€¢ No hardcoded cell positions
      â€¢ Only writes fields that exist in the template
      â€¢ Column ALWAYS = 2 (as defined in HE.xlsx)
      â€¢ Row number comes from template header mapping
    """

    # ------------------------------------------------------------
    # Dynamic column/row header mapping for the GI sheet
    # ------------------------------------------------------------
    header_map = label_rows(ws_info)

    # ------------------------------------------------------------
    # Write values
    # ------------------------------------------------------------
    for label, value in triples:
        label = norm_label(label)          # label_rows() keys are normalised
        if label not in header_map:
            # Template does not contain this field â†’ skip silently
            continue

        row_index = header_map[label]
        ws_info.cell(row=row_index, column=2).value = value

    # Done; GI sheet is now dynamically populated
    return


# ======================================================================
# BLOCK H â€” Main Orchestrator (populate_he)
# Combines all blocks A–G into one final dynamic HE-population pipeline.
# ======================================================================

def populate_he(
    wb,
    component_obj: Dict[str, Any],
    *,
    helpers=None,
    var_to_label=None,
    diag=False,
    project=None,
    pid_revision=None,
    pid_number=None,
):
    """
    FINAL ENTRY POINT.

    This orchestrator performs the 4 key stages of HE-population:

    1. Extract OperatingPoints (Hot & Cold)       â†’ Block C
    2. Build Statistics (min/max, phase, wc)      â†’ Block D
    3. Build GeneralInformation triples           â†’ Block F
    4. Write OperatingPoints & GeneralInformation â†’ Block E + Block G

    Everything is 100% template-driven, using excel_io helpers.
    """

    # ------------------------------------------------------------
    # 0. Resolve worksheet objects
    # ------------------------------------------------------------
    if "OperatingPoints-HotSide" not in wb.sheetnames or \
       "OperatingPoints-ColdSide" not in wb.sheetnames or \
       "GeneralInformation" not in wb.sheetnames:
        raise RuntimeError("HE Template does not contain required sheets.")

    ws_hot  = wb["OperatingPoints-HotSide"]
    ws_cold = wb["OperatingPoints-ColdSide"]
    ws_info = wb["GeneralInformation"]

    # ------------------------------------------------------------
    # 1. Determine fluids (Fluid 1 = Hot, Fluid 2 = Cold)
    # ------------------------------------------------------------
    species = next(iter(component_obj["cases"].values())).get("species", {})

    # Extract first species key from Hot_Mixture and Cold_Mixture
    hot_key  = list(species.get("Hot_Mixture", {}).keys())[0]
    cold_key = list(species.get("Cold_Mixture", {}).keys())[0]

    fluid_hot_name  = FLUID_CODE_MAP.get(hot_key, hot_key)
    fluid_cold_name = FLUID_CODE_MAP.get(cold_key, cold_key)

    # ------------------------------------------------------------
    # 2. Extract Operating Points (dynamic) â†’ Block C
    # ------------------------------------------------------------
    hot_rows, cold_rows = extract_op_data(component_obj)

    # ------------------------------------------------------------
    # 3. Compute HE statistics (min/max/phase/worst-case) â†’ Block D
    # ------------------------------------------------------------
    hot_stats, cold_stats = compute_he_statistics(
        hot_rows=hot_rows,
        cold_rows=cold_rows,
        fluid_hot_name=fluid_hot_name,
        fluid_cold_name=fluid_cold_name
    )

    # ------------------------------------------------------------
    # 4. Build GeneralInformation triples â†’ Block F
    # ------------------------------------------------------------
    gi_triples = build_general_info_triples(
        component_obj=component_obj,
        hot_stats=hot_stats,
        cold_stats=cold_stats,
        fluid_hot_name=fluid_hot_name,
        fluid_cold_name=fluid_cold_name,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
    )

    # ------------------------------------------------------------
    # 5. Write Operating Points â†’ Block E
    # ------------------------------------------------------------
    write_operating_points(
        ws_hot=ws_hot,
        ws_cold=ws_cold,
        hot_rows=hot_rows,
        cold_rows=cold_rows,
        helpers=helpers
    )

    # ------------------------------------------------------------
    # 6. Write GeneralInformation â†’ Block G
    # ------------------------------------------------------------
    write_general_information(
        ws_info=ws_info,
        triples=gi_triples,
        helpers=helpers
    )

    # ------------------------------------------------------------
    # 7. End
    # ------------------------------------------------------------
    if diag:
        logger.info("Finished: %s", component_obj.get('meta', {}).get('component_long'))
    return
