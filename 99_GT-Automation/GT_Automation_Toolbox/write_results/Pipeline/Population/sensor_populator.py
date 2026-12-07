# ======================================================================
# BLOCK A â€” Dynamic SENSOR Populator
# Base Imports, Sensor Type Definitions, Prefix Logic, Core Helpers
# ======================================================================

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

from write_results.Pipeline.Population.sheet_helpers import (canonical_columns, header_text_columns, label_rows, norm_label)
from write_results.Pipeline.Population.pressure import gauge_if_absolute, is_absolute_pressure, to_barg
from write_results.Pipeline.config import (
    PROJECT,
    PID_REVISION,
    PID_NUMBER,
)

# ======================================================================
# SUPPORTED SENSOR TYPES
# ======================================================================

SENSOR_RESULTS = {
    "FT": [
        "MassFlow_kgh",
        "PressureDrop_bar",
        "TemperatureInlet_C",
        "DensityInlet_kgm3",
        "PressureInlet_bar",
        "PressureOutlet_bar",
    ],
    "T": [
        "Temperature_C",
        "Density_kgm3",
        "MassFlow_kg/h",
        "Pressure_bar",
    ],
    "P": [
        "Pressure_bar",
        "Temperature_C",
        "Density_kgm3",
        "MassFlow_kg/h",
    ],
    "H": [
        "Humidity_%",
        "Pressure_bar",
        "Temperature_C",
        "Density_kgm3",
        "MassFlow_kg/h",
    ],
    "G": [
        "Mixture_H2_Mass%",
        "Mixture_Water(l)_Mass%",
        "Mixture_Water(g)_Mass%",
        "TemperatureIn_C",
        "PressureIn_bar",
        "DensityIn_kgm3",
    ],
    # placeholders (unchanged original behavior)
    "S": [],
    "B": [],
    "L": [],
}

# ======================================================================
# PREFIX EXTRACTION (unchanged, as requested)
# ======================================================================

def sensor_prefix(component_obj: Dict[str, Any]) -> str:
    """
    Extracts the sensor prefix from the long component name.

    Example:
        FT_201 â†’ FT
        T_05   â†’ T
        P_110  â†’ P
    """
    meta = component_obj.get("meta", {}) or {}

    # The component list's own type, when the orchestrator supplied it. The name
    # parse below is the fallback only: with the current naming
    # (<unit>_<sub-unit>_<type>_<number>) it yields the functional-unit code.
    component_type = str(meta.get("component_type") or "").strip().upper()
    if component_type:
        return component_type

    name = str(
        meta.get("component_long")
        or meta.get("name_short")
        or ""
    ).upper()

    if "_" in name:
        return name.split("_", 1)[0]
    return name   # fallback


# ======================================================================
# GENERIC HELPERS SHARED BY ALL SENSOR BLOCKS
# ======================================================================

def get_header_map_for_sheet(ws, helpers, labels=()) -> Dict[str, int]:
    """
    Wrapper for excel_io helper helpers["map_horizontal_headers"].
    Returns: {"Header Label": column_index, ...}
    """
    if helpers is None:
        return {}

    func = helpers.get("map_horizontal_headers")
    if func is None:
        return {}

    return canonical_columns(ws, helpers, labels)


def resolve_target_row(ws, state: str, op_point: str) -> int | None:
    """
    Locate row where:
        Column A = state
        Column B = op_point
    (Option 2 dynamic row detection)
    """
    for r in range(1, ws.max_row + 1):
        s_val = ws.cell(r, 1).value
        o_val = ws.cell(r, 2).value

        if s_val == state and str(o_val).strip() == str(op_point).strip():
            return r

    return None

# ======================================================================
# END OF BLOCK A
# Next: BLOCK B (Dynamic OperatingPoints Extractor for Sensors)
# ======================================================================

# ======================================================================
# BLOCK B â€” Dynamic OperatingPoints Extractor (Sensors)
# Extracts OP data for all supported sensor types (FT, T, P, H, G).
# 100% dynamic, no template dependencies.
# ======================================================================

