# ======================================================================
# BLOCK A — Compressor Detection & Shared Helpers
# ======================================================================

from __future__ import annotations
from typing import Dict, Any, Optional

ABS_TO_GAUGE_OFFSET = 1.01325


def is_compressor(component_obj: Dict[str, Any]) -> bool:
    """
    Detects if the component is a Compressor (CO).
    """
    meta = component_obj.get("meta", {}) or {}
    ns = str(meta.get("name_short", "")).upper()
    cl = str(meta.get("component_long", "")).upper()
    return ("CO" in ns) or ("CO" in cl)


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
# BLOCK B — Compressor OperatingPoints Extractor
# ======================================================================

from typing import List, Tuple


def extract_compressor_operating_points(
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
        # Fluid
        "t_in": [],
        "p_in": [],
        "p_out": [],
        "rho": [],
        "mf": [],
        # Coolant
        "cool_t": [],
        "cool_p": [],
        "cool_mf": [],
        "cool_dp": [],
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

            # -------- Fluid --------
            "TemperatureInlet_C": None,
            "PressureInlet_bar": None,
            "PressureOutlet_bar": None,
            "DensityInlet_kgm3": None,
            "MassFlow_kgh": None,

            # -------- Mixture (Fluid) --------
            "Mixture_O2_molefrac": None,
            "Mixture_N2_molefrac": None,
            "Mixture_H2Og_molefrac": None,

            # -------- Coolant --------
            "Coolant_TemperatureInlet_C": None,
            "Coolant_PressureInlet_bar": None,
            "Coolant_MassFlow_kgh": None,
            "Coolant_PressureDrop_bar": None,
        }

        for _pos, param_map in (pos_map or {}).items():
            for _p, entry in (param_map or {}).items():
                sig = entry.get("signal")
                val = entry.get("value")

                if sig in row and row[sig] is None:
                    row[sig] = val

        # -------- statistics --------
        if row["TemperatureInlet_C"] is not None:
            stats_raw["t_in"].append(float(row["TemperatureInlet_C"]))
        if row["PressureInlet_bar"] is not None:
            stats_raw["p_in"].append(float(row["PressureInlet_bar"]))
        if row["PressureOutlet_bar"] is not None:
            stats_raw["p_out"].append(float(row["PressureOutlet_bar"]))
        if row["DensityInlet_kgm3"] is not None:
            stats_raw["rho"].append(float(row["DensityInlet_kgm3"]))
        if row["MassFlow_kgh"] is not None:
            stats_raw["mf"].append(float(row["MassFlow_kgh"]))

        if row["Coolant_TemperatureInlet_C"] is not None:
            stats_raw["cool_t"].append(float(row["Coolant_TemperatureInlet_C"]))
        if row["Coolant_PressureInlet_bar"] is not None:
            stats_raw["cool_p"].append(float(row["Coolant_PressureInlet_bar"]))
        if row["Coolant_MassFlow_kgh"] is not None:
            stats_raw["cool_mf"].append(float(row["Coolant_MassFlow_kgh"]))
        if row["Coolant_PressureDrop_bar"] is not None:
            stats_raw["cool_dp"].append(float(row["Coolant_PressureDrop_bar"]))

        rows.append(row)
        index_map[(state, op)] = case_key

    return rows, index_map, stats_raw

# ======================================================================
# BLOCK C — Compressor Statistics Model
# ======================================================================

class CompressorStats:
    def __init__(self, r: Dict[str, List[float]]):

        # -------- Fluid --------
        self.min_t_in = min(r["t_in"]) if r["t_in"] else None
        self.max_t_in = max(r["t_in"]) if r["t_in"] else None

        self.min_p_in = min(r["p_in"]) if r["p_in"] else None
        self.max_p_in = max(r["p_in"]) if r["p_in"] else None

        self.min_p_out = min(r["p_out"]) if r["p_out"] else None
        self.max_p_out = max(r["p_out"]) if r["p_out"] else None

        self.min_rho = min(r["rho"]) if r["rho"] else None
        self.max_rho = max(r["rho"]) if r["rho"] else None

        self.min_mf = min(r["mf"]) if r["mf"] else None
        self.max_mf = max(r["mf"]) if r["mf"] else None

        # -------- Coolant --------
        self.min_cool_t = min(r["cool_t"]) if r["cool_t"] else None
        self.max_cool_t = max(r["cool_t"]) if r["cool_t"] else None

        self.min_cool_p = min(r["cool_p"]) if r["cool_p"] else None
        self.max_cool_p = max(r["cool_p"]) if r["cool_p"] else None

        self.max_cool_mf = max(r["cool_mf"]) if r["cool_mf"] else None
        self.max_cool_dp = max(r["cool_dp"]) if r["cool_dp"] else None


# ======================================================================
# BLOCK D — Compressor GeneralInformation Triple Builder
# ======================================================================

from typing import List, Tuple


