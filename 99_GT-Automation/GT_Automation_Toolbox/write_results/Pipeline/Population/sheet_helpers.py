"""
Template-sheet lookups shared by the populators (WP-2).

The populators used to call `helpers["map_horizontal_headers"](ws)` with one
argument and assume it returned `{header text: column}` (valve, reactor, HE) or
`{signal label: column}` (sensor), or used the shared helper's real result
`{column: label}` backwards (pump, heater, compressor). The shared helper has
always taken `(ws, labels, *, diag=False)` and returned `{column: label}`. Three
named functions now say what each consumer actually wants, so no populator has
to guess:

    header_text_columns(ws)         {header text as in the template: column}
    canonical_columns(ws, helpers, labels)
                                    {canonical GLX label: column}, through the
                                    shared helper, called with its real signature
    label_rows(ws)                  {normalised column-A label: row}, for the
                                    GeneralInformation sheet

Looking a label up in `label_rows` goes through `norm_label()`.
"""
import re
from typing import Any, Dict, Iterable


def norm_label(text: Any) -> str:
    """Case-, space- and newline-insensitive form of a template label."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def header_key(text: Any) -> str:
    """A template header reduced to its quantity: lower case, single spaces, the unit in
    square brackets removed. `Temperature outlet [degC]`, `[\u00b0C]` and `[C]` are one key;
    `Pressure at outlet` and `Pressure outlet` stay two (the wording is the template's)."""
    return norm_label(re.sub(r"\[[^\]]*\]", "", str(text or "")))


def header_text_columns(ws) -> Dict[str, int]:
    """Row 1 of an OperatingPoints sheet: {header text exactly as written, column}.

    Columns 1 and 2 hold the system state and the operating point, not values, so
    the scan starts at column 3. Blank header cells are skipped.
    """
    columns: Dict[str, int] = {}
    for col in range(3, (ws.max_column or 0) + 1):
        value = ws.cell(row=1, column=col).value
        if value is None or str(value).strip() == "":
            continue
        columns.setdefault(str(value).strip(), col)
    return columns


def canonical_columns(ws, helpers, labels: Iterable[str]) -> Dict[str, int]:
    """{canonical GLX label: column} through the shared helper.

    The shared helper returns {column: label}; this inverts it. It is called with
    the signature it really has, `(ws, labels, *, diag=False)`.
    """
    if not helpers or "map_horizontal_headers" not in helpers:
        return {}
    by_column = helpers["map_horizontal_headers"](ws, list(labels), diag=False)
    return {label: col for col, label in by_column.items()}


DISPLAY_ONE_DECIMAL = "0.0"


def write_number(ws, row: int, column: int, value: Any, number_format: str = DISPLAY_ONE_DECIMAL) -> None:
    """Write `value` into the cell with its full precision.

    Display rounding is a number format, not a rounded value (WP-3): the cell keeps the
    number the simulation produced, the sheet shows it to the template's precision. A
    number format the template cell already has is respected; only a cell still on
    'General' gets `number_format`. Anything that is not a number (a text, a mixture
    string) is written as it is.
    """
    cell = ws.cell(row=row, column=column)
    cell.value = value
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if is_number and cell.number_format == "General":
        cell.number_format = number_format


def label_rows(ws) -> Dict[str, int]:
    """GeneralInformation sheet: {normalised column-A label: row}. The first
    occurrence of a label wins."""
    rows: Dict[str, int] = {}
    for row in range(1, (ws.max_row or 0) + 1):
        value = ws.cell(row=row, column=1).value
        if value is None:
            continue
        rows.setdefault(norm_label(value), row)
    return rows
