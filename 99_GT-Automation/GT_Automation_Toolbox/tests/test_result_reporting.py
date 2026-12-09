"""
Tests for the QA-sheet result reporting (fixed 2026-08).

The bug: a comparison that could not be computed returned None, the caller
coerced it to 0, and create_excel() coloured by magnitude — so 0 fell into the
"<= 2 %" bucket and was written as a clean white 0.00 % row. The total absence
of verification therefore rendered *better* than a genuinely good component
(which would honestly report e.g. 0.8 %), and a reviewer scanning for red and
orange rows would read it as the best result in the batch.

Three outcomes must stay visually distinct:
    simulation failed (.err)    -> "GENERAL ERROR", red
    ran but unverifiable (None) -> "NOT VERIFIED", grey
    numeric deviation           -> the number, red / orange / white by size
"""
import openpyxl
import pytest

import component_creation.core.component_creation_core as core
from component_creation.core.run_context import RunContext


NOT_VERIFIED = core.NOT_VERIFIED


@pytest.fixture
def run():
    """A fresh RunContext for one test (supplier Gemue)."""
    return RunContext(supplier_name="Gemue")


@pytest.fixture
def sheet(tmp_path, monkeypatch):
    """A results worksheet with the real header row, saving to a temp file."""
    monkeypatch.setattr(core, "simulation_result_excel",
                        str(tmp_path / "simulation_results.xlsx"))
    book = openpyxl.Workbook()
    ws = book.active
    ws.append(["PDM Number", "Supplier", "Kvs Relative Error [%]"])
    return ws, book


def value_of(ws, row=2, col=3):
    return ws.cell(row=row, column=col).value


def fill_of(ws, row=2, col=3):
    rgb = ws.cell(row=row, column=col).fill.start_color.rgb
    return (rgb or "")[-6:]      # openpyxl prefixes an alpha channel


# ======================================================================
# New row (PDM not yet present)
# ======================================================================

class TestNewRow:

    def test_unverifiable_is_labelled_not_verified(self, sheet, run):
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=None)
        assert value_of(ws) == NOT_VERIFIED

    def test_unverifiable_is_not_written_as_a_number(self, sheet, run):
        """The regression: it must never appear as 0."""
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=None)
        assert value_of(ws) != 0

    def test_unverifiable_is_not_coloured_like_a_pass(self, sheet, run):
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=None)
        assert fill_of(ws) != core._FILL_PASS
        assert fill_of(ws) == core._FILL_NOT_VERIFIED

    def test_a_real_zero_is_still_a_pass(self, sheet, run):
        """
        A genuine 0.0 % deviation is a legitimate pass and must keep rendering
        as one — the fix must distinguish "unverified" from "perfect", not
        blanket-flag low numbers.
        """
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, 0.0, is_warning=None)
        assert value_of(ws) == 0.0
        assert fill_of(ws) == core._FILL_PASS

    @pytest.mark.parametrize("error, expected_fill", [
        (0.8, "_FILL_PASS"),
        (2.0, "_FILL_PASS"),
        (3.5, "_FILL_MARGINAL"),
        (5.0, "_FILL_MARGINAL"),
        (7.0, "_FILL_FAIL"),
    ])
    def test_numeric_thresholds_unchanged(self, sheet, run, error, expected_fill):
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, error, is_warning=None)
        assert value_of(ws) == error
        assert fill_of(ws) == getattr(core, expected_fill)

    def test_simulation_error_still_reported_separately(self, sheet, run):
        """is_warning must win over the None check — .err is a different state."""
        ws, book = sheet
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=True)
        assert value_of(ws) == "GENERAL ERROR"
        assert fill_of(ws) == core._FILL_FAIL

    def test_the_three_states_are_all_distinct(self, sheet, run):
        ws, book = sheet
        core.create_excel(run, ws, "PDM-A", book, None, is_warning=True)
        core.create_excel(run, ws, "PDM-B", book, None, is_warning=None)
        core.create_excel(run, ws, "PDM-C", book, 0.0, is_warning=None)

        rows = {ws.cell(row=r, column=1).value: (value_of(ws, r), fill_of(ws, r))
                for r in range(2, 5)}
        assert rows["PDM-A"] == ("GENERAL ERROR", core._FILL_FAIL)
        assert rows["PDM-B"] == (NOT_VERIFIED, core._FILL_NOT_VERIFIED)
        assert rows["PDM-C"] == (0.0, core._FILL_PASS)
        assert len({v[1] for v in rows.values()}) == 3


