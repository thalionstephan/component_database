# please read README.txt before running

import os # for operating system functionalities
import sys # for system-specific parameters and functions
import time # time module
import pandas as pd # Importing panda library to manipulate Excel data
import numpy as np
from openpyxl import Workbook, load_workbook # for ExtractData
from openpyxl.styles import PatternFill # for ExtractData
import gc
import re
import socket
import traceback

from toolbox import excel_cache
from toolbox.gt_files import safe_remove
from toolbox.gt_session import (
    GTSessionCache, close_documents, close_sessions, load_gt_api, open_document, open_template, wait_for_port as _wait_for_port,
)
from toolbox.progress import OperationCancelled
from component_creation.core.run_context import RunContext

# Run state lives in run_context.RunContext (one fresh instance per run_model_generation call).

Folder_01 = "01_Standalone"
Folder_02 = "02_ExternalSubassembly"


simulation_result_excel = "simulation_results.xlsx"

# Port sizes and the flow/pressure converters live in toolbox/units.py (WP-R4); the names
# stay importable from here.
from toolbox.units import (  # noqa: F401
    DN_TO_MM, OD_TO_MM, OD_WITHDRAWN, G_INCH_TO_DN, _VULGAR_FRACTIONS, _DESIGNATION_RE,
    _G_SIZE_RE, _g_thread_inches, _designation_to_mm, is_size_designation,
    convert_dn_to_mm, convert_flow_to_m3h, convert_pressure_to_bar,
)


class ProcessingContext:
    def __init__(self, df, mapping_path, short_name, units, doc=None, run=None):
        # The RunContext of the run this sheet belongs to; the part handlers
        # reach the GT documents and units through it (ctx.run.doc_gtc ...).
        self.run = run
        self.df = df
        self.mapping_path = mapping_path
        self.short_name = short_name
        self.units = units
        # The document whose parts are being processed (GTC or GTM stage).
        self.doc = doc
        
        
#define results list to be sent to gui
def save_result(run, supplier_name, sheet_name, short_name, relative_error):
    run.results.append({
        "supplier": supplier_name,
        "pdm": sheet_name,
        "component": short_name,
        # None = comparison could not be computed. Translated here so the GUI
        # result window says so explicitly instead of rendering a blank cell
        # (show_result_window falls back on `or r.get("status")`, and None is
        # falsy, so an un-translated None would just show as empty).
        "error": NOT_VERIFIED if relative_error is None else relative_error,
    })
    
class ComponentBuildError(Exception):
    """One or more part handlers failed, so the model would carry template values."""


def _run_of(args, kwargs):
    """The RunContext behind a handler call (handlers get (part, object, sheet, ctx))."""
    ctx = kwargs.get("ctx")
    if ctx is None and len(args) > 3:
        ctx = args[3]
    return getattr(ctx, "run", None)


#process wrapper
def make_safe_process(func):
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except OperationCancelled:
            raise
        except Exception as e:
            print("===================================")
            print(f"ERROR in {func.__name__}")
            print(f"ARGS: {args}")
            print(f"KWARGS: {kwargs}")
            print(f"DETAIL: {e}")
            print("===================================")
            # Remember the failure: a model saved after a failed handler holds
            # template values, so the caller must not save it as a success.
            run = _run_of(args, kwargs)
            if run is not None:
                part_name = args[0] if args else kwargs.get("part_name")
                run.part_errors.append((func.__name__, part_name, repr(e)))
            return None
    return wrapper


def _raise_if_part_errors(run, stage):
    if run.part_errors:
        details = "; ".join(
            f"{name}({part}): {err}" for name, part, err in run.part_errors)
        raise ComponentBuildError(f"{stage}: {details}")


def _close_doc(doc):
    """Close a GT document; never raises (a close failure must not mask the cause)."""
    if doc is None:
        return
    try:
        doc.close()
    except Exception as e:
        print(f"[WARNING] Could not close document: {e}")

    
#Clean files

def cleanup_simulation_files(path_01, short_name):

    print("===================================")
    print("[DEBUG] Cleaning up simulation files")
    print("===================================")

    extensions = [".dat", ".out", ".glx", ".wrn", ".sim", ".err"]

    deleted_files = []

    for file in os.listdir(path_01):
        if any(file.endswith(ext) for ext in extensions) and file.startswith(short_name):

            file_path = os.path.join(path_01, file)

            if safe_remove(file_path):
                deleted_files.append(file)
            
                if not deleted_files:
                    print("[DEBUG] No files deleted")
            
                print("[DONE] Cleanup finished")
    
    
def get_excel_single(ctx, excel_var):

    df = ctx.df
    df.columns = range(len(df.columns))

    excel_var = str(excel_var).strip()

    print(f"[DEBUG] Searching SINGLE var: {excel_var}")

    for col in df.columns:
        for row in range(len(df)):

            cell = str(df.loc[row, col]).strip()

            if cell == excel_var:

                val = df.loc[row, col + 1] if col + 1 < len(df.columns) else None
                unit = df.loc[row, col + 2] if col + 2 < len(df.columns) else None

                print(f"[DEBUG] SINGLE Value: {val}")
                print(f"[DEBUG] Unit: {unit}")

                return val, unit

    print(f"[ERROR] SINGLE '{excel_var}' NOT FOUND")
    return None, None

def get_excel_table(ctx, excel_var):

    df = ctx.df
    df.columns = range(len(df.columns))

    excel_var = str(excel_var).strip()

    print(f"[DEBUG] Searching TABLE header: {excel_var}")

    for col in df.columns:
        for row in range(len(df)):

            cell = str(df.loc[row, col]).strip()

            if cell == excel_var:

                print(f"[DEBUG] Found TABLE '{excel_var}' at row {row}, col {col}")

                if row + 1 >= len(df):
                    # The header is the last row: no unit row, no data rows.
                    print(f"[WARNING] TABLE '{excel_var}' header is the last row - no data")
                    return [], None

                unit = df.loc[row + 1, col]

                values = []
                data_row = row + 2

                while data_row < len(df):

                    val = df.loc[data_row, col]

                    if pd.isna(val):
                        break

                    try:
                        values.append(float(val))
                    except:
                        break

                    data_row += 1

                print(f"[DEBUG] TABLE Values: {values[:5]} (len={len(values)})")
                print(f"[DEBUG] Unit: {unit}")

                return values, unit

    print(f"[ERROR] TABLE '{excel_var}' NOT FOUND")
    return None, None
 
 
#==============================================================================
# Validate validity of results
#==============================================================================   
def validate_physical_values(Q, dp, name=""):

    if Q is None or dp is None:
        print(f"[CRITICAL] Missing values in {name}")
        return False

    if Q <= 0:
        print(f"[CRITICAL] Invalid flow (Q <= 0) in {name}")
        return False

    if dp <= 0:
        print(f"[CRITICAL] Invalid pressure drop (dp <= 0) in {name}")
        return False

    if Q > 1e6:
        print(f"[WARNING] Unrealistic flow in {name}")

    if dp > 100:
        print(f"[WARNING] Unrealistic pressure drop in {name}")

    return True

def validate_regression_input(Q_vals, dp_vals):

    if len(Q_vals) < 2:
        print("[CRITICAL] Not enough regression points")
        return False

    if any(q <= 0 for q in Q_vals):
        print("[CRITICAL] Invalid Q in regression data")
        return False

    if any(dp <= 0 for dp in dp_vals):
        print("[CRITICAL] Invalid DP in regression data")
        return False

    return True


def validate_flow_table(dp, q, label=""):
    """
    Refuse a pressure-drop / flow table GT-SUITE would reject at publish time.

    A table is acceptable when dp and q have the same length, hold at least two
    points, are all finite and non-negative, the flow rises strictly from point
    to point and the pressure drop never falls. (A plateau in dp with rising
    flow is a vertical step and still monotone; a flow that repeats or falls
    is not a function of dp.)

    Raises ValueError naming the first offending index and the values.
    """
    where = f" in {label}" if label else ""
    dp, q = list(dp), list(q)

    if len(dp) != len(q):
        raise ValueError(f"flow table{where}: dp has {len(dp)} points but flow has {len(q)}")
    if len(dp) < 2:
        raise ValueError(f"flow table{where}: needs at least 2 points, has {len(dp)}")

    for i, (d, f) in enumerate(zip(dp, q)):
        try:
            d, f = float(d), float(f)
        except (TypeError, ValueError):
            raise ValueError(f"flow table{where}: point {i} is not numeric (dp={dp[i]!r}, flow={q[i]!r})")
        if not (np.isfinite(d) and np.isfinite(f)):
            raise ValueError(f"flow table{where}: point {i} is not finite (dp={d}, flow={f})")
        if d < 0 or f < 0:
            raise ValueError(f"flow table{where}: point {i} is negative (dp={d}, flow={f})")

    for i in range(1, len(q)):
        if not float(q[i]) > float(q[i - 1]):
            raise ValueError(
                f"flow table{where}: flow does not increase at point {i} "
                f"(flow[{i - 1}]={q[i - 1]}, flow[{i}]={q[i]}; dp[{i - 1}]={dp[i - 1]}, dp[{i}]={dp[i]})")
        if float(dp[i]) < float(dp[i - 1]):
            raise ValueError(
                f"flow table{where}: pressure drop decreases at point {i} "
                f"(dp[{i - 1}]={dp[i - 1]}, dp[{i}]={dp[i]}; flow[{i - 1}]={q[i - 1]}, flow[{i}]={q[i]})")



################################################################################################################################################################
#%%   Get Value and Process Functions for Each Component in the Models 
################################################################################################################################################################ 
  
def get_attribute_value_and_unit(ctx, excel_variable, attribute_name):

    df = ctx.df
    df.columns = range(len(df.columns))

    try:
        # FIND COLUMN
        for col in df.columns:
            if excel_variable in df[col].values.tolist():
                attribute_col = col
                break
        else:
            return None, None

        attribute_row = (df[attribute_col] == excel_variable).idxmax()

        CalcData = [
            "ValveFlowArray",
            "ValveFlowRate",
            "ValveFlowRate2",
            "FlowRateFilter",
            "ValveAngleCoefficient",
            "FlowRateSensor",
            "SensorFlowRate",
            "SensorPressureDifference",
            "WDFlowRate"
        ]

        # =========================
        # TABLE
        # =========================
        if attribute_name in CalcData:

            if attribute_row + 1 >= len(df):
                # The header is the last row: no unit row, no data rows.
                return [], None

            values = []
            row = attribute_row + 2
            unit = df.loc[attribute_row + 1, attribute_col]

            while row < len(df):

                val = df.loc[row, attribute_col]

                if pd.isna(val):
                    break

                try:
                    values.append(float(val))
                except:
                    break

                row += 1

            return values, unit

        # =========================
        # SINGLE
        # =========================
        else:
            value = df.loc[attribute_row, attribute_col + 1] if attribute_col + 1 < len(df.columns) else None
            unit  = df.loc[attribute_row, attribute_col + 2] if attribute_col + 2 < len(df.columns) else None

            return value, unit

    except:
        return None, None


    
def mapping_sheet_for(short_name):
    """
    Which sheet of VariableMapping.xlsx describes a component type.

    Shared by call_variable_mapping() (which reads the values) and
    resolve_excel_dp_unit() (which reads one column's unit back), so the two
    cannot end up looking at different sheets for the same component.
    """
    return {
        "FT": "MappingFilter",
        "F":  "MappingSensor",
        "CV": "MappingCV",
        "H":  "MappingH",
        "WD": "MappingWD",
    }.get(short_name, "MappingValve")


def call_variable_mapping(ctx, attribute_names):

    import pandas as pd

    print("===================================")
    print("[DEBUG] VARIABLE MAPPING START")
    print(f"Component short_name: {ctx.short_name}")
    print(f"Requested attributes: {attribute_names}")

    # =========================
    # SELECT MAPPING SHEET
    # =========================
    sheet_name_map = mapping_sheet_for(ctx.short_name)

    # Memoised: this used to re-read VariableMapping.xlsx from disk on every
    # call (31 ms), and this function runs 12-13x per PV/SV/BV component.
    mapping_dict = excel_cache.read_mapping(ctx.mapping_path, sheet_name_map)

    attributes = {}
    units = {}

    # =========================
    # TABLE VARIABLES
    # =========================
    CalcData = [
        "ValveFlowArray",
        "ValveFlowRate",
        "ValveFlowRate2",
        "FlowRateFilter",
        "ValveAngleCoefficient",
        "FlowRateSensor",
        "SensorFlowRate",
        "SensorPressureDifference",
        "WDFlowRate"
    ]

    # =========================
    # PROCESS ATTRIBUTES
    # =========================
    for attr in attribute_names:

        print(f"\n[DEBUG] Processing attribute: {attr}")

        excel_var, short_gt = mapping_dict.get(attr, (None, None))

        if pd.isna(excel_var) or pd.isna(short_gt):
            print("[WARNING] No mapping found")
            continue

        excel_vars = [v.strip() for v in str(excel_var).split(",")]
        short_gts  = [v.strip() for v in str(short_gt).split(",")]

        for var, gt in zip(excel_vars, short_gts):

            print(f"[DEBUG] Mapping: {var} → {gt}")

            # =========================
            # GET VALUE
            # =========================
            if attr in CalcData:
                value, unit = get_excel_table(ctx, var)

                if value is None or len(value) == 0:
                    print(f"[ERROR] TABLE not found or empty for {var}")
                    continue

                attributes[gt] = value

            else:
                value, unit = get_attribute_value_and_unit(ctx, var, attr)

                if value is None or pd.isna(value):
                    print(f"[ERROR] Invalid or missing value for {var}")
                    continue

                if isinstance(value, str):
                    text = value.strip()
                    if text in ("", "-", "nan"):
                        print(f"[ERROR] Empty value {value!r} for {var}")
                        continue
                    if not is_size_designation(text):
                        try:
                            value = float(text.replace(",", "."))
                        except ValueError:
                            print(f"[ERROR] Non-numeric value {value!r} for {var} "
                                  "- treated as missing, not passed to GT")
                            continue

                attributes[gt] = [value]

            # =========================
            # DEBUG RAW INPUT
            # =========================
            print(f"[DEBUG] RAW value = {value} ({type(value)})")
            print(f"[DEBUG] RAW unit  = {unit} ({type(unit)})")

            # =========================
            # UNIT HANDLING (SAFE)
            # =========================

            # SPECIAL CASE: size designations carry no unit (DN15, G 1/2)
            if is_size_designation(value):
                units[gt] = ctx.units['No Unit']
                print(f"[DEBUG] Size designation {value!r} for {gt} → No Unit")
                continue

            # HANDLE VALID STRING UNITS
            if isinstance(unit, str):
                unit_clean = unit.strip()

                if unit_clean in ['', '-', 'nan']:
                    print(f"[DEBUG] Empty unit for {gt}")
                    units[gt] = ctx.units['No Unit']

                elif unit_clean in ctx.units:
                    units[gt] = ctx.units[unit_clean]
                    print(f"[DEBUG] Using unit '{unit_clean}' for {gt}")

                else:
                    print(f"[WARNING] Unknown unit '{unit_clean}' → fallback")
                    units[gt] = ctx.units['No Unit']

            # HANDLE NaN / FLOAT / NONE
            else:
                if pd.isna(unit):
                    print(f"[DEBUG] Unit is NaN for {gt}")
                else:
                    print(f"[DEBUG] Invalid unit type: {unit} ({type(unit)})")

                units[gt] = ctx.units['No Unit']

    # =========================
    # FINAL DEBUG
    # =========================
    print("\n[DEBUG] FINAL ATTRIBUTES:")
    print(attributes)

    print("[DEBUG] FINAL UNITS:")
    print(units)

    print("[DEBUG] TYPE CHECK:")
    for k, v in attributes.items():
        print(f"ATTR[{k}] -> {type(v)} inner={type(v[0]) if v else None}")

    for k, v in units.items():
        print(f"UNIT[{k}] -> {type(v)}")

    print("===================================")

    return attributes, units

# The WD template names its pipe OBJECTS "Main" and "Condensate"; the parts
# using them are called 'Main-Inlet.Pipe', 'Condensate-Outlet-Pipe' and so on,
# so the diameter is chosen by the object name.
WD_PIPE_ATTRIBUTES = {"Main": "MainPipeDia", "Condensate": "CondensPipeDia"}


def process_pipe_wd(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)

    if part is None:
        return

    attr_name = WD_PIPE_ATTRIBUTES.get(object_name)

    if attr_name is None:
        return

    attributes, units = call_variable_mapping(ctx, [attr_name])

    values = attributes.get("D1") if attributes else None

    if not values:
        raise ValueError(f"{attr_name}: no pipe diameter on the sheet for part {part_name}")

    mm = _valid_diameter_mm(values[0])

    if mm is None:
        raise ValueError(f"{attr_name}: {values[0]!r} is not a usable port size (part {part_name})")

    part.attribute_values.copy_values({"D1": [mm]}, {"D1": ctx.units["mm"]})


