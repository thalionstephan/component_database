# ======================================================================
# BLOCK A â€” Dynamic Reactor Populator
# Base imports, constants, reactor detection, core helpers
# ======================================================================

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

from write_results.Pipeline.Population.sheet_helpers import (canonical_columns, header_key, header_text_columns, label_rows, norm_label)
from write_results.Pipeline.Population.pressure import gauge_if_absolute, to_barg
from write_results.Pipeline.Population.units import header_problem
from write_results.Pipeline.config import (
    PROJECT,
    PID_REVISION,
    PID_NUMBER,
)

# ======================================================================
# SUPPORTED REACTOR SIGNALS (unchanged from original)
# ======================================================================

REACTOR_RESULT_NAMES = [
    "MassFlow_kgh",
    "VolumeFlow_m3h",
    "Inlet-Mixture_N2_molefrac",
    "Inlet-Mixture_H2_molefrac",
    "Inlet-Mixture_H2Og_molefrac",
    "Inlet-Mixture_MeOHg_molefrac",
    "Inlet-Mixture_CO2_molefrac",
    "Inlet-Mixture_CO_molefrac",
    "Outlet-Mixture_N2_molefrac",
    "Outlet-Mixture_H2_molefrac",
    "Outlet-Mixture_H2Og_molefrac",
    "Outlet-Mixture_MeOHg_molefrac",
    "Outlet-Mixture_CO2_molefrac",
    "Outlet-Mixture_CO_molefrac",
    "Inlet-Pressure",
    "PressureOutlet_bar",
    "Inlet-Temperature",
    "Outlet-Temperature",
    "DensityInlet_kgm3",
    "Heat_W",
]

# The reactors of the current model (PipeDiams.glx, read 2026-11-02) carry the shared signal
# names, not the ones this populator was written for: RX_CR_601 and RX_CR_602 have
# TemperatureInlet_C, TemperatureOutlet_C, PressureInlet_bar and PressureOutlet_bar, and
# RX_CR_101 / RX_CR_102 have PressureOutlet without the unit suffix (unit bar). Each is the
# same quantity as the older name below, so it is read as that signal; nothing else changes.
REACTOR_SIGNAL_ALIASES = {
    "TemperatureInlet_C": "Inlet-Temperature",
    "TemperatureOutlet_C": "Outlet-Temperature",
    "PressureInlet_bar": "Inlet-Pressure",
    "PressureOutlet": "PressureOutlet_bar",
}

# Template column -> reactor GLX signal, by the header's quantity (`header_key`: the unit in
# brackets does not matter, the wording does). Both wordings of a pressure header are
# accepted. `Density inlet` is deliberately NOT here: the real CR template has a second
# density column next to `Fluid density at inlet` and what it should hold (side, position,
# operating point) is not established, so it is left empty and reported (finding I-25)
# rather than given a copy of the first.
REACTOR_HEADER_SIGNALS = {
    "mass flow": "MassFlow_kgh",
    "volume flow": "VolumeFlow_m3h",
    "fluid inlet temperature": "Inlet-Temperature",
    "temperature outlet": "Outlet-Temperature",
    "pressure at inlet": "Inlet-Pressure",
    "pressure inlet": "Inlet-Pressure",
    "pressure at outlet": "PressureOutlet_bar",
    "pressure outlet": "PressureOutlet_bar",
    "fluid density at inlet": "DensityInlet_kgm3",
    "heat": "Heat_W",
}

# The canonical label each reactor signal stands for, to check a header's unit against.
REACTOR_SIGNAL_LABEL = {
    "MassFlow_kgh": "MassFlow_kgh",
    "VolumeFlow_m3h": "VolumeFlow_m3h",
    "Inlet-Temperature": "TemperatureInlet_C",
    "Outlet-Temperature": "TemperatureOutlet_C",
    "Inlet-Pressure": "PressureInlet_bar",
    "PressureOutlet_bar": "PressureOutlet_bar",
    "DensityInlet_kgm3": "DensityInlet_kgm3",
    "Heat_W": "Heat_W",
}

# ======================================================================
# REACTOR DETECTION (MUST be preserved exactly)
# ======================================================================

