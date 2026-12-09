"""
Filters (`FT`) — the two supplier data shapes and the templates they select.

A filter sheet used to always carry a Δp/flow curve: `"Volume Flow"` against
`"Pressure Drop"`, fitted after simulation by `calculate_KVs_from_pressure_loss()`
and written to the `FT_Template-GTC.gtc` `FlowPDropTableRef` (`dp_Table`).

Suppliers now also deliver the other shape: `"Valve lift in fraction"` against
a Kv column. It comes from `FT_KV_Template-GTC.gtc` / `FT_KV_StandAlone.gtm`.

That template used to be a copy of the hand valve's, Cd pair and all. Since
2026-09-10 it is not: it carries a single `FlowPDropSimple` object named
`CD-Simple`, and the fully open Kv is written to its `VOLREF` — the flow at
which the object's reference pressure drop is measured, which for a Kv is
1 bar by definition. `DPREF` (1 bar) and `RHOREF` (1000 kg/m³) stay as the
template ships them.

The point of the move is `VREFDIA`. `FlowCoefficient` weighs the Kv against a
valve reference diameter, so a Kv the bore could never pass has no consistent
solution — Landefeld's hand valves came back at 5767 %. `FlowPDropSimple` has
no reference diameter at all: it derives the orifice area from `VOLREF` alone.

A filter has no lift, so the curve collapses to that one number. Hand valves
followed onto the same object later the same day (see test_hand_valve.py), so
`is_kv_driven()` now covers both and the Cd/XYTable route has no users left.

Three decisions follow from the data shape, and all three come from one
detector (`sheet_has_kv_table()`) so they cannot disagree:

  * which templates to open        — `resolve_short_name()` -> "FT" | "FT_KV"
  * which object to write into     — `is_kv_driven()` inside
                                     process_pressure_loss_conn
  * which comparison to run        — `resolve_comparison()`, on the resolved
                                     template name

The component's identity stays `FT` throughout: files are `FT_<PDM>.gtc/.gtm`,
the results row says `FT`, and `"FT_KV"` only ever names a template pair — the
same identity-vs-template split PV/SV-as-ball-valve uses.

Sheet layouts here are the real ones: Ari `1990` and Herose `2065` (lift/Kv,
column headed `KV`) and Ari `003.037.0013` (Volume Flow / Pressure Drop).
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from conftest import FakeDoc, FakeObject, FakePart


PDM = "1990"

# Ari 1990: shut, and fully open at 49.5 m³/h.
KV_POINTS = ((0.0, 0.0), (1.0, 49.5))

# ctx.units deliberately KNOWS "m^3/h" — the unit the Kv column declares — so
# the no-unit assertions below can actually fail if the Cd-table branch stops
# stripping units.
UNITS = {"No Unit": "<nounit>", "mm": "<mm>", "s": "<s>",
         "m^3/h": "<m3h>", "mbar": "<mbar>", "bar": "<bar>"}


# ======================================================================
# The two supplier sheet shapes
# ======================================================================

def build_kv_filter_df(kv_header="KV",
                       points=KV_POINTS,
                       reference_diameter=50,
                       nennweite="DN50",
                       lift_header="Valve lift in fraction",
                       lift_unit="fraction",
                       kv_unit="m^3/h"):
    """
    A lift/Kv filter sheet, shaped like Ari `1990`: three columns, and the
    table block headed by the lift/Kv pair with a unit row under it.
    """
    rows = [
        ["General", None, None],
        ["PDM", PDM, None],
        ["Supplier", "ARI", None],
        ["Type", "Filter", None],
        [None, None, None],
        ["Geometric data", None, None],
        ["Nennweite", nennweite, None],
        ["Reference Diameter", reference_diameter, "mm"],
        [None, None, None],
        ["Calculation reference data", None, None],
        [lift_header, kv_header, None],
        [lift_unit, kv_unit, None],
    ]
    rows += [[lift, kv, None] for lift, kv in points]
    return pd.DataFrame(rows)


def build_classic_filter_df(points=((3.645971, 10.0), (16.640021, 200.7), (52.454199, 2000.0))):
    """A Δp/flow filter sheet, shaped like Ari `003.037.0013`."""
    rows = [
        ["General", None, None],
        ["PDM", "003.037.0013", None],
        ["Supplier", "ARI", None],
        [None, None, None],
        ["Geometric data", None, None],
        ["Nennweite", "DN40", None],
        ["Reference Diameter", 40, "mm"],
        [None, None, None],
        ["Calculation reference data", None, None],
        ["Volume Flow", "Pressure Drop", None],
        ["m^3/h", "mbar", None],
    ]
    rows += [[q, dp, None] for q, dp in points]
    return pd.DataFrame(rows)


# ======================================================================
# Fixtures / helpers
# ======================================================================

@pytest.fixture
def make_ft_ctx(mapping_xlsx):
    """ProcessingContext over a filter sheet; `kv=False` gives the Δp shape."""
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    def _make(kv=True, short_name="FT", **kwargs):
        df = build_kv_filter_df(**kwargs) if kv else build_classic_filter_df()
        return ProcessingContext(df=df, mapping_path=mapping_xlsx,
                                 short_name=short_name, units=UNITS,
                                 run=RunContext(units=UNITS))

    return _make


@pytest.fixture
def write_sheet(tmp_path):
    """`resolve_short_name()` reads the workbook itself, so it needs a file."""
    def _write(frame, name="FT_Supplier.xlsx", sheet=PDM):
        path = tmp_path / name
        frame.to_excel(path, sheet_name=sheet, index=False, header=False)
        return str(path)

    return _write


def run_pressure_loss(ccc, ctx, part_name="Template"):
    """
    Drive process_pressure_loss_conn() over a stand-in filter template that
    offers BOTH object routes, so the test can prove which one was taken.
    """
    part = FakePart(part_name, "PressureLossConn", {"PLOSSREF": ("dp_Table", None)})
    xytable = FakeObject("XYTable", "Cd-Table_values")
    flowcoeff = FakeObject("FlowCoefficient", "Cd-Table")
    simple = FakeObject("FlowPDropSimple", "CD-Simple")
    dp_table = FakeObject("FlowPDropTableRef", "dp_Table")

    ctx.run.units = UNITS
    ctx.run.doc_gtc = FakeDoc([part], [xytable, flowcoeff, simple, dp_table])

    result = ccc.process_pressure_loss_conn(part_name, "PressureLossConn", PDM, ctx)

    return SimpleNamespace(result=result, part=part, xytable=xytable,
                           flowcoeff=flowcoeff, simple=simple,
                           dp_table=dp_table,
                           lookups=ctx.run.doc_gtc.objects.lookups)


# ======================================================================
# sheet_has_kv_table() — the one detector
# ======================================================================

class TestDataShapeDetection:

    @pytest.mark.parametrize("kv_header", ["KV", "Kv"])
    def test_lift_kv_sheet_is_detected(self, ccc, kv_header):
        """
        Filter sheets spell it `KV`, hand-valve sheets `Kv`, and the lookup is
        case-sensitive — so both spellings have to be accepted.
        """
        assert ccc.sheet_has_kv_table(build_kv_filter_df(kv_header=kv_header)) is True

    def test_delta_p_sheet_is_not_detected(self, ccc):
        assert ccc.sheet_has_kv_table(build_classic_filter_df()) is False

    def test_a_third_spelling_is_not_guessed(self, ccc):
        """
        Guard: detection is not "anything that isn't Volume Flow". An unknown
        Kv spelling leaves the sheet on the Δp route, where it will fail
        loudly on the missing columns instead of quietly writing half a table.
        """
        assert ccc.sheet_has_kv_table(build_kv_filter_df(kv_header="Kvs")) is False

    def test_lift_column_alone_is_not_enough(self, ccc):
        df = build_kv_filter_df()
        df.iloc[10, 1] = None                      # drop the KV header
        assert ccc.sheet_has_kv_table(df) is False

    def test_kv_column_alone_is_not_enough(self, ccc):
        df = build_kv_filter_df()
        df.iloc[10, 0] = "Something else"          # drop the lift header
        assert ccc.sheet_has_kv_table(df) is False

    def test_empty_table_is_not_detected(self, ccc):
        """A header pair with no rows under it is not a characteristic."""
        assert ccc.sheet_has_kv_table(build_kv_filter_df(points=())) is False


class TestWriteRouteSelection:
    """
    Which object each component's characteristic goes into. One predicate
    since 2026-09-10, when the hand valve's template followed the filter's
    onto `FlowPDropSimple` and the Cd/XYTable route lost its last user.
    """

    def test_a_kv_filter_is_kv_driven(self, ccc, make_ft_ctx):
        assert ccc.is_kv_driven(make_ft_ctx(kv=True)) is True

    def test_a_delta_p_filter_is_not(self, ccc, make_ft_ctx):
        assert ccc.is_kv_driven(make_ft_ctx(kv=False)) is False

    @pytest.mark.parametrize("kv", [True, False])
    def test_a_hand_valve_always_is(self, ccc, make_ft_ctx, kv):
        """
        `H` needs no detection - its template has only the one object, and its
        sheet always carries a Kv table.
        """
        assert ccc.is_kv_driven(make_ft_ctx(kv=kv, short_name="H")) is True

    @pytest.mark.parametrize("short_name", ["F", "WD", "CV", "PV"])
    def test_other_components_stay_on_the_delta_p_route(
            self, ccc, make_ft_ctx, short_name):
        """
        Scope is deliberate: only `H` and `FT` have Kv templates. A sensor
        sheet that happened to carry a lift/Kv table must not be re-routed
        onto an object its template does not contain.
        """
        assert ccc.is_kv_driven(make_ft_ctx(kv=True, short_name=short_name)) is False


# ======================================================================
# Template routing
# ======================================================================

class TestTemplateRouting:

    def test_kv_sheet_selects_the_ft_kv_templates(self, ccc, write_sheet):
        book = write_sheet(build_kv_filter_df())
        assert ccc.resolve_short_name(book, PDM, "FT") == "FT_KV"

    def test_delta_p_sheet_stays_on_ft(self, ccc, write_sheet):
        book = write_sheet(build_classic_filter_df())
        assert ccc.resolve_short_name(book, PDM, "FT") == "FT"

    def test_routing_agrees_with_the_write_decision(self, ccc, write_sheet, make_ft_ctx):
        """
        The two reads that must never diverge: one from the workbook (before a
        ctx exists), one from ctx.df during part processing.
        """
        book = write_sheet(build_kv_filter_df())
        assert ccc.resolve_short_name(book, PDM, "FT") == "FT_KV"
        assert ccc.is_kv_driven(make_ft_ctx(kv=True)) is True

    def test_other_component_types_are_untouched(self, ccc, write_sheet):
        """A kv-shaped sheet must not re-route a non-filter component type."""
        book = write_sheet(build_kv_filter_df())
        for short_name in ("H", "CV", "F", "WD", "BV"):
            assert ccc.resolve_short_name(book, PDM, short_name) == short_name

    def test_ft_kv_names_the_expected_template_files(self, ccc, tmp_path):
        """
        `find_templates()` builds file names from the resolved name, so this
        pins the pair that has to exist on disk in `05_Filter`.
        """
        (tmp_path / "FT_KV_Template-GTC.gtc").write_text("")
        (tmp_path / "FT_KV_StandAlone.gtm").write_text("")
        from component_creation.core.run_context import RunContext
        run = RunContext(root=str(tmp_path))

        gtc, gtm = ccc.find_templates(run, "FT_KV")
        assert gtc.endswith("FT_KV_Template-GTC.gtc")
        assert gtm.endswith("FT_KV_StandAlone.gtm")


# ======================================================================
# What gets written
# ======================================================================

class TestKvFilterWrite:

    def test_the_fully_open_kv_goes_to_volref(self, ccc, make_ft_ctx):
        value, unit = run_pressure_loss(
            ccc, make_ft_ctx(kv=True)).simple.attribute_values.written["VOLREF"]

        assert value == [49.5]
        assert unit == UNITS["m^3/h"]

    def test_the_shut_row_is_not_the_one_written(self, ccc, make_ft_ctx):
        """
        The table runs shut -> fully open. Taking the first row would write a
        Kv of 0, and FlowPDropSimple would size an orifice of zero area.
        """
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))
        assert run.simple.attribute_values.written["VOLREF"][0] != [0.0]

    @pytest.mark.parametrize("kv_header", ["KV", "Kv"])
    def test_either_kv_spelling_reaches_volref(self, ccc, make_ft_ctx, kv_header):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True, kv_header=kv_header))
        assert run.simple.attribute_values.written["VOLREF"][0] == [49.5]

    def test_no_reference_diameter_is_written(self, ccc, make_ft_ctx):
        """
        `FlowPDropSimple` has no `VREFDIA`. The stand-in template still offers
        a `FlowCoefficient`, so a filter that fell back to the Cd path would
        write one here - which is exactly the state this move gets away from.
        """
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))

        assert run.flowcoeff.attribute_values.written == {}
        assert "VREFDIA" not in run.simple.attribute_values.written

    def test_the_reference_drop_and_density_are_left_to_the_template(
            self, ccc, make_ft_ctx):
        """
        For a Kv they are always 1 bar and 1000 kg/m3, so the template owns
        them - writing them per component would only add a way to disagree
        with `calculate_dp_deviation()`'s 1 bar target.
        """
        written = run_pressure_loss(
            ccc, make_ft_ctx(kv=True)).simple.attribute_values.written

        assert "DPREF" not in written
        assert "RHOREF" not in written

    def test_the_xytable_is_left_alone(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))

        assert run.xytable.attribute_values.written == {}
        assert not any(kind == "XYTable" for kind, _ in run.lookups)

    def test_the_delta_p_table_is_left_alone(self, ccc, make_ft_ctx):
        """
        The FT_KV template has no `dp_Table` at all; writing one would mean the
        component had been built from the wrong template pair.
        """
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))

        assert run.dp_table.attribute_values.written == {}
        assert not any(kind == "FlowPDropTableRef" for kind, _ in run.lookups)

    def test_the_kv_column_keeps_its_unit(self, ccc, make_ft_ctx):
        """
        The blanket no-unit rule is `H`-only since 2026-09-10. A KV filter's
        mapped values keep the sheet's units.
        """
        _, units = ccc.call_variable_mapping(make_ft_ctx(kv=True), ["ValveFlowRate"])
        assert units["USER2"] == UNITS["m^3/h"]

    def test_pipe_diameters_keep_millimetres(self, ccc, make_ft_ctx):
        """
        Same rule, the consequence that reaches the geometry: `MappingFilter`
        maps the pipes to "Reference Diameter", and those used to arrive as
        bare numbers because the Cd-table rule stripped the `mm`.
        """
        _, units = ccc.call_variable_mapping(make_ft_ctx(kv=True), ["PipeInletDia"])
        assert units["D1"] == UNITS["mm"]

    def test_ploss_data_carries_the_written_kv(self, ccc, make_ft_ctx):
        """
        Under the name it was written as, because process_boundary_flow() reads
        it back to impose the same number on the standalone's inlet.
        """
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))
        assert run.result == {"VOLREF": [49.5]}

    def test_the_imposed_flow_is_the_value_that_was_written(self, ccc, make_ft_ctx):
        """
        The invariant that makes the comparison mean anything: `VOLREF` is the
        flow at which the object promises 1 bar, so the inlet has to impose
        that exact flow. One resolver, one value.
        """
        ctx = make_ft_ctx(kv=True)
        run = run_pressure_loss(ccc, ctx)

        ctx.ploss_data = run.result
        inlet = FakePart("Inlet", "Inlet")
        ctx.run.doc_gtm = FakeDoc([inlet], [])
        ccc.process_boundary_flow("Inlet", "Inlet", PDM, ctx)

        assert (inlet.attribute_values.written["FLOW"]
                == run.simple.attribute_values.written["VOLREF"])

    def test_a_missing_object_is_reported_not_written_elsewhere(
            self, ccc, make_ft_ctx, capsys):
        """
        A template that moved on without the code must fail loudly, not fall
        through to another object. The library listing is what makes that one
        log line diagnosable.
        """
        part = FakePart("Template", "PressureLossConn",
                        {"PLOSSREF": ("CD-Simple", None)})
        dp_table = FakeObject("FlowPDropTableRef", "dp_Table")

        ctx = make_ft_ctx(kv=True)
        ctx.run.doc_gtc = FakeDoc([part], [dp_table])

        result = ccc.process_pressure_loss_conn(
            "Template", "PressureLossConn", PDM, ctx)

        assert result is None
        assert dp_table.attribute_values.written == {}
        assert "FlowPDropTableRef:dp_Table" in capsys.readouterr().out

    def test_a_multi_point_curve_warns_that_it_is_collapsed(
            self, ccc, make_ft_ctx, capsys):
        """
        FlowPDropSimple is a single operating point. Every filter sheet today
        is two rows, but one that grows a real curve should not lose it in
        silence.
        """
        ctx = make_ft_ctx(kv=True, points=((0.0, 0.0), (0.5, 30.0), (1.0, 49.5)))
        run = run_pressure_loss(ccc, ctx)

        assert run.simple.attribute_values.written["VOLREF"][0] == [49.5]
        assert "single point" in capsys.readouterr().out

    @pytest.mark.parametrize("part_name", ["Template", PDM])
    def test_part_ends_up_named_after_the_pdm(self, ccc, make_ft_ctx, part_name):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True), part_name=part_name)
        assert run.part.part_name == PDM


class TestClassicFilterWriteUnchanged:
    """Regression guard: the Δp/flow route must be exactly as it was."""

    def test_flow_and_pressure_drop_go_to_the_dp_table(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=False))
        written = run.dp_table.attribute_values.written

        assert written["FLOWF_VFR"][0][0] == pytest.approx(3.645971)
        assert written["DPRP"][0][0] == pytest.approx(10.0)
        assert written["flowtype"][0] == "Volume_Flow_Rate"

    def test_no_kv_object_is_touched(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=False))

        assert run.xytable.attribute_values.written == {}
        assert run.flowcoeff.attribute_values.written == {}
        assert run.simple.attribute_values.written == {}

    def test_delta_p_columns_keep_their_units(self, ccc, make_ft_ctx):
        """The Cd-table no-unit rule must not leak onto the Δp route."""
        _, units = ccc.call_variable_mapping(make_ft_ctx(kv=False), ["FlowRateFilter"])
        assert units["FLOWF_VFR"] == UNITS["m^3/h"]
        assert units["DPRP"] == UNITS["mbar"]


# ======================================================================
# resolve_comparison()
# ======================================================================

class TestComparisonDispatch:
    """
    A filter has two comparisons, and its identity (`FT`) cannot tell them
    apart. The signal is `short_name_resolved` - what `resolve_short_name()`
    already decided when it picked the templates, so the comparison cannot
    disagree with what was built.

    It used to be inferred from a `USER2` key in `ploss_data`, which was
    whatever the Cd XYTable write happened to return. That indirection broke
    the moment the FT_KV write stopped producing that key (2026-09-10).
    """

    def test_kv_filter_is_checked_on_its_pressure_drop(self, ccc):
        """
        Its Kv is imposed as the standalone's inlet flow and the drop it
        produces is measured against 1 bar.
        """
        chosen = ccc.resolve_comparison("FT", {"VOLREF": [49.5]},
                                        short_name_resolved="FT_KV")
        assert chosen is ccc.calculate_dp_deviation

    def test_a_classic_filter_is_still_fitted(self, ccc):
        """The dp/flow sheet has no Kv to impose, so it keeps the regression."""
        chosen = ccc.resolve_comparison("FT", {"FLOWF_VFR": [1.0], "DPRP": [10.0]},
                                        short_name_resolved="FT")
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    def test_a_classic_filter_is_not_swayed_by_its_data(self, ccc):
        """
        Guard: the routing must come from the resolved template, not from what
        the write returned. A classic filter carrying a stray `VOLREF` still
        gets fitted.
        """
        chosen = ccc.resolve_comparison("FT", {"VOLREF": [49.5]},
                                        short_name_resolved="FT")
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    @pytest.mark.parametrize("ploss", [None, {}])
    def test_a_kv_filter_with_nothing_written_is_unverified(self, ccc, ploss):
        """
        No `ploss_data` means nothing reached `VOLREF`, so no Kv was imposed
        and there is nothing to compare. It must NOT fall through to the
        dp/flow fit: the sheet has no `Volume Flow` / `Pressure Drop` columns
        for it to read, and the fit would report against an empty table.
        """
        assert ccc.resolve_comparison("FT", ploss,
                                      short_name_resolved="FT_KV") is None

    @pytest.mark.parametrize("ploss", [None, {}])
    def test_a_classic_filter_without_ploss_data_still_falls_back(self, ccc, ploss):
        """
        Unchanged for the dp/flow route: the fit is the documented default for
        `FT` and reports NOT VERIFIED on its own guards.
        """
        chosen = ccc.resolve_comparison("FT", ploss, short_name_resolved="FT")
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    def test_an_unresolved_filter_falls_back_to_the_fit(self, ccc):
        """
        `short_name_resolved` defaults to None for callers that do not pass it
        - the `FT` default stands rather than raising.
        """
        chosen = ccc.resolve_comparison("FT", {"FLOWF_VFR": [1.0]})
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    @pytest.mark.parametrize("short_name, expected", [
        ("H", "calculate_dp_deviation"),      # hand valves moved to the dp check 2026-09
        ("BV", "calculate_KVs_Value"),
        ("PV", "calculate_KVs_Value"),
        ("SV", "calculate_KVs_Value"),
        ("CV", "calculate_KVs_from_pressure_loss"),
        ("F", "calculate_KVs_from_pressure_loss"),
    ])
    def test_every_other_component_is_unaffected(self, ccc, short_name, expected):
        chosen = ccc.resolve_comparison(short_name, {"USER2": [0.0, 1.0]})
        assert chosen is getattr(ccc, expected)

    def test_a_ball_valve_template_does_not_reroute_its_component(self, ccc):
        """
        `short_name_resolved` is "BV" for a PV/SV realized as a ball valve.
        That is a template choice only; the comparison follows the component's
        own identity.
        """
        chosen = ccc.resolve_comparison("PV", {"USER2": [0.0, 1.0]},
                                        short_name_resolved="BV")
        assert chosen is ccc.calculate_KVs_Value

    def test_unknown_component_returns_none(self, ccc):
        """
        `process_glx_file()` prints "Missing function" on None - it must not
        raise here, or the WD/RV gap becomes an exception at a new place.
        """
        assert ccc.resolve_comparison("WD", None) is None