_VOLUME_UNIT_FACTORS_TO_LITRE = {
    "l": 1.0, "liter": 1.0, "litre": 1.0, "liters": 1.0, "litres": 1.0,
    "m^3": 1000.0, "m3": 1000.0, "m\u00b3": 1000.0,
    "cm^3": 0.001, "cm3": 0.001, "cm\u00b3": 0.001, "ml": 0.001,
}


def volume_to_litres(value, unit):
    """
    A volume in litres, from the sheet's unit text (l, liter, m^3, m3, cm^3,
    ml; case-insensitive). A blank unit cell means litres, the WD sheets'
    convention. Any other unit raises ValueError: a guess would scale the
    volume wrongly.
    """
    if unit is None or (not isinstance(unit, str) and pd.isna(unit)):
        return value
    key = str(unit).strip().lower()
    if key in ("", "-", "nan"):
        return value
    if key not in _VOLUME_UNIT_FACTORS_TO_LITRE:
        raise ValueError(f"Volume unit {unit!r} is not one of l, m^3, cm^3, ml")
    return value * _VOLUME_UNIT_FACTORS_TO_LITRE[key]


def _sheet_unit_of(ctx, attribute_name):
    """The raw unit text of a mapped single value on the sheet (None when absent)."""
    mapping = excel_cache.read_mapping(ctx.mapping_path, mapping_sheet_for(ctx.short_name))
    excel_var, _ = mapping.get(attribute_name, (None, None))
    if pd.isna(excel_var):
        return None
    _, unit = get_attribute_value_and_unit(ctx, str(excel_var).split(",")[0].strip(), attribute_name)
    return unit


def process_flowsplit_wd(part_name, object_name, sheet_name, ctx):

    print("\n===================================")
    print("[DEBUG] ENTER process_flowsplit_wd")
    print(f"Part: {part_name}")
    print(f"Object: {object_name}")
    print("===================================")

    part = ctx.run.doc_gtc.parts.get_part(part_name)

    if part is None:
        print(f"[WD] FlowSplit not found: {part_name}")
        return

    # =========================
    # MAPPING
    # =========================
    attributes, units = call_variable_mapping(ctx, ["Volume", "ExpansionDiameter"])

    print("\n[DEBUG] RAW ATTRIBUTES:", attributes)
    print("[DEBUG] RAW UNITS:", units)

    # ✅ TYPE CHECK
    for k, v in attributes.items():
        print(f"[TYPE] ATTR[{k}] -> {type(v)} | inner: {type(v[0]) if v else None}")

    for k, v in units.items():
        print(f"[TYPE] UNIT[{k}] -> {type(v)}")

    if not attributes or "VOL" not in attributes:
        print("[WD] Missing Volume")
        return

    # =========================
    # VOLUME
    # =========================
    try:
        V_raw = attributes["VOL"][0]
        print(f"[DEBUG] V_raw: {V_raw} ({type(V_raw)})")

        V = float(V_raw)
    except Exception as e:
        print("[WD] Invalid Volume:", e)
        return

    # The sheet's unit decides; GT gets litres.
    V = volume_to_litres(V, _sheet_unit_of(ctx, "Volume"))
    V_m3 = V / 1000.0

    # =========================
    # GEOMETRY
    # =========================
    import math

    r = ((3 * V_m3) / (4 * math.pi)) ** (1/3)
    r_mm = float(r * 1000)

    print(f"[DEBUG] r_mm: {r_mm}")

    # =========================
    # DIAMETER
    # =========================
    if "DIAC" not in attributes:
        print("[WD] DIAC missing → fallback")

        val, _ = get_excel_single(ctx, "Hauptstrom Nennweite")
        print(f"[DEBUG] fallback raw DN: {val} ({type(val)})")

        Dia = convert_dn_to_mm(val)
    else:
        val = attributes["DIAC"][0]
        print(f"[DEBUG] DIAC raw: {val} ({type(val)})")

        Dia = convert_dn_to_mm(val)

    if Dia is None:
        print("[WD] Invalid diameter value")
        return

    Dia = float(Dia)

    print(f"[DEBUG] Dia (mm): {Dia}")

    # =========================
    # BEFORE WRITE → CRITICAL DEBUG
    # =========================
    print("\n[DEBUG] FINAL VALUES BEFORE WRITE")
    print(f"VOL = {V} ({type(V)})")
    print(f"DIAEXP1 = {Dia} ({type(Dia)})")
    print(f"LEN1 = {r_mm} ({type(r_mm)})")

    try:
        print("\n[DEBUG] UNIT LOOKUP TEST")
        print("VOL unit key type:", type("VOL"))
        print("Units['L']:", ctx.run.units['L'])

    except Exception as e:
        print("[DEBUG] UNIT ACCESS FAILED:", e)

    # =========================
    # WRITE TO GT
    # =========================
    part.attribute_values['VOL'].set_value([V], ctx.run.units['L'])
    part.attribute_values['DIAC'].set_value([Dia], ctx.run.units['mm'])
    part.attribute_values['DX'].set_value([r_mm], ctx.run.units['mm'])

    print("[WD OK] FlowSplit write successful")
    
def process_hysteresis(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)

    if part is None:
        return

    # MappingWD keys, not GT names. "Threshold close" -> THRES1 and
    # "Threshold open" -> THRES2 as the mapping sheet pairs them. OutputHysteresis
    # (Y2) is left out: its mapping row points at "Kondensat Nennweite", a pipe
    # size, so the template value is kept until that row is corrected.
    attributes, units = call_variable_mapping(ctx, [
        "ThresholdOpen",
        "ThresholdClose",
    ])
    
    print("[WD DEBUG] Hysteresis attributes:", attributes)

    if not attributes:
        return

    part.attribute_values.copy_values(attributes, units)

    print("[WD] Hysteresis updated")

    
# Smoothing of the cracking step of a check valve (owner's spec, 2026-12-11).
# A supplier table jumps from zero flow to the first flow point within a few
# mbar; the owner wants that rise smooth. The zero-flow start point is moved
# CV_RAMP_FRACTION below the first flow point and CV_SMOOTHING_POINTS points
# on a monotone S-curve are put in between. Every supplier point from index 1
# on is kept exactly, so the smoothed table still passes through all of them.
CV_SMOOTHING_POINTS = 8
CV_RAMP_FRACTION = 0.2


def smooth_cracking_step(dp, q, n_insert=CV_SMOOTHING_POINTS):
    """
    Return (dp_new, q_new), new lists, with the cracking step turned into a ramp.

    The start point (dp[0], 0) moves to min(dp[0], (1 - CV_RAMP_FRACTION)*dp[1])
    (a crack point that already lies further down stays, so a gentle curve is
    never made steeper). Between it and the first flow point (dp[1], q[1]),
    n_insert points at equal dp spacing are placed on a cubic Hermite curve:
    slope 0 at the start, slope m1 at the end, where m1 is the slope of the
    next table segment (or the secant when there is none), clamped to
    [0, 3*secant] so the curve stays monotone (Fritsch-Carlson).

    A table that does not have the shape dp[1] > dp[0] >= 0, q[0] == 0,
    q[1] > 0 is returned as unchanged copies, with a printed reason.
    """
    dp_in, q_in = list(dp), list(q)

    def skip(reason):
        print(f"[CV] Smoothing skipped: {reason}")
        return list(dp_in), list(q_in)

    if len(dp_in) != len(q_in):
        return skip(f"table lengths differ (dp={len(dp_in)}, q={len(q_in)})")
    if len(dp_in) < 2:
        return skip(f"table has {len(dp_in)} point(s), need at least 2")
    if q_in[0] != 0:
        return skip(f"first flow point is {q_in[0]}, not 0")
    if not q_in[1] > 0:
        return skip(f"second flow point is {q_in[1]}, not > 0")
    if not dp_in[1] > dp_in[0] >= 0:
        return skip(f"pressure points {dp_in[0]}, {dp_in[1]} are not 0 <= dp0 < dp1")
    if n_insert < 1:
        return skip("no points to insert")

    dp1, q1 = float(dp_in[1]), float(q_in[1])
    dp_start = min(float(dp_in[0]), (1.0 - CV_RAMP_FRACTION) * dp1)
    h = dp1 - dp_start
    secant = q1 / h
    if len(dp_in) >= 3 and dp_in[2] > dp1:
        m1 = (q_in[2] - q1) / (dp_in[2] - dp1)
    else:
        m1 = secant
    m1 = min(max(m1, 0.0), 3.0 * secant)

    dp_new, q_new = [dp_start], [0.0]
    for k in range(1, n_insert + 1):
        t = k / (n_insert + 1)
        dp_new.append(dp_start + t * h)
        q_new.append(q1 * (3 * t**2 - 2 * t**3) + h * m1 * (t**3 - t**2))
    dp_new.extend(float(v) for v in dp_in[1:])
    q_new.extend(float(v) for v in q_in[1:])

    print(f"[CV] Cracking step smoothed: start {dp_in[0]} -> {dp_start:.6g}, "
          f"{n_insert} points inserted before dp={dp1:.6g}")
    return dp_new, q_new


def _read_valve_lift_time_s(ctx):
    """The supplier's valve lift time in seconds, or None (with a printed note)."""
    attributes, units = call_variable_mapping(ctx, ["ValveLiftTime"])
    values = attributes.get("TAU")
    if not values:
        print("[CV] No Valve Lift Time on the sheet - template TimeConstant kept")
        return None
    try:
        value = float(values[0])
    except (TypeError, ValueError):
        print(f"[CV] Valve Lift Time {values[0]!r} is not numeric - template TimeConstant kept")
        return None
    if value != value:  # NaN
        print("[CV] Valve Lift Time is empty - template TimeConstant kept")
        return None
    unit = units.get("TAU")
    if unit == ctx.units["s"]:
        return value
    if "ms" in ctx.units and unit == ctx.units["ms"]:
        return value / 1000.0
    print(f"[WARNING] [CV] Valve Lift Time unit {unit!r} is neither s nor ms - "
          "template TimeConstant kept")
    return None


def process_check_valve(part_name, object_name, sheet_name,ctx):
    checkValve = ctx.run.doc_gtc.objects.get_object('CheckValve', object_name)
    checkValve = ctx.run.doc_gtc.parts.get_part(part_name)
    checkValve.part_name = sheet_name

    # TAU is a promoted parameter of the template (the part field reads
    # [TimeConstant]), so it is set there and never written on the part.
    tau = _read_valve_lift_time_s(ctx)
    if tau is not None:
        try:
            ctx.run.doc_gtc.case_setup.parameters['TimeConstant'][0] = tau
            print(f"[CV] TimeConstant set to {tau} s")
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            print(f"[WARNING] [CV] Parameter 'TimeConstant' not found in the template "
                  f"({exc!r}) - template default kept")

    attributes, units = call_variable_mapping(ctx, ["ValveFlowRate"])
    # The part gets the smoothed table; the raw supplier table is returned,
    # because verification must compare against supplier data (the smoothed
    # table passes through every supplier point from index 1 on anyway).
    if not attributes.get("Q") or not attributes.get("DP"):
        raise ValueError(f"{sheet_name}: no Volume Flow / Pressure Drop table on the sheet")
    validate_flow_table(attributes["DP"], attributes["Q"], f"{sheet_name} (supplier table)")
    written = dict(attributes)
    written["DP"], written["Q"] = smooth_cracking_step(attributes["DP"], attributes["Q"])
    validate_flow_table(written["DP"], written["Q"], f"{sheet_name} (smoothed table)")
    checkValve.attribute_values.copy_values(written, units)
    
    valvepart = ctx.run.doc_gtc.parts.get_part(sheet_name)      
    # This section is used to access the plot and active them
    for plot in valvepart.plots.values():
        	plot.is_on = True
    return attributes
 
def process_derivative(part_name, object_name,sheet_name, ctx):
    Derivative = ctx.run.doc_gtc.objects.get_object('Derivative', object_name)
    Derivative = ctx.run.doc_gtc.parts.get_part(part_name)
    Derivative.part_name = 'Delay' # Renaming the part 
    Derivative.attribute_values['DERIV'].set_value('time')
    
def process_first_order_filter(part_name, object_name,sheet_name, ctx):
    Filter = ctx.run.doc_gtc.objects.get_object('FirstOrderFilter', object_name)
    Filter = ctx.run.doc_gtc.parts.get_part(part_name)
    Filter.part_name = 'Filter' # Renaming the part 
    Filter.attribute_values['TAUD'].set_value('0.01', ctx.run.units['s']) # 0.01 value will be override 

def process_gain(part_name, object_name, sheet_name, ctx):

    Gain = ctx.run.doc_gtc.objects.get_object('Gain', object_name)
    Gain = ctx.run.doc_gtc.parts.get_part(part_name)

    if Gain is None:
        return

    # =============================
    # CASE 1: WD (NEU)
    # =============================
    if ctx.short_name == "WD":

        Gain.part_name = 'Gain'
        attributes, units = call_variable_mapping(ctx, ["Gain"])

        if not attributes or "GAIN" not in attributes:
            print("[WD] No Gain mapping found")
            return

        val = attributes['GAIN'][0]

        if val is None or val == 0:
            print("[WD] Invalid gain input")
            return

        # KERNLOGIK
        inverted = 1.0 / float(val)
        attributes['GAIN'] = [inverted]
        Gain.attribute_values.copy_values(attributes, units)
        print(f"[WD] Gain inverted: {val} → {inverted}")

        return

    # =============================
    # CASE 2: DEFAULT (bestehend)
    # =============================
    Gain.part_name = 'Percentage-to-mm'
    attribute_names = ["ValveLiftGain"]
    attributes, units = call_variable_mapping(ctx, attribute_names)

    value = attributes['GAIN'][0] / 100    
    attributes['GAIN'] = [value]

    Gain.attribute_values.copy_values(attributes, units)
    
def process_pid_controller(part_name, object_name, sheet_name,ctx):
    PIDControl = ctx.run.doc_gtc.objects.get_object('PIDController', object_name)
    PIDControl = ctx.run.doc_gtc.parts.get_part(part_name)
    PIDControl.part_name = 'PIDController' # Renaming the part 
    
    attribute_names = ["ValveLiftPID"]
    attributes, units = call_variable_mapping(ctx, attribute_names)
    PIDControl.attribute_values.copy_values(attributes, units)
 
def process_pipe_round(part_name, object_name, sheet_name, ctx):

    Pipe = ctx.run.doc_gtm.objects.get_object('PipeRound', object_name)
    Pipe = ctx.run.doc_gtm.parts.get_part(part_name)

    if Pipe is None:
        print(f"PipeRound part not found: {part_name}")
        return

    attributes, units = call_variable_mapping(ctx, ["RefDia"])

    Pipe.attribute_values.copy_values(attributes, units)
    
def _valid_diameter_mm(raw):
    """A port-size cell as a finite diameter > 0 in mm, or None."""
    if raw is None:
        return None
    try:
        mm = convert_dn_to_mm(raw)
        mm = float(mm)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(mm) or mm <= 0:
        return None
    return mm


def _pipe_diameter_to_write(ctx, mapping_name):
    """
    (attributes, units) to write for a pipe's diameter, in mm with the mm unit,
    or None when the sheet gives no diameter at all.

    Source: the mapped row, then the plain "Nennweite" row. A diameter that is
    present but cannot be turned into a finite value > 0 raises ValueError: the
    pipe would keep the template's diameter while the run reports success.
    Only a diameter that is absent (no row, blank cell) is skipped - the
    diameter is optional, the template value then stays and a warning says so.
    """
    attributes, units = call_variable_mapping(ctx, [mapping_name])

    if not attributes:
        print(f"[DEBUG] {mapping_name} not found -> fallback to Nennweite")

        value, _ = get_excel_single(ctx, "Nennweite")

        if value is None or pd.isna(value):
            print(f"[WARNING] No {mapping_name} and no Nennweite on the sheet - "
                  "template pipe diameter kept")
            return None

        val_mm = _valid_diameter_mm(value)

        if val_mm is None:
            raise ValueError(f"Nennweite {value!r} is not a usable port size")

        print(f"[DEBUG] Fallback DN {value} -> {val_mm} mm")
        return {"D1": [val_mm]}, {"D1": ctx.units["mm"]}

    converted = {}
    converted_units = dict(units)

    for key, values in attributes.items():
        if not values or values[0] is None or pd.isna(values[0]):
            raise ValueError(f"{mapping_name} ({key}) is empty on the sheet")

        val_mm = _valid_diameter_mm(values[0])

        if val_mm is None:
            raise ValueError(f"{mapping_name} ({key}) {values[0]!r} is not a usable port size")

        converted[key] = [val_mm]
        converted_units[key] = ctx.units["mm"]

    return converted, converted_units