def is_reactor(component_obj: Dict[str, Any]) -> bool:
    """
    Detects if the component is a Reactor (CR).
    EXACT behavior preserved from original:
        - name_short contains 'CR'
        - OR component_long contains 'CR'
    """
    meta = component_obj.get("meta", {}) or {}
    ns = str(meta.get("name_short", "")).upper()
    cl = str(meta.get("component_long", "")).upper()
    return ("CR" in ns) or ("CR" in cl)

# ======================================================================
# GENERIC HELPERS SHARED BY ALL BLOCKS
# ======================================================================

def get_header_map_for_sheet(ws, helpers) -> Dict[str, int]:
    """
    Wrapper for excel_io['map_horizontal_headers'].
    Returns: { 'Header Label': column_index }
    """
    if helpers is None:
        return {}

    func = helpers.get("map_horizontal_headers")
    if func is None:
        return {}

    return header_text_columns(ws)


def resolve_target_row(ws, state: str, op_point: str) -> int | None:
    """
    Dynamic row detection:
    Finds the row where:
        Column A == state
        Column B == op_point
    Works for ANY reactor template.
    """
    for r in range(1, ws.max_row + 1):
        s_val = ws.cell(r, 1).value
        o_val = ws.cell(r, 2).value
        if s_val == state and str(o_val).strip() == str(op_point).strip():
            return r
    return None

# ======================================================================
# END OF BLOCK A
# Next: BLOCK B (Dynamic OP Extraction for Reactors)
# ======================================================================

# ======================================================================
# BLOCK B â€” Dynamic OperatingPoints Extractor (Reactor)
# Extracts all reactor OP values dynamically from GLX structure.
# Fully preserves original reactor_populator functionality.
# ======================================================================

def extract_reactor_operating_points(
    component_obj: Dict[str, Any],
    parse_case_label,
    issues=None,
) -> Tuple[List[dict], Dict[Tuple[str, str], str], Dict[str, List[float]]]:
    """
    Extract operating point data for Reactor (CR) components.

    Returns (rows, index_map, stats): one row per operating point, (state, op) -> case key, and
    the raw statistics of Block C.

    A signal may arrive under its older name or under the name the current model uses
    (`REACTOR_SIGNAL_ALIASES`). If BOTH occur in one case and disagree, which one is right is
    not known: no value is written for that signal and the collision is appended to `issues`
    (when the caller keeps one). Equal values are not a collision.
    """
    cases = component_obj.get("cases", {}) or {}

    rows = []
    index_map: Dict[Tuple[str, str], str] = {}
    series = {name: [] for name in ("temps", "press_in", "press_out", "densities",
                                    "massflows", "volume_flows", "heat")}
    stat_of = {"Inlet-Temperature": "temps", "Inlet-Pressure": "press_in",
               "PressureOutlet_bar": "press_out", "DensityInlet_kgm3": "densities",
               "MassFlow_kgh": "massflows", "VolumeFlow_m3h": "volume_flows", "Heat_W": "heat"}

    for case_key, posmap in cases.items():
        state, op_point = parse_case_label(case_key)
        row = {"State": state, "OperatingPoint": op_point}

        seen: Dict[str, Dict[str, Any]] = {}          # signal -> {name as in the GLX: value}
        for pos, pmap in (posmap or {}).items():
            if not isinstance(pmap, dict):
                continue
            for _, entry in (pmap or {}).items():
                raw = entry.get("signal")
                sig = REACTOR_SIGNAL_ALIASES.get(raw, raw)
                if sig in REACTOR_RESULT_NAMES:
                    seen.setdefault(sig, {})[raw] = entry.get("value")

        for sig, found in seen.items():
            values = list(found.values())
            if len(found) > 1 and any(v != values[0] for v in values[1:]):
                row[sig] = None
                if issues is not None:
                    issues.append(f"collision|{sig} is given by {sorted(found)} with different values "
                                  f"in case {case_key}")
            else:
                row[sig] = values[0]

        for sig, stat in stat_of.items():
            try:
                if row.get(sig) is not None:
                    series[stat].append(float(row[sig]))
            except Exception:
                pass

        rows.append(row)
        index_map[(state, op_point)] = case_key

    stats_dict = {**series}
    return rows, index_map, stats_dict
	