def extract_sensor_operating_points(
    component_obj: Dict[str, Any],
    parse_case_label,
    sensor_type: str
) -> Tuple[List[dict], Dict[Tuple[str, str], str], Dict[str, List[float]]]:
    """
    Extracts all operating point data for a given sensor type.

    Returns:
        rows:      List[dict] â€” each representing a single OP row
        index_map: {(state, op_point): case_key}
        stats:     {
                      "temps": [...],
                      "press": [...],
                      "dens": [...],
                      "mflow": [...],
                      "dp": [...],
                   }

    Fully preserves original sensor_populator behavior:
        âœ” Signal filtering per sensor_type
        âœ” parse_case_label usage
        âœ” PressureDrop fallback calculation
        âœ” Dynamic aggregation of temperature, pressure, density, massflow, dp
    """

    valid_signals = SENSOR_RESULTS.get(sensor_type, [])
    cases = component_obj.get("cases", {}) or {}

    rows = []
    index_map: Dict[Tuple[str, str], str] = {}

    # stats collectors
    temps: List[float] = []
    press: List[float] = []
    dens: List[float] = []
    mflow: List[float] = []
    dp_vals: List[float] = []

    # ------------------------------------------------------------
    # Process each GLX case dynamically
    # ------------------------------------------------------------
    for case_key, posmap in cases.items():

        # (State, OperatingPoint)
        state, op_point = parse_case_label(case_key)
        row = {"State": state, "OperatingPoint": op_point}

        # Loop through all positions in this case
        for _, pmap in (posmap or {}).items():
            if not isinstance(pmap, dict):
                continue

            for _, entry in pmap.items():
                sig = entry.get("signal")
                val = entry.get("value")

                if sig not in valid_signals:
                    continue

                # assign into row
                row[sig] = val

                # collect stats (best-effort parsing)
                try:
                    # Temperature signals
                    if "Temp" in sig or "Temperature" in sig:
                        temps.append(float(val))

                    # Absolute pressure signals only: a pressure drop is not a pressure
                    # and must not enter the min/max inlet pressure.
                    if is_absolute_pressure(sig):
                        press.append(float(val))

                    # Density signals
                    if "Density" in sig:
                        dens.append(float(val))

                    # MassFlow_xxx signals
                    if "MassFlow" in sig or sig.startswith("MassFlow"):
                        mflow.append(float(val))

                    # PressureDrop
                    if "PressureDrop" in sig:
                        dp_vals.append(float(val))

                except Exception:
                    pass

        # --------------------------------------------------------
        # PressureDrop fallback logic
        # --------------------------------------------------------
        if ("PressureDrop_bar" not in row and
            "PressureInlet_bar" in row and
            "PressureOutlet_bar" in row):
            try:
                fallback_dp = float(row["PressureInlet_bar"]) - float(row["PressureOutlet_bar"])
                row["PressureDrop_bar"] = fallback_dp
                dp_vals.append(fallback_dp)
            except Exception:
                pass

        rows.append(row)
        index_map[(state, op_point)] = case_key

    # ------------------------------------------------------------
    # Build statistics dictionary for Block C
    # ------------------------------------------------------------
    stats_dict = {
        "temps": temps,
        "press": press,
        "dens": dens,
        "mflow": mflow,
        "dp": dp_vals,
    }

    return rows, index_map, stats_dict
	
# ======================================================================
# BLOCK C â€” Sensor Statistics Aggregation
# Produces a structured statistics container (SensorStats)
# for later GI triple building and writing.
# ======================================================================

class SensorStats:
    """
    Holds all statistical values extracted from the sensor OP table.
    Mirrors all functionality from original sensor_populator, but modular.
    """

    def __init__(self):
        self.temps: List[float] = []
        self.pressures: List[float] = []     # bar(abs)
        self.densities: List[float] = []
        self.massflows: List[float] = []
        self.pressure_drops_bar: List[float] = []  # bar raw DP

    # ---- Computed properties -----------------------------------------

    @property
    def t_min(self):
        return min(self.temps) if self.temps else None

    @property
    def t_max(self):
        return max(self.temps) if self.temps else None

    @property
    def p_min_barg(self):
        """Convert bar(abs) â†’ barg for min."""
        if not self.pressures:
            return None
        return min(to_barg(p) for p in self.pressures)

    @property
    def p_max_barg(self):
        """Convert bar(abs) â†’ barg for max."""
        if not self.pressures:
            return None
        return max(to_barg(p) for p in self.pressures)

    @property
    def d_min(self):
        return min(self.densities) if self.densities else None

    @property
    def d_max(self):
        return max(self.densities) if self.densities else None

    @property
    def mf_min(self):
        return min(self.massflows) if self.massflows else None

    @property
    def mf_max(self):
        return max(self.massflows) if self.massflows else None

    @property
    def dp_max_mbar(self):
        """
        Convert DP from bar â†’ mbar for output.
        """
        if not self.pressure_drops_bar:
            return None
        return max(self.pressure_drops_bar) * 1000.0


