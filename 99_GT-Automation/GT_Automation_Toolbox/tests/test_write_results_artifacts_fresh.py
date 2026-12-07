"""
Write Results — a RunResult names only files THIS run produced (WP-1).

`Path.exists()` cannot tell this run's file from a previous run's, so the result
takes its artifact paths from what the summary writer actually wrote. Each test
leaves a previous run's file on disk, makes the current write fail, and checks
that the stale file is not reported as an artifact of the current run.

Run with an explicit base temp directory on this machine:
    pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import pandas as pd
import pytest

from test_write_results_outcomes import fail_the_pump_save
from write_results.Pipeline.run_result import PARTIAL
from write_results_world import build_world, run


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch)


def leave_a_previous_run_behind(world):
    """A summary and a failure report from an earlier run."""
    world.summary_json.parent.mkdir(parents=True, exist_ok=True)
    world.summary_json.write_text('{"status": "successful", "from": "previous run"}', encoding="utf-8")
    pd.DataFrame([{"reason": "OLD"}]).to_excel(world.failed_xlsx, index=False)


class TestOnlyThisRunsFilesAreArtifacts:

    def test_this_runs_summary_and_failure_report_are_returned(self, world, monkeypatch):
        fail_the_pump_save(monkeypatch)

        result = run(world)

        assert result.summary_json == str(world.summary_json)
        assert result.failed_xlsx == str(world.failed_xlsx)
        assert "previous run" not in world.summary_json.read_text(encoding="utf-8")

    def test_a_summary_that_could_not_be_written_is_not_reported_even_if_an_old_one_exists(
            self, world, monkeypatch):
        leave_a_previous_run_behind(world)

        def broken(self):
            raise OSError("disk full")

        monkeypatch.setattr(world.orch.SummaryWriter, "write_summary_json", broken)

        result = run(world)

        assert world.summary_json.exists()              # the previous run's file is still there
        assert result.summary_json is None              # but it is not this run's artifact
        assert result.status == PARTIAL

    def test_a_failure_report_that_could_not_be_written_is_not_reported_even_if_an_old_one_exists(
            self, world, monkeypatch):
        leave_a_previous_run_behind(world)
        fail_the_pump_save(monkeypatch)
        real_to_excel = pd.DataFrame.to_excel

        def to_excel(self, path, *args, **kwargs):
            if str(path) == str(world.failed_xlsx):
                raise PermissionError("failure report is open in Excel")
            return real_to_excel(self, path, *args, **kwargs)

        monkeypatch.setattr(pd.DataFrame, "to_excel", to_excel)

        result = run(world)

        assert world.failed_xlsx.exists()               # the stale one
        assert result.failed_xlsx is None
        assert result.summary_json == str(world.summary_json)   # this run's summary was written

    def test_a_stale_failure_report_that_cannot_be_removed_is_not_reported(
            self, world, monkeypatch):
        leave_a_previous_run_behind(world)

        from pathlib import Path
        real_unlink = Path.unlink

        def locked(self, *args, **kwargs):
            if self == world.failed_xlsx:
                raise PermissionError("file is open in Excel")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", locked)

        result = run(world)

        assert world.failed_xlsx.exists()
        assert result.failed_xlsx is None

    def test_a_failed_run_whose_summary_cannot_be_written_names_no_summary(
            self, world, monkeypatch):
        leave_a_previous_run_behind(world)

        def broken_extraction(**kwargs):
            raise ValueError("extraction blew up")

        monkeypatch.setattr(world.orch, "run_extraction", broken_extraction)
        monkeypatch.setattr(world.orch.SummaryWriter, "write_summary_json",
                            lambda self: (_ for _ in ()).throw(OSError("disk full")))

        with pytest.raises(ValueError) as caught:
            run(world)

        assert caught.value.run_result.summary_json is None
