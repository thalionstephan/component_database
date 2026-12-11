"""
Run robustness (WP-A): one failing component must not abort the run, a failed
part handler must not produce a saved model, the simulation wait must always
end, and every GT document must be closed on every exit path.
Fakes only, no GT-SUITE.
"""
import os
import time

import openpyxl
import pytest

from component_creation.core.run_context import RunContext
from toolbox.progress import OperationCancelled


# ----------------------------------------------------------------------
# Fakes
# ----------------------------------------------------------------------

class Doc:
    def __init__(self, parts=()):
        self._parts = {p.part_name: p for p in parts}
        self.closed = 0
        self.saved = 0
        self.saved_as = []
        self.parts = self

    def __iter__(self):
        return iter(list(self._parts))

    def get_part(self, name):
        return self._parts[name]

    def close(self):
        self.closed += 1

    def save(self):
        self.saved += 1

    def save_as(self, path):
        self.saved_as.append(path)
        open(path, "w").write("gtm")


class Part:
    def __init__(self, part_name, object_name):
        self.part_name = part_name
        self.object_name = object_name


class App:
    """Application with a documents mapping, as close_documents() expects."""

    def __init__(self, docs=None):
        self.documents = _Documents(docs or {})


class _Documents(dict):
    pass


@pytest.fixture(autouse=True)
def fast(ccc, monkeypatch):
    real_sleep = time.sleep
    monkeypatch.setattr(ccc.time, "sleep", lambda s: real_sleep(0.001))


# ----------------------------------------------------------------------
# A1: per-component isolation
# ----------------------------------------------------------------------

@pytest.fixture
def seq(ccc, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "PV_x.xlsx").write_text("fake")
    leftover = Doc()
    run = RunContext(supplier_folder_path=str(tmp_path), supplier_name="Sup",
                     overwrite="yes", component_type_folder="1_ProportionalValves",
                     app=App({"a": leftover}), post_app=App({"b": Doc()}))
    monkeypatch.setattr(ccc.pd, "ExcelFile", lambda path: object())
    monkeypatch.setattr(ccc, "input_supplier", lambda obj: ["S1", "S2"])
    monkeypatch.setattr(ccc, "sheets_to_build", lambda sheets, mode: list(sheets))
    monkeypatch.setattr(ccc, "extracting_data", lambda *a, **k: None)
    monkeypatch.setattr(ccc, "process_gtm_model",
                        lambda *a, **k: ccc.GTM_SIM_DISABLED)

    def go():
        ccc.creating_model_sequence(
            run, "PV", "ProportionalValve", None, 25335,
            progress_callback=lambda c, t, m: None, current=1, total=1)
        return run
    return run, go, leftover


def test_failing_component_is_recorded_and_the_next_one_runs(ccc, seq, monkeypatch):
    run, go, leftover = seq
    built = []

    def gtc(run_, ExcelFile, sheet, *a):
        built.append(sheet)
        if sheet == "S1":
            raise ValueError("SetValueError-like, not a RuntimeError")
        return ("x.gtc", "p01", "PV", None)

    monkeypatch.setattr(ccc, "creating_gtc_model", gtc)
    go()

    assert built == ["S1", "S2"]
    assert run.results == [{
        "supplier": "Sup", "pdm": "S1", "component": "PV",
        "error": "ERROR: ValueError: SetValueError-like, not a RuntimeError"}]
    # everything the failed component left open was closed
    assert leftover.closed == 1
    # and the results workbook got a GENERAL ERROR row for it
    ws = openpyxl.load_workbook(ccc.simulation_result_excel)["1_ProportionalValves"]
    assert [r for r in ws.iter_rows(values_only=True) if r[0] == "S1"][0][2] == "GENERAL ERROR"


def test_cancellation_is_never_swallowed(ccc, seq, monkeypatch):
    run, go, leftover = seq

    def gtc(*a):
        raise OperationCancelled("stop")

    monkeypatch.setattr(ccc, "creating_gtc_model", gtc)
    with pytest.raises(OperationCancelled):
        go()
    assert run.results == []