# ======================================================================
# BLOCK C FUNCTION â€” Generate Statistics from raw OP table
# ======================================================================

def compute_sensor_statistics(stats_dict: Dict[str, List[float]]) -> SensorStats:
    """
    Convert the raw stats dictionary (from Block B) into a SensorStats object.
    Fully preserves original behavior of sensor_populator.
    """

    stats = SensorStats()

    # copy raw values from extractor
    stats.temps = stats_dict.get("temps", []).copy()
    stats.pressures = stats_dict.get("press", []).copy()
    stats.densities = stats_dict.get("dens", []).copy()
    stats.massflows = stats_dict.get("mflow", []).copy()
    stats.pressure_drops_bar = stats_dict.get("dp", []).copy()

    return stats
	
# ======================================================================
# BLOCK D â€” Dynamic GeneralInformation Triple Builder (Sensors)
# Builds a list of (label, value) pairs for the GeneralInformation sheet.
# Template writing happens later in Block F.
# ======================================================================

def build_sensor_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    sensor_stats: SensorStats,
    project: str,
    pid_revision: str,
    pid_number: str,
    fluid_name_map: Dict[str, str] | None,
    fluid_info_by_component_and_case: Dict[str, Dict[str, Any]] | None,
    sensor_type: str,
) -> List[Tuple[str, Any]]:
    """
    Produces dynamic GI-triples for sensors, preserving full functionality
    of the original sensor_populator.

    Triples contain:
        ("Label as in template", value)
    Template decides if/where labels appear.
    """

    triples: List[Tuple[str, Any]] = []

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "")

    # ------------------------------------------------------------
    # 1) Project / Identity Information
    # ------------------------------------------------------------
    triples.append(("Project", project))
    triples.append(("P&ID Revision", pid_revision))
    triples.append(("P&ID Number", pid_number))

    # ------------------------------------------------------------
    # 2) Fluid Name (unchanged from old logic)
    # ------------------------------------------------------------
    fluid = "-"
    if fluid_name_map:
        for key, val in fluid_name_map.items():
            if comp_long in key:
                fluid = val
                break

    triples.append(("Fluid", fluid))

    # ------------------------------------------------------------
    # 3) Fluid Composition
    # ------------------------------------------------------------
    comp_info = (fluid_info_by_component_and_case or {}).get(comp_long, {})
    composition = ""

    # Preferred: composition at case with "100"
    for ck, entry in comp_info.items():
        if "100" in ck and entry.get("composition"):
            composition = entry["composition"]
            break

    # fallback: any valid composition
    if not composition:
        for entry in comp_info.values():
            if entry.get("composition"):
                composition = entry["composition"]
                break

    triples.append((
        "Fluid composition",
        composition or f"{fluid}: 100"
    ))

    # ------------------------------------------------------------
    # 4) Density
    # ------------------------------------------------------------
    if sensor_stats.d_min is not None:
        triples.append(("Fluid min density", sensor_stats.d_min))
        triples.append(("Fluid max density", sensor_stats.d_max))

    # ------------------------------------------------------------
    # 5) Temperature
    # ------------------------------------------------------------
    if sensor_stats.t_min is not None:
        triples.append(("Fluid inlet min temperature", sensor_stats.t_min))
        triples.append(("Fluid inlet max temperature", sensor_stats.t_max))

    # ------------------------------------------------------------
    # 6) Pressure (bara -> barg)
    # ------------------------------------------------------------
    if sensor_stats.p_min_barg is not None:
        triples.append(("Fluid inlet min pressure", sensor_stats.p_min_barg))
        triples.append(("Fluid inlet max pressure", sensor_stats.p_max_barg))

    # ------------------------------------------------------------
    # 7) Mass Flow
    # ------------------------------------------------------------
    if sensor_stats.mf_min is not None:
        triples.append(("Fluid min mass flow", sensor_stats.mf_min))
        triples.append(("Fluid max mass flow", sensor_stats.mf_max))

    # ------------------------------------------------------------
    # 8) Pressure Drop
    # ------------------------------------------------------------
    if sensor_stats.dp_max_mbar is not None:
        triples.append(("Fluid max pressure drop", sensor_stats.dp_max_mbar))

    # ------------------------------------------------------------
    # 9) Worst Case Logic (unchanged):
    #    Temp: max + 50Â°C
    #    Pressure: max + 5 bar (then convert to barg)
    # ------------------------------------------------------------
    if sensor_stats.t_max is not None:
        wc_max_temp = sensor_stats.t_max + 50.0
        triples.append(("Fluid inlet min worst case temperature", sensor_stats.t_min))
        triples.append(("Fluid inlet max worst case temperature", wc_max_temp))

    if sensor_stats.p_max_barg is not None:
        wc_pressure = sensor_stats.p_max_barg + 5.0
        triples.append(("Fluid inlet max worst case pressure", wc_pressure))

    # ------------------------------------------------------------
    # 10) Measurement Accuracy (unchanged)
    # ------------------------------------------------------------
    triples.append(("Measurement accuracy (end of life)", 7))

    # ------------------------------------------------------------
    # 11) Nominal diameter (always "-")
    # ------------------------------------------------------------
    triples.append(("Nominal diameter", "-"))

    # ------------------------------------------------------------
    # 12) Designation (unchanged)
    # ------------------------------------------------------------
    triples.append(("Designation", f"Fluid from Fluid Code : {sensor_type}"))

    return triples
	
	
	
