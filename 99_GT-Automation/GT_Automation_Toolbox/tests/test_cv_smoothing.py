"""
Check-valve cracking-step smoothing and the TimeConstant parameter.

The oracles are computed here by hand, not by calling the function under test.
"""
import pandas as pd
import pytest

from conftest import FakeDoc, FakePart

CV_UNITS = {"No Unit": "<nounit>", "s": "<s>", "ms": "<ms>", "mbar": "<mbar>",
            "m^3/h": "<m3h>"}


# ----------------------------------------------------------------------
# smooth_cracking_step
# ----------------------------------------------------------------------

GESTRA_DP = [29.5, 30.0, 200.0, 300.0, 500.0]
GESTRA_Q = [0.0, 8.0, 20.52, 25.2, 32.04]


def _assert_valid_curve(dp, q):
    assert all(b > a for a, b in zip(dp, dp[1:])), "dp must be strictly increasing"
    assert all(b >= a for a, b in zip(q, q[1:])), "q must be non-decreasing"


class TestSmoothing:
    def test_gestra_like_table(self, ccc):
        dp, q = ccc.smooth_cracking_step(GESTRA_DP, GESTRA_Q)

        assert len(dp) == len(q) == 5 + 8
        assert dp[0] == pytest.approx(24.0)          # 0.8 * 30
        assert q[0] == 0.0
        # Equal spacing: 6 / 9 per step, strictly between 24 and 30.
        for k in range(1, 9):
            assert dp[k] == pytest.approx(24.0 + k * 6.0 / 9.0)
            assert 24.0 < dp[k] < 30.0
        assert dp[1:9] == sorted(dp[1:9])
        # Supplier points from index 1 on are untouched.
        assert dp[9:] == GESTRA_DP[1:]
        assert q[9:] == GESTRA_Q[1:]
        _assert_valid_curve(dp, q)
        # Zero start slope: the first step is far below a linear ramp (q1/9).
        assert q[1] < 0.1 * 8.0
        # S-curve is below the secant at the start.
        assert all(q[k] < 8.0 for k in range(1, 9))

    def test_inputs_not_modified(self, ccc):
        dp, q = list(GESTRA_DP), list(GESTRA_Q)
        ccc.smooth_cracking_step(dp, q)
        assert dp == GESTRA_DP and q == GESTRA_Q

    def test_gentle_table_keeps_its_start(self, ccc):
        dp, q = ccc.smooth_cracking_step([16.0, 50.0, 60.0], [0.0, 1.57, 1.7])

        assert dp[0] == 16.0                         # 0.8*50 = 40 > 16
        assert dp[9:] == [50.0, 60.0]
        assert q[9:] == [1.57, 1.7]
        assert all(16.0 < x < 50.0 for x in dp[1:9])
        _assert_valid_curve(dp, q)

    def test_zero_pressure_start_stays_zero(self, ccc):
        dp, q = ccc.smooth_cracking_step([0.0, 10.0, 20.0], [0.0, 2.0, 3.0])

        assert dp[0] == 0.0
        assert dp[1] == pytest.approx(10.0 / 9.0)
        assert dp[9:] == [10.0, 20.0]
        _assert_valid_curve(dp, q)

    def test_two_point_table_uses_secant(self, ccc):
        dp, q = ccc.smooth_cracking_step([9.0, 10.0], [0.0, 5.0])

        assert len(dp) == 10
        assert dp[0] == pytest.approx(8.0)
        assert (dp[-1], q[-1]) == (10.0, 5.0)
        # Hermite with slope 0 at start and the secant (2.5 per unit) at the
        # end: at t = 0.5, y = 5*(0.75-0.25) + 2*2.5*(0.125-0.25) = 1.875.
        # dp = 9.0 is the midpoint only for an even number of points; use k=4
        # (t = 4/9) instead: 5*(3*16/81-2*64/729) + 2*2.5*(64/729-16/81).
        t = 4 / 9
        expected = 5 * (3 * t**2 - 2 * t**3) + 2 * 2.5 * (t**3 - t**2)
        assert q[4] == pytest.approx(expected)
        _assert_valid_curve(dp, q)

    @pytest.mark.parametrize("dp, q", [
        ([29.5, 30.0, 200.0], [1.0, 8.0, 20.0]),        # q[0] != 0
        ([10.0], [0.0]),                                 # one point
        ([], []),                                        # empty
        ([1.0, 2.0, 3.0], [0.0, 1.0]),                   # length mismatch
        ([1.0, 2.0], [0.0, 0.0]),                        # no flow after zero
        ([2.0, 1.0], [0.0, 1.0]),                        # dp not increasing
        ([-1.0, 1.0], [0.0, 1.0]),                       # negative dp
    ])
    def test_unsuitable_tables_come_back_unchanged(self, ccc, dp, q):
        dp_in, q_in = list(dp), list(q)
        dp_new, q_new = ccc.smooth_cracking_step(dp, q)

        assert (dp_new, q_new) == (dp_in, q_in)
        assert dp_new is not dp and q_new is not q

    def test_steep_next_segment_is_clamped_monotone(self, ccc):
        # Next segment slope = (1000-1)/(31-30) = 999 per unit; secant is
        # 1/6 per unit, so the end slope is clamped to 3*secant = 0.5.
        dp, q = ccc.smooth_cracking_step([29.5, 30.0, 31.0], [0.0, 1.0, 1000.0])

        _assert_valid_curve(dp, q)
        assert q[1:9] == sorted(q[1:9])
        assert all(0.0 <= v <= 1.0 for v in q[:9])
        # With m1 = 0.5 and h = 6: the last inserted point (t = 8/9) is
        # 1*(3*64/81-2*512/729) + 6*0.5*(512/729-64/81)
        t = 8 / 9
        expected = (3 * t**2 - 2 * t**3) + 6 * 0.5 * (t**3 - t**2)
        assert q[8] == pytest.approx(expected)

    def test_falling_next_segment_gives_flat_end_slope(self, ccc):
        dp, q = ccc.smooth_cracking_step([9.0, 10.0, 20.0], [0.0, 1.0, 0.5])

        assert all(0.0 <= v <= 1.0 for v in q[:9])
        assert q[:9] == sorted(q[:9])

    def test_custom_point_count(self, ccc):
        dp, q = ccc.smooth_cracking_step(GESTRA_DP, GESTRA_Q, n_insert=3)

        assert len(dp) == 5 + 3
        assert dp[1:4] == pytest.approx([24.0 + 1.5, 24.0 + 3.0, 24.0 + 4.5])


