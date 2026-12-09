"""
PV/SV realized as a ball valve — the angle sheet and the Cd table.

A ball valve has no lift: the stroke is an ANGLE, and a supplier sheet says so
in two places at once — `"Max. valve lift"` becomes `"Max. valve angle"` in the
geometry block, and the Cd table's abscissa column is the angle rather than the
lift. The toolbox understood the first substitution (it is what routes a PV/SV
onto the BV template) but not the second: `MappingValve` named only
`"Valve Lift"` for `THETA`, so an angle-labelled table lost its breakpoints
while its Cd values were still written — a Cd curve pinned to the template's
default angles, reported as one `[ERROR] TABLE not found` line.

Fixed 2026-09 in the mapping workbook rather than in code: the
`ValveAngleCoefficient` row now lists BOTH labels against the same GT key
(`"Valve Lift,Valve angle,Forward CD,Reverse CD"` → `"THETA,THETA,CD11,CD22"`).
That works because `call_variable_mapping()` zips the two comma lists pairwise
and skips a pair whose Excel label is not in the sheet, so whichever spelling
is present fills `THETA`.

Which means the mechanism these tests protect is `call_variable_mapping()`'s
skip-and-continue behaviour. The mapping row is data (`VariableMapping.xlsx`
is not in git and the hermetic suite cannot see it) — but if that behaviour
ever changed to abort on a missing label, or to refuse to reuse a GT key, the
row would silently stop working. The fixture in conftest mirrors the real row.

Sheet layouts here are the real ones: SV `2297` (Gemüe, angle-labelled) and
PV `007.001.0156` (Norgren, lift-labelled but holding degrees).
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from conftest import FakeDoc, FakePart


PDM = "2297"

# Gemüe SV 2297: shut, and fully open at 90° with Cd 1.8525.
ANGLE_POINTS = ((0.0, 0.0), (90.0, 1.8525027081421936))

UNITS = {"No Unit": "<nounit>", "mm": "<mm>", "s": "<s>",
         "m^3/h": "<m3h>", "bar": "<bar>"}


# ======================================================================
# Supplier sheet
# ======================================================================

def build_ball_valve_df(table_header="Valve angle",
                        table_header_unit="°",
                        points=ANGLE_POINTS,
                        max_angle=90,
                        angle_unit="°",
                        reference_diameter=45,
                        no_nc="NC",
                        opening=0.8,
                        closing=0.8,
                        nennweite="DN10",
                        kv=150):
    """
    A PV/SV sheet for a valve realized as a ball valve.

    Defaults reproduce SV 2297: `"Max. valve angle"` in the geometry block and
    an angle-labelled Cd table. Pass `table_header="Valve Lift"` /
    `table_header_unit="-"` for the older Norgren spelling, which holds the
    same degrees under the lift label.
    """
    rows = [
        ["General", None, None, None, None],
        ["PDM", PDM, None, None, None],
        ["Supplier", "Gemue", None, None, None],
        ["Valve Type", "SV", None, None, None],
        [None, None, None, None, None],
        ["Geometric data", None, None, None, None],
        ["Nennweite", nennweite, None, None, None],
        ["Curve shape", "linear", None, None, None],
        ["Normally Open/Close", no_nc, None, None, None],
        ["Reference Diameter", reference_diameter, "mm", None, None],
        [None, None, None, None, None],
        ["Dynamic Behaviour", None, None, None, None],
        ["Opening Time", opening, "s", None, None],
        ["Closing Time", closing, "s", None, None],
        [None, None, None, None, None],
        ["Calculation reference data", None, None, None, None],
        [table_header, "L/D", "Forward CD", "Reverse CD", "Kv"],
        [table_header_unit, "-", "-", "-", "m^3/h"],
    ]
    # L/D is left empty on both real sheets; Kv only matters to the comparison.
    rows += [[angle, None, cd, cd, kv if angle else 0] for angle, cd in points]

    if max_angle is not None:
        # `max_angle=None` omits the row entirely, which is the genuine
        # standalone BV shape: those sheets record the stroke under
        # "Max. valve lift" and resolve no ValveAngle at all.
        rows.insert(9, ["Max. valve angle", max_angle, angle_unit, None, None])

    return pd.DataFrame(rows)


def build_lift_valve_df():
    """A conventional lift-based SV sheet — no angle anywhere."""
    return pd.DataFrame([
        ["General", None, None, None, None],
        ["PDM", PDM, None, None, None],
        ["Geometric data", None, None, None, None],
        ["Nennweite", "DN10", None, None, None],
        ["Normally Open/Close", "NC", None, None, None],
        ["Max. valve lift", 10, "mm", None, None],
        ["Reference Diameter", 10, "mm", None, None],
        ["Opening Time", 0.8, "s", None, None],
        ["Closing Time", 0.8, "s", None, None],
        [None, None, None, None, None],
        ["Calculation reference data", None, None, None, None],
        ["Valve Lift", "L/D", "Forward CD", "Reverse CD", "Kv"],
        ["fraction", "-", "-", "-", "m^3/h"],
        [0, 0, 0, 0, 0],
        [1, 1, 1.000351, 1.000351, 4],
    ])


# ======================================================================
# Fixtures
# ======================================================================

@pytest.fixture
def make_bv_ctx(mapping_xlsx):
    """Factory for a ProcessingContext over a ball-valve supplier sheet."""
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    def _make(short_name="SV", **kwargs):
        return ProcessingContext(
            df=build_ball_valve_df(**kwargs),
            mapping_path=mapping_xlsx,
            short_name=short_name,
            units=UNITS,
            run=RunContext(units=UNITS),
        )

    return _make


@pytest.fixture
def write_sheet(tmp_path):
    """
    Write a frame out as a workbook sheet named after the PDM.

    `resolve_short_name()` re-reads the workbook itself (it runs before any
    ProcessingContext exists), so template-routing tests need a real file.
    """
    def _write(frame, name="Supplier.xlsx"):
        path = tmp_path / name
        frame.to_excel(path, sheet_name=PDM, index=False, header=False)
        return str(path)

    return _write


def run_process_ball_valve(ccc, ctx, part_name="Template"):
    part = FakePart(part_name, "BallValve")
    ctx.run.units = UNITS
    ctx.run.doc_gtc = FakeDoc([part])
    ccc.process_ball_valve(part_name, "BallValve", PDM, ctx)
    return SimpleNamespace(part=part, written=part.attribute_values.written,
                           calls=part.attribute_values.copy_calls)


# ======================================================================
# An angle in the geometry block routes to the BV template
# ======================================================================

class TestAngleSheetRoutesToTheBallValveTemplate:

    @pytest.mark.parametrize("short_name", ["SV", "PV"])
    def test_populated_angle_selects_the_bv_template(
            self, ccc, write_sheet, short_name):
        book = write_sheet(build_ball_valve_df())
        assert ccc.resolve_short_name(book, PDM, short_name) == "BV"

    def test_a_lift_sheet_is_left_alone(self, ccc, write_sheet):
        """Guard: the routing must key on the angle, not on being a valve."""
        book = write_sheet(build_lift_valve_df())
        assert ccc.resolve_short_name(book, PDM, "SV") == "SV"

    def test_behaviour_detection_agrees_with_the_routing(self, ccc, make_bv_ctx):
        """
        Two independent reads of the same row: `resolve_short_name()` reads the
        workbook directly, `is_ball_valve_component()` goes through the mapping.
        They have to agree or a BV template gets lift-based part values.
        """
        assert ccc.is_ball_valve_component(make_bv_ctx()) is True

    def test_sv_gets_the_fractional_angle_equation(self, ccc, make_bv_ctx):
        """
        Cross-check on a realistic sheet: an SV's `open` is a 0-1 fraction, so
        NC is `=open*90` — not the PV percentage form. (The full realization ×
        NO/NC matrix lives in test_valve_logic.py.)
        """
        part = FakePart("Gain", "MathEquation")
        ctx = make_bv_ctx()
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)
        assert part.attribute_values.written["EQUATION"][0] == "=open*90"


# ======================================================================
# The Cd table accepts either spelling of its abscissa
# ======================================================================

class TestCdTableAbscissaLabel:

    @pytest.mark.parametrize("header, header_unit", [
        ("Valve angle", "°"),      # SV 2297 and every angle sheet from now on
        ("Valve Lift", "-"),       # Norgren PV 007.001.0156, degrees under the old label
    ])
    def test_either_spelling_fills_theta(self, ccc, make_bv_ctx, header, header_unit):
        ctx = make_bv_ctx(table_header=header, table_header_unit=header_unit)
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveAngleCoefficient"])

        assert attributes["THETA"] == [0.0, 90.0]

    @pytest.mark.parametrize("header", ["Valve angle", "Valve Lift"])
    def test_cd_columns_stay_aligned_with_theta(self, ccc, make_bv_ctx, header):
        """
        THETA[i] and CD11[i] are one point of the curve. A shorter or missing
        THETA doesn't fail loudly — it silently re-indexes the whole Cd curve.
        """
        ctx = make_bv_ctx(table_header=header, table_header_unit="-",
                          points=((0.0, 0.0), (45.0, 0.9), (90.0, 1.85)))
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveAngleCoefficient"])

        assert attributes["THETA"] == [0.0, 45.0, 90.0]
        assert len(attributes["CD11"]) == len(attributes["THETA"])
        assert len(attributes["CD22"]) == len(attributes["THETA"])

    def test_degrees_are_passed_through_unscaled(self, ccc, make_bv_ctx):
        """The column holds degrees, not a 0-1 fraction; nothing rescales it."""
        attributes, _ = ccc.call_variable_mapping(
            make_bv_ctx(), ["ValveAngleCoefficient"])
        assert max(attributes["THETA"]) == 90.0

    def test_the_degree_symbol_is_tolerated_as_the_unit(self, ccc, make_bv_ctx):
        """
        `°` is not a name GT's unit table is expected to carry, so it falls back
        to No Unit with a warning rather than failing the lookup. THETA is
        written unitless either way — pinned so the fallback stays a fallback.
        """
        _, units = ccc.call_variable_mapping(
            make_bv_ctx(table_header_unit="°"), ["ValveAngleCoefficient"])
        assert units["THETA"] == UNITS["No Unit"]

    def test_an_unknown_spelling_yields_no_theta(self, ccc, make_bv_ctx):
        """
        Guard: the tests above are not passing because THETA appears no matter
        what. A third spelling is still unresolved — and that is the failure
        this whole fix is about.
        """
        ctx = make_bv_ctx(table_header="Valve position", table_header_unit="-")
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveAngleCoefficient"])

        assert "THETA" not in attributes

    def test_a_missed_label_does_not_block_the_other_columns(
            self, ccc, make_bv_ctx):
        """
        The mechanism the mapping row depends on: an Excel label that is not in
        the sheet is skipped, and the remaining label→key pairs are still
        processed. Turn that `continue` into a `break` and the alias row stops
        working.
        """
        ctx = make_bv_ctx(table_header="Valve position", table_header_unit="-")
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveAngleCoefficient"])

        assert attributes["CD11"] == [0.0, pytest.approx(1.8525027081421936)]
        assert attributes["CD22"] == [0.0, pytest.approx(1.8525027081421936)]

    def test_one_gt_key_may_be_named_by_several_labels(self, ccc, make_bv_ctx):
        """
        Documented, not desired: nothing stops two labels from targeting one GT
        key, and if a sheet ever carried BOTH headers the later pair would win.
        No real sheet does — but the alias row is only safe while that stays
        true, so it is stated here rather than assumed.
        """
        ctx = make_bv_ctx()
        ctx.df.loc[len(ctx.df)] = ["Valve Lift", None, None, None, None]
        ctx.df.loc[len(ctx.df)] = ["-", None, None, None, None]
        ctx.df.loc[len(ctx.df)] = [42.0, None, None, None, None]

        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveAngleCoefficient"])
        assert attributes["THETA"] == [0.0, 90.0]     # "Valve angle" came last


# ======================================================================
# process_ball_valve() — what reaches the part
# ======================================================================

class TestProcessBallValveWrites:

    def test_angle_and_reference_diameter(self, ccc, make_bv_ctx):
        run = run_process_ball_valve(ccc, make_bv_ctx())

        assert run.written["THRANG"][0] == [90]
        assert run.written["DIA"][0] == [45]
        assert run.written["DIA"][1] == UNITS["mm"]

    def test_cd_table_reaches_the_part(self, ccc, make_bv_ctx):
        run = run_process_ball_valve(ccc, make_bv_ctx())

        assert run.written["THETA"][0] == [0.0, 90.0]
        assert run.written["CD11"][0] == [0.0, pytest.approx(1.8525027081421936)]
        assert run.written["CD22"][0] == [0.0, pytest.approx(1.8525027081421936)]

    def test_basics_and_table_are_written_separately(self, ccc, make_bv_ctx):
        """
        Two `copy_values()` calls, so a missing Cd table cannot cost the angle
        and diameter (and vice versa).
        """
        run = run_process_ball_valve(ccc, make_bv_ctx())
        assert len(run.calls) == 2

    def test_missing_cd_table_still_writes_the_basics(self, ccc, make_bv_ctx):
        ctx = make_bv_ctx(table_header="Valve position", table_header_unit="-")
        run = run_process_ball_valve(ccc, ctx)

        assert run.written["THRANG"][0] == [90]
        assert "THETA" not in run.written

    @pytest.mark.parametrize("part_name", ["Template", PDM])
    def test_part_ends_up_named_after_the_pdm(self, ccc, make_bv_ctx, part_name):
        """
        `calculate_KVs_Value()` looks the simulated part up as `f"{PDM}!{PDM}"`,
        so a part left called `Template` reports NOT VERIFIED however good the
        model is.
        """
        run = run_process_ball_valve(ccc, make_bv_ctx(), part_name=part_name)
        assert run.part.part_name == PDM


# ======================================================================
# The Gain equation takes its full stroke from the sheet
# ======================================================================

class TestFullStrokeAngleComesFromTheSheet:
    """
    Added 2026-09. The four ball-valve equations used to end in a literal `90`
    while `process_ball_valve()` wrote the sheet's own `"Max. valve angle"` to
    `THRANG` — so a valve with, say, a 60° stroke was commanded a third past
    its own travel. Both now read the same row.
    """

    @pytest.mark.parametrize("short_name, no_nc, expected", [
        ("SV", "NC", "=open*60"),
        ("SV", "NO", "=(1-open)*60"),
        ("PV", "NC", "=open/100*60"),
        ("PV", "NO", "=(100-open)/100*60"),
    ])
    def test_equation_uses_the_sheets_angle(
            self, ccc, make_bv_ctx, short_name, no_nc, expected):
        ctx = make_bv_ctx(short_name=short_name, max_angle=60, no_nc=no_nc)
        part = FakePart("Gain", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)

        assert part.attribute_values.written["EQUATION"][0] == expected

    def test_ninety_degrees_still_reads_as_before(self, ccc, make_bv_ctx):
        """
        Every sheet in the database today is 90°, so the change must be a no-op
        for all of them — including the formatting: `=open*90`, not `=open*90.0`.
        """
        ctx = make_bv_ctx(max_angle=90)
        part = FakePart("Gain", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)

        assert part.attribute_values.written["EQUATION"][0] == "=open*90"

    def test_a_fractional_angle_survives(self, ccc, make_bv_ctx):
        ctx = make_bv_ctx(max_angle=60.5)
        part = FakePart("Gain", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)

        assert part.attribute_values.written["EQUATION"][0] == "=open*60.5"

    def test_equation_and_thrang_agree(self, ccc, make_bv_ctx):
        """
        The point of the change: the angle in the equation is the same number
        that reaches the BallValve part, from one row of the sheet.
        """
        ctx = make_bv_ctx(max_angle=60)
        run = run_process_ball_valve(ccc, ctx)

        part = FakePart("Gain", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)

        assert run.written["THRANG"][0] == [60]
        assert part.attribute_values.written["EQUATION"][0].endswith("*60")

    def test_genuine_bv_without_an_angle_row_falls_back_to_ninety(
            self, ccc, make_bv_ctx):
        """
        A standalone `BV` sheet records its stroke as `"Max. valve lift"` in
        degrees, so `ValveAngle` resolves to nothing. 90 is what every such
        sheet in the database holds, and it is what those components were
        generated with before this change.
        """
        ctx = make_bv_ctx(short_name="BV", max_angle=None)
        assert ccc.resolve_ball_valve_angle(ctx) == 90.0

    @pytest.mark.parametrize("garbage", ["n/a", "", "ninety"])
    def test_an_unusable_angle_falls_back_rather_than_crashing(
            self, ccc, make_bv_ctx, garbage):
        ctx = make_bv_ctx(max_angle=garbage)
        assert ccc.resolve_ball_valve_angle(ctx) == 90.0


class TestSwitchTravelRateUsesTheSameAngle:
    """
    `process_switch()` converts the opening/closing times into a travel RATE
    (full stroke / time) when a `Limiter` is connected. Its ball-valve stroke
    was a literal `90` too — so once the `Gain` equation started reading the
    sheet, a non-90° valve got a rate assuming more travel than it is ever
    commanded to move, and would have reported reaching full open sooner than
    it does. Both now take the stroke from the same row.
    """

    def _run(self, ccc, ctx):
        switch = FakePart("Switch-1", "Switch")
        ctx.run.doc_gtc = FakeDoc([switch, FakePart("Limiter-1", "Limiter")])
        ccc.process_switch("Switch-1", "Switch", PDM, ctx)
        return switch.attribute_values.written

    def test_rate_uses_the_sheets_angle(self, ccc, make_bv_ctx):
        written = self._run(ccc, make_bv_ctx(max_angle=60, opening=0.8, closing=0.8))

        assert written["INPUT1"][0] == [pytest.approx(75.0)]     # 60° / 0.8 s
        assert written["INPUT2"][0] == [pytest.approx(75.0)]

    def test_ninety_degrees_is_unchanged(self, ccc, make_bv_ctx):
        """Every sheet in the database is 90°, so nothing may move for them."""
        written = self._run(ccc, make_bv_ctx(max_angle=90, opening=0.8, closing=0.8))
        assert written["INPUT1"][0] == [pytest.approx(112.5)]    # 90° / 0.8 s

    def test_opening_and_closing_scale_independently(self, ccc, make_bv_ctx):
        written = self._run(ccc, make_bv_ctx(max_angle=60, opening=0.5, closing=2.0))

        assert written["INPUT1"][0] == [pytest.approx(120.0)]    # 60 / 0.5
        assert written["INPUT2"][0] == [pytest.approx(30.0)]     # 60 / 2.0

    def test_rate_and_equation_agree_on_the_stroke(self, ccc, make_bv_ctx):
        """
        The reason this had to change with the Gain equation: a rate built on
        90° while the command tops out at 60° describes a valve that does not
        exist.
        """
        ctx = make_bv_ctx(max_angle=60, opening=1.0, closing=1.0)

        written = self._run(ccc, ctx)
        gain = FakePart("Gain", "MathEquation")
        ctx.run.doc_gtc = FakeDoc([gain])
        ccc.process_math_equation("Gain", "MathEquation", PDM, ctx)

        assert written["INPUT1"][0] == [pytest.approx(60.0)]     # 60° in 1 s
        assert gain.attribute_values.written["EQUATION"][0] == "=open*60"

    def test_rate_is_still_written_without_a_time_unit(self, ccc, make_bv_ctx):
        """The value is °/s — keeping the seconds unit would still be wrong."""
        ctx = make_bv_ctx(max_angle=60)
        switch = FakePart("Switch-1", "Switch")
        ctx.run.doc_gtc = FakeDoc([switch, FakePart("Limiter-1", "Limiter")])
        ccc.process_switch("Switch-1", "Switch", PDM, ctx)

        _, units = switch.attribute_values.copy_calls[-1]
        assert units["INPUT1"] == UNITS["No Unit"]

    def test_lift_valves_are_untouched(self, ccc, make_ctx):
        """
        Guard: the angle only applies to the ball-valve branch. A lift valve
        still divides its max lift by the time.
        """
        ctx = make_ctx("SV", [("Opening Time", 2.0, "s"), ("Closing Time", 4.0, "s"),
                              ("Max. valve lift", 10.0, "mm")])
        written = self._run(ccc, ctx)

        assert written["INPUT1"][0] == [pytest.approx(5.0)]      # 10 mm / 2 s