# ======================================================================
# BLOCK E â€” Dynamic OperatingPoints Writer (Sensors)
# Writes OP values using template header mapping from excel_io.
# ======================================================================

def write_sensor_operating_points(
    ws,
    *,
    rows: List[dict],                # Extracted OP data from Block B
    index_map: Dict[Tuple[str, str], str],
    helpers
):
    """
    Writes operating point values into the template sheet "OperatingPoints".

    DYNAMICS:
      âœ… Column resolution via helpers["map_horizontal_headers"](ws)
      âœ… Row resolution via resolve_target_row()
      âœ… NO hardcoded column numbers
      âœ… NO assumptions about template structure
      âœ… ONLY writes values for headers that actually exist in the template
    """

    # ------------------------------------------------------------
    # 1) Dynamische Spalten Ã¼ber excel_io ermitteln
    # ------------------------------------------------------------
    labels = sorted({k for entry in rows for k in entry if k not in ("State", "OperatingPoint")})
    header_map = get_header_map_for_sheet(ws, helpers, labels)

    if not header_map:
        # Template hat keine erkennbaren OP-Header
        return

    # ------------------------------------------------------------
    # 2) Jede Operating-Point-Zeile dynamisch schreiben
    # ------------------------------------------------------------
    for entry in rows:
        state = entry["State"]
        op    = entry["OperatingPoint"]

        # Zeile bestimmen (Option 2)
        row_index = resolve_target_row(ws, state, op)
        if row_index is None:
            continue

        # Alle Signale in dieser Zeile durchgehen
        for sig, value in entry.items():

            # interne Keys Ã¼berspringen
            if sig in ("State", "OperatingPoint"):
                continue

            # Nur schreiben, wenn Template diesen Header besitzt
            if sig not in header_map:
                continue

            col = header_map[sig]

            # Druckfelder in barg konvertieren (wie im Original)
            value = gauge_if_absolute(sig, value)     # a pressure drop stays as it is

            ws.cell(row=row_index, column=col).value = value

    # fertig
    return
	
# ======================================================================
# BLOCK F â€” Dynamic GeneralInformation Writer (Sensors)
# Writes the (label, value) triples into the GeneralInformation sheet
# using dynamic template header mapping (excel_io).
# ======================================================================

