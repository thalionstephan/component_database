# -*- coding: utf-8 -*-
"""
excel_io.py — FINAL STRICT TYPE_MAP VERSION (Option C, backward compatible)

• Uses TYPE_MAP provided by caller (main.py) to determine template filenames.
• Template filename MUST be exactly "<TYPE>.xlsx" (TYPE key from TYPE_MAP, uppercase).
• No fuzzy matching, no slugging, no guessing.
• Preserves your original parsing logic for components and template parameters.
• Backward-compatible wrapper: also tolerates old call signature without TYPE_MAP.
"""
from __future__ import annotations
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Union
import pandas as pd
import logging

from toolbox import excel_cache

log = logging.getLogger(__name__)

# =============================================================================
# ASCII HELPERS (unchanged)
# =============================================================================
_ASCII_MAP = {
    "°C": "C", "℃": "C", "°F": "F", "℉": "F",
    "°": "",
    "µ": "u", "μ": "u",
    "Ω": "Ohm", "Ω": "Ohm",
    "²": "^2", "³": "^3",
    "×": "x", "·": "*",
}
_UMLAUT_MAP = {"ä":"ae","ö":"oe","ü":"ue","Ä":"Ae","Ö":"Oe","Ü":"Ue","ß":"ss"}

def sanitize_ascii(text: str) -> str:
    if text is None:
        return ""
    s = str(text)
    for k, v in _ASCII_MAP.items():
        s = s.replace(k, v)
    for k, v in _UMLAUT_MAP.items():
        s = s.replace(k, v)
    s = unicodedata.normalize("NFKC", s)
    s = s.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip()

def _sanitize_unit(u: str) -> str:
    return sanitize_ascii(u or "")

def _slug(s: str) -> str:
    s = sanitize_ascii(s).lower()
    s = s.replace('-', ' ').replace('_', ' ')
    return ' '.join(s.split())

# =============================================================================
# MODEL (unchanged)
# =============================================================================
@dataclass
class Template:
    source_file: str
    parameters: Dict[str, Dict[str, str]]  # label -> {position, parameter, unit}

@dataclass
class Component:
    name: str               # LONG name (B + "_" + C)
    component_type: str     # normalized
    template: Optional[Template]
    extra: Dict[str, str]   # includes unit, pid, raw_type, name_short, name_long, fail_position, fluid_code

# =============================================================================
# TYPE NORMALIZATION (unchanged)
# =============================================================================
def normalize_type(t: str) -> str:
    t = (t or "").upper()
    if t in {"OPV", "OCO", "OSV", "OBV"}:
        return "O"
    return t

# =============================================================================
# READ COMPONENTS FROM EXCEL (original behavior preserved)
# =============================================================================
def read_components_from_excel(
    path: Path,
    sheet_name: int,
    col_unit: int,  # Column B (Functional Unit)
    col_fname: int, # (unused)
    col_comp: int,  # Column C (P&ID Component Number)
    col_fail: int,      # Column G (Fail position)
    col_fluid_code: int, # optional fluid_code column
) -> List[Component]:
    """Construct short/long names and carry extra fields (original logic)."""
    log.debug("Reading component list from: %s", path)

    # Sheet selection logic
    if sheet_name is not None:
        df = excel_cache.read_sheet(path, sheet_name, engine="openpyxl")
    else:
        try:
            names = excel_cache.sheet_names(path, engine="openpyxl")
            sn = names[1] if len(names) > 1 else names[0]
            df = excel_cache.read_sheet(path, sn, engine="openpyxl")
        except Exception:
            df = excel_cache.read_sheet(path, 0, engine="openpyxl")

    components: List[Component] = []
    for _, row in df.iterrows():
        unit_raw = row.iloc[col_unit]
        pid_raw  = row.iloc[col_comp]
        fail_raw = (row.iloc[col_fail] if (col_fail is not None and col_fail < len(row)) else None)
        fcode_raw= (row.iloc[col_fluid_code] if (col_fluid_code is not None and col_fluid_code < len(row)) else None)

        unit = str(unit_raw).strip() if unit_raw is not None else ""
        pid  = str(pid_raw).strip()  if pid_raw  is not None else ""
        fail_position = str(fail_raw).strip() if fail_raw is not None else ""

        # Name construction
        name_short = sanitize_ascii(pid) 
        if    unit == "nan":
            name_long = name_short # Column C
        else: 
            name_long  = sanitize_ascii(f"{unit}_{pid}") # Column B + "_" + Column C

        # Component type from Column C tokens
        tokens = pid.split("_")
        raw_type = tokens[1] if len(tokens) > 1 else ""
        component_type = normalize_type(raw_type)

        # Fluid code
        if fcode_raw is not None and str(fcode_raw).strip() != "":
            fluid_code = str(fcode_raw).strip()
        else:
            m = re.search(r"(\d)", name_short)
            fluid_code = m.group(1) if m else ""

        components.append(
            Component(
                name=name_long,
                component_type=component_type,
                template=None,
                extra={
                    "unit": unit,
                    "pid": pid,
                    "raw_type": raw_type,
                    "name_short": name_short,
                    "name_long": name_long,
                    "fail_position": fail_position,
                    "fluid_code": fluid_code,
                },
            )
        )
    return components

