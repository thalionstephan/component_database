from pathlib import Path

# === User-configurable paths ===
COMPONENT_LIST_PATH: Path = Path("./BOP Components P_ID MeOH500_V02.xlsx")
TEMPLATE_DIR: Path = Path("./templates")

# Search options
TEMPLATE_SEARCH_RECURSIVE: bool = True

# Excel column indices (0-based)
COL_IDX_FUNCTIONAL_UNIT: int = 0   # Column A
COL_IDX_FUNCTION_NUMBER: int  = 1  # Column B
COL_IDX_COMPONENT_NUMBER: int = 2  # Column C

# Sheet selection (None = first sheet)
COMPONENTS_SHEET_NAME: str | None = None

# Optional JSON output
OUTPUT_JSON_PATH: Path | None = Path("./components_with_templates.json")

# Sheet candidates
GENERIC_OP_SHEET_CANDIDATES: tuple[str, ...] = (
    "operatingpoints",
    "operating points",
    "operating_points",
)
HE_HOT_SHEET_CANDIDATES: tuple[str, ...] = ("operatingpoints-hotside",)
HE_COLD_SHEET_CANDIDATES: tuple[str, ...] = ("operatingpoints-coldside",)