# ======================================================================
# Existing row (PDM already present — the overwrite branch)
# ======================================================================

class TestExistingRow:
    """
    create_excel() has two near-duplicate branches; the fix has to cover both
    or a re-run of an already-recorded component would still show 0.
    """

    def _seed(self, run, ws, book, pdm, error):
        core.create_excel(run, ws, pdm, book, error, is_warning=None)

    def test_overwriting_with_unverifiable_shows_not_verified(self, sheet, run):
        ws, book = sheet
        self._seed(run, ws, book, "007.001.0001", 1.0)
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=None)
        assert value_of(ws) == NOT_VERIFIED
        assert fill_of(ws) == core._FILL_NOT_VERIFIED

    def test_overwriting_does_not_add_a_row(self, sheet, run):
        ws, book = sheet
        self._seed(run, ws, book, "007.001.0001", 1.0)
        before = ws.max_row
        core.create_excel(run, ws, "007.001.0001", book, None, is_warning=None)
        assert ws.max_row == before

    def test_overwriting_a_pass_with_a_failure_recolours(self, sheet, run):
        ws, book = sheet
        self._seed(run, ws, book, "007.001.0001", 0.5)
        core.create_excel(run, ws, "007.001.0001", book, 9.0, is_warning=None)
        assert fill_of(ws) == core._FILL_FAIL


# ======================================================================
# GUI results popup
# ======================================================================

class TestSaveResult:

    def test_unverifiable_is_labelled_for_the_popup(self, run):
        core.save_result(run, "Gemue", "007.001.0001", "PV", None)
        assert run.results[-1]["error"] == NOT_VERIFIED

    def test_label_is_truthy_so_the_popup_does_not_blank_it(self, run):
        """
        show_result_window() renders `r.get("error") or r.get("status")`. A raw
        None is falsy and would fall through to a missing "status" key, showing
        an empty cell — silently hiding the failure again.
        """
        core.save_result(run, "Gemue", "007.001.0001", "PV", None)
        row = run.results[-1]
        assert bool(row.get("error") or row.get("status"))

    def test_numeric_results_pass_through_unchanged(self, run):
        core.save_result(run, "Gemue", "007.001.0001", "PV", 3.25)
        assert run.results[-1]["error"] == 3.25

    def test_a_real_zero_is_preserved_not_relabelled(self, run):
        core.save_result(run, "Gemue", "007.001.0001", "PV", 0.0)
        assert run.results[-1]["error"] == 0.0


# ======================================================================
# The actual call site
# ======================================================================