# =============================================================================
# PARAMETER PARSERS (original behavior preserved)
# =============================================================================
def _read_parameters_from_operatingpoints(path: Path) -> Dict[str, Dict[str, str]]:
    # Memoised: attach_templates() calls this once per COMPONENT, but components
    # share templates by type — 332 components resolve to only 26 template files.
    try:
        names = excel_cache.sheet_names(path, engine="openpyxl")
    except Exception:
        return {}
    if "OperatingPoints" not in names:
        return {}
    df = excel_cache.read_sheet(path, "OperatingPoints", header=None, engine="openpyxl")
    if df.empty or df.shape[1] < 3:
        return {}
    header = df.iloc[0, 2:]  # parameters start at column C
    labels = [str(v).strip() for v in header if str(v).strip() not in ("", "nan", "None")]
    params: Dict[str, Dict[str, str]] = {}
    for raw in labels:
        params[raw] = {"position": "", "parameter": raw, "unit": ""}
    return params

_HE_SHEETS = ("OperatingPoints-HotSide", "OperatingPoints-ColdSide")

def _read_parameters_from_he_sides(path: Path) -> Dict[str, Dict[str, str]]:
    try:
        names = excel_cache.sheet_names(path, engine="openpyxl")
    except Exception:
        return {}
    params: Dict[str, Dict[str, str]] = {}
    for sh in _HE_SHEETS:
        if sh not in names:
            continue
        try:
            df = excel_cache.read_sheet(path, sh, header=None, engine="openpyxl")
        except Exception:
            continue
        if df.empty:
            continue
        header = df.iloc[0, :]
        labels = [str(v).strip() for v in header if str(v).strip() not in ("", "nan", "None")]
        # Side hint embedded via sheet name
        for raw in labels:
            params[raw] = {"position": sh, "parameter": raw, "unit": ""}
    return params

def _read_template_parameters_legacy(path: Path) -> Dict[str, Dict[str, str]]:
    # The original relied on pd.read_excel() RAISING for a missing sheet to try
    # the next candidate. That can't be memoised (a raise stores nothing, so the
    # miss path would hit the disk on every call), so the sheet list is checked
    # up front instead — same outcome, no exception per attempt. The try/except
    # stays as a safety net for a present-but-unreadable sheet.
    try:
        names = excel_cache.sheet_names(path, engine="openpyxl")
    except Exception:
        return {}

    df = None
    for candidate in ("Parameters", "Parameter", "PARAMETERS"):
        if candidate not in names:
            continue
        try:
            df = excel_cache.read_sheet(path, candidate, engine="openpyxl")
            break
        except Exception:
            df = None
    if df is None:
        return {}
    params: Dict[str, Dict[str, str]] = {}
    for _, row in df.iterrows():
        raw = str(row.get("Parameter", "")).strip()
        if raw:
            params[raw] = {"position": "", "parameter": raw, "unit": ""}
    return params

