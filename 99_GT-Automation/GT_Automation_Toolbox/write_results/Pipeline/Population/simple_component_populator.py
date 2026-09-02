# -*- coding: utf-8 -*-
"""
simple_component_populator.py — UPDATED VERSION WITH:
- Min/max inlet temperature
- Min/max inlet pressure (bara → barg)
- Min/max inlet density
- Min/max inlet mass flow
- Fail position written to first page
- Fluid extraction (left untouched from original)
- Fluid composition
- Type designation
- Nominal diameters
"""

from __future__ import annotations

import logging
import traceback
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)


def dbg(msg: str):
    logger.debug(msg)


# ===============================================================
# Build Operating Points Table (min/max extraction)
# ===============================================================
def _build_operating_points_table(component_obj: Dict[str, Any], parse_case_label):
    dbg("Building OP table...")

    meta = component_obj.get("meta", {}) or {}
    plot_labels = list(meta.get("plot_labels", []) or [])
    rows_dict = []
    index_map: Dict[Tuple[str, int], str] = {}

    temps = []
    press_abs = []
    densities = []        # <-- NEW
    massflows = []        # <-- NEW

    cases = component_obj.get("cases", {}) or {}

    for case_key, pos_map in cases.items():
        try:
            state, op = parse_case_label(case_key)
            


            
            
        except Exception:
            dbg(f"ERROR parsing case label {case_key}")
            traceback.print_exc()
            continue

        row = {"State": state, "OperatingPoint": op}
        for lbl in plot_labels:
            row[lbl] = None

        for _pos, param_map in (pos_map or {}).items():
            for _param, d in (param_map or {}).items():
                sig = (d or {}).get("signal")
                val = (d or {}).get("value")

                if sig in row and row[sig] is None:
                    row[sig] = val

                # Temperature extraction
                if sig in ("TemperatureInlet_C", "Temperature_C") and val is not None:
                    try:
                        temps.append(float(val))
                    except:
                        pass

                # Pressure extraction
                if sig in ("PressureInlet_bar", "Pressure_bar") and val is not None:
                    try:
                        press_abs.append(float(val))
                    except:
                        pass

                # Density extraction (NEW)
                if sig in ("DensityInlet_kgm3", "Density_kgm3") and val is not None:
                    try:
                        densities.append(float(val))
                    except:
                        pass

                # Mass flow extraction (NEW)
                if sig in ("MassFlowInlet_kgh", "MassFlow_kgh", "MassFlow_kg_h") and val is not None:
                    try:
                        massflows.append(float(val))
                    except:
                        pass

        rows_dict.append(row)
        index_map[(state, op)] = case_key

    # Sorting rules
    def sort_key(r):
        s = (r["State"] or "").lower()
        if s == "bol":
            return (0, r["OperatingPoint"])
        if s == "eol":
            return (1, r["OperatingPoint"])
        return (2, r["OperatingPoint"])

    rows_dict.sort(key=sort_key)

    header = ["State", "OperatingPoint"] + plot_labels
    rows = [[r.get(h) for h in header] for r in rows_dict]

    return {
        "header": header,
        "rows": rows,
        "index": index_map,
        "plot_labels": plot_labels,
        "temps": temps,
        "press_abs": press_abs,
        "densities": densities,     # <-- NEW
        "massflows": massflows,     # <-- NEW
    }


