# ======================================================================
# BLOCK A — Pump Detection & Shared Helpers
# ======================================================================

from __future__ import annotations
from typing import Dict, Any, Optional

ABS_TO_GAUGE_OFFSET = 1.01325


def is_pump(component_obj: Dict[str, Any]) -> bool:
    """
    Detects if the component is a Pump (PU).
    """
    meta = component_obj.get("meta", {}) or {}

    name_short = str(meta.get("name_short", "")).upper()
    component_long = str(meta.get("component_long", "")).upper()

    return ("PU" in name_short) or ("PU" in component_long)


def to_barg(p_abs: Optional[float]) -> Optional[float]:
    """
    Convert absolute pressure [bar(a)] → gauge pressure [bar(g)].
    """
    if p_abs is None:
        return None
    try:
        return float(p_abs) - ABS_TO_GAUGE_OFFSET
    except Exception:
        return None
    
# ======================================================================
# BLOCK B — Pump OperatingPoints Extractor
# ======================================================================

from typing import List, Tuple


def extract_pump_operating_points(
    component_obj: Dict[str, Any],
    parse_case_label,
) -> Tuple[
    List[dict],
    Dict[Tuple[str, int], str],
    Dict[str, List[float]],
]:

    rows: List[dict] = []
    index_map: Dict[Tuple[str, int], str] = {}

    stats_raw = {
        "temp_in": [],
        "p_in": [],
        "p_out": [],
        "density": [],
        "massflow": [],
    }

    cases = component_obj.get("cases", {}) or {}

    for case_key, pos_map in cases.items():
        try:
            state, op = parse_case_label(case_key)
        except Exception:
            continue

        row = {
            "State": state,
            "OP": op,
            "TemperatureInlet_C": None,
            "PressureInlet_bar": None,
            "PressureOutlet_bar": None,
            "DensityInlet_kgm3": None,
            "MassFlow_kgh": None,
        }

        for _pos, param_map in (pos_map or {}).items():
            for _param, entry in (param_map or {}).items():
                sig = entry.get("signal")
                val = entry.get("value")

                if sig in row and row[sig] is None:
                    row[sig] = val

        if row["TemperatureInlet_C"] is not None:
            stats_raw["temp_in"].append(float(row["TemperatureInlet_C"]))
        if row["PressureInlet_bar"] is not None:
            stats_raw["p_in"].append(float(row["PressureInlet_bar"]))
        if row["PressureOutlet_bar"] is not None:
            stats_raw["p_out"].append(float(row["PressureOutlet_bar"]))
        if row["DensityInlet_kgm3"] is not None:
            stats_raw["density"].append(float(row["DensityInlet_kgm3"]))
        if row["MassFlow_kgh"] is not None:
            stats_raw["massflow"].append(float(row["MassFlow_kgh"]))

        rows.append(row)
        index_map[(state, op)] = case_key

    return rows, index_map, stats_raw

# ======================================================================
# BLOCK C — Pump Statistics Model
# ======================================================================

class PumpStats:
    def __init__(self, stats_raw: Dict[str, List[float]]):
        self.min_temp_in = min(stats_raw["temp_in"]) if stats_raw["temp_in"] else None
        self.max_temp_in = max(stats_raw["temp_in"]) if stats_raw["temp_in"] else None

        self.min_p_in = min(stats_raw["p_in"]) if stats_raw["p_in"] else None
        self.max_p_in = max(stats_raw["p_in"]) if stats_raw["p_in"] else None

        self.min_p_out = min(stats_raw["p_out"]) if stats_raw["p_out"] else None
        self.max_p_out = max(stats_raw["p_out"]) if stats_raw["p_out"] else None

        self.min_density = min(stats_raw["density"]) if stats_raw["density"] else None
        self.max_density = max(stats_raw["density"]) if stats_raw["density"] else None

        self.min_massflow = min(stats_raw["massflow"]) if stats_raw["massflow"] else None
        self.max_massflow = max(stats_raw["massflow"]) if stats_raw["massflow"] else None
        
# ======================================================================
# BLOCK D — Pump GeneralInformation Triple Builder
# ======================================================================

from typing import List, Tuple