# ======================================================================
# BLOCK C â€” Reactor Statistics Aggregation
# Produces a ReactorStats container for GI triple builder.
# Preserves 100% of the original reactor_populator behavior.
# ======================================================================

class ReactorStats:
    """
    Container for min/max statistics of all reactor-related parameters.
    This mirrors the original reactor_populator logic exactly but in
    a modular, maintainable, dynamic form.
    """

    def __init__(self):
        self.temps: List[float] = []
        self.press_in: List[float] = []       # absolute bar
        self.press_out: List[float] = []      # absolute bar
        self.densities: List[float] = []
        self.massflows: List[float] = []
        self.volume_flows: List[float] = []
        self.heat_values: List[float] = []

        # dp in mbar will be computed as:
        # (InletP - OutletP) * 1000
        self.dp_mbar: List[float] = []

    # ---- Computed properties -----------------------------------------

    @property
    def t_min(self): return min(self.temps) if self.temps else None

    @property
    def t_max(self): return max(self.temps) if self.temps else None

    @property
    def p_min_barg(self):
        if not self.press_in:
            return None
        return min([to_barg(p) for p in self.press_in])

    @property
    def p_max_barg(self):
        if not self.press_in:
            return None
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
    def vf_min(self): return min(self.volume_flows) if self.volume_flows else None

    @property
    def vf_max(self): return max(self.volume_flows) if self.volume_flows else None

    @property
    def heat_min(self): return min(self.heat_values) if self.heat_values else None

    @property
    def heat_max(self): return max(self.heat_values) if self.heat_values else None

    @property
    def dp_max_mbar(self):
        """Maximum pressure drop in mbar."""
        return max(self.dp_mbar) if self.dp_mbar else None


# ======================================================================
# BLOCK C FUNCTION â€” Convert raw stats â†’ ReactorStats
# ======================================================================

def compute_reactor_statistics(
    rows: List[dict],
    stats_raw: Dict[str, List[float]]
) -> ReactorStats:
    """
    Convert raw extracted reactor statistics into a ReactorStats model.

    This preserves ALL original functionality:
      - min/max temperature
      - min/max pressure (converted to barg later)
      - dp calculations in mbar using Inlet-Pressure - PressureOutlet_bar
      - volume flow support
      - heat support
    """

    stats = ReactorStats()

    # Copy raw statistical arrays
    stats.temps = stats_raw.get("temps", []).copy()
    stats.press_in = stats_raw.get("press_in", []).copy()
    stats.press_out = stats_raw.get("press_out", []).copy()
    stats.densities = stats_raw.get("densities", []).copy()
    stats.massflows = stats_raw.get("massflows", []).copy()
    stats.volume_flows = stats_raw.get("volume_flows", []).copy()
    stats.heat_values = stats_raw.get("heat", []).copy()

    # ------------------------------------------------------------
    # Compute dp (bar â†’ mbar) â†’ identical behavior to original
    # ------------------------------------------------------------
    for row in rows:
        p_in = row.get("Inlet-Pressure")
        p_out = row.get("PressureOutlet_bar")

        try:
            if p_in is not None and p_out is not None:
                dp_mbar = (float(p_in) - float(p_out)) * 1000.0
                stats.dp_mbar.append(dp_mbar)
        except Exception:
            pass

    return stats

# ======================================================================
# BLOCK D â€” Dynamic GeneralInformation Triple Builder (Reactor)
# Builds (label, value) pairs for GI sheet â€” NO template logic here.
# Preserves 100% of original reactor_populator functionality.
# ======================================================================

