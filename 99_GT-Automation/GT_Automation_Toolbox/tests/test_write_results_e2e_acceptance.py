"""
Write Results end to end — acceptance tests for what is STILL pending (WP-0, layer 2).

Everything WP-2 fixed moved to test_write_results_wp2.py as ordinary tests. What is
left here is behaviour that belongs to later work packages, each
`xfail(strict=True, raises=AssertionError)`:
  * strict: when the fix lands the test XPASSes and fails the run, so the marker
    has to be removed in that change;
  * raises=AssertionError: only a wrong RESULT counts as the expected failure. A
    crash, a missing file or any other exception shows up as a real failure, so an
    unrelated defect cannot hide behind the marker.

Expected values are specified from the fake inputs, not from the code. The pressure
tests that were pinned here (pump, generic path) passed with WP-3 and live in
test_write_results_wp3.py.

No test asserts anything that waits on a pending decision (register groups A to E).
"""
import pytest

from write_results_world import build_world, run


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch, with_feedback=True)


def pending(work_package, why):
    return pytest.mark.xfail(strict=True, raises=AssertionError,
                             reason=f"{work_package}: {why}")


class TestEolTimeSeriesThroughRunPipeline:

    @pytest.fixture
    def recorded(self, world, monkeypatch):
        seen = []
        monkeypatch.setattr(world.orch, "extract_sensor_timeseries",
                            lambda *, doc, sensor_names, case_mode: seen.append((case_mode, doc.label)) or {})
        monkeypatch.setattr(world.orch, "write_sensor_timeseries_csvs",
                            lambda data, *, base_dir: None)
        return seen

    @pytest.mark.parametrize("mode", ["eol", "eol100"])
    @pending("WP-6", "EoL export modes read the BoL document only")
    def test_an_eol_mode_reads_the_eol_document(self, world, recorded, mode):
        run(world, extract_time_series=True, ts_case_mode=mode)

        # Only that the EoL document reaches extraction. Whether the BoL one also
        # does, and how conflicting cases are reported, wait on register group A.
        assert "EoL" in {label for _, label in recorded}