def test_unreadable_supplier_workbook_is_recorded_under_its_file_name(ccc, seq, monkeypatch):
    run, go, _ = seq

    def boom(path):
        raise PermissionError("locked")

    monkeypatch.setattr(ccc.pd, "ExcelFile", boom)
    go()
    assert run.results[0]["pdm"] == "PV_x.xlsx"
    assert run.results[0]["error"] == "ERROR: PermissionError: locked"
    # WP-B B12: a supplier-level failure is a popup result only, no workbook row
    assert not os.path.exists(ccc.simulation_result_excel) or not [
        r for r in openpyxl.load_workbook(ccc.simulation_result_excel)[
            "1_ProportionalValves"].iter_rows(values_only=True) if r[0] == "PV_x.xlsx"]


def test_run_model_generation_returns_results_when_a_supplier_blows_up(ccc, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "1_ProportionalValves" / "Sup").mkdir(parents=True)

    class Gtt:
        units = {}
        unit_categories = {}

    class FakeApp:
        gtt = Gtt()
        documents = {}

    class Application:
        @staticmethod
        def get_instance(application_type=None, **kw):
            return FakeApp()

    monkeypatch.setattr(ccc, "load_gt_api", lambda: Application)
    monkeypatch.setattr(ccc, "_close_gt_sessions", lambda a, b: None)

    def boom(*a, **k):
        raise KeyError("escaped")

    monkeypatch.setattr(ccc, "creating_model_sequence", boom)
    results = ccc.run_model_generation(str(tmp_path), ["1"], True, 1, 2, "m.xlsx")
    assert results[0]["error"].startswith("ERROR: KeyError")
    assert results[0]["pdm"] == "Sup"
    # WP-B B12: the supplier backstop reports in the popup only, no workbook row
    assert not os.path.exists(ccc.simulation_result_excel) or "Sup" not in [
        r[0] for sh in openpyxl.load_workbook(ccc.simulation_result_excel)
        for r in sh.iter_rows(values_only=True)]


# ----------------------------------------------------------------------
# A9: progress total
# ----------------------------------------------------------------------

def test_progress_total_excludes_system_folders(ccc, tmp_path, monkeypatch):
    base = tmp_path / "1_ProportionalValves"
    for name in ("Sup1", "Sup2", "99_Archive", "98_Tools", "97_Misc"):
        (base / name).mkdir(parents=True)

    class Gtt:
        units = {}
        unit_categories = {}

    class FakeApp:
        gtt = Gtt()

    class Application:
        @staticmethod
        def get_instance(application_type=None, **kw):
            return FakeApp()

    monkeypatch.setattr(ccc, "load_gt_api", lambda: Application)
    monkeypatch.setattr(ccc, "_close_gt_sessions", lambda a, b: None)
    monkeypatch.setattr(ccc, "creating_model_sequence", lambda *a, **k: None)
    seen = []
    ccc.run_model_generation(str(tmp_path), ["1"], True, 1, 2, "m.xlsx",
                             progress_callback=lambda c, t, m: seen.append((c, t)))
    assert seen[-1] == (2, 2)
    assert {t for _, t in seen} == {2}


# ----------------------------------------------------------------------
# A2: handler failures
# ----------------------------------------------------------------------

@pytest.fixture
def gtc_stage(ccc, tmp_path, monkeypatch):
    doc = Doc([Part("P1", "Gain")])
    run = RunContext(app=object(), supplier_folder_path=str(tmp_path), overwrite="yes",
                     supplier_name="Sup", component_type_folder="x")
    monkeypatch.setattr(ccc.excel_cache, "read_sheet", lambda *a, **k: __import__("pandas").DataFrame())
    monkeypatch.setattr(ccc, "resolve_short_name", lambda *a: "PV")
    monkeypatch.setattr(ccc, "find_templates", lambda r, n: ("a.gtc", "a.gtm"))
    monkeypatch.setattr(ccc, "open_template", lambda app, path: doc)

    def call():
        return ccc.creating_gtc_model(run, "e.xlsx", "S1", "ProportionalValve", "PV", None)
    return ccc, run, doc, call, monkeypatch


def test_handler_failure_blocks_the_save_and_raises(gtc_stage):
    ccc, run, doc, call, mp = gtc_stage

    def bad(part, obj, sheet, ctx):
        raise ValueError("no value")

    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(bad))
    with pytest.raises(ccc.ComponentBuildError) as exc:
        call()
    assert "bad" in str(exc.value) and "P1" in str(exc.value) and "no value" in str(exc.value)
    assert doc.saved_as == []
    assert doc.closed == 1
    assert run.part_errors[0][0] == "bad"
    assert run.doc_gtc is None