def build_reactor_general_info_triples(
    *,
    component_obj: Dict[str, Any],
    reactor_stats: ReactorStats,
    project: str,
    pid_revision: str,
    pid_number: str,
    fluid_name_map: Dict[str, str] | None,
    fluid_info_by_component_and_case: Dict[str, Dict[str, Any]] | None,
) -> List[Tuple[str, Any]]:
    """
    Creates the GI triples for a Reactor (CR).
    This logic is a 1:1 modular rewrite of _build_first_page_values()
    from the original reactor_populator.py â€” NO behavior changed.
    """

    triples: List[Tuple[str, Any]] = []

    meta = component_obj.get("meta", {}) or {}
    comp_long = meta.get("component_long", "")

    # ------------------------------------------------------------
    # 1) Identity Triples
    # ------------------------------------------------------------
    triples.append(("Project", project))
    triples.append(("P&ID Revision", pid_revision))
    triples.append(("P&ID Number", pid_number))

    # ------------------------------------------------------------
    # 2) Fluid Name (original logic)
    # ------------------------------------------------------------
    fluid_name = "-"
    if fluid_name_map:
        for k, v in fluid_name_map.items():
            if comp_long in k:
                fluid_name = v
                break

    triples.append(("Fluid", fluid_name))

    # ------------------------------------------------------------
    # 3) Composition (unchanged logic)
    # ------------------------------------------------------------
    comp_info = (fluid_info_by_component_and_case or {}).get(comp_long, {})
    composition = ""

    # Prefer composition in case containing "100"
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

    triples.append(("Fluid composition", composition or (fluid_name + ": 100")))

    # ------------------------------------------------------------
    # 4) Temperatures (min / max)
    # ------------------------------------------------------------
    if reactor_stats.t_min is not None:
        triples.append(("Fluid inlet min temperature", reactor_stats.t_min))
        triples.append(("Fluid inlet max temperature", reactor_stats.t_max))

    # ------------------------------------------------------------
    # 5) Pressures (absolute â†’ barg)
    # ------------------------------------------------------------
    if reactor_stats.p_min_barg is not None:
        triples.append(("Fluid inlet min pressure", reactor_stats.p_min_barg))
        triples.append(("Fluid inlet max pressure", reactor_stats.p_max_barg))

    # ------------------------------------------------------------
    # 6) Density
    # ------------------------------------------------------------
    if reactor_stats.d_min is not None:
        triples.append(("Fluid min density", reactor_stats.d_min))
        triples.append(("Fluid max density", reactor_stats.d_max))

    # ------------------------------------------------------------
    # 7) Mass Flow
    # ------------------------------------------------------------
    if reactor_stats.mf_min is not None:
        triples.append(("Fluid min mass flow", reactor_stats.mf_min))
        triples.append(("Fluid max mass flow", reactor_stats.mf_max))

    # ------------------------------------------------------------
    # 8) Pressure drop (in mbar)
    # ------------------------------------------------------------
    if reactor_stats.dp_max_mbar is not None:
        triples.append(("Fluid max pressure drop", reactor_stats.dp_max_mbar))

    # ------------------------------------------------------------
    # 9) Designation (unchanged)
    # ------------------------------------------------------------
    triples.append(("Designation", f"{fluid_name} CR"))

    return triples
	

# ======================================================================
# BLOCK E â€” Numeric OperatingPoints Writer (Reactor)
# Writes ONLY numerical reactor OP values (MassFlow, Pressure, Temp, Heat, etc.)
# Mixtures are handled separately in Block F.
# ======================================================================

def write_reactor_operating_points(
    ws,
    *,
    rows: List[dict],
    index_map: Dict[Tuple[str, str], str],
    helpers
):
    """
    Writes ALL numerical operating point values for the Reactor.

    RULES:
      â€¢ Column-selection is fully dynamic via excel_io (â€œmap_horizontal_headersâ€)
      â€¢ Row-selection fully dynamic via resolve_target_row()
      â€¢ Pressure signals converted abs â†’ barg
      â€¢ Mixture writing is delegated to Block F
    """

    # ------------------------------------------------------------
    # 1) Dynamische Spaltenzuordnung aus Template
    # ------------------------------------------------------------
    header_map = get_header_map_for_sheet(ws, helpers)
    if not header_map:
        return

    # Build reverse lookup: template label â†’ GLX signal
    # Example:
    #   "Mass flow [kg/h]" â†’ "MassFlow_kgh"

    # ------------------------------------------------------------
    # 2) Dynamisches Schreiben aller numerischer Werte
    # ------------------------------------------------------------
    for entry in rows:

        state = entry["State"]
        op    = entry["OperatingPoint"]

        # dynamische Zeilenfindung
        row_index = resolve_target_row(ws, state, op)
        if row_index is None:
            continue

        # Jede Spalte aus Template prÃ¼fen
        for label, col in header_map.items():

            # label muss einem GLX-Signal zugeordnet sein
            sig = REACTOR_HEADER_SIGNALS.get(header_key(label))
            if sig is None:
                continue

            problem = header_problem(REACTOR_SIGNAL_LABEL[sig], label)
            if problem:                      # the unit does not fit: write nothing, report it
                (helpers.get("issues") or {}).get("list", []).append("unit|" + problem)
                continue

            # Wert aus GLX?
            if sig not in entry:
                continue

            value = entry[sig]

            # Druckkonvertierung abs â†’ barg wie im Original
            if sig in ("Inlet-Pressure", "PressureOutlet_bar"):
                value = gauge_if_absolute(sig, value)

            # Schreiben ins Sheet
            ws.cell(row=row_index, column=col).value = value

    # Block E done
    return
	
