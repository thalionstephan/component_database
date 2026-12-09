"""
Write Results end to end — characterization tests (WP-0, layer 1).

`run_pipeline()` runs for real over a generated world (write_results_world.py):
three components, three generated templates, a fake BoL and EoL GLX document.
The saved workbooks are reopened and read back.

These pin what the pipeline does around the populators: that it runs to the end,
the session and failure handling, and which time-series document is read. The
tests that recorded the identity, merge and dispatch defects were removed when
WP-2 fixed them; what WP-2 asserts now is in test_write_results_wp2.py, and the
behaviour still waiting on a later package is in
test_write_results_e2e_acceptance.py. The pass-through tests (cleanup, save
failure) are regression coverage and stay.

Run with an explicit base temp directory on this machine, because pytest cannot
write to its default one:

    .venv\\Scripts\\python.exe -m pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import pytest

import write_results_world as world_mod
from write_results_world import (
    COMPONENTS, PUMP, SENSOR, VALVE, build_world, op_cell, run, saved_files,
)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch)


def short_name_of(component):
    return component[1]


class TestTodaysOutput:

    def test_the_run_completes_and_writes_one_workbook_per_component(self, world):
        run(world)

        assert len(saved_files(world)) == 3

    def test_the_summary_reports_no_failure_for_these_empty_workbooks(self, world):
        run(world)

        assert not world.failed_xlsx.exists()
        assert world.summary_json.exists()


class TestSessionAndFailureReporting:
    """Regression coverage. These describe correct behaviour and must keep passing."""

    def test_both_documents_and_the_session_are_closed_after_a_run(self, world):
        run(world)

        assert world.session.opened == [world_mod.BOL_PATH, world_mod.EOL_PATH]
        assert world.bol_doc.closed and world.eol_doc.closed
        assert world.session.app_closed

    def test_a_workbook_save_failure_is_recorded_as_population_error(self, world, monkeypatch):
        import pandas as pd
        from openpyxl.workbook.workbook import Workbook

        real_save = Workbook.save

        def failing_save(self, filename, *args, **kwargs):
            if "AX_PU_301" in str(filename):
                raise PermissionError("workbook is open in Excel")
            return real_save(self, filename, *args, **kwargs)

        monkeypatch.setattr(Workbook, "save", failing_save)

        run(world)

        # The failed component is reported, with the cause, and nothing was saved for it.
        failed = pd.read_excel(world.failed_xlsx)
        assert list(failed["reason"]) == ["population_error"]
        assert list(failed["component_name_short"]) == [short_name_of(PUMP)]
        assert list(failed["component_name_long"]) == [world_mod.long_name(PUMP)]
        assert "workbook is open in Excel" in str(failed["details"].iloc[0])
        assert not any("PU_301" in name for name in saved_files(world))

        # The other two components are still written, and the summary is final.
        assert len(saved_files(world)) == 2
        assert world.summary_json.exists()
        assert world.session.app_closed


class TestTimeSeriesDocumentSelection:

    @pytest.fixture
    def recorded(self, world, monkeypatch):
        seen = []
        monkeypatch.setattr(world.orch, "extract_sensor_timeseries",
                            lambda *, doc, sensor_names, case_mode: seen.append((case_mode, doc.label)) or {})
        monkeypatch.setattr(world.orch, "write_sensor_timeseries_csvs",
                            lambda data, *, base_dir: None)
        return seen

    # WP-6 (I-5): each export mode reads the file it names; "all" reads both.
    @pytest.mark.parametrize("mode, docs", [
        ("all", ["BoL", "EoL"]), ("bol", ["BoL"]), ("bol100", ["BoL"]),
        ("eol", ["EoL"]), ("eol100", ["EoL"])])
    def test_each_mode_reads_the_document_it_names(self, world, recorded, mode, docs):
        run(world, extract_time_series=True, ts_case_mode=mode)

        assert recorded == [(mode, d) for d in docs]