def test_good_handlers_save_and_close(gtc_stage):
    ccc, run, doc, call, mp = gtc_stage
    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(lambda *a: None))
    path, *_ = call()
    assert doc.saved_as == [path] and doc.closed == 1 and run.part_errors == []


def test_handler_cancellation_propagates_and_closes(gtc_stage):
    ccc, run, doc, call, mp = gtc_stage

    def cancel(*a):
        raise OperationCancelled("x")

    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(cancel))
    with pytest.raises(OperationCancelled):
        call()
    assert doc.saved_as == [] and doc.closed == 1


def test_part_errors_are_reset_per_component(gtc_stage):
    ccc, run, doc, call, mp = gtc_stage
    run.part_errors = [("old", "p", "e")]
    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(lambda *a: None))
    call()
    assert run.part_errors == []


# ----------------------------------------------------------------------
# GTM stage: A2 + A5
# ----------------------------------------------------------------------

@pytest.fixture
def gtm_stage(ccc, tmp_path, monkeypatch):
    pre = Doc()
    gen = Doc([Part("P1", "Gain")])

    class Documents:
        @staticmethod
        def open_document(path):
            return gen

    class FakeApp:
        documents = Documents()

    run = RunContext(app=FakeApp(), overwrite="yes", supplier_name="Sup")
    monkeypatch.setattr(ccc, "find_templates", lambda r, n: ("a.gtc", "a.gtm"))
    monkeypatch.setattr(ccc, "open_template", lambda app, path: pre)
    monkeypatch.setattr(ccc, "point_subassemblies_to", lambda d, f: None)
    monkeypatch.setattr(ccc.excel_cache, "read_sheet", lambda *a, **k: __import__("pandas").DataFrame())
    monkeypatch.setattr(ccc.time, "sleep", lambda s: None)

    def call(**kw):
        return ccc.process_gtm_model(run, "x.gtc", "S1", str(tmp_path), "e.xlsx",
                                     "ProportionalValve", "PV", "PV", None,
                                     lambda *a: None, 1, 1, **kw)
    return ccc, run, pre, gen, call, monkeypatch, tmp_path


def test_simulation_disabled_saves_and_closes_the_generated_gtm(gtm_stage):
    ccc, run, pre, gen, call, mp, tmp = gtm_stage
    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(lambda *a: None))
    assert call(run_simulation=False) == ccc.GTM_SIM_DISABLED
    assert gen.saved == 1 and gen.closed == 1 and pre.closed == 1
    assert run.doc_gtm is None


def test_gtm_handler_failure_neither_saves_nor_simulates(gtm_stage):
    ccc, run, pre, gen, call, mp, tmp = gtm_stage

    def bad(*a):
        raise ValueError("x")

    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(bad))
    mp.setattr(ccc, "running_simulation",
               lambda *a, **k: pytest.fail("must not simulate"))
    with pytest.raises(ccc.ComponentBuildError):
        call(run_simulation=True)
    assert gen.saved == 0 and gen.closed == 1
    assert not (tmp / "PV_S1.gtm").exists()   # the unprocessed copy is removed


def test_simulation_exception_still_returns_simulated(gtm_stage):
    ccc, run, pre, gen, call, mp, tmp = gtm_stage
    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(lambda *a: None))

    def boom(*a, **k):
        raise OSError("gt died")

    mp.setattr(ccc, "running_simulation", boom)
    assert call(run_simulation=True) == ccc.GTM_SIMULATED


def test_simulation_cancellation_propagates(gtm_stage):
    ccc, run, pre, gen, call, mp, tmp = gtm_stage
    mp.setitem(ccc.process_functions, "Gain", ccc.make_safe_process(lambda *a: None))

    def cancel(*a, **k):
        raise OperationCancelled("x")

    mp.setattr(ccc, "running_simulation", cancel)
    with pytest.raises(OperationCancelled):
        call(run_simulation=True)


# ----------------------------------------------------------------------
# running_simulation: A3, A4, A11
# ----------------------------------------------------------------------

