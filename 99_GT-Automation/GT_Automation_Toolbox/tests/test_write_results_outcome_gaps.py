"""
Write Results — WP-1, the second slice: gaps in the first one.

Companion to test_write_results_outcomes.py (same world, same contract). Each
test group closes one gap found in review of the first slice:

  * CSV exports are counted from what was written, and per-file failures reach
    the run outcome;
  * the returned status and the saved summary file agree;
  * a failed or cancelled run still carries the full result (`exc.run_result`),
    including progress made before the stop and secondary reporting errors;
  * artifact paths are files that exist;
  * a pipe counts as written only if the SAVED pipe list holds a populated row;
  * Tk is touched on the main thread only.

Run with an explicit base temp directory on this machine:
    pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import threading
from types import SimpleNamespace

import pandas as pd
import pytest

from test_write_results_outcomes import fail_the_pump_save, summary
from toolbox.progress import OperationCancelled
from write_results.Pipeline.run_result import (
    CANCELLED, FAILED, PARTIAL, SUCCESSFUL, Counts, RunResult,
)
from write_results_world import build_world, run, saved_files


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch)


SERIES = {"x": [0.0, 1.0], "y": [1.0, 2.0], "x_unit": "s", "y_unit": "bar"}
EMPTY_SERIES = {"x": [], "y": [], "x_unit": "s", "y_unit": "bar"}


# ----------------------------------------------------------------------
# CSV exports
# ----------------------------------------------------------------------

class TestTimeSeriesExportOutcome:

    @pytest.fixture
    def extraction(self, world, monkeypatch):
        """Make the BoL extraction return the given data (the EoL file has none: since
        WP-6 mode "all" reads both files). The CSV writer stays real."""
        def give(data):
            monkeypatch.setattr(world.orch, "extract_sensor_timeseries",
                                lambda *, doc, sensor_names, case_mode:
                                data if doc.label == "BoL" else {})
        return give

    def test_confirmed_exports_are_counted_and_empty_series_are_skipped_not_failed(
            self, world, extraction):
        extraction({"BoL_100": {"AS_AX_P_101": {"Pressure": SERIES, "Spare": EMPTY_SERIES}}})

        result = run(world, extract_time_series=True)

        assert result.time_series.as_dict() == {
            "requested": 2, "written": 1, "skipped": 1, "failed": 0, "unprocessed": 0}
        assert result.status == SUCCESSFUL
        assert len(list(world.time_series.rglob("*.csv"))) == 1

    def test_a_file_that_cannot_be_written_makes_the_run_partial_and_is_named(
            self, world, extraction, monkeypatch):
        extraction({"BoL_100": {"AS_AX_P_101": {"Pressure": SERIES, "Temperature": SERIES}}})

        from pathlib import Path
        real_open = Path.open

        def locked(self, *args, **kwargs):
            if self.name.endswith("_Pressure.csv"):
                raise PermissionError("csv is open in Excel")
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", locked)

        result = run(world, extract_time_series=True)

        assert result.status == PARTIAL
        assert result.time_series.as_dict() == {
            "requested": 2, "written": 1, "skipped": 0, "failed": 1, "unprocessed": 0}
        assert any("time series file not written" in m and "Pressure.csv" in m
                   and "open in Excel" in m for m in result.errors)
        assert summary(world)["status"] == PARTIAL
        assert summary(world)["counts"]["time_series"]["failed"] == 1

    def test_a_sensor_with_no_data_at_all_is_an_error(self, world, extraction):
        extraction({})

        result = run(world, extract_time_series=True)

        assert result.status == PARTIAL
        assert any("no time series data for sensor AS_AX_P_101" in m for m in result.errors)


# ----------------------------------------------------------------------
# Returned status and saved summary agree
# ----------------------------------------------------------------------

class TestStatusConsistency:

    def test_a_failed_failure_report_makes_both_the_result_and_the_file_partial(
            self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)
        real_to_excel = pd.DataFrame.to_excel

        def to_excel(self, path, *args, **kwargs):
            if str(path) == str(world.failed_xlsx):
                raise PermissionError("failure report is open in Excel")
            return real_to_excel(self, path, *args, **kwargs)

        monkeypatch.setattr(pd.DataFrame, "to_excel", to_excel)

        result = run(world)

        saved = summary(world)
        assert result.status == saved["status"] == PARTIAL
        assert saved["errors"] == result.errors

    def test_a_failed_diagnostics_file_cannot_leave_the_summary_saying_successful(
            self, world, monkeypatch):
        def broken(self):
            raise PermissionError("diagnostics file is locked")

        monkeypatch.setattr(world.orch.SummaryWriter, "write_diagnostics_txt", broken)

        result = run(world)

        saved = summary(world)
        assert result.status == saved["status"] == PARTIAL
        assert any("diagnostics could not be written" in e for e in saved["errors"])
        assert saved["errors"] == result.errors

    def test_a_summary_file_that_cannot_be_written_is_an_error_in_the_result(
            self, world, monkeypatch):
        def broken(self):
            raise OSError("disk full")

        monkeypatch.setattr(world.orch.SummaryWriter, "write_summary_json", broken)

        result = run(world)

        assert result.status == PARTIAL
        assert any("summary could not be written" in m and "disk full" in m
                   for m in result.errors)


# ----------------------------------------------------------------------
# Failed and cancelled runs carry the full result
# ----------------------------------------------------------------------

class TestResultOnTheRaisedException:

    def test_a_failed_run_carries_its_result_and_an_unchanged_exception(self, world, monkeypatch):
        def broken_extraction(**kwargs):
            raise ValueError("extraction blew up")

        monkeypatch.setattr(world.orch, "run_extraction", broken_extraction)

        with pytest.raises(ValueError, match="extraction blew up") as caught:
            run(world)

        carried = caught.value.run_result
        assert carried.status == FAILED
        assert any("ValueError: extraction blew up" in e for e in carried.errors)
        # Three components were requested and the run never got to any of them.
        assert carried.components.as_dict() == {
            "requested": 3, "written": 0, "skipped": 0, "failed": 0, "unprocessed": 3}
        assert carried.components.reconciles

    def test_a_reporting_error_is_carried_next_to_the_original(self, world, monkeypatch):
        def broken_extraction(**kwargs):
            raise ValueError("original problem")

        monkeypatch.setattr(world.orch, "run_extraction", broken_extraction)
        monkeypatch.setattr(world.orch.SummaryWriter, "write_reports",
                            lambda self: (_ for _ in ()).throw(RuntimeError("disk full")))

        with pytest.raises(ValueError, match="original problem") as caught:
            run(world)

        errors = caught.value.run_result.errors
        assert any("summary could not be written" in e and "disk full" in e for e in errors)

    def test_a_run_cancelled_halfway_keeps_what_it_had_already_saved(self, world):
        # Steps: load, extract BoL, extract EoL, then one per component. The sixth
        # is the third component's step, so two workbooks exist when it fires.
        calls = []

        def cancel_on_the_sixth(step, total, message):
            calls.append(message)
            if len(calls) == 6:
                raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled) as caught:
            run(world, progress_callback=cancel_on_the_sixth)

        expected = {"requested": 3, "written": 2, "skipped": 0, "failed": 0, "unprocessed": 1}
        assert len(saved_files(world)) == 2
        assert caught.value.run_result.status == CANCELLED
        assert caught.value.run_result.components.as_dict() == expected
        assert summary(world)["counts"]["components"] == expected

    def test_a_failure_counted_before_the_cancel_is_kept(self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)
        calls = []

        def cancel_on_the_sixth(step, total, message):
            calls.append(message)
            if len(calls) == 6:
                raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled) as caught:
            run(world, progress_callback=cancel_on_the_sixth)

        assert caught.value.run_result.components.as_dict() == {
            "requested": 3, "written": 1, "skipped": 0, "failed": 1, "unprocessed": 1}

    def test_a_failure_before_any_document_is_opened_carries_a_reconciled_result(
            self, world, monkeypatch):
        monkeypatch.delenv("GTIHOME")

        with pytest.raises(EnvironmentError) as caught:
            run(world)

        carried = caught.value.run_result
        assert carried.status == FAILED
        assert all(c.reconciles for c in carried.counts().values())


# ----------------------------------------------------------------------
# Artifact paths
# ----------------------------------------------------------------------

class TestArtifactPaths:

    def test_a_clean_run_has_a_summary_and_no_failure_report_path(self, world):
        result = run(world)

        assert result.failed_xlsx is None
        assert result.summary_json == str(world.summary_json)

    def test_a_run_that_is_partial_only_because_of_time_series_has_no_failure_report(
            self, world, monkeypatch):
        def broken(*, doc, sensor_names, case_mode):
            raise ValueError("time axis missing")

        monkeypatch.setattr(world.orch, "extract_sensor_timeseries", broken)

        result = run(world, extract_time_series=True)

        assert result.status == PARTIAL
        assert result.failed_xlsx is None
        assert not world.failed_xlsx.exists()

    def test_a_component_failure_returns_the_failure_report_that_exists(self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)

        result = run(world)

        assert result.failed_xlsx == str(world.failed_xlsx)
        assert world.failed_xlsx.exists()


# ----------------------------------------------------------------------
# Pipes: written means the saved pipe list holds a populated row
# ----------------------------------------------------------------------

class TestPipeWrittenFromTheSavedTable:

    def _source(self, tmp_path):
        names = ["AX201 (1)", "AX201 (2)", "AX210 (3)", "MX508 (4)"]
        frame = pd.DataFrame({f"c{i}": [None] * len(names) for i in range(23)})
        frame["c0"] = names
        # As in the real pipe list, the nominal-diameter column already holds text.
        frame["c4"] = ["DN-"] * len(names)
        path = tmp_path / "PipeList.xlsx"
        frame.to_excel(path, index=False)
        return path

    def test_extracted_values_alone_do_not_make_a_pipe_written(self, tmp_path):
        from write_results.Pipeline.Results_Creation.write_pipe_table import (
            confirm_filled_rows, filled_path, write_pipe_table,
        )

        source = self._source(tmp_path)
        out_dir = tmp_path / "out"
        pipes = {
            "AX201": {"DN": "DN40", "Diameter": 42.0, "Pressure BoL": 3.0},  # rows match, values land
            "AX210": {},                                                    # row matches, nothing to write
            "ZZ999": {"DN": "DN25", "Diameter": 30.0},                      # has values, no row matches
        }

        write_pipe_table(pipes=pipes, out_dir=out_dir, source_excel=source)

        assert confirm_filled_rows(filled_path(out_dir, source), pipes.keys()) == {"AX201"}

    def test_pipe_counts_use_the_confirmed_pipes(self):
        from write_results.Pipeline.orchestrator import _pipe_counts

        counts = _pipe_counts({"AX201": {}, "AX210": {}, "ZZ999": {}}, {"AX201"})

        assert counts.as_dict() == {"requested": 3, "written": 1, "skipped": 0,
                                    "failed": 2, "unprocessed": 0}


# ----------------------------------------------------------------------
# Tk is touched on the main thread only
# ----------------------------------------------------------------------

class TestGuiThreading:
    """`ResultsTab._start` hands the run to the shared `TaskRunner`: its worker
    thread runs the pipeline, and the posted finish runs on the Tk main thread. A real Tk window is not created: the tab is built without __init__
    and given recording stand-ins for the widgets."""

    @pytest.fixture
    def tab(self, monkeypatch):
        from gui.tabs import results_tab

        scheduled, dialogs, state = [], [], {"finished": 0, "button": None, "status": None}

        tab = results_tab.ResultsTab.__new__(results_tab.ResultsTab)
        getter = lambda value: SimpleNamespace(get=lambda: value)
        tab._project = getter("P")
        tab._pid_rev = getter("R")
        tab._pid_num = getter("N")
        tab._glx_bol = getter("bol.glx")
        tab._glx_eol = getter("")
        tab._do_components = getter(True)
        tab._do_pipes = getter(False)
        tab._do_ts = getter(False)
        tab._port_post = getter("25335")
        tab._get_ts_mode = lambda: "all"
        tab._progress = {}
        tab._status = SimpleNamespace(config=lambda **kw: state.update(status=kw.get("text")))
        tab._run_btn = SimpleNamespace(config=lambda **kw: state.update(button=kw.get("state")))
        tab._app = SimpleNamespace(
            is_running=lambda: False,
            start_run=lambda: None,
            make_reporter=lambda *a: SimpleNamespace(update=lambda *x: None),
            finish_run=lambda: state.update(finished=state["finished"] + 1),
            ui=SimpleNamespace(post=scheduled.append))

        from gui import runner
        tab._runner = runner.TaskRunner(tab._app, tab._progress, tab._status,
                                        tab._run_btn, name="Pipeline")

        for name, kind in (("showinfo", "info"), ("showwarning", "warning"), ("showerror", "error")):
            for module in (results_tab, runner):
                monkeypatch.setattr(module.messagebox, name,
                                    lambda title, text, _k=kind: dialogs.append(
                                        (_k, text, threading.current_thread())))
        return tab, results_tab, scheduled, dialogs, state

    def _run_in_worker(self, tab):
        before = set(threading.enumerate())
        tab._start()                                   # the form is read on this (main) thread
        for worker in set(threading.enumerate()) - before:
            worker.join(timeout=10)

    def test_the_worker_shows_nothing_and_schedules_one_finish(self, tab, monkeypatch):
        tab, results_tab, scheduled, dialogs, state = tab
        monkeypatch.setattr(results_tab, "run_pipeline",
                            lambda **kw: RunResult(status=SUCCESSFUL, components=Counts(1, 1)))

        self._run_in_worker(tab)

        assert dialogs == [] and state["finished"] == 0 and state["button"] == "disabled"
        assert len(scheduled) == 1

    def test_the_dialog_and_the_release_happen_on_the_main_thread(self, tab, monkeypatch):
        tab, results_tab, scheduled, dialogs, state = tab
        monkeypatch.setattr(results_tab, "run_pipeline",
                            lambda **kw: RunResult(status=SUCCESSFUL, components=Counts(1, 1)))
        self._run_in_worker(tab)

        scheduled[0]()

        assert [kind for kind, _, _ in dialogs] == ["info"]
        assert dialogs[0][2] is threading.current_thread()
        assert state["finished"] == 1 and state["button"] == "normal"

    def test_a_failed_run_shows_the_exception_and_the_counts_it_carries(self, tab, monkeypatch):
        tab, results_tab, scheduled, dialogs, state = tab

        def failing(**kw):
            exc = ValueError("extraction blew up")
            exc.run_result = RunResult(status=FAILED, components=Counts(120, 80, 0, 5, 35),
                                       errors=["summary could not be written: disk full"])
            raise exc

        monkeypatch.setattr(results_tab, "run_pipeline", failing)
        self._run_in_worker(tab)

        scheduled[0]()

        kind, text, _ = dialogs[0]
        assert kind == "error"
        assert "extraction blew up" in text
        assert "80 of 120 written, 5 failed, 35 not processed" in text
        assert "summary could not be written: disk full" in text
        assert state["status"] == "Failed" and state["finished"] == 1

    def test_a_cancelled_run_shows_what_it_had_done(self, tab, monkeypatch):
        tab, results_tab, scheduled, dialogs, state = tab

        def cancelled(**kw):
            exc = OperationCancelled("User cancelled")
            exc.run_result = RunResult(status=CANCELLED, components=Counts(3, 2, 0, 0, 1))
            raise exc

        monkeypatch.setattr(results_tab, "run_pipeline", cancelled)
        self._run_in_worker(tab)

        scheduled[0]()

        kind, text, _ = dialogs[0]
        assert kind == "info"
        assert "Pipeline cancelled by user." in text and "2 of 3 written, 1 not processed" in text
        assert state["status"] == "Cancelled"

    def test_an_exception_without_a_result_still_shows_its_message(self, tab, monkeypatch):
        tab, results_tab, scheduled, dialogs, state = tab

        def plain(**kw):
            raise RuntimeError("no result attached")

        monkeypatch.setattr(results_tab, "run_pipeline", plain)
        self._run_in_worker(tab)

        scheduled[0]()

        assert dialogs[0][:2] == ("error", "no result attached")
        assert state["finished"] == 1


class TestResultMessage:

    @pytest.fixture
    def describe(self):
        from gui.tabs import results_tab
        return results_tab.ResultsTab._describe

    def test_a_failure_report_line_appears_only_when_the_file_exists(self, describe):
        without = describe(RunResult(status=PARTIAL, components=Counts(2, 1, 0, 1),
                                     summary_json="S.json", failed_xlsx=None))
        with_file = describe(RunResult(status=PARTIAL, components=Counts(2, 1, 0, 1),
                                       summary_json="S.json", failed_xlsx="F.xlsx"))

        assert "Failure report" not in without
        assert "Failure report: F.xlsx" in with_file