# ----------------------------------------------------------------------
# process_check_valve
# ----------------------------------------------------------------------

def _mapping(tmp_path):
    path = tmp_path / "VariableMapping.xlsx"
    cols = ["Variable in Python Script", "Variable Name in Excel Data",
            "Short Name in GT"]
    rows = [("ValveLiftTime", "Valve Lift Time", "TAU"),
            ("ValveFlowRate", "Volume Flow,Pressure Drop", "Q,DP")]
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(rows, columns=cols).to_excel(
            writer, sheet_name="MappingCV", index=False)
    return str(path)


def _sheet(lift_time=(0.1, "s"), dp=GESTRA_DP, q=GESTRA_Q):
    n = len(dp)
    rows = [[None] * 4 for _ in range(n + 6)]
    if lift_time is not None:
        rows[0] = ["Valve Lift Time", lift_time[0], lift_time[1], None]
    rows[2][2], rows[2][3] = "Volume Flow", "Pressure Drop"
    rows[3][2], rows[3][3] = "m^3/h", "mbar"
    for i in range(n):
        rows[4 + i][2], rows[4 + i][3] = q[i], dp[i]
    return pd.DataFrame(rows)


@pytest.fixture
def cv_setup(tmp_path):
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    mapping = _mapping(tmp_path)

    def _build(lift_time=(0.1, "s"), parameters=None):
        part = FakePart("CV_2256", "cv_obj")
        part.plots = {}
        doc = FakeDoc(parts=[part])
        if parameters is not None:
            doc.case_setup.parameters = parameters
        run = RunContext(units=CV_UNITS)
        run.doc_gtc = doc
        ctx = ProcessingContext(df=_sheet(lift_time), mapping_path=mapping,
                                short_name="CV", units=CV_UNITS, run=run)
        return ctx, doc, part

    return _build


class TestProcessCheckValve:
    def test_smoothed_table_written_and_tau_goes_to_parameter(self, ccc, cv_setup):
        ctx, doc, part = cv_setup()

        returned = ccc.process_check_valve("CV_2256", "cv_obj", "CV_2256", ctx)

        written = part.attribute_values.written
        assert "TAU" not in written
        assert all("TAU" not in call[0] for call in part.attribute_values.copy_calls)
        assert doc.case_setup.parameters["TimeConstant"][0] == 0.1
        # Smoothed table: 8 inserted points, start at 24, supplier points kept.
        q_vals, q_unit = written["Q"]
        dp_vals, dp_unit = written["DP"]
        assert len(dp_vals) == len(q_vals) == 13
        assert dp_vals[0] == pytest.approx(24.0)
        assert dp_vals[9:] == GESTRA_DP[1:]
        assert q_vals[9:] == GESTRA_Q[1:]
        assert q_unit == CV_UNITS["m^3/h"]
        assert dp_unit == CV_UNITS["mbar"]
        # Returned attributes are the raw supplier table.
        assert returned["Q"] == GESTRA_Q
        assert returned["DP"] == GESTRA_DP
        assert "TAU" not in returned

    def test_milliseconds_are_converted(self, ccc, cv_setup):
        ctx, doc, _ = cv_setup(lift_time=(100, "ms"))

        ccc.process_check_valve("CV_2256", "cv_obj", "CV_2256", ctx)

        assert doc.case_setup.parameters["TimeConstant"][0] == pytest.approx(0.1)

    def test_other_unit_keeps_template_default(self, ccc, cv_setup, capsys):
        ctx, doc, _ = cv_setup(lift_time=(0.1, "mbar"))

        ccc.process_check_valve("CV_2256", "cv_obj", "CV_2256", ctx)

        assert doc.case_setup.parameters["TimeConstant"][0] is None
        assert "[WARNING]" in capsys.readouterr().out

    def test_missing_lift_time_keeps_template_default(self, ccc, cv_setup):
        ctx, doc, part = cv_setup(lift_time=None)

        ccc.process_check_valve("CV_2256", "cv_obj", "CV_2256", ctx)

        assert doc.case_setup.parameters["TimeConstant"][0] is None
        assert "TAU" not in part.attribute_values.written
        assert "DP" in part.attribute_values.written

    def test_missing_parameter_does_not_crash(self, ccc, cv_setup, capsys):
        ctx, doc, part = cv_setup(parameters={"Lift": [None]})

        returned = ccc.process_check_valve("CV_2256", "cv_obj", "CV_2256", ctx)

        assert "[WARNING]" in capsys.readouterr().out
        assert "DP" in part.attribute_values.written
        assert returned["DP"] == GESTRA_DP