# ======================================================================
# BLOCK F â€” Dynamic Mixture Writer (Reactor-Specific)
# Writes inlet/outlet mixture strings based on header keywords.
# This functionality is UNIQUE to the Reactor populator.
# ======================================================================

def write_reactor_mixtures(
    ws,
    *,
    component_obj: Dict[str, Any],
    index_map: Dict[Tuple[str, str], str],
    helpers,
    fluid_info_by_component_and_case,
):
    """
    Writes mixture inlet/outlet strings dynamically into the OperatingPoints sheet.

    Preserves *all* original behavior:
      â€¢ mixture strings generated via helpers["format_mixture_str"]
      â€¢ Header detection via â€œmixture inletâ€ / â€œmixture outletâ€
      â€¢ Mixture written per operating point using (State, OperatingPoint)
    """

    fmt_mix = helpers["format_mixture_str"]
    comp_long = component_obj.get("meta", {}).get("component_long", "")

    # ------------------------------------------------------------
    # 1) Identify mixture columns by scanning header row dynamically
    # ------------------------------------------------------------
    header_strings = [
        str(ws.cell(row=1, column=c).value or "").lower()
        for c in range(1, ws.max_column + 1)
    ]

    mixture_inlet_cols = [
        c for c, h in enumerate(header_strings, start=1)
        if "mixture inlet" in h
    ]

    mixture_outlet_cols = [
        c for c, h in enumerate(header_strings, start=1)
        if "mixture outlet" in h
    ]

    # ------------------------------------------------------------
    # 2) Fill mixture values row-by-row
    # ------------------------------------------------------------
    for r in range(2, ws.max_row + 1):
        state = ws.cell(r, 1).value
        op    = ws.cell(r, 2).value

        key = (state, op)
        if key not in index_map:
            continue

        case_key = index_map[key]

        # --- inlet mixture strings ---
        for col in mixture_inlet_cols:
            ws.cell(row=r, column=col).value = fmt_mix(
                comp_long, case_key, "inlet", fluid_info_by_component_and_case
            )

        # --- outlet mixture strings ---
        for col in mixture_outlet_cols:
            ws.cell(row=r, column=col).value = fmt_mix(
                comp_long, case_key, "outlet", fluid_info_by_component_and_case
            )

    # Done (same behavior as old populator, only cleaner)
    return


# ======================================================================
# BLOCK G â€” Dynamic GeneralInformation Writer (Reactor)
# Writes the (label, value) triples into the designated GI-sheet.
# Template structure is discovered entirely via excel_io helpers.
# ======================================================================

def write_reactor_general_information(
    ws_info,
    *,
    triples: List[Tuple[str, Any]],
    helpers,
    diag: bool = False
):
    """
    Writes GeneralInformation values for reactors.

    Behavior:
      â€¢ 100% dynamic via header mapping from excel_io
      â€¢ Writes ONLY fields actually present in the template
      â€¢ Writes values always into column 2
      â€¢ No changes to reactor logic, only formatting
    """

    # ------------------------------------------------------------
    # 1. Get dynamic header map for the GI sheet
    # ------------------------------------------------------------
    header_map = label_rows(ws_info)

    if not header_map:
        if diag:
            logger.warning("No recognizable headers found in GI sheet.")
        return

    # ------------------------------------------------------------
    # 2. Write triples dynamically
    # ------------------------------------------------------------
    for label, value in triples:
        label = norm_label(label)          # label_rows() keys are normalised
        if label not in header_map:
            # Field does not exist in template â†’ skip silently
            continue

        row_index = header_map[label]

        # Always column 2 in your template conventions
        ws_info.cell(row=row_index, column=2).value = value

    if diag:
        logger.debug("GeneralInformation written dynamically.")

    return
	
