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

WP-R6 added the rest of what every populator used to carry its own copy of:

    op_row_index(ws), op_row(index, state, op)
                                    {(state, operating point): row}, built once per OperatingPoints
                                    sheet, and the lookup into it
    write_label_values(ws, triples) the GeneralInformation writer (2- or 3-tuples)
    find_sheet(wb, *names)          the first of several sheet names that exists
    report_issue(helpers, kind, message), report_negative_drop(...)
                                    the one way to put a problem into the run's issue list
"""
import re
from typing import Any, Dict, Iterable, Optional, Tuple

from write_results.Pipeline import soc
from write_results.Pipeline.Population.pressure import is_pressure_drop

GI_SHEET_NAMES = ("GeneralInformation", "General", "Info")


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


def write_label_values(ws, triples, *, value_col: int = 2, unit_col: int = 3) -> None:
    """Write `(label, value)` or `(label, value, unit)` triples into a GeneralInformation
    sheet: the row is the one whose column-A label matches (through `norm_label`), the value
    goes to `value_col` with its full precision (`write_number`), the unit, when the triple
    has one, to `unit_col`. A label the template does not have is skipped.

    A label that occurs twice in a template resolves to its first row (`label_rows`). None of
    the 25 real templates repeats a label, so this and the last-wins rule the first-page
    writer used to apply give the same sheets."""
    rows = label_rows(ws)
    for triple in triples:
        row = rows.get(norm_label(triple[0]))
        if not row:
            continue
        write_number(ws, row, value_col, triple[1])
        if len(triple) > 2:
            ws.cell(row=row, column=unit_col, value=triple[2])


def find_sheet(wb, *names: str):
    """The first worksheet of `wb` whose title is one of `names`, or None."""
    for name in names:
        if name in wb.sheetnames:
            return wb[name]
    return None


def _op_number(value: Any) -> Optional[int]:
    """The operating-point number a template cell or a case label stands for: an integer, an
    integer written as text, or a state-of-charge label through `soc` (None while that
    assignment is undecided). None for anything else."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if soc.is_soc_label(text):
        return soc.case_number(text)
    try:
        return int(text)
    except ValueError:
        return None


def _state_key(state: Any) -> str:
    return norm_label(state)


def op_row_index(ws, *, soc_rows: bool = False) -> Dict[Tuple[str, int], int]:
    """OperatingPoints sheet: {(state, operating point): row}, from column A (state) and
    column B (operating point), built once per sheet. The state is compared through
    `norm_label` (case and spacing do not matter), the operating point as an integer; the
    template rows `SOC-LP` / `SOC-HP` are keyed by the case number `soc` assigns them. A row
    without a state or with an operating point that is not a number is not indexed; the first
    row wins for a repeated key.

    `soc_rows`: index the `SOC-LP` / `SOC-HP` rows. Only the simple populator writes SoC rows
    today; letting the other families fill them is register item I-32, which waits for the
    owner, so they leave it False and those rows stay unmatched, as before."""
    index: Dict[Tuple[str, int], int] = {}
    for row in range(2, (ws.max_row or 0) + 1):
        state = ws.cell(row=row, column=1).value
        cell = ws.cell(row=row, column=2).value
        if not soc_rows and cell is not None and soc.is_soc_label(str(cell).strip()):
            continue
        number = _op_number(cell)
        if state is None or not str(state).strip() or number is None:
            continue
        index.setdefault((_state_key(state), number), row)
    return index


def op_row(index: Dict[Tuple[str, int], int], state: Any, op: Any) -> Optional[int]:
    """The row of `index` (from `op_row_index`) for a case's state and operating point."""
    number = _op_number(op)
    if number is None:
        return None
    return index.get((_state_key(state), number))


def issue_list(helpers) -> list:
    """The issue list of the component being populated (`helpers["issues"]["list"]`),
    created when the caller supplied none; a throw-away list when there are no helpers."""
    if not isinstance(helpers, dict):
        return []
    return helpers.setdefault("issues", {}).setdefault("list", [])


def report_issue(helpers, kind: str, message: str) -> None:
    """Append `kind|message` to the component's issue list (kinds: unit, soc, unresolved,
    collision, negdp)."""
    issue_list(helpers).append(f"{kind}|{message}")


def report_negative_drop(helpers, label: Any, state: Any, op: Any, value: Any) -> None:
    """A pressure drop below zero is written as it is (D-RF-3) and listed here: the issue
    `negdp|<state> OP <op> (<label>)|<value in bar>` names the case and the value."""
    if not is_pressure_drop(label) or isinstance(value, bool):
        return
    try:
        number = float(value)
    except (TypeError, ValueError):
        return
    if number < 0:
        report_issue(helpers, "negdp", f"{state} OP {op} ({label})|{number!r}")
