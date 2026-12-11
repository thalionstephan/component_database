"""
Regression tests for the 2026-08 valve-behaviour fixes (Component Creation).

Every test here corresponds to a bug that actually shipped:

  * resolve_normally_open_close()  — the NO/NC value was never read at all
  * process_math_equation()        — the SV-lift NO/NC formulas were swapped
  * process_signal_generator()     — NAMXYT was hardcoded to the NC table
  * process_switch()               — opening/closing time -> travel rate
"""
import pytest

from conftest import FakeDoc, FakeObject, FakePart


# ======================================================================
# resolve_normally_open_close()
# ======================================================================

class TestResolveNormallyOpenClose:
    """
    The old implementation routed this through call_variable_mapping().

    NOTE — corrected 2026-08: that path did in fact return the right value,
    but only by accident. `NormallyOpenClose` has a blank 'Short Name in GT',
    which pandas yields as float('nan'); nan is not None, so it slips past
    call_variable_mapping()'s `short_gt is None` guard and the value ends up
    keyed under the literal string 'nan'. Reading the cell directly removes
    that dependency and adds the normalisation/validation pinned below, which
    is the real behavioural difference.
    """

    def test_reads_nc_from_sheet(self, ccc, make_ctx):
        ctx = make_ctx("SV", [("Normally Open/Close", "NC", None)])
        assert ccc.resolve_normally_open_close(ctx) == "NC"

    def test_reads_no_from_sheet(self, ccc, make_ctx):
        ctx = make_ctx("PV", [("Normally Open/Close", "NO", None)])
        assert ccc.resolve_normally_open_close(ctx) == "NO"

    @pytest.mark.parametrize("raw", [" nc ", "nc", "Nc"])
    def test_normalises_case_and_whitespace(self, ccc, make_ctx, raw):
        ctx = make_ctx("SV", [("Normally Open/Close", raw, None)])
        assert ccc.resolve_normally_open_close(ctx) == "NC"

    def test_missing_row_defaults_to_no(self, ccc, make_ctx):
        ctx = make_ctx("PV", [("Some Other Field", 1.0, None)])
        assert ccc.resolve_normally_open_close(ctx) == "NO"

    @pytest.mark.parametrize("garbage", ["maybe", "N.O.", "open", 1.0, "NO/NC"])
    def test_unexpected_value_defaults_to_no(self, ccc, make_ctx, garbage):
        """
        The old inline lookup passed any cell content through verbatim, so a
        typo'd value silently failed every downstream `val == 'NO'` test and
        took the NC branch. Anything that isn't NO/NC must now fall back to
        the documented default instead.
        """
        ctx = make_ctx("PV", [("Normally Open/Close", garbage, None)])
        assert ccc.resolve_normally_open_close(ctx) == "NO"

    def test_blank_short_name_in_mapping_is_not_relied_upon(self, ccc, make_ctx):
        """
        Guard: this mapping row has a blank 'Short Name in GT' (float nan), so
        call_variable_mapping() skips it (WP-B B7; it used to key it under
        'nan'). resolve_normally_open_close() reads the cell directly and works
        regardless.
        """
        ctx = make_ctx("SV", [("Normally Open/Close", "NC", None)])
        via_mapping, _ = ccc.call_variable_mapping(ctx, ["NormallyOpenClose"])
        assert via_mapping == {}
        assert ccc.resolve_normally_open_close(ctx) == "NC"


# ======================================================================
# process_math_equation() — the Gain equation
# ======================================================================

def _run_math_equation(ccc, ctx, part_name="Gain-1"):
    part = FakePart(part_name, "MathEquation")
    ctx.run.doc_gtc = FakeDoc([part])
    ccc.process_math_equation(part_name, "MathEquation", "007.001.0001", ctx)
    written = part.attribute_values.written
    return part, (written["EQUATION"][0] if "EQUATION" in written else None)


