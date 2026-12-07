"""
Write Results — truthful run outcomes (WP-1).

The outcome contract is in write_results/Pipeline/run_result.py and in
write_results/DECISIONS_AND_WORK_PACKAGES.md (WP-1). A run that reaches its end
returns a RunResult (successful or partial); a failed or cancelled run raises
the original exception, after its result has been written to the summary.

Runs `run_pipeline()` for real over the generated world in
write_results_world.py. Run with an explicit base temp directory on this
machine:  pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import json
import sys

import pandas as pd
import pytest

import write_results_world as world_mod
from toolbox.progress import OperationCancelled
from write_results.Pipeline.run_result import (
    CANCELLED, FAILED, PARTIAL, SUCCESSFUL, Counts, classify, reconciliation_errors,
)
from write_results_world import PUMP, build_world, run, saved_files


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch)


def summary(world):
    return json.loads(world.summary_json.read_text(encoding="utf-8"))


def fail_the_pump_save(monkeypatch):
    from openpyxl.workbook.workbook import Workbook

    real_save = Workbook.save

    def failing_save(self, filename, *args, **kwargs):
        if "AX_PU_301" in str(filename):
            raise PermissionError("workbook is open in Excel")
        return real_save(self, filename, *args, **kwargs)

    monkeypatch.setattr(Workbook, "save", failing_save)


def assert_session_cleaned_up(world):
    """The session was closed and every document the run opened was closed."""
    assert world.session.app_closed
    for path in world.session.opened:
        assert world.session.docs_by_path[path].closed


# ----------------------------------------------------------------------
# The contract's building blocks
# ----------------------------------------------------------------------

class TestCounts:

    def test_counts_that_add_up_reconcile(self):
        assert Counts(requested=5, written=3, skipped=1, failed=1).reconciles

    def test_counts_that_do_not_add_up_are_reported(self):
        messages = reconciliation_errors({"components": Counts(requested=5, written=3),
                                          "pipes": Counts(requested=2, written=2)})

        assert len(messages) == 1
        assert "components" in messages[0] and "requested 5" in messages[0]

    @pytest.mark.parametrize("counts, errors, expected", [
        ({"a": Counts(2, 2, 0, 0)}, [], SUCCESSFUL),
        ({"a": Counts(2, 1, 0, 1)}, [], PARTIAL),
        ({"a": Counts(2, 2, 0, 0)}, ["a secondary error"], PARTIAL),
        ({"a": Counts(0, 0, 0, 0)}, [], SUCCESSFUL),
    ])
    def test_a_run_that_reached_its_end_is_successful_or_partial(self, counts, errors, expected):
        assert classify(counts, errors) == expected

    def test_skipped_items_do_not_make_a_run_partial(self):
        assert classify({"a": Counts(requested=3, written=2, skipped=1)}, []) == SUCCESSFUL

    def test_pipe_counts_classify_each_pipe_by_whether_it_has_values(self):
        from write_results.Pipeline.orchestrator import _pipe_counts

        counts = _pipe_counts({"AX201": {}, "AX210": {}, "MX508": {}}, ["AX201", "ZZ999"])

        assert counts.as_dict() == {"requested": 3, "written": 1, "skipped": 0, "failed": 2, "unprocessed": 0}
        assert counts.reconciles


# ----------------------------------------------------------------------
# A run that reaches its end
# ----------------------------------------------------------------------

class TestRunsThatReachTheirEnd:

    def test_a_clean_run_is_successful_with_reconciled_counts(self, world):
        result = run(world)

        assert result.status == SUCCESSFUL
        assert result.components.as_dict() == {"requested": 3, "written": 3, "skipped": 0, "failed": 0, "unprocessed": 0}
        assert all(c.reconciles for c in result.counts().values())
        assert result.errors == []

    def test_the_summary_file_carries_the_same_result(self, world):
        result = run(world)

        written = summary(world)
        assert written["status"] == SUCCESSFUL
        assert written["counts"]["components"] == result.components.as_dict()
        assert written["components_total"] == 3

    def test_a_failed_component_makes_the_run_partial_with_the_failure_counted(
            self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)

        result = run(world)

        assert result.status == PARTIAL
        assert result.components.as_dict() == {"requested": 3, "written": 2, "skipped": 0, "failed": 1, "unprocessed": 0}
        assert len(saved_files(world)) == 2
        assert summary(world)["status"] == PARTIAL
        assert summary(world)["counts"]["components"]["failed"] == 1
        failed = pd.read_excel(world.failed_xlsx)
        assert list(failed["reason"]) == ["population_error"]
        assert result.failed_xlsx == str(world.failed_xlsx)

    def test_a_time_series_failure_is_reported_not_only_logged(self, world, monkeypatch):
        def broken(*, doc, sensor_names, case_mode):
            raise ValueError("time axis missing")

        monkeypatch.setattr(world.orch, "extract_sensor_timeseries", broken)

        result = run(world, extract_time_series=True)

        assert result.status == PARTIAL
        # The number of files is unknown when the extraction itself fails, so it is
        # not guessed: zero files counted, the failure carried as an error.
        assert result.time_series.as_dict() == Counts().as_dict()
        assert any("time axis missing" in message for message in result.errors)
        assert any("time axis missing" in message for message in summary(world)["errors"])


# ----------------------------------------------------------------------
# Stale failure report
# ----------------------------------------------------------------------

class TestStaleFailureReport:

    def test_a_clean_run_removes_the_previous_runs_failure_report(self, world):
        world.failed_xlsx.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"reason": "population_error", "component_name_short": "OLD"}]).to_excel(
            world.failed_xlsx, index=False)

        result = run(world)

        assert result.status == SUCCESSFUL
        assert not world.failed_xlsx.exists()

    def test_a_failure_report_that_cannot_be_removed_is_an_error_not_silence(
            self, world, monkeypatch):
        world.failed_xlsx.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"reason": "OLD"}]).to_excel(world.failed_xlsx, index=False)

        from pathlib import Path
        real_unlink = Path.unlink

        def locked(self, *args, **kwargs):
            if self == world.failed_xlsx:
                raise PermissionError("file is open in Excel")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", locked)

        result = run(world)

        assert result.status == PARTIAL
        assert any("failure report could not be written" in m and "open in Excel" in m
                   for m in result.errors)


# ----------------------------------------------------------------------
# Reporting problems are secondary errors
# ----------------------------------------------------------------------

class TestSecondaryErrors:

    def test_a_failure_report_that_cannot_be_written_is_reported_with_the_original_failure(
            self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)
        real_to_excel = pd.DataFrame.to_excel

        def to_excel(self, path, *args, **kwargs):
            if str(path) == str(world.failed_xlsx):
                raise PermissionError("failure report is open in Excel")
            return real_to_excel(self, path, *args, **kwargs)

        monkeypatch.setattr(pd.DataFrame, "to_excel", to_excel)

        result = run(world)

        assert result.status == PARTIAL
        assert result.components.failed == 1                      # the original failure is kept
        assert any("failure report is open in Excel" in m for m in result.errors)
        assert summary(world)["write_errors"][0].startswith("failure report could not be written")

    def test_a_summary_failure_does_not_replace_the_original_exception(self, world, monkeypatch):
        def broken_extraction(**kwargs):
            raise ValueError("original problem")

        monkeypatch.setattr(world.orch, "run_extraction", broken_extraction)
        monkeypatch.setattr(world.orch.SummaryWriter, "write_reports",
                            lambda self: (_ for _ in ()).throw(RuntimeError("disk full")))

        with pytest.raises(ValueError, match="original problem"):
            run(world)

        assert_session_cleaned_up(world)


# ----------------------------------------------------------------------
# Cancelled and failed runs
# ----------------------------------------------------------------------

class TestCancelledAndFailedRuns:

    def test_a_cancelled_run_raises_and_records_cancelled(self, world):
        calls = []

        def cancel_on_the_third_step(step, total, message):
            calls.append(message)
            if len(calls) == 3:
                raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled):
            run(world, progress_callback=cancel_on_the_third_step)

        assert summary(world)["status"] == CANCELLED
        assert_session_cleaned_up(world)

    def test_a_failure_in_the_middle_raises_the_original_and_records_failed(
            self, world, monkeypatch):
        def broken_extraction(**kwargs):
            raise ValueError("extraction blew up")

        monkeypatch.setattr(world.orch, "run_extraction", broken_extraction)

        with pytest.raises(ValueError, match="extraction blew up"):
            run(world)

        written = summary(world)
        assert written["status"] == FAILED
        assert any("ValueError: extraction blew up" in e for e in written["errors"])
        assert_session_cleaned_up(world)

    def test_a_cancelled_run_leaves_no_stale_failure_report_behind(self, world):
        world.failed_xlsx.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame([{"reason": "OLD"}]).to_excel(world.failed_xlsx, index=False)

        def cancel(step, total, message):
            raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled):
            run(world, progress_callback=cancel)

        assert not world.failed_xlsx.exists()
        assert summary(world)["status"] == CANCELLED


class TestFailuresBeforeAnyDocumentIsOpened:

    def test_a_missing_gtihome_is_a_failed_run_with_a_summary(self, world, monkeypatch):
        monkeypatch.delenv("GTIHOME")

        with pytest.raises(EnvironmentError, match="GTIHOME"):
            run(world)

        written = summary(world)
        assert written["status"] == FAILED
        assert any("GTIHOME" in e for e in written["errors"])
        assert world.session.opened == []

    def test_a_session_that_cannot_start_is_a_failed_run_with_a_summary(self, world, monkeypatch):
        def no_licence(**kwargs):
            raise RuntimeError("no licence seat free")

        monkeypatch.setattr(sys.modules["gtisoft.core.application"].Application,
                            "get_instance", no_licence)

        with pytest.raises(RuntimeError, match="no licence seat free"):
            run(world)

        written = summary(world)
        assert written["status"] == FAILED
        assert any("no licence seat free" in e for e in written["errors"])
        assert world.session.opened == []

    def test_a_missing_bol_path_is_a_failed_run_and_the_session_is_still_closed(self, world):
        with pytest.raises(RuntimeError, match="GLX BoL path is required"):
            run(world, glx_bol="")

        assert summary(world)["status"] == FAILED
        assert world.session.app_closed

    def test_a_document_that_cannot_be_opened_is_a_failed_run_and_the_session_is_closed(
            self, world):
        world.session.docs_by_path.pop(world_mod.BOL_PATH)

        with pytest.raises(KeyError):
            run(world)

        assert summary(world)["status"] == FAILED
        assert world.session.app_closed


# ----------------------------------------------------------------------
# What the user is shown
# ----------------------------------------------------------------------

class TestResultMessage:
    """The dialog the GUI shows when `run_pipeline()` returns. Tk itself is not
    started; only the message and the dialog kind are checked."""

    @pytest.fixture
    def dialogs(self, monkeypatch):
        from gui.tabs import results_tab

        shown = []
        monkeypatch.setattr(results_tab.messagebox, "showinfo",
                            lambda title, text: shown.append(("info", title, text)))
        monkeypatch.setattr(results_tab.messagebox, "showwarning",
                            lambda title, text: shown.append(("warning", title, text)))
        return results_tab.ResultsTab._show_result, shown

    def test_a_successful_run_shows_an_information_dialog_with_counts(self, dialogs):
        show, shown = dialogs
        from write_results.Pipeline.run_result import RunResult

        show(RunResult(status=SUCCESSFUL, components=Counts(3, 3, 0, 0),
                       summary_json="S.json", failed_xlsx=None))

        kind, _, text = shown[0]
        assert kind == "info"
        assert "3 of 3 written" in text and "Summary: S.json" in text
        assert "Failure report" not in text

    def test_a_partial_run_shows_a_warning_that_names_the_failure_report_and_the_errors(self, dialogs):
        show, shown = dialogs
        from write_results.Pipeline.run_result import RunResult

        show(RunResult(status=PARTIAL, components=Counts(120, 80, 0, 40),
                       errors=["time series extraction failed: boom"],
                       summary_json="S.json", failed_xlsx="F.xlsx"))

        kind, _, text = shown[0]
        assert kind == "warning"
        assert "80 of 120 written, 40 failed" in text
        assert "Failure report: F.xlsx" in text
        assert "time series extraction failed: boom" in text