@pytest.fixture
def sim(ccc, tmp_path, monkeypatch):
    monkeypatch.setattr(ccc, "SIM_POLL", 0.01)
    doc_new = Doc()

    class Sims:
        action = staticmethod(lambda: None)

        @classmethod
        def run_simulation(cls, doc, **kw):
            cls.action()

    class Documents:
        @staticmethod
        def open_document(path):
            return doc_new

    class FakeApp:
        documents = Documents()
        simulations = Sims

    run = RunContext(app=FakeApp(), doc_gtm=Doc(), model_name="M")

    def go(**kw):
        ccc.running_simulation(run, str(tmp_path / "PV_M.gtm"), str(tmp_path), "PV", **kw)
    return ccc, go, Sims, doc_new, tmp_path, monkeypatch


def test_wait_ends_on_timeout_when_out_lacks_the_success_line(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim
    mp.setattr(ccc, "SIM_TIMEOUT", 0.3)

    def action():
        (tmp / "PV_M.dat").write_text("d")
        (tmp / "PV_M.out").write_text("still running\nnothing else\n")

    Sims.action = staticmethod(action)
    t0 = time.time()
    go()
    assert time.time() - t0 < 10
    assert doc_new.closed == 1


def test_wait_ends_as_soon_as_the_err_file_exists(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim
    mp.setattr(ccc, "SIM_TIMEOUT", 600)

    def action():
        (tmp / "PV_M.dat").write_text("d")
        (tmp / "PV_M.err").write_text("boom")

    Sims.action = staticmethod(action)
    t0 = time.time()
    go()
    assert time.time() - t0 < 10
    assert doc_new.closed == 1


def test_out_with_undecodable_bytes_is_read(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim

    def action():
        (tmp / "PV_M.dat").write_text("d")
        (tmp / "PV_M.out").write_bytes(b"\xff\xfe junk\nGLX generated successfully\n")

    Sims.action = staticmethod(action)
    go()
    assert doc_new.closed == 1


def test_cancel_check_stops_the_wait_and_closes_the_doc(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim
    Sims.action = staticmethod(lambda: (tmp / "PV_M.dat").write_text("d"))

    def cancel():
        raise OperationCancelled("x")

    with pytest.raises(OperationCancelled):
        go(cancel_check=cancel)
    assert doc_new.closed == 1


def test_doc_is_closed_when_run_simulation_raises(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim

    def action():
        raise OSError("gt")

    Sims.action = staticmethod(action)
    with pytest.raises(OSError):
        go()
    assert doc_new.closed == 1


def test_undeletable_stale_file_is_an_error(sim):
    ccc, go, Sims, doc_new, tmp, mp = sim
    (tmp / "PV_M.glx").write_text("stale")

    def locked(path):
        raise PermissionError("locked")

    mp.setattr(ccc.os, "remove", locked)
    mp.setattr(ccc.time, "sleep", lambda s: None)
    Sims.action = staticmethod(lambda: pytest.fail("must not simulate"))
    with pytest.raises(RuntimeError, match="stale"):
        go()
    assert doc_new.closed == 1


# ----------------------------------------------------------------------
# A6 / A7: postprocess results
# ----------------------------------------------------------------------

@pytest.fixture
def post(ccc, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "01"
    folder.mkdir()
    run = RunContext(component_type_folder="1_ProportionalValves", supplier_name="Sup")
    return ccc, run, folder, monkeypatch


def extract(ccc, run, folder):
    ccc.extracting_data(run, "S1", str(folder), "e.xlsx", 1, "PV",
                        lambda *a: None, 1, 1)


def test_no_result_file_is_an_error_result(post):
    ccc, run, folder, mp = post
    extract(ccc, run, folder)
    assert [r["error"] for r in run.results] == ["ERROR: no result file"]
    ws = openpyxl.load_workbook(ccc.simulation_result_excel)["1_ProportionalValves"]
    assert [r for r in ws.iter_rows(values_only=True) if r[0] == "S1"][0][2] == "GENERAL ERROR"


def test_postprocess_exception_becomes_an_error_result(post):
    ccc, run, folder, mp = post
    (folder / "PV_S1.glx").write_text("g")

    def boom(*a, **k):
        raise ValueError("bad glx")

    mp.setattr(ccc, "process_glx_file", boom)
    extract(ccc, run, folder)
    assert [r["error"] for r in run.results] == ["ERROR: ValueError: bad glx"]


def test_locked_results_workbook_does_not_lose_the_result(post):
    ccc, run, folder, mp = post
    (folder / "PV_S1.glx").write_text("g")

    class Glx:
        closed = 0

        def get_case_rlts(self):
            return object()

        def close(self):
            Glx.closed += 1

    class PostApp:
        class gtt:
            units = {}
            unit_categories = {}

    run.post_app = PostApp
    mp.setattr(ccc, "open_document", lambda app, path: Glx())
    mp.setattr(ccc, "resolve_comparison", lambda *a: (lambda *b: 1.5))

    def locked(*a, **k):
        raise PermissionError("open in Excel")

    mp.setattr(ccc, "create_excel", locked)
    extract(ccc, run, folder)
    assert [r["error"] for r in run.results] == [1.5]
    assert Glx.closed == 1


# ----------------------------------------------------------------------
# A8: create_excel existing row
# ----------------------------------------------------------------------

@pytest.fixture
def xl(ccc, tmp_path, monkeypatch):
    monkeypatch.setattr(ccc, "simulation_result_excel", str(tmp_path / "r.xlsx"))
    book = openpyxl.Workbook()
    ws = book.active
    ws.append(["PDM Number", "Supplier", "Kvs Relative Error [%]"])
    return ccc, RunContext(supplier_name="Sup"), ws, book


def colour(ws, col):
    c = ws.cell(row=2, column=col).fill
    return (c.start_color.rgb or "")[-6:] if c.fill_type else None


def test_existing_row_error_writes_general_error_and_paints_all_three(xl):
    ccc, run, ws, book = xl
    ccc.create_excel(run, ws, "S1", book, 1.0)          # earlier pass
    ccc.create_excel(run, ws, "S1", book, None, True)   # now a failure
    assert ws.cell(row=2, column=3).value == "GENERAL ERROR"
    assert [colour(ws, c) for c in (1, 2, 3)] == ["FF0000"] * 3


def test_existing_row_pass_clears_the_old_failure_colour(xl):
    ccc, run, ws, book = xl
    ccc.create_excel(run, ws, "S1", book, None, True)   # earlier failure
    ccc.create_excel(run, ws, "S1", book, 1.0)          # now a pass
    assert ws.cell(row=2, column=3).value == 1.0
    assert colour(ws, 1) is None and colour(ws, 2) is None
    assert colour(ws, 3) == "FFFFFF"


def test_existing_row_not_verified_replaces_an_old_number(xl):
    ccc, run, ws, book = xl
    ccc.create_excel(run, ws, "S1", book, 9.0)
    ccc.create_excel(run, ws, "S1", book, None)
    assert ws.cell(row=2, column=3).value == ccc.NOT_VERIFIED
    assert colour(ws, 3) == "BFBFBF"


# ----------------------------------------------------------------------
# A10: comparisons
# ----------------------------------------------------------------------

def test_kvs_value_empty_sheet_is_not_verified(ccc, monkeypatch):
    import pandas as pd

    class Ds:
        class data:
            Y = [5.0]

        class y_unit:
            unit_name = "m^3/h"

    class Plots:
        def get_dataset(self):
            return Ds

    class Parts:
        def __len__(self):
            return 1

        def get_all_plots(self, name):
            return Plots()

    class Rlts:
        def get_all_parts(self, name):
            return Parts()

    monkeypatch.setattr(ccc.excel_cache, "read_sheet",
                        lambda *a, **k: pd.DataFrame([[None, None]]))
    assert ccc.calculate_KVs_Value(Rlts(), "S1", "e.xlsx") is None
    monkeypatch.setattr(ccc.excel_cache, "read_sheet",
                        lambda *a, **k: pd.DataFrame([["a", "b"]]))   # < 5 columns
    assert ccc.calculate_KVs_Value(Rlts(), "S1", "e.xlsx") is None


def test_kvs_value_finds_the_flat_result_part(ccc, monkeypatch):
    import pandas as pd
    asked = []

    class Rlts:
        def get_all_parts(self, name):
            asked.append(name)
            return []

    monkeypatch.setattr(ccc.excel_cache, "read_sheet",
                        lambda *a, **k: pd.DataFrame([[1, 2, 3, 4, 5]]))
    assert ccc.calculate_KVs_Value(Rlts(), "S1", "e.xlsx") is None
    assert asked[0] == "S1"      # flat name first, not only 'S1!S1'