# ===============================================================
# First Page Writer (extended)
# ===============================================================
def _write_first_page_generic(
    ws,
    component_obj: Dict[str, Any],
    *,
    project,
    pid_revision,
    pid_number,
    write_first_page,
    op_table,
    fluid_name_map,
    fluid_info_by_component_and_case,
    diag=False,
):

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long") or meta.get("component") or ""
    comp_short = meta.get("name_short") or meta.get("pid") or ""

    triples = [
        ("Simulation file name", meta.get("source_file", ""), ""),
        ("Project", project, ""),
        ("P&ID Revision", pid_revision, ""),
        ("P&ID Number", pid_number, ""),
    ]

    # ====== Min/max temperature ======
    temps = op_table.get("temps", [])
    if temps:
        triples.append(("Fluid inlet min temperature", min(temps), "°C"))
        triples.append(("Fluid inlet max temperature", max(temps), "°C"))

    # ====== Min/max pressure → barg ======
    press_abs = op_table.get("press_abs", [])
    if press_abs:
        min_barg = round(min(press_abs) - 1.01325, 1)
        max_barg = round(max(press_abs) - 1.01325, 1)
        triples.append(("Fluid inlet min pressure", min_barg, "barg"))
        triples.append(("Fluid inlet max pressure", max_barg, "barg"))

    # ====== Measurement accuracy ======
    triples.append(("Measurement accuracy (end of life)", 10, "%"))

    # ====== Fail Position (NEW) ======
    fail_pos = meta.get("fail_position", "")
    if fail_pos:
        triples.append(("Fail position", fail_pos, ""))

    # ====== Correct Fluid Extraction ======
    component_long = component_obj.get("meta", {}).get("component_long", "") or ""
    fluid_name = "-"
    
    # 1. Direct substring match (component_long inside dictionary key)
    for key, value in fluid_name_map.items():
        if component_long and component_long in key:
            fluid_name = value
            break
    
    # 2. Numeric fallback
    if fluid_name == "-":
        # Extract trailing number block, e.g. "502"
        number_block = ""
        parts = component_long.split("_")
        if len(parts) > 1:
            number_block = parts[-1]
    
        if number_block:
            for key, value in fluid_name_map.items():
                if number_block in key:
                    fluid_name = value
                    break
    
    triples.append(("Fluid", fluid_name, ""))


    # ==============================================================  
    # FLUID COMPOSITION (existing logic)
    # ==============================================================  
    glx_comp = None
    if fluid_info_by_component_and_case:
        comp_info = fluid_info_by_component_and_case.get(comp_long, {})

        # Prefer EoL 100%
        for case_key, entry in comp_info.items():
            if "100" in case_key or case_key.endswith("_100"):
                if entry.get("composition"):
                    glx_comp = entry["composition"]
                    break

        # fallback any composition
        if not glx_comp:
            for entry in comp_info.values():
                if entry.get("composition"):
                    glx_comp = entry["composition"]
                    break

    if glx_comp:
        composition = glx_comp
    else:
        composition = f"{fluid_name}: 100"

    triples.append(("Fluid composition", composition, "vol%"))

    # ==============================================================  
    # TYPE + DESIGNATION
    # ==============================================================  
    parts = comp_short.split("_")
    comp_type_code = "-"
    if len(parts) >= 3:
        comp_type_code = parts[-2].strip()

    type_map_override = meta.get("type_map_override") or {}
    type_name = type_map_override.get(comp_type_code, comp_type_code)
    designation = f"{type_name} {fluid_name}".strip()
    triples.append(("Designation", designation, ""))

    # ==============================================================  
    # NOMINAL DIAMETER LOGIC
    # ==============================================================  
    valve_meta = meta.get("valve", {}) or {}

    d_up = valve_meta.get("upstream_diameter")
    d_up_unit = valve_meta.get("upstream_diameter_unit", "mm")

    d_down = valve_meta.get("downstream_diameter")
    d_down_unit = valve_meta.get("downstream_diameter_unit", "mm")

    d3 = valve_meta.get("diameter_3")
    d3_unit = valve_meta.get("diameter_3_unit", "mm")

    # main selection
    if d3:
        main_d = d3
        main_u = d3_unit
    elif d_up:
        main_d = d_up
        main_u = d_up_unit
    elif d_down:
        main_d = d_down
        main_u = d_down_unit
    else:
        main_d = "-"
        main_u = ""

    triples.append(("Nominal diameter", main_d, main_u))

    triples.append(("Nominal diameter 1", d_up if d_up else "-", d_up_unit if d_up else ""))
    triples.append(("Nominal diameter 2", d_down if d_down else "-", d_down_unit if d_down else ""))
    triples.append(("Nominal diameter 3", d3 if d3 else "-", d3_unit if d3 else ""))

    # ==============================================================  
    # Min/max DENSITY (NEW)
    # ==============================================================  
    densities = op_table.get("densities", [])
    if densities:
        triples.append(("Fluid inlet min density", min(densities), "kg/m³"))
        triples.append(("Fluid inlet max density", max(densities), "kg/m³"))

    # ==============================================================  
    # Min/max MASS FLOW (NEW)
    # ==============================================================  
    massflows = op_table.get("massflows", [])
    if massflows:
        triples.append(("Fluid inlet min mass flow", min(massflows), "kg/h"))
        triples.append(("Fluid inlet max mass flow", max(massflows), "kg/h"))

    # ====== Write all fields ======
    write_first_page(ws, triples, diag=diag)