def build_pump_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    pump_stats: PumpStats,
    project: str,
    pid_revision: str,
    pid_number: str,
    fluid_name_map: Dict[str, str],
) -> List[Tuple[str, Any, str]]:

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "")
    fluid = fluid_name_map.get(comp_long, "-")

    triples: List[Tuple[str, Any, str]] = [
        ("Project", project, ""),
        ("P&ID Revision", pid_revision, ""),
        ("P&ID Number", pid_number, ""),
        ("Designation", f"Pump - {fluid}", ""),
        ("Fluid", fluid, ""),
    ]

    if pump_stats.min_temp_in is not None:
        triples += [
            ("Fluid inlet min temperature", pump_stats.min_temp_in, "°C"),
            ("Fluid inlet max temperature", pump_stats.max_temp_in, "°C"),
        ]

    if pump_stats.min_p_in is not None:
        triples += [
            ("Fluid inlet min pressure", to_barg(pump_stats.min_p_in), "barg"),
            ("Fluid inlet max pressure", to_barg(pump_stats.max_p_in), "barg"),
        ]

    if pump_stats.min_p_out is not None:
        triples += [
            ("Fluid outlet min pressure", to_barg(pump_stats.min_p_out), "barg"),
            ("Fluid outlet max pressure", to_barg(pump_stats.max_p_out), "barg"),
        ]

    if pump_stats.min_density is not None:
        triples += [
            ("Fluid min density", pump_stats.min_density, "kg/m³"),
            ("Fluid max density", pump_stats.max_density, "kg/m³"),
        ]

    if pump_stats.min_massflow is not None:
        triples += [
            ("Fluid min mass flow", pump_stats.min_massflow, "kg/h"),
            ("Fluid max mass flow", pump_stats.max_massflow, "kg/h"),
        ]

    return triples

# ======================================================================
# BLOCK E — Pump OperatingPoints Writer (Dynamic Header Mapping)
# ======================================================================

PUMP_OP_LABELS = [
    "TemperatureInlet_C",
    "PressureInlet_bar",
    "PressureOutlet_bar",
    "DensityInlet_kgm3",
    "MassFlow_kgh",
]


def write_pump_operating_points(
    ws,
    *,
    rows: List[dict],
    helpers,
    diag: bool = False,
):
    """
    Reactor-style dynamic OP writer for Pump components.
    """

    map_headers = helpers["map_horizontal_headers"]
    header_map = map_headers(ws, PUMP_OP_LABELS, diag=diag)

    for r in range(2, ws.max_row + 1):
        state = ws.cell(r, 1).value
        op = ws.cell(r, 2).value

        for entry in rows:
            if entry["State"] == state and str(entry["OP"]) == str(op):

                for label, col in header_map.items():
                    val = entry.get(label)

                    if label.endswith("_bar") and val is not None:
                        val = to_barg(val)

                    if val is not None:
                        ws.cell(r, col, val)
                        
# ======================================================================
# BLOCK F — Mixtures
# ======================================================================
# Not applicable for Pump components.

# ======================================================================
# BLOCK G — Pump GeneralInformation Writer
# ======================================================================

def write_pump_general_information(
    ws_info,
    *,
    triples: List[Tuple[str, Any, str]],
    helpers,
    diag: bool = False,
):
    helpers["write_first_page"](ws_info, triples, diag=diag)
    
# ======================================================================
# BLOCK H — Main Orchestrator (populate_pump)
# ======================================================================

def populate_pump(
    *,
    wb,
    component_obj: Dict[str, Any],
    project: str,
    pid_revision: str,
    pid_number: str,
    helpers,
    diag: bool = False,
    fluid_name_map: Optional[Dict[str, str]] = None,
):

    rows, index_map, stats_raw = extract_pump_operating_points(
        component_obj,
        helpers["parse_case_label"],
    )

    pump_stats = PumpStats(stats_raw)

    triples = build_pump_general_info_triples(
        component_obj=component_obj,
        pump_stats=pump_stats,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fluid_name_map=fluid_name_map or {},
    )

    if "GeneralInformation" in wb.sheetnames:
        write_pump_general_information(
            wb["GeneralInformation"],
            triples=triples,
            helpers=helpers,
            diag=diag,
        )

    if "OperatingPoints" in wb.sheetnames:
        write_pump_operating_points(
            wb["OperatingPoints"],
            rows=rows,
            helpers=helpers,
            diag=diag,
        )