def write_sensor_general_information(
    ws_info,
    *,
    triples: List[Tuple[str, Any]],
    helpers,
    diag=False
):
    """
    Writes GeneralInformation triples into the template.
    
    The template determines:
        â€¢ Which labels exist
        â€¢ On which row they appear
    We determine:
        â€¢ What value belongs to which label (Block D)
    
    Notes:
        - No row numbers are hardcoded.
        - Column is ALWAYS 2 (value column).
        - Missing labels in the template are silently ignored.
    """

    # ------------------------------------------------------------
    # 1) Dynamic header map via excel_io
    # ------------------------------------------------------------
    header_map = label_rows(ws_info)

    if not header_map:
        if diag:
            logger.warning("No recognizable headers in GeneralInformation sheet.")
        return

    # ------------------------------------------------------------
    # 2) Write only fields existing in template
    # ------------------------------------------------------------
    for label, value in triples:
        label = norm_label(label)          # label_rows() keys are normalised
        if label not in header_map:
            # Template doesn't have this field â†’ skip cleanly
            continue

        row = header_map[label]

        # Always column 2 in your template structure
        ws_info.cell(row=row, column=2).value = value

    if diag:
        logger.debug("GeneralInformation written dynamically.")

    return

# ======================================================================
# BLOCK G â€” Main Orchestrator (populate_sensor)
# Combines Blocks Aâ€“F into a complete dynamic sensor-population pipeline.
# ======================================================================

def populate_sensor(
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
):
    """
    FINAL ENTRY POINT for the sensor populator.

    Workflow:
        1) Determine sensor type (prefix)
        2) Validate sensor type is supported
        3) Extract OperatingPoints using Block B
        4) Build statistics (Block C)
        5) Build GI triples (Block D)
        6) Write OP sheet (Block E)
        7) Write GI sheet (Block F)

    100% template-driven, zero hardcoding, fully dynamic.
    """

    # ------------------------------------------------------------
    # 1. Determine sensor type using preserved prefix logic
    # ------------------------------------------------------------
    sensor_type = sensor_prefix(component_obj)

    if sensor_type not in SENSOR_RESULTS:
        if diag:
            logger.warning("Unsupported sensor prefix: %s", sensor_type)
        return

    # Sensors S, B, L â†’ no OP data defined (unchanged original logic)
    if not SENSOR_RESULTS[sensor_type]:
        if diag:
            logger.warning("Sensor %s has no signals. Skipping.", sensor_type)
        return

    # ------------------------------------------------------------
    # 2. Extract OperatingPoints (Block B)
    # ------------------------------------------------------------
    rows, index_map, stats_raw = extract_sensor_operating_points(
        component_obj,
        helpers["parse_case_label"],
        sensor_type
    )

    # ------------------------------------------------------------
    # 3. Build sensor statistics (Block C)
    # ------------------------------------------------------------
    sensor_stats = compute_sensor_statistics(stats_raw)

    # ------------------------------------------------------------
    # 4. Build GeneralInformation Triples (Block D)
    # ------------------------------------------------------------
    gi_triples = build_sensor_general_info_triples(
        component_obj=component_obj,
        sensor_stats=sensor_stats,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fluid_name_map=fluid_name_map,
        fluid_info_by_component_and_case=fluid_info_by_component_and_case,
        sensor_type=sensor_type,
    )

    # ------------------------------------------------------------
    # 5. Write OperatingPoints (Block E)
    # ------------------------------------------------------------
    if "OperatingPoints" in wb.sheetnames:
        write_sensor_operating_points(
            wb["OperatingPoints"],
            rows=rows,
            index_map=index_map,
            helpers=helpers
        )

    # ------------------------------------------------------------
    # 6. Write GeneralInformation (Block F)
    # ------------------------------------------------------------
    gi_sheet = None
    for name in ("GeneralInformation", "General", "Info"):
        if name in wb.sheetnames:
            gi_sheet = wb[name]
            break

    if gi_sheet is not None:
        write_sensor_general_information(
            gi_sheet,
            triples=gi_triples,
            helpers=helpers,
            diag=diag
        )

    # ------------------------------------------------------------
    # 7. Done
    # ------------------------------------------------------------
    if diag:
        comp_long = component_obj.get("meta", {}).get("component_long")
        logger.info("Finished: %s", comp_long)

    return