class TestGainEquation:
    """
    The four realizations x NO/NC. The convention — verified against three of
    the four branches that were already correct — is:

        NC -> direct formula      (open * ...)
        NO -> complement formula  ((1-open) / (100-open) * ...)

    The SV-lift branch had these swapped, which is the bug the user hit on
    Gemue SV 2283 (a known-NC valve that came out behaving normally-open).
    """

    LIFT_ROWS = [("Max. valve lift", 12.0, "mm")]
    ANGLE_ROWS = [("Max. valve angle", 90.0, None)]

    @pytest.mark.parametrize(
        "short_name, rows, no_nc, expected",
        [
            # --- SV, lift-based: THE REGRESSION. NC must be the DIRECT form. ---
            ("SV", LIFT_ROWS, "NC", "=open*[Lift]"),
            ("SV", LIFT_ROWS, "NO", "=(1-open)*[Lift]"),
            # --- PV, lift-based (percentage) ---
            ("PV", LIFT_ROWS, "NC", "=open*[Lift]/100"),
            ("PV", LIFT_ROWS, "NO", "=(100-open)*[Lift]/100"),
            # --- SV realized as ball valve (fraction, 90 deg) ---
            ("SV", ANGLE_ROWS, "NC", "=open*90"),
            ("SV", ANGLE_ROWS, "NO", "=(1-open)*90"),
            # --- PV realized as ball valve (percentage, 90 deg) ---
            ("PV", ANGLE_ROWS, "NC", "=open/100*90"),
            ("PV", ANGLE_ROWS, "NO", "=(100-open)/100*90"),
        ],
    )
    def test_equation_matrix(self, ccc, make_ctx, short_name, rows, no_nc, expected):
        ctx = make_ctx(short_name, rows + [("Normally Open/Close", no_nc, None)])
        _, equation = _run_math_equation(ccc, ctx)
        assert equation == expected

    def test_sv_lift_nc_is_not_the_complement_form(self, ccc, make_ctx):
        """Explicit guard against the exact regression, so it can't silently return."""
        ctx = make_ctx("SV", self.LIFT_ROWS + [("Normally Open/Close", "NC", None)])
        _, equation = _run_math_equation(ccc, ctx)
        assert equation != "=(1-open)*[Lift]", (
            "SV-lift NC is using the NO (complement) formula again — "
            "an NC valve will behave normally-open"
        )

    def test_lift_branch_sets_case_setup_parameter(self, ccc, make_ctx):
        ctx = make_ctx("PV", self.LIFT_ROWS + [("Normally Open/Close", "NC", None)])
        part = FakePart("Gain-1", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain-1", "MathEquation", "007.001.0001", ctx)
        assert ctx.run.doc_gtc.case_setup.parameters["Lift"][0] == 12.0

    def test_ball_valve_branch_does_not_need_lift(self, ccc, make_ctx):
        """A ball-valve-realized valve has no 'Max. valve lift' value at all."""
        ctx = make_ctx("PV", self.ANGLE_ROWS + [("Normally Open/Close", "NC", None)])
        _, equation = _run_math_equation(ccc, ctx)
        assert equation == "=open/100*90"

    def test_non_valve_component_is_ignored(self, ccc, make_ctx):
        ctx = make_ctx("FT", [("Normally Open/Close", "NC", None)])
        _, equation = _run_math_equation(ccc, ctx)
        assert equation is None


class TestBallValveDetection:
    """
    A presence-only check misfires: both 'Max. valve lift' and
    'Max. valve angle' exist as fixed rows on every PV/SV sheet, with only
    the applicable one filled in. Detection must require a real VALUE.
    """

    def test_populated_angle_means_ball_valve(self, ccc, make_ctx):
        ctx = make_ctx("PV", [("Max. valve angle", 90.0, None)])
        assert ccc.is_ball_valve_component(ctx) is True

    def test_empty_angle_row_is_not_a_ball_valve(self, ccc, make_ctx):
        ctx = make_ctx("PV", [("Max. valve angle", None, None),
                              ("Max. valve lift", 12.0, "mm")])
        assert ccc.is_ball_valve_component(ctx) is False

    def test_genuine_bv_is_always_a_ball_valve(self, ccc, make_ctx):
        ctx = make_ctx("BV", [("Max. valve lift", 12.0, "mm")])
        assert ccc.is_ball_valve_component(ctx) is True


# ======================================================================
# process_signal_generator() — NAMXYT
# ======================================================================

OPENING_TIME_TABLES = [
    FakeObject("XYTable", "ValveOpeningTime-NC"),
    FakeObject("XYTable", "ValveOpeningTime-NO"),
]


class TestSignalGeneratorNamxyt:
    """
    The table-driven standalones. Every GTM template hardcoded NAMXYT to
    'ValveOpeningTime-NC' and no code ever touched it, so NO valves simulated
    with the "starts closed" signal.

    These templates are the ones that still carry the opening-time tables -
    `1_ProportionalValves/BV_StandAlone.gtm` and the lift-based PV/SV pair.
    The switch-valve ball-valve standalone had its tables deleted in favour of
    a constant (2026-09); that branch is covered in
    TestSignalGeneratorConstant below.
    """

    def _run(self, ccc, ctx):
        part = FakePart("SignalGenerator-1", "SignalGenerator")
        ctx.run.doc_gtm = FakeDoc([part], list(OPENING_TIME_TABLES))
        ccc.process_signal_generator(
            "SignalGenerator-1", "SignalGenerator", "007.001.0001", ctx
        )
        written = part.attribute_values.written
        return written["NAMXYT"][0] if "NAMXYT" in written else None

    @pytest.mark.parametrize("no_nc, expected", [
        ("NO", "ValveOpeningTime-NO"),
        ("NC", "ValveOpeningTime-NC"),
    ])
    def test_table_follows_no_nc(self, ccc, make_ctx, no_nc, expected):
        ctx = make_ctx("SV", [("Normally Open/Close", no_nc, None)])
        assert self._run(ccc, ctx) == expected

    def test_operates_on_the_gtm_document(self, ccc, make_ctx):
        """The SignalGenerator only exists in the standalone GTM, not the GTC."""
        ctx = make_ctx("PV", [("Normally Open/Close", "NO", None)])
        ctx.run.doc_gtc = FakeDoc([])          # deliberately empty
        assert self._run(ccc, ctx) == "ValveOpeningTime-NO"

    def test_non_valve_component_is_ignored(self, ccc, make_ctx):
        ctx = make_ctx("WD", [("Normally Open/Close", "NO", None)])
        assert self._run(ccc, ctx) is None


# ======================================================================
# process_switch() — opening/closing travel rate
# ======================================================================

class TestSwitchTravelRate:
    """
    INPUT1/INPUT2 used to be scaled by a magic `* 0.993 / 5`. They now carry a
    travel RATE (full stroke / time) — but only when a Limiter is connected;
    a FirstOrderFilter wants the raw time instead.
    """

    TIMES = [("Opening Time", 2.0, "s"), ("Closing Time", 4.0, "s")]

    def _run(self, ccc, ctx, extra_parts):
        switch = FakePart("Switch-1", "Switch")
        ctx.run.doc_gtc = FakeDoc([switch] + extra_parts)
        ccc.process_switch("Switch-1", "Switch", "007.001.0001", ctx)
        return switch

    def test_lift_based_uses_lift_over_time(self, ccc, make_ctx):
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [FakePart("Limiter-1", "Limiter")])
        written = switch.attribute_values.written
        assert written["INPUT1"][0] == [pytest.approx(5.0)]    # 10 mm / 2 s
        assert written["INPUT2"][0] == [pytest.approx(2.5)]    # 10 mm / 4 s

    def test_ball_valve_uses_90_degrees_over_time(self, ccc, make_ctx):
        ctx = make_ctx("SV", self.TIMES + [("Max. valve angle", 90.0, None)])
        switch = self._run(ccc, ctx, [FakePart("Limiter-1", "Limiter")])
        written = switch.attribute_values.written
        assert written["INPUT1"][0] == [pytest.approx(45.0)]   # 90 deg / 2 s
        assert written["INPUT2"][0] == [pytest.approx(22.5)]   # 90 deg / 4 s

    def test_rate_is_written_without_a_time_unit(self, ccc, make_ctx):
        """The value is mm/s or deg/s now — keeping the seconds unit would be wrong."""
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [FakePart("Limiter-1", "Limiter")])
        _, units = switch.attribute_values.copy_calls[-1]
        assert units["INPUT1"] == "<nounit>"
        assert units["INPUT2"] == "<nounit>"

    def test_filter_only_template_keeps_the_raw_time(self, ccc, make_ctx):
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [FakePart("Filter-1", "FirstOrderFilter")])
        written = switch.attribute_values.written
        assert written["INPUT1"][0] == [pytest.approx(2.0)]
        assert written["INPUT2"][0] == [pytest.approx(4.0)]

    def test_filter_only_template_keeps_the_seconds_unit(self, ccc, make_ctx):
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [FakePart("Filter-1", "FirstOrderFilter")])
        _, units = switch.attribute_values.copy_calls[-1]
        assert units["INPUT1"] == "<s>"

    def test_detection_ignores_unconnected_filter_when_limiter_present(self, ccc, make_ctx):
        """
        Today's templates carry BOTH: a connected Limiter and an orphaned
        FirstOrderFilter. The Limiter must win.
        """
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [
            FakePart("Filter-1", "FirstOrderFilter"),
            FakePart("Limiter-1", "Limiter"),
        ])
        assert switch.attribute_values.written["INPUT1"][0] == [pytest.approx(5.0)]

    def test_part_is_renamed(self, ccc, make_ctx):
        ctx = make_ctx("SV", self.TIMES + [("Max. valve lift", 10.0, "mm")])
        switch = self._run(ccc, ctx, [FakePart("Limiter-1", "Limiter")])
        assert switch.part_name == "Switch_Open-Close"

    def test_missing_lift_writes_nothing_rather_than_mixed_values(self, ccc, make_ctx):
        """
        A half-converted write (one rate, one raw time) would be worse than
        no write at all, so a failed calculation must abort cleanly.
        """
        ctx = make_ctx("SV", self.TIMES)      # no lift, no angle
        switch = self._run(ccc, ctx, [FakePart("Limiter-1", "Limiter")])
        assert switch.attribute_values.copy_calls == []


