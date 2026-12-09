"""WP-6 / I-5: the time-series export reads the result file its mode names.

Runs the SQLite backend on the fixtures of test_write_results_sqlite_backend (BoL file
with BoL_100 and BoL_50, EoL file with EoL_100); no GT-SUITE.
"""
import pytest

from test_write_results_sqlite_backend import sq, run  # noqa: F401  (fixture and helper)


def spy(sq, monkeypatch):
    """Record (db, case_mode) of every database read; write nothing."""
    import write_results.Pipeline.Results_Extraction.sensor_values as sv
    seen = []
    real = sv.sensor_timeseries

    def wrapped(db, smap, components, *, case_mode="all"):
        seen.append((db, case_mode))
        return real(db, smap, components, case_mode=case_mode)
    monkeypatch.setattr(sq.orch, "sensor_timeseries", wrapped)
    return seen


def cases_written(sq):
    return {p.parent.name for p in sq.time_series.rglob("*.csv")} | \
           {part for p in sq.time_series.rglob("*.csv") for part in p.relative_to(sq.time_series).parts}


def trace_files(sq_run):
    return {e["file"] for e in sq_run.sensor_trace if e.get("phase") == "time_series"}


@pytest.mark.parametrize("mode", ["eol", "eol100"])
def test_eol_modes_read_the_eol_database_and_trace_eol(sq, monkeypatch, mode):
    seen = spy(sq, monkeypatch)
    sqlite_runs = []
    real_open = sq.orch._SqliteRun.open

    def keep(self, *a):
        sqlite_runs.append(self)
        return real_open(self, *a)
    monkeypatch.setattr(sq.orch._SqliteRun, "open", keep)

    run(sq, do_components=False, do_pipes=False, extract_time_series=True, ts_case_mode=mode)

    run_ = sqlite_runs[0]
    assert [m for _, m in seen] == [mode]
    assert seen[0][0] is run_.db_eol and run_.db_eol is not run_.db_bol
    assert trace_files(run_) <= {"EoL"}
    names = cases_written(sq)
    assert "EoL_100" in names and "BoL_100" not in names and "BoL_50" not in names


@pytest.mark.parametrize("mode", ["bol", "bol100"])
def test_bol_modes_read_the_bol_database_in_two_file_mode(sq, monkeypatch, mode):
    seen = spy(sq, monkeypatch)
    run(sq, do_components=False, do_pipes=False, extract_time_series=True, ts_case_mode=mode)
    assert len(seen) == 1
    names = cases_written(sq)
    assert "BoL_100" in names and "EoL_100" not in names


def test_all_reads_both_and_merges_without_overwriting(sq, monkeypatch):
    seen = spy(sq, monkeypatch)
    result = run(sq, do_components=False, do_pipes=False, extract_time_series=True, ts_case_mode="all")
    assert len(seen) == 2 and seen[0][0] is not seen[1][0]
    names = cases_written(sq)
    assert {"BoL_100", "BoL_50", "EoL_100"} <= names
    assert not any("excluded" in e for e in result.errors)


def test_all_prefixes_unlabelled_cases_with_their_files_lifecycle(sq):
    from write_results.Pipeline.orchestrator import _merge_timeseries
    series = {"S": {"sig": {"x": [0], "y": [1]}}}
    errors = []
    merged = _merge_timeseries({"BoL": {"SoC-HP": series}, "EoL": {"SoC-HP": series, "BoL_7": series}},
                               "a/BoL.glx", "a/EoL.glx", errors)
    assert set(merged) == {"BoL_SoC-HP", "EoL_SoC-HP"}
    assert any("excluded" in e for e in errors)          # the BoL-labelled case in the EoL file


def test_one_file_mode_reads_the_one_file_for_every_mode(sq, monkeypatch):
    seen = spy(sq, monkeypatch)
    for mode in ("eol", "all", "bol100"):
        run(sq, glx_eol=None, do_components=False, do_pipes=False,
            extract_time_series=True, ts_case_mode=mode)
    assert len(seen) == 3 and len({id(db) for db, _ in seen}) == 3   # one fresh BoL db per run
    assert [m for _, m in seen] == ["eol", "all", "bol100"]


def test_one_file_mode_traces_bol(sq, monkeypatch):
    runs = []
    real_open = sq.orch._SqliteRun.open
    monkeypatch.setattr(sq.orch._SqliteRun, "open",
                        lambda self, *a: (runs.append(self), real_open(self, *a))[1])
    run(sq, glx_eol=None, do_components=False, do_pipes=False, extract_time_series=True,
        ts_case_mode="eol")
    assert trace_files(runs[0]) <= {"BoL"} and runs[0].db_eol is None


def test_an_eol_mode_without_an_eol_source_is_an_error_not_a_bol_read(sq, monkeypatch):
    seen = spy(sq, monkeypatch)
    from write_results.Pipeline.orchestrator import _run_timeseries_phase
    run_ = sq.orch._SqliteRun()
    run_.db_bol, run_.map_bol = object(), object()          # an EoL file was selected, no db
    monkeypatch.setattr(sq.orch, "_sqlite_sensor_names", lambda components: ["S"])
    counts, errors = _run_timeseries_phase(None, [], "eol", sqlite=run_,
                                           glx_bol="b.glx", glx_eol="e.glx")
    assert seen == []
    assert counts.requested == 0
    assert any("EoL" in e and "nothing was read" in e for e in errors)