# ======================================================================
# BLOCK H â€” Main Orchestrator (populate_reactor)
# Connects Blocks Aâ€“G + additional Mixture Block F into the full populator.
# ======================================================================

def populate_reactor(
    *,
    wb,
    component_obj: Dict[str, Any],
    project: str,
    pid_revision: str,
    pid_number: str,
    helpers,
    var_to_label,
    diag: bool = False,
    fluid_name_map=None,
    fluid_info_by_component_and_case=None
):
    """
    FINAL ENTRY POINT for the modular, dynamic Reactor Populator (CR).

    The workflow is:

      1) Reactor detection (Block A)
      2) Extract OP data               â†’ Block B
      3) Compute reactor statistics     â†’ Block C
      4) Build GI triples               â†’ Block D
      5) Write numeric OP data          â†’ Block E
      6) Write mixture inlet/outlet     â†’ Block F
      7) Write GeneralInformation page  â†’ Block G

    All template interactions use excel_io helpers (dynamic mapping).
    """

    # ------------------------------------------------------------
    # 1. Verify component is a Reactor
    # ------------------------------------------------------------
    if not is_reactor(component_obj):
        if diag:
            logger.debug("Component skipped (not a CR).")
        return

    # ------------------------------------------------------------
    # 2. Extract Operating Points (Block B)
    # ------------------------------------------------------------
    rows, index_map, stats_raw = extract_reactor_operating_points(
        component_obj,
        helpers["parse_case_label"],
        issues=(helpers.get("issues") or {"list": []})["list"],
    )

    # ------------------------------------------------------------
    # 3. Compute statistics (Block C)
    # ------------------------------------------------------------
    reactor_stats = compute_reactor_statistics(
        rows=rows,
        stats_raw=stats_raw
    )

    # ------------------------------------------------------------
    # 4. Build GeneralInformation triples (Block D)
    # ------------------------------------------------------------
    gi_triples = build_reactor_general_info_triples(
        component_obj=component_obj,
        reactor_stats=reactor_stats,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fluid_name_map=fluid_name_map,
        fluid_info_by_component_and_case=fluid_info_by_component_and_case,
    )

    # ------------------------------------------------------------
    # 5. Write OperatingPoints sheet (numeric values) â€” Block E
    # ------------------------------------------------------------
    if "OperatingPoints" in wb.sheetnames:
        ws_op = wb["OperatingPoints"]

        write_reactor_operating_points(
            ws_op,
            rows=rows,
            index_map=index_map,
            helpers=helpers
        )

        # --------------------------------------------------------
        # 6. Write Reactor Mixtures (unique feature) â€” Block F
        # --------------------------------------------------------
        write_reactor_mixtures(
            ws_op,
            component_obj=component_obj,
            index_map=index_map,
            helpers=helpers,
            fluid_info_by_component_and_case=fluid_info_by_component_and_case
        )

    else:
        if diag:
            logger.warning("No 'OperatingPoints' sheet found.")

    # ------------------------------------------------------------
    # 7. Write GeneralInformation sheet â€” Block G
    # ------------------------------------------------------------
    gi_sheet = None
    for name in ("GeneralInformation", "General", "Info"):
        if name in wb.sheetnames:
            gi_sheet = wb[name]
            break

    if gi_sheet is not None:
        write_reactor_general_information(
            gi_sheet,
            triples=gi_triples,
            helpers=helpers,
            diag=diag
        )
    else:
        if diag:
            logger.warning("GI sheet not found.")

    # ------------------------------------------------------------
    # 8. Done
    # ------------------------------------------------------------
    if diag:
        comp_long = component_obj.get("meta", {}).get("component_long")
        logger.info("Finished: %s", comp_long)

    return