# ===============================================================
# OperatingPoints horizontal writer (unchanged)
# ===============================================================
def _write_operating_points_horizontal(
    ws,
    op_table,
    *,
    helpers,
    var_to_label,
    diag=False,
    fluid_info_by_component_and_case=None,
    component_obj=None,
):

    dbg("Writing OperatingPoints...")

    map_headers = helpers["map_horizontal_headers"]
    compute_dp = helpers["compute_dp"]
    format_mix = helpers["format_mixture_str"]

    header = op_table["header"]
    rows = op_table["rows"]
    plot_labels = header[2:]

    col_map = map_headers(ws, plot_labels, diag=diag)

    existing = {}
    r = 2
    max_r = ws.max_row or 200

    while r <= max_r:
        s = ws.cell(row=r, column=1).value
        o = ws.cell(row=r, column=2).value

        if s is None and o is None:
            r += 1
            continue

        s_val = str(s).strip() if s else ""
        try:
            
            o_str = str(o).strip().lower()
            # NEW: support both SoC-LP and SoC-HP
            if o_str in ("soc-lp", "soc lp", "lp"):
                op_val = -2
            elif o_str in ("soc-hp", "soc hp", "hp", "soc"):
                op_val = -1
            else:
                op_val = int(str(o).strip())
        except:
            op_val = None

        if s_val and op_val is not None:
            existing[(s_val, op_val)] = r

        r += 1

    by_state_op = {}
    for row_data in rows:
        state, op = row_data[0], int(row_data[1])
        rowmap = {}
        for i, lbl in enumerate(plot_labels):
            idx = 2 + i
            rowmap[lbl] = row_data[idx] if idx < len(row_data) else None
        by_state_op[(state, op)] = rowmap

    comp_long = ""
    if component_obj:
        meta = component_obj.get("meta") or {}
        comp_long = str(meta.get("component_long") or meta.get("component") or "")

    # fill sheet
    for (state, op), r_idx in existing.items():
        rowmap = by_state_op.get((state, op), {})
        for c, label in col_map.items():
            val = rowmap.get(label)

            # --- Combined DP logic (direct preferred, fallback allowed) ---
            if label in ("PressureDrop_bar", "PressureLoss_bar", "PressureDrop", "PressureLoss"):
            
                # 1) DIRECT DP PROVIDED → use it if numeric
                direct = rowmap.get(label)
                is_numeric = False
                try:
                    direct_val = float(direct)
                    is_numeric = True
                except:
                    direct_val = None
            
                if is_numeric:
                    val = direct_val
            
                else:
                    # 2) FALLBACK: only if direct DP is missing or not numeric
                    p_in = rowmap.get("PressureInlet_bar")
                    p_out = rowmap.get("PressureOutlet_bar")
            
                    try:
                        if p_in is not None and p_out is not None:
                            val = float(p_in) - float(p_out)
                        else:
                            val = None   # nothing to fill
                    except:
                        val = None


            if label in ("MixtureInlet_molf", "MixtureOutlet_molf"):
                case_key = op_table["index"].get((state, op))
                where = "inlet" if label == "MixtureInlet_molf" else "outlet"
                val = format_mix(
                    comp_long, case_key, where, fluid_info_by_component_and_case
                )

            if isinstance(val, (int, float)):
                try:
                    val = round(float(val), 1)
                except:
                    pass

            if val is not None:
                ws.cell(row=r_idx, column=c, value=val)


# ===============================================================
# PUBLIC API
# ===============================================================
def populate_simple_component(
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

    dbg("Simple component population begins")

    names = [ws.title for ws in wb.worksheets]

    op_table = _build_operating_points_table(
        component_obj, helpers["parse_case_label"]
    )

    component_obj.setdefault("meta", {})["type_map_override"] = helpers.get("type_map_override", {})

    # First Page
    for name in ("GeneralInformation", "General", "Info"):
        if name in names:
            _write_first_page_generic(
                ws=wb[name],
                component_obj=component_obj,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                write_first_page=helpers["write_first_page"],
                op_table=op_table,
                fluid_name_map=fluid_name_map,
                fluid_info_by_component_and_case=fluid_info_by_component_and_case,
                diag=diag,
            )
            break

    # Operating Points
    if "OperatingPoints" in names:
        _write_operating_points_horizontal(
            ws=wb["OperatingPoints"],
            op_table=op_table,
            helpers=helpers,
            var_to_label=var_to_label,
            diag=diag,
            fluid_info_by_component_and_case=fluid_info_by_component_and_case,
            component_obj=component_obj,
        )

    dbg("Simple component population complete.")