class TestSignalGeneratorConstant:
    """
    The switch-valve ball-valve standalone (`2_SwitchValves/BV_StandAlone.gtm`)
    no longer has the opening-time tables: the valve is driven from a constant
    written straight into `NAMXYT`, which is a "Constant or Dependency
    Reference Object" and takes either an object name or a number. For an SV
    the constant is the fully open COMMAND (1 for NC, 0 for NO), because the Gain
    equation takes `open` as a fraction (WP-B B10); for a standalone BV it is
    the fully open command in percent (100 for NC, 0 for NO), which the Gain
    equation `=open/100*angle` turns into the stroke (owner, 2026-12-11).

    Both template styles report `SGNLTYPE = 'constant_or_reference'`, so the
    tables' presence is the discriminator - not that attribute.
    """

    def _run(self, ccc, ctx, objects=()):
        part = FakePart("SignalGenerator", "SignalGenerator")
        ctx.run.doc_gtm = FakeDoc([part], list(objects))
        ccc.process_signal_generator(
            "SignalGenerator", "SignalGenerator", "2297", ctx
        )
        return part.attribute_values.written

    def test_an_sv_gets_the_fully_open_command_not_the_angle(self, ccc, make_ctx):
        ctx = make_ctx("SV", [("Max. valve angle", 90.0, None),
                              ("Normally Open/Close", "NC", None)])
        assert self._run(ccc, ctx)["NAMXYT"][0] == [pytest.approx(1.0)]

    def test_a_non_ninety_stroke_does_not_change_the_sv_command(self, ccc, make_ctx):
        """The angle scales inside the Gain equation, not in the command."""
        ctx = make_ctx("SV", [("Max. valve angle", 60.0, None),
                              ("Normally Open/Close", "NC", None)])
        assert self._run(ccc, ctx)["NAMXYT"][0] == [pytest.approx(1.0)]

    def test_a_nc_ball_valve_gets_one_hundred_percent_not_the_angle(self, ccc, make_ctx):
        """The percentage equation maps 100 % to the full stroke (90 deg here)."""
        ctx = make_ctx("BV", [("Max. valve lift", 90.0, "deg"),
                              ("Normally Open/Close", "NC", None)])
        assert self._run(ccc, ctx)["NAMXYT"][0] == [pytest.approx(100.0)]

    def test_a_no_ball_valve_gets_zero_percent(self, ccc, make_ctx):
        """'=(100-open)/100*angle': open = 0 gives the full stroke."""
        ctx = make_ctx("BV", [("Max. valve lift", 90.0, "deg"),
                              ("Normally Open/Close", "NO", None)])
        assert self._run(ccc, ctx)["NAMXYT"][0] == [pytest.approx(0.0)]

    def test_a_non_ninety_stroke_does_not_change_the_bv_command(self, ccc, make_ctx):
        ctx = make_ctx("BV", [("Max. valve lift", 60.0, "deg"),
                              ("Normally Open/Close", "NC", None)])
        assert self._run(ccc, ctx)["NAMXYT"][0] == [pytest.approx(100.0)]

    def test_it_is_written_as_a_list(self, ccc, make_ctx):
        """`set_value()` treats every attribute as a vector."""
        ctx = make_ctx("SV", [("Max. valve angle", 90.0, None),
                              ("Normally Open/Close", "NC", None)])
        assert isinstance(self._run(ccc, ctx)["NAMXYT"][0], list)

    def test_no_table_name_is_written(self, ccc, make_ctx):
        """
        The tables are gone from that template, so naming one would point the
        signal at an object that does not exist.
        """
        ctx = make_ctx("SV", [("Max. valve angle", 90.0, None),
                              ("Normally Open/Close", "NC", None)])
        written = self._run(ccc, ctx)["NAMXYT"][0]
        assert "ValveOpeningTime" not in str(written)

    def test_a_template_that_still_has_tables_keeps_using_them(self, ccc, make_ctx):
        """
        Regression guard for the PV ball-valve and lift-based standalones: the
        same component type must still get the table name when the tables are
        there, so converting one template cannot break the others.
        """
        ctx = make_ctx("SV", [("Max. valve angle", 90.0, None),
                              ("Normally Open/Close", "NC", None)])
        written = self._run(ccc, ctx, objects=OPENING_TIME_TABLES)
        assert written["NAMXYT"][0] == "ValveOpeningTime-NC"

    def test_the_discriminator_sees_either_table(self, ccc):
        """Only one of the pair needs to be present for the table style."""
        for table in ("ValveOpeningTime-NC", "ValveOpeningTime-NO"):
            doc = FakeDoc([], [FakeObject("XYTable", table)])
            assert ccc.has_opening_time_tables(doc) is True

    def test_the_discriminator_ignores_other_objects(self, ccc):
        doc = FakeDoc([], [FakeObject("XYTable", "Cd-Table_values"),
                           FakeObject("FlowCoefficient", "Cd-Table")])
        assert ccc.has_opening_time_tables(doc) is False

    def test_non_valve_components_are_still_ignored(self, ccc, make_ctx):
        ctx = make_ctx("WD", [("Max. valve angle", 90.0, None)])
        assert self._run(ccc, ctx) == {}
