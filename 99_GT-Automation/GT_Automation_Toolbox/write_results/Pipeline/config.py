import sys as _sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_PROJECT_ROOT))

from toolbox.config_loader import load_settings as _load_settings

# ---------------------------------------------------------------------------
# Machine-specific settings — sourced from settings.toml (project root).
# Edit settings.toml to change paths/project for your installation.
# ---------------------------------------------------------------------------
_s = _load_settings()

PROJECT      = _s.project_name
PID_REVISION = _s.pid_revision
PID_NUMBER   = _s.pid_number

DEFAULT_PORT_POST = _s.port_post

BASE_DIR = Path(_s.write_base) if _s.write_base else _PROJECT_ROOT / "write_results"

OUTPUT_TIME_SERIES = BASE_DIR / "06_Time_Series"
PID_EXCEL          = BASE_DIR / "02_List_BOP_Components/TH0001_BOP_Status_Components_R00V03.xlsx"
PIPING_EXCEL       = BASE_DIR / "03_PipeTable/20260617_PipeList_PIDV05-01.xlsx"
TEMPLATE_DIR       = BASE_DIR / "01_Template_Process_Data_For_Components"
OUTPUT_DIR         = BASE_DIR / "04_Filled_Templates"
OUTPUT_PIPES_DIR   = BASE_DIR / "05_Filled_Pipe_Table"
GLX_FILE_BoL       = Path(_s.glx_bol) if _s.glx_bol else Path("")
GLX_FILE_EoL       = _s.glx_eol  # empty string means no EoL file

# Unpacked GLX result database (WP-9). Empty dir = %LOCALAPPDATA%/GT_Automation_Toolbox/glx_cache,
# resolved by glx_sqlite when it is used. Keep = leave the unpacked db for the next run.
GLX_CACHE_DIR  = _s.glx_cache_dir
GLX_CACHE_KEEP = _s.glx_cache_keep

# "sqlite" (default) or "gtpost"; run_pipeline(backend=...) overrides it.
EXTRACTION_BACKEND = _s.extraction_backend

# Pipe table "Max ..." columns (owner rule D-WR-5), seconds: ignore everything before
# PIPE_MAX_IGNORE_FIRST_S; a maximum counts only if held for at least PIPE_MAX_MIN_HOLD_S.
PIPE_MAX_MIN_HOLD_S = _s.pipe_max_min_hold_s
PIPE_MAX_IGNORE_FIRST_S = _s.pipe_max_ignore_first_s

SUMMARY_JSON = BASE_DIR / "99_Process_Summary/pipeline_summary.json"
FAILED_XLSX  = BASE_DIR / "99_Process_Summary/failed_components_summary.xlsx"
DIAG_TXT     = BASE_DIR / "99_Process_Summary/case_rlt_available_partnames.txt"

TYPE_MAP = {
    'BV': 'Ball valve',
    'P': 'Pressure sensor',
    'T': 'Temperature sensor',
    'TK': 'Tank',
    'FT': 'Filter',
    'CV': 'Check valve',
    'CR': 'Reactor',
    'RV': 'Relief valve',
    'H': 'Humidity sensor',
    'G': 'Gas sensor',
    'PV': 'Proportional valve',
    'SV': 'Switch valve',
    'OTV': 'Feedback',
    'O': 'Feedback',      # OPV, OBV, OSV, OCO all resolve to type O (excel_io.normalize_type); O.xlsx
    'OPV': 'Feedback',
    'OBV': 'Feedback',
    'CO': 'Compressor',
    'VV': 'Venting valve',
    'PC': 'Pressure control valve',
    'HE': 'Heat Exchanger',
    'PU': 'Pump',
    'WD': 'Water drainer',
    'WS': 'Water separator',
    'HT': 'Heater',
    'F': 'Flow sensor',
    'IE': 'Ion exchanger',
    'L': 'Level sensor',
    'PEL': 'Power electronics',
    'TV': 'Trajectory valve',
    'S': 'Conductivity sensor',
    'B': 'Fire detector',
}

FLUID_CODE_MAP = {
    '1': 'Reformate',
    '2': 'Air',
    '3': 'Coolant Water/Glycol 50/50 %V',
    '4': 'Water',
    '5': 'Methanol',
    '6': 'Exhaust',
    '7': 'Nitrogen',
    '8': 'Hydrogen',
    '9': 'Coolant Glysantin',
}

# ============================================================
# HE-POPULATOR CONFIGURATION
# User-editable constants
# ============================================================

# ------------------------------------------------------------
# Worst-case offsets
# ------------------------------------------------------------
WORST_CASE_TEMP_OFFSET = 30.0      # °C (added to max, subtracted from min)
WORST_CASE_PRESSURE_OFFSET = 3.0   # bar (added to max, subtracted from min)

# Sensor worst case (D-RF-4): the maximum temperature / gauge pressure plus these, the minimum as is.
SENSOR_WORST_CASE_TEMP_OFFSET = 50.0       # degC (added to the maximum inlet temperature)
SENSOR_WORST_CASE_PRESSURE_OFFSET = 5.0    # bar (added to the maximum inlet pressure, in barg)

# ------------------------------------------------------------
# Pressure conversion
# ------------------------------------------------------------
ABS_TO_GAUGE_OFFSET = 1.0          # bar (p_abs - 1 = barg)

# ------------------------------------------------------------
# Boiling temperature tables for phase transition checks
# Pressure in bar(abs) : Boiling temperature in °C
# ------------------------------------------------------------
BOILING_TABLE_WATER = {
    1.0: 100.0,
    2.0: 120.0,
    3.0: 133.0,
    4.0: 143.0,
    5.0: 151.0,
    6.0: 158.0,
    8.0: 170.0,
    10.0: 180.0,
}

BOILING_TABLE_METHANOL = {
    1.0: 64.7,
    2.0: 84.0,
    3.0: 96.0,
    4.0: 108.0,
    5.0: 116.0,
    6.0: 123.0,
    8.0: 135.0,
    10.0: 145.0,
}

# ------------------------------------------------------------
# State-of-charge cases: the one assignment lives in Pipeline/soc.py (register I-26). The
# unused mapping table that used to be here contradicted the live code and was removed.
# ------------------------------------------------------------

# ------------------------------------------------------------
# Prefix definitions (Hot/Cold)
# ------------------------------------------------------------
HOT_PREFIX = "Hot-"
COLD_PREFIX = "Cold-"

# Mixture normalization
MIXTURE_PREFIXES = ["Hot_Mixture_", "Cold_Mixture_", "Hot-Mixture_", "Cold-Mixture_"]