def process_pipe_inlet(part_name, object_name, sheet_name, ctx):

    # The stage's own document (GTC or GTM); run.doc_gtc is closed in the GTM stage.
    PipeInlet = ctx.doc.parts.get_part(part_name)

    if PipeInlet is None:
        print(f"PipeInlet not found: {part_name}")
        return

    resolved = _pipe_diameter_to_write(ctx, "PipeInletDia")

    if resolved is None:
        return

    PipeInlet.attribute_values.copy_values(*resolved)


def process_pipe_outlet(part_name, object_name, sheet_name, ctx):

    # The stage's own document: run.doc_gtm can still hold the
    # previous component's GTM while the GTC stage runs.
    part = ctx.doc.parts.get_part(part_name)

    if part is None:
        print(f"PipeOutlet part not found: {part_name}")
        return

    resolved = _pipe_diameter_to_write(ctx, "PipeOutletDia")

    if resolved is None:
        return

    part.attribute_values.copy_values(*resolved)


def process_position_switch(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = 'Position_Switch'

    attributes, units = call_variable_mapping(ctx, ["ValveLiftSwitch"])

    if attributes:
        part.attribute_values.copy_values(attributes, units)
    
# Sheet names that are NOT component data. Matched case-insensitively, as
# substrings of the sheet name: every other sheet in a supplier workbook is
# taken to be one component's data.
#
# Each entry needs its trailing comma. Three of them once sat here without
# one, so Python concatenated the literals into a single unmatchable
# "DataExstractedDataUebersicht" — and because the entries were capitalised
# while the sheet name is lower-cased, they could not have matched even with
# the commas. The sheets they exist to exclude (`DATA`, `Uebersicht`,
# `DataExstracted_RITAG`) were built as components instead, one per supplier,
# every run. Fixed 2026-09.
NON_DATA_SHEET_KEYWORDS = (
    "template",
    "change",
    "log",
    "general",
    "considerations",
    "pd mnr",
    "pdmnr",
    "overview",
    "readme",
    "tabelle",
    "sheet",
    "table",
    "dataexstracted",       # subsumed by "data", kept as the author wrote it
    "data",
    "uebersicht",
)


# The three exclusive modes of the GUI's "General" radio group.
#   yes : build everything, overwriting existing files
#   no  : build everything, but skip components that already exist
#   new : build only NEW PDM numbers, overwriting them
OVERWRITE_MODES = ("yes", "no", "new")


def is_new_pdm(sheet_name):
    """
    True for a "new" PDM number — one without the dotted structure.

    The database carries two generations of PDM number: the dotted
    `003.020.0024` form and the plain `2297` form. A sheet name with no `.`
    in it is the new form.
    """
    return "." not in str(sheet_name)


def overwrites_existing(overwrite_mode):
    """Whether the selected mode replaces a component that already exists."""
    return overwrite_mode in ("yes", "new")


def in_overwrite_scope(sheet_name, overwrite_mode):
    """
    Whether a sheet is in scope at all for the selected mode.

    Only "new" narrows the scope — to PDM numbers without the dotted
    structure. The other two modes build every data sheet, and differ only in
    what they do about files that already exist.
    """
    if overwrite_mode == "new":
        return is_new_pdm(sheet_name)

    return True


def sheets_to_build(sheet_names, overwrite_mode):
    """
    The sheets a run should build, in workbook order, logging why each of the
    others was skipped.

    Both filters live here rather than inline in creating_model_sequence(),
    because that function needs a live GT-SUITE session to reach — which is
    how the non-data keyword list managed to be broken for as long as it was.
    """
    for sheet_name in sheet_names:

        if not is_data_sheet(sheet_name):
            print(f"[SKIP] Ignoring non-data sheet: {sheet_name}")
            continue

        if not in_overwrite_scope(sheet_name, overwrite_mode):
            print(f"[SKIP] Not a new PDM number: {sheet_name}")
            continue

        yield sheet_name


def is_data_sheet(sheet_name):
    """
    True when a workbook sheet holds one component's data.

    The rule is "use what is in the workbook": every sheet is component data
    unless its name matches one of the known exceptions above.
    """
    clean = str(sheet_name).strip().lower()

    return not any(keyword in clean for keyword in NON_DATA_SHEET_KEYWORDS)


# Filter sheets spell the Kv column "KV"; hand-valve sheets spell it "Kv".
KV_TABLE_LABELS = ("KV", "Kv")


def sheet_has_kv_table(df):
    """
    True when a supplier sheet gives its flow characteristic as a lift/Kv
    table instead of a Δp/flow curve.

    Filters arrive in both shapes: the classic sheet has "Volume Flow" /
    "Pressure Drop" columns, the newer one a "Valve lift in fraction" column
    against a Kv column — the same shape hand valves use, which is why such a
    filter is built from the FT_KV templates and written the same way.

    Both decisions that depend on the shape call this one function — the
    template routing (resolve_short_name, reading the workbook) and the part
    processing (is_kv_driven, reading ctx.df) — so they cannot disagree.
    """
    probe = ProcessingContext(df=df, mapping_path=None, short_name=None, units=None)

    lift, _ = get_excel_table(probe, "Valve lift in fraction")

    if not lift:
        return False

    return any(get_excel_table(probe, label)[0] for label in KV_TABLE_LABELS)


# The template pair a lift/Kv filter is built from. It is a TEMPLATE name,
# never a component identity - see resolve_short_name(). Shared by the routing
# that picks the templates and the comparison that has to know which was used.
FT_KV_TEMPLATE = "FT_KV"


def is_kv_driven(ctx):
    """
    True when this component's characteristic IS a Kv: hand valves always, and
    filters whose sheet carries a lift/Kv table instead of a Δp/flow curve.

    One predicate governs everything that follows from that — which object the
    value is written into (`FlowPDropSimple`), which mapping row is read
    (`ValveFlowRate`), and how the component is verified (its Kv imposed at
    the standalone's inlet, the drop measured against 1 bar).

    It used to be three. `H` wrote a `FlowCoefficient` + `XYTable` pair,
    `FT_KV` a `FlowPDropSimple`, and this was the union of the two. Both
    templates now carry the single `FlowPDropSimple`, so the distinction has
    no referent left.

    For a filter this reads the sheet, so it is the same detector the template
    routing used (`resolve_short_name` -> FT_KV_TEMPLATE): the object written
    and the template opened cannot disagree.
    """
    if ctx.short_name == "H":
        return True

    return ctx.short_name == "FT" and sheet_has_kv_table(ctx.df)


# The whole pressure-loss reference of both Kv templates: one FlowPDropSimple
# object, spelled `CD-Simple` in the file. The lookup is case-sensitive, so
# this matches the templates exactly (`CD-`, not `Cd-`).
FLOW_PDROP_SIMPLE_OBJECT = ("FlowPDropSimple", "CD-Simple")


def report_object_library(run):
    """
    Log what the GTC's object library actually holds.

    Called when a pressure-loss reference will not resolve. The lookup keys are
    a GT template name plus an object name and both come from the template
    file, so a miss almost always means the template moved on without the code
    — worth one readable line rather than a bare `None` two frames up.
    """
    def describe(key):
        # `key['object_name']` is the proven shape (process_switch() reads the
        # library the same way). The template half is only wanted for the log,
        # so it degrades to the object name alone rather than losing the line.
        try:
            return f"{key['template_name']}:{key['object_name']}"
        except Exception:
            return str(key.get("object_name", key))

    try:
        entries = sorted(describe(key) for key in run.doc_gtc.objects.keys())
    except Exception as e:
        print(f"[DEBUG] Could not list the object library: {e}")
        return

    print(f"[DEBUG] object library holds: {', '.join(entries)}")


def rename_reference_object(run, sheet_name, template_name, base):
    """
    Give this component's pressure-loss object a PDM-unique name, so that
    every generated component does not carry the template's name for it.

    GT re-points every reference itself, verified live and in the saved XML —
    the part's `PLOSSREF` follows:

        before: PLOSSREF='CD-Simple'
        after : PLOSSREF='CD-Simple_2412'

    Worth doing even though components are used as EXTERNAL sub-assemblies,
    whose objects stay encapsulated: importing two hand valves into one GTM
    left the parent's object library untouched, so the names could not have
    met that way. But the parent's object view does not show nested content
    either, so that observation cannot distinguish "separate namespaces" from
    "not displayed", and a workflow that flattened a component into its parent
    would make two `CD-Simple` collide — silently, both valves then sharing
    one Kv. A unique name costs one rename.

    Must be called AFTER the value is written, because that write looks the
    object up by its template name.
    """
    obj = run.doc_gtc.objects.get_object(template_name, base)

    if obj is None:
        print(f"[WARNING] {base} not found - already renamed?")
        return False

    new_name = f"{base}_{sheet_name}"

    try:
        obj.object_name = new_name
    except Exception as e:
        print(f"[ERROR] Could not rename {base} to {new_name}: {e}")
        return False

    print(f"[DEBUG] {base} renamed to {new_name}")

    return True


def process_pressure_loss_conn(part_name, object_name, sheet_name, ctx):

    print("\n===================================")
    print("[DEBUG] PROCESS PRESSURE LOSS")
    print(f"Part: {part_name}")
    print(f"Object: {object_name}")
    print(f"Sheet/PDM: {sheet_name}")

    part = ctx.run.doc_gtc.parts.get_part(part_name)

    if part is None:
        print("[ERROR] Part not found")
        return None

    part.part_name = sheet_name

    ref = part.attribute_values["PLOSSREF"].get_value()
    print(f"[DEBUG] PLOSSREF: {ref}")

    # ==================================================
    # OBJECT SELECTION
    # ==================================================
    simple_obj = None
    ref_obj = None

    if is_kv_driven(ctx):
        simple_obj = ctx.run.doc_gtc.objects.get_object(*FLOW_PDROP_SIMPLE_OBJECT)

        if simple_obj is None:
            print("[ERROR] FlowPDropSimple object not found:"
                  f" {FLOW_PDROP_SIMPLE_OBJECT[1]}")
            report_object_library(ctx.run)
            return None

        print("[DEBUG] Using FlowPDropSimple object")

    else:
        ref_obj = ctx.run.doc_gtc.objects.get_object("FlowPDropTableRef", ref)

        if ref_obj is None:
            print(f"[ERROR] FlowPDropTableRef not found: {ref}")
            report_object_library(ctx.run)
            return None

        print("[DEBUG] Using FlowPDropTableRef object")

    # ==================================================
    # SELECT MAPPING
    # ==================================================
    # The Kv check comes first: it covers H, and the FT sheets that carry a
    # lift/Kv table instead of the Δp/flow columns FlowRateFilter would look
    # for. Both read the same row into the same object.
    if is_kv_driven(ctx):
        attribute_names = ["ValveFlowRate"]

    elif ctx.short_name == "F":
        attribute_names = ["FlowRateSensor"]

    elif ctx.short_name == "FT":
        attribute_names = ["FlowRateFilter"]

    elif ctx.short_name == "WD":
        attribute_names = ["WDFlowRate"]  # or correct mapping for your WD dp-table

    else:
        print(f"[ERROR] No mapping for {ctx.short_name}")
        return None

    attributes, units = call_variable_mapping(ctx, attribute_names)

    print("[DEBUG] ATTRIBUTES:")
    print(attributes)
    print("[DEBUG] ATTRIBUTE KEYS:", list(attributes.keys()))

    if not is_kv_driven(ctx):
        # The Δp/flow table of FT, F and WD. Without it the object would keep
        # the template's table while the component is reported as built.
        flow = attributes.get("FLOWF_VFR")
        dp = attributes.get("DPRP")

        if not flow or not dp:
            raise ValueError(
                f"{sheet_name}: no usable Volume Flow / Pressure Drop table "
                f"(found keys {sorted(attributes)})")

        validate_flow_table(dp, flow, f"{sheet_name} (FLOWF_VFR/DPRP)")

    # ==================================================
    # WRITE TO MODEL
    # ==================================================
    try:

        # ==================================================
        # FlowPDropSimple WRITE (H, and FT with a lift/Kv sheet)
        # ==================================================
        # One number, not a curve: VOLREF is the flow at which the object's
        # reference pressure drop is measured, and Kv IS that flow at 1 bar.
        # DPREF and RHOREF stay as the template ships them - for a Kv the
        # reference drop is always 1 bar, so the template is the right owner.
        # No VREFDIA either: this object derives its orifice area from VOLREF
        # alone, which is the whole point of moving off FlowCoefficient.
        if is_kv_driven(ctx):

            kv = resolve_reference_kv(ctx, attributes)

            if kv is None:
                return None

            warn_if_curve_is_discarded(attributes)

            try:
                simple_obj.attribute_values['VOLREF'].set_value(
                    [kv], ctx.run.units[INLET_FLOW_UNIT])

            except Exception as e:
                print(f"[ERROR] VOLREF write failed: {e}")
                return None

            print(f"[SUCCESS] VOLREF written: {kv} {INLET_FLOW_UNIT}")

            # Last, so the lookup above still finds the template name.
            rename_reference_object(ctx.run, sheet_name, *FLOW_PDROP_SIMPLE_OBJECT)

            # The Kv, under the name it was written as. process_boundary_flow()
            # reads it back to impose the same number on the standalone inlet,
            # so the imposed flow and the object's reference flow are one value
            # from one place and cannot drift apart.
            return {"VOLREF": [kv]}

        # ==================================================
        # STANDARD CASE
        # ==================================================
        else:

            ref_obj.attribute_values['flowtype'].set_value('Volume_Flow_Rate')

            print("[DEBUG] Writing FlowPDropTableRef")

            ref_obj.attribute_values.copy_values(attributes, units)

            print("[SUCCESS] FlowPDropTableRef written")

            return attributes  # ploss_data

    except Exception as e:
        print(f"[ERROR] write FAILED: {e}")
        if not is_kv_driven(ctx):
            # The table is the component; a failed write must not look built.
            raise
        return None
    
def process_proportional_valve(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = sheet_name

    attributes, units = call_variable_mapping(ctx, ["ValveReferenceDia", "ValveFlowArray"])

    if attributes:
        part.attribute_values.copy_values(attributes, units)
    
def process_switch_valve(part_name, object_name, sheet_name,ctx):
    valve = ctx.run.doc_gtc.objects.get_object('ValveActuLiftCdConn', object_name)
    valve = ctx.run.doc_gtc.parts.get_part(part_name)
    valve.part_name = sheet_name # Renaming the part according to the PDM number

    attribute_names = ["ValveReferenceDia", "ValveFlowArray"]
    attributes, units = call_variable_mapping(ctx, attribute_names)
    valve.attribute_values.copy_values(attributes, units)
    
def process_safety_valve(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = sheet_name

    attributes, units = call_variable_mapping(ctx, ["ValveLiftTime", "ValveFlowRate2"])

    act_pressure, _ = get_attribute_value_and_unit(ctx, "Actuation Pressure", "ActuationPressure")

    if not attributes:
        return

    # The actuation pressure is what masks the flow below cracking; without it
    # the valve would flow from dp = 0 on, so a blank cell is an error.
    if act_pressure is None or pd.isna(act_pressure):
        raise ValueError(f"{sheet_name}: Actuation Pressure is missing on the sheet")

    try:
        MDOT = np.array(attributes["MDOT"])
        DP = np.array(attributes["DP"])

        MDOT[DP < act_pressure] = 0

        attributes["MDOT"] = MDOT.tolist()

        part.attribute_values.copy_values(attributes, units)

    except Exception as e:
        print(f"[ERROR] SafetyValve failed: {e}")
    
def is_ball_valve_component(ctx):
    # NOTE: check for an actual populated "Max. valve angle" value, not just the row
    # label — the label can exist as a template row in every PV/SV sheet while only
    # being filled in for genuine ball valves; a presence-only check would misfire
    # on every lift-based valve too.
    angle_attributes, _ = call_variable_mapping(ctx, ["ValveAngle"])
    return ctx.short_name == "BV" or bool(angle_attributes)

def resolve_ball_valve_angle(ctx, default=90.0):
    # Full stroke of a ball valve, in degrees: the supplier's "Max. valve angle"
    # (ValveAngle -> THRANG) — the same row that identifies the valve as a ball
    # valve in the first place, and the same value process_ball_valve() writes
    # to the BallValve part. Reading it here keeps the commanded angle and the
    # valve's own travel from disagreeing.
    #
    # Falls back to `default` for a genuine standalone BV: those sheets record
    # the stroke as "Max. valve lift" in degrees and resolve no ValveAngle at
    # all, and 90 is what every such sheet in the database holds.
    angle_attributes, _ = call_variable_mapping(ctx, ["ValveAngle"])
    values = angle_attributes.get("THRANG") if angle_attributes else None

    if values:
        try:
            return float(values[0])
        except (TypeError, ValueError):
            print(f"[WARNING] Unusable 'Max. valve angle' value {values[0]!r}"
                  f" -> using {default}")

    return default

def _find_connected_part_by_object_name(doc, target_object_name):
    for existing_part_name in doc.parts:
        existing_part = doc.parts.get_part(existing_part_name)
        if existing_part is not None and existing_part.object_name == target_object_name:
            return existing_part
    return None

def process_switch(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = 'Switch_Open-Close'

    attributes, units = call_variable_mapping(ctx, ["ValveOpeningTime", "ValveClosingTime"])

    # The block actually connected downstream of the switch determines what
    # INPUT1/INPUT2 mean: a connected "Limiter" wants a slew RATE (travel
    # distance / time), a connected "FirstOrderFilter" wants the raw time
    # directly as its time constant. Check what's actually wired into this
    # component's GTC rather than assuming — some templates use one, some
    # the other.
    has_limiter = _find_connected_part_by_object_name(ctx.run.doc_gtc, "Limiter") is not None

    if has_limiter:
        # INPUT1/INPUT2 become a speed (travel distance / time) — full lift
        # [mm] for lift-based valves, the full-stroke ANGLE for ball-valve-
        # realized ones. Same lift/angle distinction as the Gain equation, and
        # now the same stroke: both take it from "Max. valve angle", so the
        # rate cannot assume more travel than the valve is commanded to move.
        try:
            if is_ball_valve_component(ctx):
                travel = resolve_ball_valve_angle(ctx)
            else:
                lift_attributes, _ = call_variable_mapping(ctx, ["ValveLiftGain"])
                travel = lift_attributes['GAIN'][0]

            attributes['INPUT1'][0] = travel / attributes['INPUT1'][0]
            attributes['INPUT2'][0] = travel / attributes['INPUT2'][0]

            # The value is now a rate (mm/s or °/s), not a time — clear the
            # seconds unit carried over from the raw ValveOpeningTime /
            # ValveClosingTime lookup instead of misapplying it.
            units['INPUT1'] = ctx.units['No Unit']
            units['INPUT2'] = ctx.units['No Unit']

        except Exception as e:
            print(f"[ERROR] Switch opening/closing rate calculation failed: {e}")
            return
    else:
        print("[DEBUG] No Limiter connected → using raw opening/closing time in the switch")

    part.attribute_values.copy_values(attributes, units)
    
# The standalone's inlet is a BoundaryFlow whose FLOW attribute ("Volumetric
# Flow Rate", m^3/h) imposes the valve's own Kv. Verified against the live
# template: object name "Inlet", GT template "BoundaryFlow", FLOW's radio is
# the active one. COMP is the fluid Composition ("Water") - not a flow rate.
INLET_FLOW_ATTRIBUTE = "FLOW"
INLET_FLOW_UNIT = "m^3/h"


# Where the fully open Kv can be found, in the order the sources are tried.
# `USER2` is the hand valve's XY-table ordinate; `VOLREF` is the KV filter's
# FlowPDropSimple reference flow. Both are written by the GTC stage and both
# hold the Kv in m^3/h.
KV_KEYS = ("USER2", "VOLREF")


def resolve_reference_kv(ctx, attributes=None):
    """
    The component's fully open Kv, in m³/h — one value, one place.

    Two callers need it and must agree: the GTC stage writes it into the model
    (a hand valve's XY table, a KV filter's `VOLREF`), and the GTM stage
    imposes it on the standalone's inlet, where `calculate_dp_deviation()` then
    expects the model to answer with a 1 bar drop. A disagreement between the
    two would not fail — it would quietly report a deviation that is really
    just the ratio of two different Kv values.

    It is the LAST entry of the lift/Kv table: shut → fully open, and Kv is
    defined at fully open. Sources, in order: a table already resolved by the
    caller, then the one the GTC stage handed on (`ctx.ploss_data`), then the
    sheet.
    """
    values = None

    for source in (attributes, getattr(ctx, "ploss_data", None)):
        if not source:
            continue

        for key in KV_KEYS:
            if source.get(key):
                values = source[key]
                break

        if values:
            break

    if not values:
        mapped, _ = call_variable_mapping(ctx, ["ValveFlowRate"])
        values = mapped.get("USER2") if mapped else None

    if not values:
        print("[ERROR] No Kv table - cannot resolve the reference Kv")
        return None

    try:
        kv = float(values[-1])
    except (TypeError, ValueError):
        print(f"[ERROR] Unusable Kv {values[-1]!r}")
        return None

    if kv <= 0:
        print(f"[ERROR] Kv must be positive, got {kv}")
        return None

    return kv


def warn_if_curve_is_discarded(attributes):
    """
    Say so when a lift/Kv sheet carries more than the shut and fully open rows.

    `FlowPDropSimple` is a single operating point, so anything between them is
    dropped. Every sheet in the database today — filter and hand valve alike —
    is exactly those two rows, and neither template has anything left to drive
    a lift axis with: the hand valve's `SignalGenerator` and `ActuatorConn`
    parts went when it moved off the Cd table, leaving both templates a plain
    flow path. A sheet that grows a real curve should still not lose it in
    silence.
    """
    lift = attributes.get("USER1") or []

    if len(lift) > 2:
        print(f"[WARNING] Kv table has {len(lift)} rows; FlowPDropSimple takes"
              " a single point, so only the fully open Kv is used")


def process_boundary_flow(part_name, object_name, sheet_name, ctx):
    """
    Impose the valve's Kv as the standalone's inlet volumetric flow rate.

    Kv-driven components are verified the other way round from the rest:
    instead of imposing 1 bar and measuring the flow, the flow is fixed at the
    Kv and the pressure drop it produces is measured — which must be 1 bar by
    the definition of Kv. That removes the pipes from the comparison, since
    the drop is read across the component's own part.

    `is_kv_driven()` is exactly the right set: hand valves always, and the
    filters whose sheet carries a lift/Kv table (`FT_KV`). The two write their
    Kv into different objects — an XY table and a `FlowPDropSimple` — but they
    are excited and read identically, which is why this is the one place that
    still treats them as one kind. Both standalones have a `BoundaryFlow`
    inlet; a classic `FT` keeps its `BoundaryPressure` one, whose object is not
    named `Inlet`, so the dispatcher never reaches this function for it.
    """
    if not is_kv_driven(ctx):
        return

    part = ctx.run.doc_gtm.parts.get_part(part_name)

    if part is None:
        print(f"[ERROR] BoundaryFlow part not found: {part_name}")
        return

    kv = resolve_reference_kv(ctx)

    if kv is None:
        return

    part.attribute_values[INLET_FLOW_ATTRIBUTE].set_value(
        [kv], ctx.run.units[INLET_FLOW_UNIT])

    print(f"[DEBUG] Imposed {kv} {INLET_FLOW_UNIT} on {part_name}"
          f" ({INLET_FLOW_ATTRIBUTE})")


def process_sub_assembly_external(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtm.parts.get_part(part_name)

    if part is None:
        print(f"SubAssembly part not found: {part_name}")
        return

    value = sbasfile_value(ctx.gtc_file)
    print(f"[DEBUG] SBASFILE FINAL → {value}")

    part.attribute_values['SBASFILE'].set_value(value)
    part.part_name = sheet_name


def sbasfile_value(gtc_file):
    """The SBASFILE attribute text for a compound: `<D:/normalised/forward/slash.gtc>`."""
    return "<" + os.path.normpath(gtc_file).replace("\\", "/") + ">"


def point_subassemblies_to(doc, gtc_file):
    """Point every SubAssemblyExternal part of `doc` at `gtc_file`; returns how many."""
    value = sbasfile_value(gtc_file)
    count = 0
    for part_name in doc.parts:
        part = doc.parts.get_part(part_name)
        if part is not None and part.object_name == "SubAssemblyExternal":
            part.attribute_values['SBASFILE'].set_value(value)
            count += 1
    print(f"[DEBUG] {count} external subassembly reference(s) → {value}")
    return count


def resolve_normally_open_close(ctx):
    """
    Return the valve's "NO" or "NC" state, defaulting to "NO".

    Read straight from the Excel cell rather than through
    call_variable_mapping(), because "NormallyOpenClose" is never written to a
    GT attribute — it only selects which equation / XYTable to apply. Going
    through the mapping table technically worked, but only by accident: the
    blank "Short Name in GT" cell arrives from pandas as float('nan'), which
    slips past that function's `short_gt is None` guard and ends up keying the
    result dict under the literal string 'nan'. Reading the cell directly
    avoids depending on that, and lets us normalise case/whitespace and reject
    values that aren't actually NO/NC (previously any stray cell content was
    passed straight through, and every `val == 'NO'` test downstream would
    quietly treat it as NC).
    """
    val, _ = get_excel_single(ctx, "Normally Open/Close")

    if val is None or (isinstance(val, float) and pd.isna(val)):
        print("[DEBUG] Normally Open/Close not found → using default NO")
        return "NO"

    val = str(val).strip().upper()

    if val not in ("NO", "NC"):
        print(f"[WARNING] Unexpected Normally Open/Close value '{val}' → using default NO")
        return "NO"

    return val

def has_opening_time_tables(doc):
    """
    True when a standalone carries the NC/NO opening-time XY tables.

    `NAMXYT` is "Constant or Dependency Reference Object": it holds either the
    name of an object or a plain number. Both template styles report
    `SGNLTYPE = 'constant_or_reference'`, so the tables' presence is what
    distinguishes them — verified live: `2_SwitchValves/BV_StandAlone.gtm` has
    none (the tables were deleted in favour of a constant), while
    `1_ProportionalValves/BV_StandAlone.gtm` still has both.
    """
    return any("ValveOpeningTime" in key['object_name'] for key in doc.objects.keys())


def process_signal_generator(part_name, object_name, sheet_name, ctx):
    if ctx.short_name not in ["SV", "BV", "PV"]:
        return

    part = ctx.run.doc_gtm.parts.get_part(part_name)
    if part is None:
        return

    # A standalone that still has the opening-time tables wants NAMXYT to name
    # one of them; one without them drives the valve from a constant instead,
    # and that constant is the valve's full-stroke angle.
    if has_opening_time_tables(ctx.run.doc_gtm):
        val = resolve_normally_open_close(ctx)
        table_name = "ValveOpeningTime-NC" if val == "NC" else "ValveOpeningTime-NO"

        part.attribute_values['NAMXYT'].set_value(table_name)
        print(f"[DEBUG] SignalGenerator NAMXYT → {table_name} (valve={ctx.short_name}, state={val})")
        return

    if ctx.short_name == "SV":
        # The SV Gain equation takes `open` as a fraction 0..1
        # ('=(1-open)*angle' for NO, '=open*angle' for NC), so the constant
        # is the fully open COMMAND: 1 for NC, 0 for NO - never the angle.
        command = 0.0 if resolve_normally_open_close(ctx) == "NO" else 1.0
        part.attribute_values['NAMXYT'].set_value([command])
        print(f"[DEBUG] SignalGenerator NAMXYT -> {command} (fully open command, valve=SV)")
        return

    # PV/BV: the Gain equation takes `open` in percent
    # ('=(100-open)/100*angle' for NO, '=open/100*angle' for NC), so fully
    # open is 100 % for NC and 0 % for NO; the equation turns that into the
    # valve angle (owner, 2026-12-11: "recalculate from 100 % to 90°").
    command = 0.0 if resolve_normally_open_close(ctx) == "NO" else 100.0
    part.attribute_values['NAMXYT'].set_value([command])
    print(f"[DEBUG] SignalGenerator NAMXYT -> {command} % (fully open command, valve={ctx.short_name})")

def process_math_equation(part_name, object_name, sheet_name, ctx):

    if ctx.short_name not in ["SV", "BV", "PV"]:
        return

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = 'Gain'

    # ===== BALL VALVE DETECTION (PV/SV resolved to BV template) =====
    is_ball_valve = is_ball_valve_component(ctx)

    # ===== NORMAL OPEN/CLOSE =====
    val = resolve_normally_open_close(ctx)

    if is_ball_valve:
        # Full stroke from the sheet rather than a hardcoded 90: a valve whose
        # "Max. valve angle" is not 90° was previously commanded past its own
        # travel, since process_ball_valve() writes that same angle to THRANG.
        # ":g" keeps an integral angle looking like one (90.0 -> "90").
        angle = f"{resolve_ball_valve_angle(ctx):g}"

        if ctx.short_name == "SV":
            # SV realized as ball valve → fractional open (0-1)
            if val == 'NO':
                part.attribute_values['EQUATION'].set_value(f'=(1-open)*{angle}')
            else:
                part.attribute_values['EQUATION'].set_value(f'=open*{angle}')
        else:
            # PV realized as ball valve (or genuine BV) → percentage open (0-100)
            if val == 'NO':
                part.attribute_values['EQUATION'].set_value(f'=(100-open)/100*{angle}')
            else:
                part.attribute_values['EQUATION'].set_value(f'=open/100*{angle}')
        return

    # ===== LIFT (linear valves) =====
    attributes, units = call_variable_mapping(ctx, ["ValveLiftGain"])

    if not attributes or 'GAIN' not in attributes:
        return

    ctx.run.doc_gtc.case_setup.parameters['Lift'][0] = attributes['GAIN'][0]

    if ctx.short_name == "SV":
        # SV using lift → fractional open (0-1)
        if val == 'NO':
            part.attribute_values['EQUATION'].set_value('=(1-open)*[Lift]')
        else:
            part.attribute_values['EQUATION'].set_value('=open*[Lift]')
    else:
        # PV using lift → percentage open (0-100)
        if val == 'NO':
            part.attribute_values['EQUATION'].set_value('=(100-open)*[Lift]/100')
        else:
            part.attribute_values['EQUATION'].set_value('=open*[Lift]/100')
    
def process_ball_valve(part_name, object_name, sheet_name, ctx):

    part = ctx.run.doc_gtc.parts.get_part(part_name)
    if part is None:
        return

    part.part_name = sheet_name

    # ===== BASIC =====
    attributes, units = call_variable_mapping(ctx, ["ValveAngle", "BallValveReferenceDia"])

    if attributes:
        part.attribute_values.copy_values(attributes, units)

    # ===== COEFFICIENT =====
    attributes, units = call_variable_mapping(ctx, ["ValveAngleCoefficient"])

    if attributes:
        part.attribute_values.copy_values(attributes, units)
    
def process_percentage_to_valveangle(part_name, object_name, sheet_name, ctx):

    # =========================
    # GET OBJECTS
    # =========================
    angle_map = ctx.run.doc_gtc.objects.get_object('Lookup1D', object_name)
    array = ctx.run.doc_gtc.objects.get_object('XYTable', 'Percentage_to_ValveAngleData')

    if array is None:
        print("XYTable 'Percentage_to_ValveAngleData' not found")
        return

    # =========================
    # READ EXISTING VALUES
    # =========================
    angle_list = array.attribute_values['USER2'][:]

    # =========================
    # LOAD MAPPING
    # =========================
    attributes, units = call_variable_mapping(ctx, ["ValveAngle"])

    if not attributes:
        print("[WARNING] No ValveAngle mapping found")
        return

    # =========================
    # EXTRACT VALUE
    # =========================
    try:
        valve_angle = next(iter(attributes.values()))[0]
    except Exception as e:
        print(f"[ERROR] Could not extract ValveAngle: {e}")
        return

    # =========================
    # UPDATE TABLE
    # =========================
    new_list = angle_list[:1] + [valve_angle]

    try:
        array.attribute_values['USER2'].set_value(new_list)
    except Exception as e:
        print(f"[ERROR] Failed updating valve angle table: {e}")
        

    
# Dictionary for process_functions 
process_functions = { # "Prefix/Object_name": functions
    "CheckValve": process_check_valve,
    "Derivative": process_derivative,
    "FirstOrderFilter": process_first_order_filter,
    "Gain": process_gain,
    "PIDController": process_pid_controller,
    "PipeRound": process_pipe_round,
    "PositionSwitch": process_position_switch,
    "PressureLossConn": process_pressure_loss_conn,
    "ProportionalValve": process_proportional_valve,
    "SwitchValve": process_switch_valve,
    "ReliefValve": process_safety_valve,
    "Switch": process_switch,
    "SubAssemblyExternal": process_sub_assembly_external,
    "MathEquation" : process_math_equation,
    "SignalGenerator": process_signal_generator,
    "Inlet": process_boundary_flow,
    "BallValve": process_ball_valve,
    "PercentagetoValveAngle": process_percentage_to_valveangle,
    "Inlet_Pipe": process_pipe_inlet,
    "Outlet_Pipe": process_pipe_outlet,  
    "FlowSplitGeneral": process_flowsplit_wd,
    # The WD template's object is "Hysteresis-1" (its part is "Hysteresis");
    # the GTC stage routes by object name.
    "Hysteresis-1": process_hysteresis,
    "Main": process_pipe_wd,
    "Condensate": process_pipe_wd

} 

# ======================================
# ✅ APPLY GLOBAL SAFETY WRAPPER
# ======================================
for key in process_functions:
    process_functions[key] = make_safe_process(process_functions[key])

################################################################################################################################################################
#%%   Functions for Step 1: Creating Compound Model
################################################################################################################################################################ 
# determine if the component a proportional or ball valve

def find_templates(run, short_name):
    parent_directory = os.path.dirname(run.root)

    parent_files = os.listdir(parent_directory)
    root_files = os.listdir(run.root)

    GTCname = f"{short_name}_Template-GTC.gtc"
    GTMname = f"{short_name}_StandAlone.gtm"

    # normalize
    parent_files_lower = {f.lower(): f for f in parent_files}
    root_files_lower = {f.lower(): f for f in root_files}

    GTC_lower = GTCname.lower()
    GTM_lower = GTMname.lower()

    gtc_model = None
    gtm_model = None

    # check parent
    if GTC_lower in parent_files_lower and GTM_lower in parent_files_lower:
        gtc_model = os.path.join(parent_directory, parent_files_lower[GTC_lower])
        gtm_model = os.path.join(parent_directory, parent_files_lower[GTM_lower])

    # fallback root
    elif GTC_lower in root_files_lower and GTM_lower in root_files_lower:
        gtc_model = os.path.join(run.root, root_files_lower[GTC_lower])
        gtm_model = os.path.join(run.root, root_files_lower[GTM_lower])

    # fallback: 15_Sensor/1_MassFlowSensor — sensor templates are stored
    # alongside its suppliers, one level deeper than root ("15_Sensor")
    elif short_name == "F":
        mass_flow_dir = os.path.join(run.root, "1_MassFlowSensor")
        if os.path.isdir(mass_flow_dir):
            mass_flow_files_lower = {f.lower(): f for f in os.listdir(mass_flow_dir)}
            if GTC_lower in mass_flow_files_lower and GTM_lower in mass_flow_files_lower:
                gtc_model = os.path.join(mass_flow_dir, mass_flow_files_lower[GTC_lower])
                gtm_model = os.path.join(mass_flow_dir, mass_flow_files_lower[GTM_lower])

    if not gtc_model or not gtm_model:
        print(f" No template for {short_name} → skipping")
        return None

    print("USING TEMPLATES:")
    print("GTC:", gtc_model)
    print("GTM:", gtm_model)

    return gtc_model, gtm_model

def resolve_short_name(ExcelFile, sheet_name, short_name):
    """
    PV and SV can switch to BV.
    FT can switch to FT_KV.
    BV stays BV.
    All others unchanged.
    """

    if short_name not in ["PV", "SV", "FT"]:
        return short_name

    df_local = excel_cache.read_sheet(ExcelFile, sheet_name)
    df_local.columns = range(len(df_local.columns))

    # RULE: a filter whose sheet gives lift/Kv instead of Δp/flow is built
    # from the FT_KV templates — the Cd XYTable pair, same as a hand valve.
    if short_name == "FT":
        if sheet_has_kv_table(df_local):
            print(f"FT → {FT_KV_TEMPLATE} detected → using {FT_KV_TEMPLATE} template")
            return FT_KV_TEMPLATE
        return short_name

    first_column = df_local.iloc[:, 0]

    # RULE: angle → BV, but only if "Max. valve angle" actually has a value —
    # the row label can exist as a template placeholder on every PV/SV sheet
    # and only be populated for genuine ball valves.
    angle_rows = first_column[first_column == "Max. valve angle"].index

    for row in angle_rows:
        value = df_local.loc[row, 1] if 1 in df_local.columns else None
        if value is not None and not pd.isna(value):
            print(f"{short_name} → BV detected → using BV template")
            return "BV"

    # else keep original
    return short_name


# Creating Compound model .gtc from Excel data
def creating_gtc_model(run, ExcelFile, sheet_name, component_type, short_name, variable_mapping_path):

    ploss_data = None

    # ========================
    # READ EXCEL
    # ========================
    df_local = excel_cache.read_sheet(ExcelFile, sheet_name)


    print("===================================")
    print("[DEBUG] EXCEL LOAD")
    print(f"File: {ExcelFile}")
    print(f"Sheet: {sheet_name}")
    print("Preview:")
    print(df_local.head(10))
    print("===================================")

    ctx = ProcessingContext(
        df=df_local,
        mapping_path=variable_mapping_path,
        short_name=short_name,
        units=run.units,
        run=run
    )



    # ========================
    # RESOLVE TEMPLATE TYPE
    # (PV & SV can become BV)
    # ========================
    short_name_resolved = resolve_short_name(ExcelFile, sheet_name, short_name)

    # ========================
    # FIND TEMPLATE
    # ========================
    result = find_templates(run, short_name_resolved)

    if result is None:
        print(f"Skipping {sheet_name} → no template found")
        return None

    run.gtc_model, run.gtm_model = result

    # ========================
    # OPEN TEMPLATE
    # ========================
    print("Opening GTC:", run.gtc_model)
    print(f"[DEBUG] opening GTC template: '{run.gtc_model}'")
    run.doc_gtc = open_template(run.app, run.gtc_model)

    if run.doc_gtc is None:
        raise RuntimeError(f"Failed to open GTC template: {run.gtc_model}")

    run.part_errors = []
    try:
        print("GTC successfully opened")
        ctx.doc = run.doc_gtc

        if run.doc_gtm is None:
            run.doc_gtm = run.doc_gtc

        # ========================
        # CREATE FOLDERS
        # ========================
        PDMFolderName = os.path.join(run.supplier_folder_path, sheet_name)

        if not os.path.exists(PDMFolderName):
            os.makedirs(PDMFolderName)

        path_01 = os.path.join(PDMFolderName, Folder_01)
        if not os.path.exists(path_01):
            os.makedirs(path_01)

        path_02 = os.path.join(PDMFolderName, Folder_02)
        if not os.path.exists(path_02):
            os.makedirs(path_02)

        # ========================
        # PROCESS PARTS
        # ========================
        for part_name in run.doc_gtc.parts:
        
            part = run.doc_gtc.parts.get_part(part_name)
            object_name = part.object_name
            print(f"Object name: {object_name}")
        
            # FIX: Template → PDM umbenennen
            if part_name == "Template":
                print(f"[DEBUG] Renaming Template → {sheet_name}")
                part.part_name = sheet_name
                part_name = sheet_name   # wichtig für weiteren Flow
    
            # routing wie vorher
            prefix_process = object_name
            if object_name == "PipeRound":
                prefix_process = part_name


            if prefix_process in process_functions:
                results = process_functions[prefix_process](
                    part_name,
                    object_name,
                    sheet_name,
                    ctx
                )
            
                if prefix_process in ["PressureLossConn", "CheckValve"] and results is not None:
                    ploss_data = results

        # A failed handler left template values in the model: do not save it.
        _raise_if_part_errors(run, "GTC")

        # ========================
        # SAVE MODEL
        # ========================
        # NOTE: saved under the ORIGINAL identity (short_name), not short_name_resolved —
        # a PV/SV realized as a ball valve is built from the BV template internally, but
        # is still a PV/SV component and must be named/tracked as such downstream.
        FileNamePDM = sheet_name.replace('.', '-')
        SaveFileName = short_name + '_' + FileNamePDM + '.gtc'
        FilePath = os.path.join(path_02, SaveFileName)

        if overwrites_existing(run.overwrite):
            run.doc_gtc.save_as(FilePath)
            print(f"File saved: {sheet_name}.gtc")

        elif not os.path.exists(FilePath):
            run.doc_gtc.save_as(FilePath)
            print(f"File saved: {sheet_name}.gtc")

        else:
            print(f"{sheet_name}.gtc already exists → skipping")

        return FilePath, path_01, short_name_resolved, ploss_data
    finally:
        # Every exit path closes the template (saved or not); the alias to
        # doc_gtm must not outlive it.
        _close_doc(run.doc_gtc)
        if run.doc_gtm is run.doc_gtc:
            run.doc_gtm = None
        run.doc_gtc = None


################################################################################################################################################################
#%%  Functions for Step 2: Creating StandAlone Model and Running the Simulation
################################################################################################################################################################ 
    
# Stage result of process_gtm_model: the string says whether THIS call ran the
# simulation. Only GTM_SIMULATED means fresh .glx/.err files may exist; every
# other value means whatever is on disk is left over from an earlier run and
# must not decide this component's outcome.
GTM_SIMULATED = "simulated"
GTM_NO_TEMPLATE = "no GTM template"
GTM_EXISTS = "GTM already exists (overwrite off)"
GTM_SIM_DISABLED = "simulation disabled"


def process_gtm_model(run, gtc_file, sheet_name, path_01, ExcelFile,
                      component_type, short_name, short_name_resolved, variable_mapping_path, progress_callback=None, current=None, total=None, ploss_data = None, run_simulation=True):
    # short_name        = original component identity (PV/SV/BV) — used for naming, ctx, results
    # short_name_resolved = template variant (may be "BV" for a PV/SV realized as a ball valve) — used only to find the matching GTM template

    # ========================
    # FIND TEMPLATE (MATCH GTC)
    # ========================
    result = find_templates(run, short_name_resolved)

    if result is None:
        print(f"Skipping GTM for {sheet_name} → no template")
        return GTM_NO_TEMPLATE

    _, run.gtm_model = result

    print("Opening GTM TEMPLATE:", run.gtm_model)
    print(f"[DEBUG] opening GTM template: '{run.gtm_model}'")
    doc_gtm_pre = open_template(run.app, run.gtm_model)

    if doc_gtm_pre is None:
        raise RuntimeError(f"Failed to open GTM template: {run.gtm_model}")

    print("GTM template opened")

    run.part_errors = []
    generated = False   # the generated GTM exists on disk because of THIS call
    handed_over = False  # running_simulation owns (and closes) run.doc_gtm
    try:
        # The template refers to its compound by a path relative to the template
        # folder; saved into 01_Standalone that reference points at nothing, and
        # GT-SUITE 2027 refuses to reopen a model with a missing reference (2026
        # opened it and the SubAssemblyExternal handler fixed it afterwards).
        point_subassemblies_to(doc_gtm_pre, gtc_file)

        # ========================
        # SAVE NEW GTM
        # ========================
        run.model_name = sheet_name.replace('.', '-')
        SaveFileName = short_name + '_' + run.model_name + '.gtm'
        FilePath = os.path.join(path_01, SaveFileName)

        if overwrites_existing(run.overwrite):

            print(f"[DEBUG] FilePath='{FilePath}'")
            print(f"[DEBUG] Exists={os.path.exists(FilePath)}")

            doc_gtm_pre.save_as(FilePath)
            generated = True

        elif not os.path.exists(FilePath):
            doc_gtm_pre.save_as(FilePath)
            generated = True

        else:
            print(f"{sheet_name}.gtm already exists → skipping")
            return GTM_EXISTS
    finally:
        _close_doc(doc_gtm_pre)

    # ========================
    # OPEN GENERATED GTM
    # ========================
    try:
        print("Opening generated GTM:", FilePath)
        print(f"[DEBUG] opening generated GTM: '{FilePath}'")
        run.doc_gtm = run.app.documents.open_document(FilePath)

        if run.doc_gtm is None:
            raise RuntimeError(f"Failed to open generated GTM: {FilePath}")

        print("Generated GTM opened")

        df_local = excel_cache.read_sheet(ExcelFile, sheet_name)

        ctx = ProcessingContext(
            df=df_local,
            mapping_path=variable_mapping_path,
            short_name=short_name,
            units=run.units,
            doc=run.doc_gtm,
            run=run)
        ctx.gtc_file = gtc_file
        # The GTM part loop passes only (part_name, object_name, sheet_name, ctx),
        # so the Kv table the GTC stage produced rides along on the context - same
        # pattern as gtc_file above.
        ctx.ploss_data = ploss_data

        # ========================
        # PROCESS PARTS
        # ========================
        for part_name in run.doc_gtm.parts:
            part = run.doc_gtm.parts.get_part(part_name)
            part_name = part.part_name
            object_name = part.object_name

            prefix = object_name

            if object_name == "PipeRound":
                prefix = part_name

            if prefix in process_functions:
                process_functions[prefix](
                    part_name,
                    object_name,
                    sheet_name,
                    ctx
                )

        # A failed handler left template values in the model: neither save nor
        # simulate it.
        try:
            _raise_if_part_errors(run, "GTM")
        except ComponentBuildError:
            _close_doc(run.doc_gtm)
            run.doc_gtm = None
            if generated:
                # The file on disk is the unprocessed template copy; leaving it
                # would make a non-overwrite rerun treat it as finished.
                safe_remove(FilePath)
            raise

        # ========================
        # SAVE + SIMULATION
        # ========================
        run.doc_gtm.save()

        if not run_simulation:
            print(f"[SKIP] Simulation disabled → leaving {sheet_name} unsimulated")
            return GTM_SIM_DISABLED

        if progress_callback:
            progress_callback(current, total, f"{short_name}-{run.supplier_name} | Run Simulation")

        handed_over = True   # running_simulation closes run.doc_gtm first thing
        try:
            running_simulation(
                run, FilePath, path_01, short_name,
                cancel_check=(
                    (lambda: progress_callback(
                        current, total,
                        f"{short_name}-{run.supplier_name} | Run Simulation"))
                    if progress_callback else None))
        except OperationCancelled:
            raise
        except Exception as e:
            # Print, but still return GTM_SIMULATED: the postprocess judges
            # whatever files exist (and reports "no result file" if none).
            print(f"Error during simulation: {type(e).__name__}: {e}")
            print(traceback.format_exc())

        # The simulation was attempted in this call (even if it errored), so the
        # postprocessing stage judges its files.
        return GTM_SIMULATED
    finally:
        if not handed_over:
            _close_doc(run.doc_gtm)
        run.doc_gtm = None


# Waiting limits of running_simulation (module level so tests can shorten them).
SIM_DAT_TIMEOUT = 60     # s until the .dat file must exist
SIM_TIMEOUT = 600        # s until the simulation must have finished
SIM_POLL = 1             # s between two looks at the result files


def running_simulation(run, FilePath, path_01, short_name, cancel_check=None):
    # cancel_check: optional callable invoked every poll; it raises
    # OperationCancelled when the user cancelled (it is never swallowed here).
    _close_doc(run.doc_gtm) # Close the GTM template model
    run.doc_gtm = None
    print(f"[DEBUG] opening simulation GTM: '{FilePath}'")
    time.sleep(2)
    doc_new = run.app.documents.open_document(FilePath) # Open newly created .gtm model

    try:
        # Running the simulation
        def remove_file(file_path):

            if not os.path.isfile(file_path):
                return

            for attempt in range(10):

                try:
                    os.remove(file_path)
                    print(f"[DELETE] {file_path}")
                    return

                except PermissionError as e:
                    print(
                        f"[LOCKED] {os.path.basename(file_path)} "
                        f"attempt {attempt+1}/10"
                    )
                    time.sleep(2)

            # A stale .glx/.err/.out left behind would be judged as this run's
            # result, so this is an error, not a warning.
            raise RuntimeError(f"Could not remove stale file {file_path}")

        stem = os.path.join(path_01, f"{short_name}_{run.model_name}")
        dat_file_path = stem + ".dat"
        out_file_path = stem + ".out"
        err_file_path = stem + ".err"

        # .glx and .err too: extracting_data judges whatever .glx/.err it finds in path_01,
        # so a previous run's files would decide this run's outcome (review P1).
        file_names = ['dat', 'out', 'sim', 'wrn', 'glx', 'err']
        for file_name in file_names:
            remove_file(f"{stem}.{file_name}")

        # Run the simulation, include g='on' if want to enable the simulation monitor in GT-Post
        run.app.simulations.run_simulation(doc_new, p='off', m='on', implicitConflict='keep', SAObjectConflict='keep', doe='off', q='off')

        # Make sure .dat is created
        created_dat = False

        start_time = time.time()
        while time.time() - start_time < SIM_DAT_TIMEOUT:
            if cancel_check:
                cancel_check()
            if os.path.isfile(dat_file_path):
                created_dat = True
                break
            if os.path.isfile(err_file_path):
                break
            time.sleep(SIM_POLL / 2)

        if created_dat is False:
            print(f'No .dat file for {run.model_name} (error file or {SIM_DAT_TIMEOUT} s time limit). Aborting simulation.')

        else:
            print(f'Starting GT-SUITE Simulation for {run.model_name}')

            start_time = time.time()

            # Every iteration looks at cancel, .err, .out and the clock, so no
            # state of the files can keep it waiting forever.
            while True:

                if cancel_check:
                    cancel_check()

                if os.path.isfile(err_file_path):
                    print(f' Simulation error file for {run.model_name}')
                    break

                if os.path.isfile(out_file_path):
                    try:
                        with open(out_file_path, 'r', encoding='utf-8', errors='replace') as f:
                            lines = f.readlines()[-20:]  #only last lines
                    except OSError:
                        lines = []   # GT still holds the file; look again

                    if any("GLX generated successfully" in line for line in lines):
                        print(f' Simulation finished for {run.model_name}')
                        break

                if time.time() - start_time > SIM_TIMEOUT:
                    print(" Timeout waiting for simulation end")
                    break

                time.sleep(SIM_POLL)

            print(f'Completed running simulation for {run.model_name}')
    finally:
        _close_doc(doc_new)

    try:
        del doc_new
    except:
        pass

    gc.collect()

    print("[DEBUG] Waiting for GT to release files...")
    time.sleep(3)

    
################################################################################################################################################################
#%%   Functions for ExtractData and Comparing Simulation Results
################################################################################################################################################################
PLOT_DP_ADJACENT = "Average Pressure Drop Between Adjacent Volumes"

# Kv is defined at a 1 bar drop, so a model fed its own Kv must produce exactly
# that.
TARGET_DP_BAR = 1.0


def find_result_part(case_rlts, PDM):
    """
    The result entity for a component's own part, whatever the standalone
    happened to call it.

    GT-POST presents the part either flat under the PDM or prefixed by the
    sub-assembly it sits in, depending on how the standalone template wraps
    the GTC. Verified against a real GLX: the current H template yields a flat
    `2412`, while `2412!2412` matches nothing — so both forms are tried, and
    the one that hit is logged.
    """
    for candidate in (PDM, f"{PDM}!{PDM}", f"*!{PDM}"):
        parts = case_rlts.get_all_parts(candidate)

        if len(parts):
            print(f"[DEBUG] results part matched as {candidate!r}")
            return parts

    print(f"[ERROR] No result part for {PDM}")
    return None


def calculate_dp_deviation(case_rlts, PDM, ExcelFile,
                           variable_mapping_path=None,
                           short_name=None,
                           ploss_data=None):
    """
    How far the valve's own pressure drop lands from 1 bar, in per cent.

    The hand-valve standalone imposes the Kv as the inlet volumetric flow
    (see process_boundary_flow), so the drop across the valve must come out at
    1 bar — that is what Kv means. The result is SIGNED: positive means the
    model is more restrictive than the sheet's Kv, negative less.

    This replaced comparing the simulated flow against the Kv, which silently
    measured something else: with Q = Kv·√Δp, that error reduces to
    |1 − √Δp| — the valve's share of the imposed drop, which the inlet and
    outlet pipes take most of when the Kv is large relative to the line size.
    """
    parts = find_result_part(case_rlts, PDM)

    if parts is None:
        return None

    dataset = parts.get_all_plots(PLOT_DP_ADJACENT).get_dataset()

    if dataset is None:
        print(f"[ERROR] '{PLOT_DP_ADJACENT}' not found for {PDM}")
        return None

    values = dataset.data.Y

    if values is None or len(values) == 0:
        print(f"[ERROR] Empty pressure-drop dataset for {PDM}")
        return None

    dp_bar = convert_pressure_to_bar(values[0], dataset.y_unit.unit_name)

    if dp_bar is None:
        return None

    deviation = (dp_bar - TARGET_DP_BAR) / TARGET_DP_BAR * 100

    print(f"[SIM] Δp = {dp_bar} bar (target {TARGET_DP_BAR})")
    print(f"[RESULT] DEVIATION = {deviation:.2f}%")

    return deviation


def calculate_KVs_direct(case_rlts, PDM, ExcelFile,
                         variable_mapping_path=None,
                         short_name=None,
                         ploss_data=None):

    print(f"\n[DEBUG] KV DIRECT CALCULATION → {PDM}")

    part_name = f"{PDM}!{PDM}"

    # ==========================================================
    # 1. FLOW
    # ==========================================================
    flow_plot = case_rlts.get_all_parts(part_name)\
                         .get_all_plots('Average Volumetric Flow Rate')\
                         .get_dataset()

    if flow_plot is None:
        print("[ERROR] Flow dataset not found")
        return None

    values = flow_plot.data.Y
    unit   = flow_plot.y_unit
    unit =  unit.unit_name

    Q_sim = convert_flow_to_m3h(values[0], unit)

    if Q_sim is None:
        print("[ERROR] Flow conversion failed")
        return None

    print(f"[SIM] Q = {Q_sim} m³/h")

    # ==========================================================
    # 2. PRESSURE
    # ==========================================================
    dp_sim_bar = None

    dp_plot = case_rlts.get_all_parts(part_name)\
                       .get_all_plots('Average Pressure Drop Between Adjacent Volumes')\
                       .get_dataset()

    if dp_plot is not None:
        dp_value = dp_plot.data.Y[0]
        dp_unit  = dp_plot.y_unit
        dp_unit= dp_unit.unit_name

        if dp_value > 0:
            dp_sim_bar = convert_pressure_to_bar(dp_value, dp_unit)

    print(f"[SIM] Δp = {dp_sim_bar} bar")
    
    
    if not validate_physical_values(Q_sim, dp_sim_bar, PDM):
        return None


    # ==========================================================
    # 3. KV (Excel)
    # ==========================================================
    if ploss_data is None:
        print("[ERROR] No ploss_data provided")
        return None

    Kv_list = ploss_data.get("USER2")

    if not Kv_list:
        print("[ERROR] No Kv data")
        return None

    Kv = float(Kv_list[-1])

    print(f"[EXCEL] Kv = {Kv}")

    if Kv == 0:
        print("[ERROR] Kv is zero")
        return None

    # ==========================================================
    # 4. COMPARISON
    # ==========================================================
    error = abs(Q_sim - Kv)
    relative_error = (error / abs(Kv)) * 100

    print(f"[RESULT] ERROR = {relative_error:.2f}%")

    # ==========================================================
    # 5. PHYSICAL CHECK
    # ==========================================================
    if dp_sim_bar is not None and abs(dp_sim_bar - 1.0) > 0.2:
        print("[WARNING] Δp != 1 bar → direct KV comparison physically inconsistent")

    return relative_error


def calculate_KVs_Value(case_rlts, PDM, ExcelFile,
                       variable_mapping_path=None,
                       short_name=None,
                       ploss_data=None):

    print(f"\n[DEBUG] KV VALUE CALCULATION → {PDM}")

    parts = find_result_part(case_rlts, PDM)
    if parts is None:
        return None

    flow_plots = parts.get_all_plots('Average Volumetric Flow Rate')
    flow_ds = flow_plots.get_dataset() if flow_plots is not None else None

    if flow_ds is None:
        print("[ERROR] Flow dataset missing")
        return None

    values = flow_ds.data.Y
    unit = flow_ds.y_unit
    unit= unit.unit_name

    Q_sim = convert_flow_to_m3h(values[0], unit)


    if Q_sim is None or Q_sim <= 0:
        print(f"[CRITICAL] Invalid flow in {PDM}")
        return None


    print(f"[SIM] Q = {Q_sim} m³/h")

    # ==========================================================
    # KV FROM EXCEL
    # ==========================================================
    # header=None here (unlike every other call) — the cache keys on `header`
    # so this cannot collide with the header=0 reads of the same sheet.
    df_local = excel_cache.read_sheet(ExcelFile, PDM, header=None)

    row_index = df_local.iloc[:, 0].last_valid_index()
    if row_index is None:
        print("[ERROR] No data rows in the Excel sheet")
        return None

    try:
        Kv = df_local.iloc[row_index, 4]
        Kv = float(Kv)
    except (IndexError, TypeError, ValueError):
        print("[ERROR] Invalid Kv from Excel")
        return None

    print(f"[EXCEL] Kv = {Kv}")

    # ==========================================================
    # COMPARISON
    # ==========================================================
    if Kv == 0:
        return None

    error = abs(Q_sim - Kv)
    relative_error = (error / abs(Kv)) * 100

    print(f"[RESULT] ERROR = {relative_error:.2f}%")

    return relative_error

# GT keys for the two columns of a Δp/flow characteristic, across MappingCV /
# MappingFilter / MappingSensor. Used to find which Excel label each column
# has, without assuming the order of the comma-separated mapping pairs.
DP_GT_KEYS = ("DP", "DPRP")
FLOW_GT_KEYS = ("Q", "FLOWF_VFR")

# What each column is assumed to be when the sheet does not say. Every sheet
# in the database does say, so these are defensive.
DEFAULT_DP_UNIT = "mbar"
DEFAULT_FLOW_UNIT = "m^3/h"


def resolve_excel_column_unit(ExcelFile, sheet_name, mapping_path, short_name,
                              gt_keys, default):
    """
    The unit the supplier sheet declares for one column of its Δp/flow table,
    e.g. "mbar" or "L/min".

    `ploss_data` carries only values — call_variable_mapping() resolves the
    unit into a GT unit object and the raw name is dropped — so the comparison
    has to read it back from the sheet. The Excel label is taken from the same
    mapping row the write used, paired by GT key rather than by position.

    Returns `default` when the sheet has no unit cell (with a warning), and
    `None` when the mapping itself cannot be resolved.
    """
    try:
        mapping = excel_cache.read_mapping(mapping_path,
                                           mapping_sheet_for(short_name))
    except Exception as e:
        print(f"[WARNING] Could not read mapping for the Δp unit: {e}")
        return None

    column_label = None

    for excel_var, short_gt in mapping.values():
        if excel_var is None or short_gt is None:
            continue

        pairs = zip(str(excel_var).split(","), str(short_gt).split(","))

        for label, gt in pairs:
            if gt.strip() in gt_keys:
                column_label = label.strip()
                break

        if column_label:
            break

    if column_label is None:
        print(f"[WARNING] No {gt_keys[0]} column in "
              f"{mapping_sheet_for(short_name)}")
        return None

    df_local = excel_cache.read_sheet(ExcelFile, sheet_name)
    probe = ProcessingContext(df=df_local, mapping_path=None,
                              short_name=None, units=None)

    _, unit = get_excel_table(probe, column_label)

    if unit is None or pd.isna(unit) or not str(unit).strip():
        print(f"[WARNING] No unit cell under {column_label!r}"
              f" -> assuming {default}")
        return default

    print(f"[DEBUG] Excel unit for {column_label!r}: {str(unit).strip()}")

    return str(unit).strip()


def calculate_KVs_from_pressure_loss(case_rlts, PDM, ExcelFile,
                                     variable_mapping_path,
                                     short_name,
                                     ploss_data=None):

    print(f"\n[DEBUG] KV FROM PLOSS → {PDM}")

    # ==========================================================
    # 1. SIMULATION DATA
    # ==========================================================
    # This comparison uses the single-entity API (get_part / get_plot); the
    # candidate names are the ones find_result_part() tries, flat PDM first.
    part = None
    for candidate in (PDM, f"{PDM}!{PDM}"):
        try:
            part = case_rlts.get_part(candidate)
        except Exception:
            part = None
        if part is not None:
            print(f"[DEBUG] results part matched as {candidate!r}")
            break

    if part is None:
        print("[ERROR] Part not found")
        return None

    flow_plot = part.get_plot("Average Volumetric Flow Rate")
    dp_plot   = part.get_plot("Average Pressure Drop Between Adjacent Volumes")

    if flow_plot is None or dp_plot is None:
        print("[ERROR] Missing plots")
        return None

    flow_ds = flow_plot.get_dataset()
    dp_ds   = dp_plot.get_dataset()

    if flow_ds is None or dp_ds is None:
        print("[ERROR] Missing datasets")
        return None

    flow_vals = flow_ds.data.Y
    dp_vals_sim = dp_ds.data.Y

    flow_unit = flow_ds.y_unit
    flow_unit= flow_unit.unit_name
    dp_unit   = dp_ds.y_unit
    dp_unit = dp_unit.unit_name

    Q_sim = convert_flow_to_m3h(np.mean(flow_vals), flow_unit)
    dp_sim_bar = convert_pressure_to_bar(np.mean(dp_vals_sim), dp_unit)
    
        
    if not validate_physical_values(Q_sim, dp_sim_bar, PDM):
        return None


    if Q_sim is None or dp_sim_bar is None:
        return None

    print(f"[SIM] Q = {Q_sim} | Δp = {dp_sim_bar}")

    # ==========================================================
    # 2. EXCEL DATA
    # ==========================================================
    if ploss_data is None:
        print("[ERROR] Missing ploss_data")
        return None

    if short_name == "CV":
        Q_excel  = ploss_data.get("Q")
        DP_excel = ploss_data.get("DP")
    else:
        Q_excel  = ploss_data.get("FLOWF_VFR")
        DP_excel = ploss_data.get("DPRP")

    if not Q_excel or not DP_excel:
        print("[ERROR] Missing Excel data")
        return None

    # ==========================================================
    # 3. CLEAN DATA
    # ==========================================================
    # The Δp column used to be divided by 1000 with an "assume mbar" comment.
    # 88 sheets are indeed mbar, but 2 are Pa and 1 is bar, and for those the
    # whole Δp axis came out 100x / 1000x off. That mis-scaled `k` by sqrt of
    # the same factor (10x low for Pa, 31.6x high for bar) AND pushed the
    # simulated Δp outside the fitted range — which is why an exploding error
    # always arrived together with the "extrapolation" warning. Fixed 2026-09
    # by reading the unit the sheet declares and routing it through the same
    # converter every other comparison uses.
    dp_unit_excel = resolve_excel_column_unit(
        ExcelFile, PDM, variable_mapping_path, short_name,
        DP_GT_KEYS, DEFAULT_DP_UNIT)

    if dp_unit_excel is None:
        print(f"[WARNING] Falling back to {DEFAULT_DP_UNIT} for the Δp column")
        dp_unit_excel = DEFAULT_DP_UNIT

    # The flow column had no conversion at all — it was implicitly assumed to
    # be m³/h. 67 sheets are, but 10 are L/min and one is L/h, and reading
    # L/min as m³/h makes the supplier flow 16.67x too large, which reported
    # 94% error on components that were fine (L/h: 1000x -> 99.9%).
    flow_unit_excel = resolve_excel_column_unit(
        ExcelFile, PDM, variable_mapping_path, short_name,
        FLOW_GT_KEYS, DEFAULT_FLOW_UNIT)

    if flow_unit_excel is None:
        print(f"[WARNING] Falling back to {DEFAULT_FLOW_UNIT} for the flow column")
        flow_unit_excel = DEFAULT_FLOW_UNIT

    dp_vals = []
    q_vals = []

    for q, dp in zip(Q_excel, DP_excel):

        try:
            q_val = convert_flow_to_m3h(float(q), flow_unit_excel)

            if q_val is None:
                print(f"[CRITICAL] Unsupported flow unit {flow_unit_excel!r}"
                      f" in {PDM} - cannot compare")
                return None

            if isinstance(dp, str):
                dp = dp.replace(",", ".")

            dp_val = float(dp)

            dp_bar = convert_pressure_to_bar(dp_val, dp_unit_excel)

            if dp_bar is None:
                # The sheet declares a unit the converter does not know.
                # Guessing would reintroduce exactly the bug above, so the
                # component is reported NOT VERIFIED instead.
                print(f"[CRITICAL] Unsupported Δp unit {dp_unit_excel!r}"
                      f" in {PDM} - cannot compare")
                return None

        except:
            continue

        if q_val <= 0 or dp_bar <= 0:
            continue

        dp_vals.append(dp_bar)
        q_vals.append(q_val)

    if len(dp_vals) < 2:
        print("[ERROR] Not enough data")
        return None

    dp_vals = np.array(dp_vals)
    q_vals  = np.array(q_vals)

    # ==========================================================
    # 4. RANGE CHECK
    # ==========================================================
    if dp_sim_bar < dp_vals.min() or dp_sim_bar > dp_vals.max():
        print("[WARNING] Δp outside Excel range → extrapolation")
    
    if not validate_regression_input(q_vals, dp_vals):
        return None

    # ==========================================================
    # 5. FLOW COEFFICIENT FIT  (Q = Kv * sqrt(dp))
    # ==========================================================
    # Exponent fixed at 0.5 — the standard valve/orifice Kv sizing law
    # (same relation as CalcKv.py's _kv_liquid: Kv = Q * sqrt(rho_rel/dp)),
    # rather than a freely-fit power-law exponent from a log-log
    # regression. With only a handful of noisy supplier points, a free
    # exponent (previous np.polyfit(log_dp, log_q, 1) approach) can drift
    # far from the true 0.5 while still looking like a good fit on those
    # points — then diverges badly as soon as dp_sim falls outside the
    # fitted range, since Δp^n grows very differently for wrong n. Fixing
    # n to its physically correct value leaves only one parameter (Kv) to
    # fit, which is far more robust to sparse/noisy data and, because it
    # matches the real underlying physics, extrapolates correctly by
    # construction instead of by chance.
    sqrt_dp = np.sqrt(dp_vals)
    n = 0.5
    k = np.sum(q_vals * sqrt_dp) / np.sum(dp_vals)  # least-squares Kv

    print(f"[FIT] Q = {k:.5f} * Δp^0.5")

    # ==========================================================
    # 6. EVALUATE
    # ==========================================================
    Q_expected = k * (dp_sim_bar ** n)

    print(f"[EXPECTED] Q = {Q_expected}")

    if Q_expected <= 0:
        return None

    # ==========================================================
    # 7. ERROR
    # ==========================================================
    error = abs(Q_sim - Q_expected)
    relative_error = (error / abs(Q_expected)) * 100

    print(f"[RESULT] ERROR = {relative_error:.2f}%")

    # ==========================================================
    # 8. FIT QUALITY
    # ==========================================================
    q_fit = k * sqrt_dp
    ss_res = np.sum((q_vals - q_fit) ** 2)
    ss_tot = np.sum((q_vals - np.mean(q_vals)) ** 2)

    r2 = 1 - ss_res / ss_tot


    print(f"[FIT QUALITY] R² = {r2:.4f}")

    if r2 < 0.95:
        # A poor fit here means the supplier data itself deviates from
        # the sqrt(dp) law (e.g. mixed laminar/turbulent regime) rather
        # than an exponent-fitting artifact — worth checking the source
        # data rather than re-introducing a free exponent.
        print("[WARNING] poor regression quality — supplier data deviates from the sqrt(Δp) law")

    return relative_error


# Dictionary for extracting data comparisson for each component
prefix_comparison = { 
    "PV": calculate_KVs_Value,
    "PCV": calculate_KVs_Value,
    "SV": calculate_KVs_Value,
    "BV": calculate_KVs_Value,
    "F": calculate_KVs_from_pressure_loss,
    "FT": calculate_KVs_from_pressure_loss,
    "CV": calculate_KVs_from_pressure_loss,
    "H": calculate_dp_deviation
#    "RV": calculate_ActPress_MassFlow,
    
    }

def resolve_comparison(short_name, ploss_data=None, short_name_resolved=None):
    """
    Pick the post-simulation comparison for a component.

    `prefix_comparison` keys on `short_name` alone, but a filter has two
    shapes: the Δp/flow sheet is fitted (`calculate_KVs_from_pressure_loss`),
    while the lift/Kv sheet is verified the hand-valve way — its Kv imposed as
    the inlet flow, and the drop it produces measured against 1 bar
    (`calculate_dp_deviation`).

    `short_name_resolved` is what separates them: `resolve_short_name()`
    already decided the shape when it picked the templates, so asking it again
    here cannot disagree with what was built. It used to be inferred from a
    `USER2` key in `ploss_data`, which is what the Cd XYTable write happened to
    return — an indirection that broke the moment the FT_KV write stopped
    producing that key.

    A KV filter that produced no `ploss_data` had nothing written into its
    `VOLREF`, so there is no Kv to have imposed and nothing to compare: that
    returns None (NOT VERIFIED) rather than falling through to a Δp/flow fit
    the sheet has no columns for.

    `short_name_resolved` may also be "BV" for a PV/SV realized as a ball
    valve. That is a template choice only — the comparison still follows the
    component's own identity, so nothing keys on it.
    """
    if short_name == "FT" and short_name_resolved == FT_KV_TEMPLATE:
        if not ploss_data:
            print("[ERROR] KV filter has no written Kv - nothing to compare")
            return None

        return calculate_dp_deviation

    return prefix_comparison.get(short_name)


# Extracting simulation results and compare to the provided supplier data in excel    
def _open_results_sheet(run):
    """(book, sheet) of the component type in the results workbook; created when missing."""
    try:
        book = load_workbook(simulation_result_excel)
    except FileNotFoundError:
        book = Workbook()
        book.save(simulation_result_excel)
        book = load_workbook(simulation_result_excel)

    try:
        sheet = book[run.component_type_folder]
    except KeyError:
        book.create_sheet(run.component_type_folder)
        sheet = book[run.component_type_folder]
        sheet.append(['PDM Number', 'Supplier', 'Kvs Relative Error [%]'])
    return book, sheet


def _write_error_row(run, sheet_name, book=None, sheet=None):
    """Red GENERAL ERROR row for the component; a failure to write it is only printed."""
    try:
        if sheet is None:
            if run.component_type_folder is None:
                return
            book, sheet = _open_results_sheet(run)
        create_excel(run, sheet, sheet_name, book, None, True)
    except OperationCancelled:
        raise
    except Exception as e:
        print(f"[WARNING] Could not write the error row of {sheet_name}: {type(e).__name__}: {e}")


def record_component_error(run, sheet_name, short_name, message, book=None, sheet=None,
                           write_row=True):
    """
    One component failed: tell the popup first (the result must survive a
    locked workbook), then paint its row in the results workbook.

    write_row=False is for a failure above component level (an unreadable
    supplier workbook, a supplier backstop): `sheet_name` is then a file or
    supplier name, not a PDM, so it gets a popup entry but no workbook row.
    """
    save_result(run, run.supplier_name, sheet_name, short_name, message)
    if write_row:
        _write_error_row(run, sheet_name, book, sheet)


def _error_text(e):
    return f"ERROR: {type(e).__name__}: {e}"


NO_RESULT_FILE = "ERROR: no result file"


def extracting_data(run, sheet_name, path_01, ExcelFile, port_post, short_name, progress_callback=None, current=None, total=None, port_ise=None, variable_mapping_path=None, ploss_data=None, short_name_resolved=None):

    n_results = len(run.results)
    book = sheet = None

    try:
        book, sheet = _open_results_sheet(run)

        for glx_file in os.listdir(path_01):

            if glx_file.endswith(".err"):
                print(f"Simulation error in '{glx_file}'")
                # The popup has to hear about it too, or a failed simulation is
                # simply missing from the report while every other outcome is
                # listed. Popup first: a locked workbook must not hide it.
                record_component_error(run, sheet_name, short_name, GENERAL_ERROR,
                                       book, sheet)
                break

            elif glx_file.startswith(short_name) and glx_file.endswith('.glx'):

                print(f"Processing {glx_file}")
               
                if progress_callback:
                    progress_callback(current, total, f"{short_name}-{run.supplier_name} | Postprocess")


                glx_path = os.path.join(path_01, glx_file)

                process_glx_file(
                    run,
                    glx_path,
                    sheet_name,
                    ExcelFile,
                    sheet,
                    book,
                    short_name,
                    port_post,
                    port_ise, 
                    variable_mapping_path,
                    ploss_data = ploss_data,
                    short_name_resolved = short_name_resolved
                )

        if len(run.results) == n_results:
            # The simulation was attempted but left neither .glx nor .err
            # (timeout, no .dat, run_simulation raised): that is a failure, not
            # a component to drop silently.
            print(f"[ERROR] No result file for {sheet_name} in {path_01}")
            record_component_error(run, sheet_name, short_name, NO_RESULT_FILE,
                                   book, sheet)

    except OperationCancelled:
        # This blanket handler exists to keep one bad component from aborting
        # the whole run — but a user cancellation is not a per-component
        # failure. Without this re-raise, clicking Cancel during the
        # Postprocess step (whose progress_callback is invoked inside this
        # try) was swallowed and the run simply carried on to the next
        # component.
        raise

    except Exception as e:
        print(f"Extraction error: {e}")
        print(traceback.format_exc())
        if len(run.results) == n_results:
            record_component_error(run, sheet_name, short_name, _error_text(e),
                                   book, sheet)

# Written into the result column when a comparison could not be computed.
NOT_VERIFIED = "NOT VERIFIED"
GENERAL_ERROR = "GENERAL ERROR"   # the simulation itself failed (.err file)

# Result-column fill colours.
_FILL_FAIL         = "FF0000"   # > 5 % deviation, or a simulation .err file
_FILL_MARGINAL     = "FFA500"   # 2-5 % deviation
_FILL_PASS         = "FFFFFF"   # <= 2 % deviation
_FILL_NOT_VERIFIED = "BFBFBF"   # comparison could not be computed at all


def _fill_cells(sheet, row, colour, columns=(1, 2, 3)):
    """Paint the cells; colour None clears the fill."""
    if colour is None:
        fill = PatternFill(fill_type=None)
    else:
        fill = PatternFill(start_color=colour, end_color=colour, fill_type="solid")
    for col in columns:
        sheet.cell(row=row, column=col).fill = fill


def create_excel(run, sheet, PDM, book, relative_error = None, is_warning=False):
    # THREE distinct outcomes, deliberately (fixed 2026-08):
    #   is_warning            -> the simulation itself failed (.err file)
    #   relative_error is None -> it ran, but the comparison could not be
    #                             computed (missing plot, invalid flow, too
    #                             few supplier points, Kv == 0, ...)
    #   numeric               -> a real deviation, coloured by magnitude
    # The middle case used to be coerced to 0 by the caller, which landed in
    # the "<= 2 %" bucket and was written as a clean white 0.00 % row - so the
    # total ABSENCE of verification rendered better than a genuinely good
    # result. It is now written as NOT_VERIFIED on a grey row instead.
    # if isinstance(sheet, WriteOnlyWorksheet):  # Check if it's a WriteOnlyWorksheet
    #     print("Warning: Cannot access 'max_row' on a WriteOnlyWorksheet.")
    #     return
    print("b")
    PDM_Number = [sheet.cell(row=i, column=1).value for i in range(2, sheet.max_row + 1)]
    if PDM in PDM_Number:
        # If PDM exists, overwrite values
        for row in range(2, sheet.max_row + 1):
            if sheet.cell(row=row, column=1).value == PDM:
                sheet.cell(row=row, column=2, value=run.supplier_name)
                # Drop the previous run's colour first: a pass only paints
                # column 3 and would otherwise keep an old red/orange row.
                _fill_cells(sheet, row, None)
                if is_warning: # .err file from the simulation
                    sheet.cell(row=row, column=3, value=GENERAL_ERROR)
                    _fill_cells(sheet, row, _FILL_FAIL)
                elif relative_error is None: # ran, but could not be verified
                    sheet.cell(row=row, column=3, value=NOT_VERIFIED)
                    _fill_cells(sheet, row, _FILL_NOT_VERIFIED)
                else:
                    sheet.cell(row=row, column=3, value=relative_error)
                    # Colour by MAGNITUDE: calculate_dp_deviation() returns a
                    # SIGNED deviation from 1 bar (2026-09), and a bare
                    # `> 5` painted -22 % as a clean pass. Every other
                    # comparison returns an absolute value, so this changes
                    # nothing for them.
                    if abs(relative_error) > 5: # entire row red
                        _fill_cells(sheet, row, _FILL_FAIL)
                    elif 2 < abs(relative_error) <= 5: # entire row orange
                        _fill_cells(sheet, row, _FILL_MARGINAL)
                    else: # <= 2 % -> white result cell
                        _fill_cells(sheet, row, _FILL_PASS, (3,))
               
        book.save(simulation_result_excel) 
   
    else:
        # If PDM doesn't exist, create a new row below the last valid row of the PDM number
        new_row = [PDM, run.supplier_name]
        new_row_index = sheet.max_row + 1
        if is_warning:
            new_row.append(GENERAL_ERROR)
            sheet.append(new_row)
            _fill_cells(sheet, new_row_index, _FILL_FAIL)
        elif relative_error is None:
            new_row.append(NOT_VERIFIED)
            sheet.append(new_row)
            _fill_cells(sheet, new_row_index, _FILL_NOT_VERIFIED)
        else:
            new_row.append(relative_error)
            sheet.append(new_row)
            if abs(relative_error) > 5:
                _fill_cells(sheet, new_row_index, _FILL_FAIL)
            elif 2 < abs(relative_error) <= 5:
                _fill_cells(sheet, new_row_index, _FILL_MARGINAL)
            else:
                _fill_cells(sheet, new_row_index, _FILL_PASS, (3,))
        #sheet.auto_filter.ref = sheet.dimensions  # Apply auto-filter
        #sheet.sort.sort_range = sheet.dimensions  # Sort the sheet
    book.save(simulation_result_excel)

def process_glx_file(run, glx_file, sheet_name, ExcelFile, sheet, book, short_name,port_post, port_ise, variable_mapping_path,ploss_data=None, short_name_resolved=None): # extracting the simulation result data and calculate the relative error
   
    # Extracting the datas 

    run.units_post = run.post_app.gtt.units
    run.unit_categories_post = run.post_app.gtt.unit_categories
    
    #OPEN RESULT FILE WITH POST
    print(f"[DEBUG] opening GLX: '{glx_file}'")
    print(f"[DEBUG] glx_file repr = {repr(glx_file)}")
    doc_glx = open_document(run.post_app, glx_file)
    
    print(" GLX opened in POST")

    try:
        case_rlts = doc_glx.get_case_rlts()
        PDM = sheet_name

        # Call the appropriate function based on the prefix
        # For example for Proportional Valve, we want to calculate the relative error for KVs value only

        comparison = resolve_comparison(short_name, ploss_data,
                                        short_name_resolved)

        # No comparison IS a result - NOT VERIFIED - and has to reach both the
        # sheet and the popup as one. Left unassigned, the create_excel() call
        # below raised UnboundLocalError, which extracting_data()'s blanket
        # handler swallowed as "Extraction error": no row, no popup entry, the
        # component simply missing from the report.
        relative_error = None

        if comparison is not None:
            relative_error = comparison(case_rlts, PDM, ExcelFile, variable_mapping_path, short_name, ploss_data)

            # A None result means the comparison could not be computed. It used
            # to be coerced to 0 here, which create_excel() then rendered as a
            # clean white 0.00 % row - indistinguishable from (in fact better
            # than) a genuinely verified pass. It is now passed through as None
            # so create_excel() / save_result() can report NOT VERIFIED.

            #print(f"processing object: {object_name}")
        else:
            print("Missing function for relative error calculation")

        # Popup first: a locked results workbook (open in Excel) must not
        # make the finished comparison vanish from the report.
        save_result(run, run.supplier_name, PDM, short_name, relative_error)
        try:
            create_excel(run, sheet, PDM, book, relative_error, is_warning = None)
        except Exception as e:
            print(f"[WARNING] Could not write {PDM} to {simulation_result_excel}: "
                  f"{type(e).__name__}: {e}")
    finally:
        # Close even if comparison/excel writing raised, so a failed
        # component doesn't leave a GLX document open in the GT POST session.
        doc_glx.close()

    try:
        del case_rlts
    except:
        pass
    
    try:
        del doc_glx
    except:
        pass
    
    gc.collect()

        
################################################################################################################################################################
#%%   Function for Process Steps
################################################################################################################################################################
    
def _cleanup_after_component(run):
    """Close whatever a failed component left open in GT-ISE / GT-POST."""
    close_documents(run.app, label="GT ISE")
    if run.post_app is not None:
        close_documents(run.post_app, label="GT POST")
    run.doc_gtc = run.doc_gtm = None


def _component_failed(run, sheet_name, short_name, e, supplier_level=False):
    """
    One component (or the supplier workbook) failed: log it, release every
    document it left open and record an ERROR result, so the run goes on with
    the next one. A supplier-level failure (supplier_level=True) is reported
    in the popup only; the results workbook holds rows of real components.
    """
    print("===================================")
    print(f"[ERROR] {sheet_name}: {type(e).__name__}: {e}")
    print(traceback.format_exc())
    print("===================================")
    _cleanup_after_component(run)
    record_component_error(run, sheet_name, short_name, _error_text(e),
                           write_row=not supplier_level)


def _build_component(run, short_name, component_type, variable_mapping_path, port_post,
                     ExcelFile, sheet_name, progress_callback, current, total,
                     delete_sim_files, port_ise, do_simulation):
    """GTC -> GTM -> simulation -> postprocessing of ONE sheet (PDM)."""
    FileNamePDM = sheet_name.replace('.', '-')

    PDMFolderName = os.path.join(run.supplier_folder_path, sheet_name)
    path_02 = os.path.join(PDMFolderName, Folder_02)
    path_01 = os.path.join(PDMFolderName, Folder_01)

    SaveNameGTC = short_name + "_" + FileNamePDM + ".gtc"
    FilePathGTC = os.path.join(path_02, SaveNameGTC)

    # skip existing
    if not overwrites_existing(run.overwrite) and os.path.exists(FilePathGTC):
        print(f"{SaveNameGTC} exists → SKIP COMPLETE COMPONENT")
        return

    # ========================
    # CREATE GTC
    # ========================
    progress_callback(current, total, f"{short_name}-{run.supplier_name} | Create GTC")
               
    result = creating_gtc_model(
        run,
        ExcelFile,
        sheet_name,
        component_type,
        short_name,
        variable_mapping_path
    )

    if result is None:
        return

    gtc_file, path_01, short_name_resolved,  ploss_data = result

    # short_name_resolved may be "BV" for a PV/SV realized as a ball valve —
    # that only picks the GTM template; the component is still saved/tracked
    # downstream under its original identity (short_name).
    print(f"[FLOW] {sheet_name} → using {short_name_resolved} template")

    # ========================
    # CREATE GTM
    # ========================
    progress_callback(current, total, f"{short_name}-{run.supplier_name} | Create GTM")


    gtm_stage = process_gtm_model(
        run,
        gtc_file,
        sheet_name,
        path_01,
        ExcelFile,
        component_type,
        short_name,
        short_name_resolved,
        variable_mapping_path,
        progress_callback,
        current,
        total,
        ploss_data=ploss_data,
        run_simulation=do_simulation
    )


    # ========================
    # POST PROCESSING
    # ========================
    if gtm_stage == GTM_SIMULATED:
        extracting_data(
            run,
            sheet_name,
            path_01,
            ExcelFile,
            port_post,
            short_name,
            progress_callback,
            current,
            total,
            port_ise,
            variable_mapping_path,
            ploss_data=ploss_data,
            short_name_resolved=short_name_resolved
        )
    else:
        # No simulation ran in this call: old .glx/.err files must not
        # decide this component's outcome.
        print(f"[SKIP] Postprocessing {sheet_name}: {gtm_stage}")
        progress_callback(current, total,
                          f"{short_name}-{run.supplier_name} | Postprocess skipped ({gtm_stage})")


    #==========================
    # CLEAN UP
    #==========================

    if delete_sim_files:

        print("[DEBUG] Waiting before cleanup...")
        gc.collect()
        time.sleep(5)
        print("=== START CLEANUP ===")
        cleanup_simulation_files(path_01, short_name)
        print("=== END CLEANUP ===")


# Sequence of creating gtc then gtm model
def creating_model_sequence(run, short_name, component_type, variable_mapping_path, port_post, progress_callback=None, current=None, total=None, delete_sim_files=False, port_ise=None, do_generation=True, do_simulation=True):

    if short_name is None:
        print("Unknown component type → skip")
        return

    invalid_folder_prefixes = ("96_", "97_", "98_", "99_")
    
    for file_name in os.listdir(run.supplier_folder_path):
    
        full_path = os.path.join(run.supplier_folder_path, file_name)
    
        # SKIP DIRECTORIES (ganz wichtig!)
        if os.path.isdir(full_path):
            print(f"[SKIP] Ignoring subfolder: {file_name}")
            continue
    
        # SKIP SYSTEM FILES/FOLDERS
        if file_name.startswith(invalid_folder_prefixes):
            print(f"[SKIP] Ignoring system entry: {file_name}")
            continue
    
        # ONLY PROCESS VALID EXCEL FILES
        if not (file_name.startswith(short_name + "_") and file_name.endswith(".xlsx")):
            continue

        ExcelFilePath = os.path.join(run.supplier_folder_path, file_name)
        print(f"Processing {ExcelFilePath}")

        
        ExcelFile = ExcelFilePath
        try:
            ExcelObj = pd.ExcelFile(ExcelFilePath)
            PDMs = input_supplier(ExcelObj)
            sheets = sheets_to_build(PDMs, run.overwrite)
        except OperationCancelled:
            raise
        except Exception as e:
            # An unreadable supplier workbook (locked, corrupt) costs only
            # this workbook, reported under its file name.
            _component_failed(run, file_name, short_name, e, supplier_level=True)
            continue

        for sheet_name in sheets:

            print(f"[PROCESS] Sheet: {sheet_name}")

            if not do_generation:
                print(f"[SKIP] Model generation disabled → skipping {sheet_name}")
                continue

            try:
                _build_component(
                    run, short_name, component_type, variable_mapping_path, port_post,
                    ExcelFile, sheet_name, progress_callback, current, total,
                    delete_sim_files, port_ise, do_simulation)
            except OperationCancelled:
                raise
            except Exception as e:
                _component_failed(run, sheet_name, short_name, e)


def input_PDM(ExcelFile,selected_input): # auxiliary function for user input: PDM number
    sheet_names = ExcelFile.sheet_names # Specify the sheet name
    PDM = selected_input
    PDMs = [sheet for sheet in sheet_names if PDM in sheet] 
    return PDMs

def input_supplier(ExcelFile):   # auxiliary function for user input: supplier name
    PDMs = ExcelFile.sheet_names # Specify the sheet name
    return PDMs

# Define valve type path and GTCmodel path 
def component_type_path(component_number):

    mapping = {
        # VALVES (main folder 04_Valves with subfolders) 
        "1": ("1_ProportionalValves", "PV", "ProportionalValve"),
        "2": ("2_SwitchValves", "SV", "SwitchValve"),
        "3": ("3_PressureControlValve", "PCV", "PressureControlValve"),
        "4": ("4_CheckValve", "CV", "CheckValve"),
        "5": ("5_SafetyValve", "RV", "ReliefValve"),
        "6": ("6_3-2WayValves", "3WV", "3WayValve"),
        "7": ("7_HandValves", "H", "HandValve"),
        "8": ("9_ThrottleValve", "TV", "ThrottleValve"),
        "9": ("10_BallValve", "BV", "BallValve"),
        "10": ("05_Filter", "FT", "Filter"),
        "11": ("15_Sensor", "F", "FlowTransmitter"),
        "12": ("12_WaterDrainer", "WD", "WaterDrainer"),
        
    }

    return mapping.get(component_number, (None, None, None))


################################################################################################################################################################
#%%   Get User Input
################################################################################################################################################################
# Dictionary to store component types
component_types = {
    '1': 'Proportional Valve',
    '2': 'Switch Valve',
    '3': 'Pressure Control Valve',
    '4': 'Check Valve',
    '5': 'Safety Valve',
    '6': 'Filter',
    '7': 'Hand valves',
    '9':'Throttle valves',
    '10':'Ball valves',
    '12': 'Water drainer',
    '15':'Sensor'
    
    
}

# #create any GTCompound .gtc by choosing it path
# def CreateGTC(name, pnid_name, Path, Previous_part, x, y):
#     GTC = doc.parts.create_part('SubAssemblyExternal', name, pnid_name ,location_x=x, location_y=y)
#     GTC.attribute_values['SBASFILE'].set_value(f"<{Path}>")
#     GTC.attribute_values['SHOWASSEMBLY'].set_value(['on'])
#     doc.links.create_link(Previous_part.part_name, None, None, GTC.part_name, None, None)
#     return GTC

################################################################################################################################################################
#%%   Main
################################################################################################################################################################

GATEWAY_RETRY_TIMEOUT = 60   # seconds to wait for a half-started GT-ISE to listen


def _start_ise(Application, port):
    """
    Start (or attach to) GT-ISE, surviving the vendor's one-shot gateway connect.

    `get_instance()` launches GT-ISE and connects exactly once after it prints
    `GATEWAY_PORT=`, which can be before the gateway is ready - a cold start
    then raises although the instance it launched is fine. Waiting for the port
    to accept connections before retrying makes the retry very likely to attach
    to that instance instead of launching another.

    That is a likelihood, not a guarantee: `get_instance()` launches a new
    instance whenever its own gateway handshake fails, even on an open port.
    And when it raises, we never receive a handle, so an instance it launched
    cannot be closed from here. The final error therefore says so, rather than
    leaving a licence seat held silently.
    """
    orphan_note = (
        f" - a GT-ISE launched by the failed start-up may still be running on "
        f"port {port} and holding a licence seat; close it "
        f"(netstat -ano | findstr {port}) before running again."
    )
    try:
        return Application.get_instance(application_type='gtise', port=port)
    except RuntimeError as first_error:
        print(f"[INIT] GT-ISE gateway not ready ({first_error}); "
              f"waiting up to {GATEWAY_RETRY_TIMEOUT} s for port {port}...")
        if not _wait_for_port(port, GATEWAY_RETRY_TIMEOUT):
            raise RuntimeError(f"{first_error}{orphan_note}") from first_error
        try:
            return Application.get_instance(application_type='gtise', port=port)
        except RuntimeError as second_error:
            raise RuntimeError(f"{second_error}{orphan_note}") from second_error


def _close_gt_sessions(ise_app_ref, post_app_ref) -> None:
    """
    Close every open document and terminate the GT-ISE / GT-POST session.

    `post_app_ref` here is a GT-POST view *adapted* from `ise_app_ref`
    (started with `from_application=`), not a separate process — closing
    it only releases the adapter's reference on the parent. The actual
    headless process and its py4j gateway are owned by `ise_app_ref`, so
    that one must be force-closed to actually end the session and free
    the license seat. Called from a `finally` block so a Component
    Creation run never leaves GT-ISE occupying a license after it
    finishes — whether it succeeded or raised partway through — which
    would otherwise require a second license seat when another tool
    (e.g. Write Results) starts its own GT-SUITE session afterwards.
    """
    if close_sessions(post_app_ref, ise_app_ref):
        print("[INFO] GT ISE session closed.")


# One GT-ISE (+ GT-POST view) per GUI, reused by every run: the site has a single
# automation licence and a start costs ~30 s. Closed by release_gt_session().
_gt_session = GTSessionCache()


def _open_gt_session(Application, port_ise, port_post):
    """Start GT-ISE, then the GT-POST view adapted from it; (ise, post)."""
    print("[INIT] Starting GT ISE...")
    ise = _start_ise(Application, port_ise)
    print("[INIT] Starting GT POST (attached to ISE)...")
    try:
        post = Application.get_instance(
            application_type='gtpost',
            port=port_post,
            from_application=ise
        )
    except BaseException:
        # No handle for POST, but ISE is ours: do not leave its licence seat held.
        _close_gt_sessions(ise, None)
        raise
    return ise, post


def release_gt_session() -> bool:
    """
    Close the cached GT-ISE / GT-POST session (same order as `_close_gt_sessions`)
    and forget it. True when a session was released; a no-op when none is cached.
    Never raises. Call it from the GUI thread only while no run is going (window
    close, the "Release GT licence" button).
    """
    try:
        return _gt_session.release(_close_gt_sessions)
    except Exception:
        return False


# Supplier folders that are not suppliers (counted nowhere, processed nowhere).
SYSTEM_FOLDER_PREFIXES = ("97_", "98_", "99_")


def run_model_generation(root_dir, comp_numbers, overwrite,
                         port_ise, port_post, variable_mapping_path,
                         progress_callback=None,
                         options=None,
                         delete_sim_files=False,
                         gt_version=None):
    # gt_version: GT-SUITE install to run in ("v2026", "v2027"); None = the
    # `gt_version` setting. A session of another version is released first.

    if options is None:
        options = {
        "do_generation": True,
        "do_simulation": True,
        "do_comparison": True}

    do_generation = options.get("do_generation", True)
    do_simulation = options.get("do_simulation", True)

    # One fresh RunContext per call: nothing of an earlier run is visible here.
    run = RunContext()

    # Start every run cold: workbooks may have been edited since the last run,
    # and mtime keying alone would leave the previous run's entries around.
    excel_cache.clear()

    run.root_dir = root_dir
    run.overwrite = overwrite

    # -----------------------------
    # INIT GT
    # -----------------------------
    if gt_version and _gt_session.has_session() and _gt_session.version != gt_version:
        # gtisoft must never be re-imported while a session of the old version lives.
        print(f"[INIT] GT version changed to {gt_version}; releasing the previous session.")
        release_gt_session()
    Application = load_gt_api(gt_version) if gt_version else load_gt_api()


    # ------------------------------------------------------------------
    # Everything below, the session acquisition included, must run inside
    # try/finally: any exception raised while starting POST, walking the
    # database or generating a component must still close the GT-ISE/GT-POST
    # session - otherwise it keeps a license seat occupied when another tool
    # (e.g. Write Results) tries to start its own GT-SUITE session next.
    # ------------------------------------------------------------------
    run_error = None
    try:
        run.ise_app, run.post_app = _gt_session.acquire(
            port_ise, port_post,
            lambda pi, pp: _open_gt_session(Application, pi, pp),
            _close_gt_sessions, version=gt_version)

        # existing code uses "app" → point it to ISE
        run.app = run.ise_app

        run.units = run.app.gtt.units
        run.unit_categories = run.app.gtt.unit_categories

        # =============================
        # CALCULATE TOTAL WORKLOAD
        # =============================
        total = 0

        # The same folders the main loop skips must not be counted, or the
        # progress bar never reaches 100 %.
        def counted(names):
            return [d for d in names if not d.startswith(SYSTEM_FOLDER_PREFIXES)]

        for current_root, dirs, files in os.walk(run.root_dir):
            for comp in comp_numbers:
                comp_folder, _, _ = component_type_path(comp)

                if os.path.basename(current_root) == comp_folder:

                    if comp_folder == "15_Sensor":
                        # Suppliers nest one level deeper: 15_Sensor/1_MassFlowSensor/<Supplier>
                        mass_flow_dir = os.path.join(current_root, "1_MassFlowSensor")
                        supplier_count = 0
                        if os.path.isdir(mass_flow_dir):
                            supplier_count = len(counted(
                                d for d in os.listdir(mass_flow_dir)
                                if os.path.isdir(os.path.join(mass_flow_dir, d))
                            ))
                        total += max(supplier_count, 1)
                    else:
                        total += max(len(counted(dirs)), 1)

        total = max(total, 1)
        current = 0

        # =============================
        # MAIN PROCESSING LOOP
        # =============================
        for current_root, dirs, files in os.walk(run.root_dir):

            run.root = current_root

            for comp in comp_numbers:

                run.component_number = comp
                run.component_type_folder, run.short_name, run.component_type = component_type_path(run.component_number)

                if run.component_type_folder is None:
                    continue

                # EXAKTES MATCHING
                if os.path.basename(current_root) != run.component_type_folder:
                    continue

                # HANDLE FOLDERS WITHOUT SUPPLIERS (Filter / Sensors)
                effective_dirs = dirs if len(dirs) > 0 else [None]

                # 15_Sensor now splits by sensor kind; only mass flow sensors
                # are supported, and suppliers nest one level deeper there:
                # 15_Sensor/1_MassFlowSensor/<Supplier>
                if run.component_type_folder == "15_Sensor":
                    for skipped_dir in dirs:
                        if skipped_dir != "1_MassFlowSensor":
                            print(f"[SKIP] Sensor type not supported: {skipped_dir}")

                    mass_flow_dir = os.path.join(current_root, "1_MassFlowSensor")
                    supplier_subnames = []
                    if os.path.isdir(mass_flow_dir):
                        supplier_subnames = sorted(
                            d for d in os.listdir(mass_flow_dir)
                            if os.path.isdir(os.path.join(mass_flow_dir, d))
                        )
                    effective_dirs = [
                        os.path.join("1_MassFlowSensor", d) for d in supplier_subnames
                    ]

                invalid_folder_prefixes = SYSTEM_FOLDER_PREFIXES

                for supplier_rel in effective_dirs:

                    # SKIP SYSTEM FOLDERS
                    if supplier_rel is not None and os.path.basename(supplier_rel).startswith(invalid_folder_prefixes):
                        print(f"[SKIP] Ignoring system folder: {supplier_rel}")
                        continue

                    # =========================
                    # NORMAL FLOW
                    # =========================
                    if supplier_rel is None:
                        run.supplier_folder_path = run.root
                        run.supplier_name = "NO_SUPPLIER"
                    else:
                        run.supplier_folder_path = os.path.join(run.root, supplier_rel)
                        run.supplier_name = os.path.basename(supplier_rel)

                    supplier_display = run.supplier_name

                    current += 1


                    if progress_callback:
                        progress_callback(current, total, f"{run.short_name}-{supplier_display} | Init")

                    print(f"[RUN] {run.short_name} → {supplier_display}")

                    # =============================
                    # RUN PIPELINE
                    # =============================
                    try:
                        creating_model_sequence(
                            run,
                            run.short_name,
                            run.component_type,
                            variable_mapping_path,
                            port_post,
                            progress_callback,
                            current,
                            total,
                            delete_sim_files,
                            port_ise,
                            do_generation=do_generation,
                            do_simulation=do_simulation
                        )
                    except OperationCancelled:
                        raise
                    except Exception as e:
                        # Backstop: creating_model_sequence isolates each
                        # component itself; whatever still escapes costs only
                        # this supplier, never the whole run.
                        _component_failed(run, supplier_display, run.short_name, e,
                                          supplier_level=True)

        return run.results

    except BaseException as exc:
        run_error = exc
        raise

    finally:
        # The session stays up for the next run (one licence seat, ~30 s per
        # start): only close the documents this run left open, so the next run
        # starts clean. A connection failure drops the session instead. The apps
        # are closed by release_gt_session() (window close / "Release GT licence").
        _gt_session.end_of_run(_close_gt_sessions, run_error)