from __future__ import annotations

import json
import logging
import re
from typing import Dict, Optional, Tuple, Iterable, Any

from models import Component

logger = logging.getLogger(__name__)

# Columns in OP-sheets we should ignore (non-physical)
_IGNORE_COLS_NORM = {"systemstate", "operatingpoint", "system_state", "operating_point"}


def normalize_sheet_name(name: str) -> str:
    """
    Normalize an Excel sheet name for robust matching:
    - lowercase
    - strip whitespace
    - remove separators (space, '-', '_', '/')
    """
    return re.sub(r"[\s\-_\/]+", "", str(name).strip().lower())


def normalize_text(text: str) -> str:
    """Trim and collapse whitespace. Safe for None."""
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text).strip())


def parse_param_and_unit(header: str) -> Tuple[str, Optional[str]]:
    """
    Extract (parameter_name, unit) from headers like:
        "Temperature inlet [°C]" -> ("Temperature inlet", "°C")
    If no unit is present, returns (clean_header, None).
    """
    header = normalize_text(header)
    m = re.match(r"^(.*?)\s*\[(.*?)\]\s*$", header)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return header, None


def detect_component_type(component_number: str) -> str:
    """
    Determine component kind from the component number:
        "<FU>_<Kind>_<Nr>"  -> Kind is 2nd block
        e.g., "MX_BV_501" -> "BV"
    """
    parts = str(component_number).split("_")
    return parts[1].upper().strip() if len(parts) >= 2 else ""


def build_component_name(function_number: str, component_number: str) -> str:
    """
    Build full name = "<FunctionNumber>_<ComponentNumber>" (B + "_" + C).
    """
    return f"{normalize_text(function_number)}_{normalize_text(component_number)}"


def extract_parameters_from_columns(columns: Iterable[str]) -> Dict[str, str]:
    """
    Given column headers from an OP dataframe, return a mapping {parameter: unit}.
    Ignores typical non-parameter columns.
    """
    params: Dict[str, str] = {}
    for col in columns:
        norm = normalize_sheet_name(str(col))
        if norm in _IGNORE_COLS_NORM:
            continue
        name, unit = parse_param_and_unit(str(col))
        if name:
            params[name] = unit or ""
    return params


def to_json_serializable(obj: Any) -> Any:
    """
    Convert dataclasses/dicts/lists to JSON-serializable structures.
    """
    if isinstance(obj, list):
        return [to_json_serializable(x) for x in obj]
    if hasattr(obj, "__dataclass_fields__"):
        # Convert dataclass to dict using __dict__ (slots=True → vars works too)
        return {k: to_json_serializable(v) for k, v in vars(obj).items()}
    if isinstance(obj, dict):
        return {k: to_json_serializable(v) for k, v in obj.items()}
    return obj


def dump_components_to_json(components: list[Component], path: str) -> None:
    """
    Persist the components (Option B) to JSON with UTF-8 encoding.
    """
    payload = to_json_serializable(components)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info("Wrote JSON to %s", path)