# =============================================================================
# STRICT TEMPLATE MATCHING (Option C) — Backward compatible wrapper
# =============================================================================
def attach_templates(components, template_dir: Path, *args, recursive=True, **kwargs):
    """
    Backward-compatible entry point.

    Accepts either:
    • NEW (Option C): attach_templates(components, template_dir, TYPE_MAP, recursive=True)
    • OLD (legacy):   attach_templates(components, template_dir, recursive=True)

    In the OLD case, a TypeError will be raised to prompt providing TYPE_MAP,
    but we avoid the Python error "multiple values for argument 'recursive'".
    """
    # Detect TYPE_MAP passed by keyword
    type_map = kwargs.pop('type_map', None)

    # Detect TYPE_MAP or legacy call via positional args
    if args:
        first = args[0]
        if isinstance(first, dict):
            type_map = first
        elif isinstance(first, bool):
            # Legacy call where the 3rd positional was 'recursive'
            recursive = first

    if type_map is None:
        raise TypeError(
            "attach_templates requires TYPE_MAP (Option C). "
            "Call as: attach_templates(components, template_dir, TYPE_MAP, recursive=True)"
        )

    # ---- STRICT: template stem must equal TYPE key (uppercase) ----
    patterns = ["*.xlsx", "*.xlsm", "*.xls"]
    files: List[Path] = []
    for pat in patterns:
        files.extend(template_dir.glob(pat))
    file_index = {f.stem.upper(): f for f in files}

    for comp in components:
        ctype = comp.component_type.upper().strip()

        # Validate type against TYPE_MAP
        if ctype not in type_map:
            log.warning("Component type '%s' not in TYPE_MAP — no template attached.", ctype)
            comp.template = None
            continue

        chosen = file_index.get(ctype)
        if not chosen:
            log.warning("Missing template for type '%s': expected %s.xlsx", ctype, ctype)
            comp.template = None
            continue

        # Parse parameters in order of preference
        params = _read_parameters_from_operatingpoints(chosen)
        if not params:
            params = _read_parameters_from_he_sides(chosen)
        if not params:
            params = _read_template_parameters_legacy(chosen)

        comp.template = Template(str(chosen), params)
        if not params:
            log.warning("Template '%s' contains NO parameter definitions.", chosen.name)
            
            
# =============================================================================
# READ PIPING LIST FROM PIPING_EXCEL
# =============================================================================

def read_piping_from_excel(path: Path) -> Dict[str, Dict[str, str]]:
    """
    Reads piping list from Excel.
    - Column A must be labeled 'Name' in first row
    - Pipe names like 'CX201 (794)' → 'CX201'
    - Uses first 5 characters only

    ✅ NEW:
    - ignores entries like "()"
    - ignores entries starting with "x" or "X"
    """

    try:
        # sheet_name=0 matches the original call, which omitted it (pandas default).
        df = excel_cache.read_sheet(path, 0, header=0, engine="openpyxl")
    except Exception as e:
        log.error("Failed to read piping excel %s: %s", path, e)
        return {}

    if df.empty or "Name" not in df.columns:
        log.warning("PIPING_EXCEL has no 'Name' column: %s", path)
        return {}

    result: Dict[str, Dict[str, str]] = {}

    for raw in df["Name"].dropna():
        raw_str = str(raw).strip()
        if not raw_str:
            continue

        # --------------------------------------------------------
        # ORIGINAL LOGIC
        # --------------------------------------------------------
        base = raw_str.split("(")[0].strip()

        # --------------------------------------------------------
        # ✅ NEW FILTERS (ONLY ADDITION)
        # --------------------------------------------------------

        # ignore empty result after split
        if not base:
            continue

        # ignore "()"
        if base in ("()", "( )"):
            continue

        # ignore names starting with x / X
        if base.lower().startswith("x"):
            continue

        # --------------------------------------------------------
        # ORIGINAL LOGIC CONTINUES
        # --------------------------------------------------------
        pipe_name = base[:5]

        result[pipe_name] = {
            "100%_BOL_Temperature_C": "",
            "100%_BOL_Pressure_bara": "",
            "100%_BOL_Mass_Flow_kgh": "",
            "Max._Operating_Temperature_C": "",
            "Max._Operating_Pressure_bara": "",
            "Max._Operating_Mass_Flow_kgh": "",
            "Pipe_Diameter_mm": "",
        }

    log.info("Loaded %d pipe entries from PIPING_EXCEL", len(result))

    return result