class TestProcessGlxFileIntegration:
    """
    The `None -> 0` coercion lived in process_glx_file(), so its removal has to
    be pinned there — testing create_excel() alone would not catch someone
    reinstating it.
    """

    @pytest.fixture
    def wired(self, sheet, run, monkeypatch, fake_gtisoft):
        ws, book = sheet

        class Glx:
            def get_case_rlts(self):
                return object()

            def close(self):
                pass

        class Documents:
            def open_document(self, path, *args, **kwargs):
                return Glx()

        class Gtt:
            units = {"No Unit": "<nounit>"}
            unit_categories = {}

        class Post:
            gtt = Gtt()
            documents = Documents()

        run.post_app = Post()
        yield ws, book

    def _run(self, run, ws, book, short_name="PV", **kwargs):
        core.process_glx_file(
            run,
            "PV_007-001-0001.glx", "007.001.0001", "supplier.xlsx",
            ws, book, short_name, 25335, 25333, "mapping.xlsx", **kwargs,
        )

    def test_no_comparison_at_all_is_not_verified(self, wired, run):
        """
        `resolve_comparison()` returning None - a component type without one,
        or a KV filter whose write produced no ploss_data. Before this,
        `relative_error` was never assigned on that branch and the call below
        raised UnboundLocalError, swallowed upstream as "Extraction error": the
        component vanished from both the sheet and the popup.
        """
        ws, book = wired
        self._run(run, ws, book, short_name="WD")          # WD has no comparison
        assert value_of(ws) == NOT_VERIFIED
        assert run.results[-1]["error"] == NOT_VERIFIED

    def test_kv_filter_without_ploss_data_is_not_verified(self, wired, run):
        ws, book = wired
        self._run(run, ws, book, short_name="FT", ploss_data=None,
                  short_name_resolved="FT_KV")
        assert value_of(ws) == NOT_VERIFIED
        assert run.results[-1]["error"] == NOT_VERIFIED

    def test_none_reaches_the_sheet_as_not_verified(self, wired, run, monkeypatch):
        ws, book = wired
        monkeypatch.setitem(core.prefix_comparison, "PV", lambda *a, **k: None)
        self._run(run, ws, book)
        assert value_of(ws) == NOT_VERIFIED
        assert fill_of(ws) == core._FILL_NOT_VERIFIED

    def test_none_reaches_the_popup_as_not_verified(self, wired, run, monkeypatch):
        ws, book = wired
        monkeypatch.setitem(core.prefix_comparison, "PV", lambda *a, **k: None)
        self._run(run, ws, book)
        assert run.results[-1]["error"] == NOT_VERIFIED

    def test_numeric_result_is_unaffected(self, wired, run, monkeypatch):
        ws, book = wired
        monkeypatch.setitem(core.prefix_comparison, "PV", lambda *a, **k: 4.0)
        self._run(run, ws, book)
        assert value_of(ws) == 4.0
        assert run.results[-1]["error"] == 4.0

    def test_genuine_zero_still_records_as_zero(self, wired, run, monkeypatch):
        """Guards against an over-broad fix that relabels every falsy result."""
        ws, book = wired
        monkeypatch.setitem(core.prefix_comparison, "PV", lambda *a, **k: 0.0)
        self._run(run, ws, book)
        assert value_of(ws) == 0.0
        assert fill_of(ws) == core._FILL_PASS
        assert run.results[-1]["error"] == 0.0


class TestSimulationErrorReachesThePopup:
    """
    A `.err` file in the standalone folder is the simulation itself failing.
    create_excel() already painted that red as GENERAL ERROR; the popup was
    never told - `save_result()` was only called from process_glx_file(), which
    the `.err` branch never reaches - so a failed component was the one
    outcome missing from the report window.
    """

    @pytest.fixture
    def failed_run(self, tmp_path, monkeypatch, run):
        folder = tmp_path / "01_Standalone"
        folder.mkdir()
        (folder / "H_2243.err").write_text("solver blew up")
        monkeypatch.chdir(tmp_path)                 # simulation_result_excel is relative
        run.component_type_folder = "7_HandValves"
        run.supplier_name = "Landefeld"
        yield folder

    def test_general_error_is_pushed_to_the_popup(self, failed_run, run):
        core.extracting_data(run, "2243", str(failed_run), "irrelevant.xlsx", 25335, "H",
                             lambda *a: None, 1, 1)

        assert run.results == [{
            "supplier": "Landefeld", "pdm": "2243",
            "component": "H", "error": core.GENERAL_ERROR,
        }]

    def test_the_sheet_and_the_popup_say_the_same_thing(self, failed_run, run):
        core.extracting_data(run, "2243", str(failed_run), "irrelevant.xlsx", 25335, "H",
                             lambda *a: None, 1, 1)

        from openpyxl import load_workbook
        ws = load_workbook(core.simulation_result_excel)["7_HandValves"]
        sheet_value = [row for row in ws.iter_rows(values_only=True)
                       if row[0] == "2243"][0][2]

        assert sheet_value == run.results[-1]["error"] == "GENERAL ERROR"