def build_compressor_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    stats: CompressorStats,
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
        ("Designation", f"Compressor - {fluid}", ""),
        ("Fluid", fluid, ""),
    ]

    # -------- Fluid --------
    if stats.min_t_in is not None:
        triples += [
            ("Fluid inlet min temperature", stats.min_t_in, "°C"),
            ("Fluid inlet max temperature", stats.max_t_in, "°C"),
        ]

    if stats.min_p_in is not None:
        triples += [
            ("Fluid inlet min pressure", to_barg(stats.min_p_in), "barg"),
            ("Fluid inlet max pressure", to_barg(stats.max_p_in), "barg"),
        ]

    if stats.min_p_out is not None:
        triples += [
            ("Fluid outlet min pressure", to_barg(stats.min_p_out), "barg"),
            ("Fluid outlet max pressure", to_barg(stats.max_p_out), "barg"),
        ]

    if stats.min_rho is not None:
        triples += [
            ("Fluid min density", stats.min_rho, "kg/m³"),
            ("Fluid max density", stats.max_rho, "kg/m³"),
        ]

    if stats.min_mf is not None:
        triples += [
            ("Fluid min mass flow", stats.min_mf, "kg/h"),
            ("Fluid max mass flow", stats.max_mf, "kg/h"),
        ]

    # -------- Coolant --------
    triples.append(("Coolant", "-", ""))
    triples.append(("Coolant composition", "-", "vol%"))

    if stats.min_cool_t is not None:
        triples += [
            ("Coolant inlet min temperature", stats.min_cool_t, "°C"),
            ("Coolant inlet max temperature", stats.max_cool_t, "°C"),
        ]

    if stats.min_cool_p is not None:
        triples += [
            ("Coolant inlet min pressure", to_barg(stats.min_cool_p), "barg"),
            ("Coolant inlet max pressure", to_barg(stats.max_cool_p), "barg"),
        ]

    if stats.max_cool_dp is not None:
        triples.append(
            ("Coolant max pressure drop", stats.max_cool_dp * 1000.0, "mbar")
        )

    if stats.max_cool_mf is not None:
        triples.append(
            ("Coolant max mass flow", stats.max_cool_mf, "kg/h")
        )

    return triples

# ======================================================================
# BLOCK E — Compressor OperatingPoints Writer (Dynamic)
# ======================================================================

COMPRESSOR_OP_LABELS = [
    "TemperatureInlet_C",
    "PressureInlet_bar",
    "PressureOutlet_bar",
    "DensityInlet_kgm3",
    "MassFlow_kgh",
    "Coolant_MassFlow_kgh",
    "Coolant_PressureDrop_bar",
    "Coolant_TemperatureInlet_C",
    "Coolant_PressureInlet_bar",
]


def write_compressor_operating_points(
    ws,
    *,
    rows: List[dict],
    helpers,
    diag: bool = False,
):

    map_headers = helpers["map_horizontal_headers"]
    header_map = map_headers(ws, COMPRESSOR_OP_LABELS, diag=diag)

    for r in range(2, ws.max_row + 1):
        state = ws.cell(r, 1).value
        op = ws.cell(r, 2).value

        for e in rows:
            if e["State"] == state and str(e["OP"]) == str(op):

                for label, col in header_map.items():
                    val = e.get(label)

                    if label.endswith("_bar") and val is not None:
                        val = to_barg(val)

                    if label == "Coolant_PressureDrop_bar" and val is not None:
                        val = val * 1000.0  # bar → mbar

                    if val is not None:
                        ws.cell(r, col, val)
                        
# ======================================================================
# BLOCK F — Compressor Mixture Writer (Dynamic)
# ======================================================================

COMPRESSOR_MIXTURE_LABELS = [
    "Mixture_O2_molefrac",
    "Mixture_N2_molefrac",
    "Mixture_H2Og_molefrac",
]


def write_compressor_mixtures(
    ws,
    *,
    rows,
    helpers,
    diag: bool = False,
):
    """
    Writes compressor fluid mixture mole fractions per OperatingPoint.
    """

    map_headers = helpers["map_horizontal_headers"]
    header_map = map_headers(ws, COMPRESSOR_MIXTURE_LABELS, diag=diag)

    if not header_map:
        return

    for r in range(2, ws.max_row + 1):
        state = ws.cell(r, 1).value
        op = ws.cell(r, 2).value

        for row in rows:
            if row["State"] == state and str(row["OP"]) == str(op):
                for label, col in header_map.items():
                    val = row.get(label)
                    if val is not None:
                        ws.cell(r, col, round(float(val), 4))
                        
# ======================================================================
# BLOCK G — Compressor GeneralInformation Writer
# ======================================================================

def write_compressor_general_information(
    ws_info,
    *,
    triples,
    helpers,
    diag: bool = False,
):
    helpers["write_first_page"](ws_info, triples, diag=diag)
    
# ======================================================================
# BLOCK H — Main Orchestrator (populate_compressor)
# ======================================================================

def populate_compressor(
    *,
    wb,
    component_obj: Dict[str, Any],
    project: str,
    pid_revision: str,
    pid_number: str,
    helpers,
    diag: bool = False,
    fluid_name_map=None,
):

    rows, index_map, raw = extract_compressor_operating_points(
        component_obj,
        helpers["parse_case_label"],
    )

    stats = CompressorStats(raw)

    triples = build_compressor_general_info_triples(
        component_obj=component_obj,
        stats=stats,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fluid_name_map=fluid_name_map or {},
    )

    if "GeneralInformation" in wb.sheetnames:
        write_compressor_general_information(
            wb["GeneralInformation"],
            triples=triples,
            helpers=helpers,
            diag=diag,
        )

    if "OperatingPoints" in wb.sheetnames:
        ws_op = wb["OperatingPoints"]

        write_compressor_operating_points(
            ws_op,
            rows=rows,
            helpers=helpers,
            diag=diag,
        )

        write_compressor_mixtures(
            ws_op,
            rows=rows,
            helpers=helpers,
            diag=diag,
        )