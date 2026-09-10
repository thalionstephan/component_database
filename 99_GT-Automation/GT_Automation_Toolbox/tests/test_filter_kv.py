"""
Filters (`FT`) — the two supplier data shapes and the templates they select.

A filter sheet used to always carry a Δp/flow curve: `"Volume Flow"` against
`"Pressure Drop"`, fitted after simulation by `calculate_KVs_from_pressure_loss()`
and written to the `FT_Template-GTC.gtc` `FlowPDropTableRef` (`dp_Table`).

Suppliers now also deliver the other shape: `"Valve lift in fraction"` against
a Kv column. That is the hand-valve shape, and it is built the hand-valve way —
from `FT_KV_Template-GTC.gtc` / `FT_KV_StandAlone.gtm`, whose object library
carries the same `Cd-Table` (FlowCoefficient) + `Cd-Table_values` (XYTable)
pair as `H_Template-GTC.gtc`, and verified by comparing flow at Δp = 1 bar
straight against the last Kv.

Three decisions follow from the data shape, and all three come from one
detector (`sheet_has_kv_table()`) so they cannot disagree:

  * which templates to open        — `resolve_short_name()` -> "FT" | "FT_KV"
  * which object to write into     — `uses_cd_table()` inside process_pressure_loss_conn
  * which comparison to run        — `resolve_comparison()`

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

    def _make(kv=True, short_name="FT", **kwargs):
        df = build_kv_filter_df(**kwargs) if kv else build_classic_filter_df()
        return ProcessingContext(df=df, mapping_path=mapping_xlsx,
                                 short_name=short_name, units=UNITS)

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
    dp_table = FakeObject("FlowPDropTableRef", "dp_Table")

    ccc.UNITS = UNITS
    ccc.doc_gtc = FakeDoc([part], [xytable, flowcoeff, dp_table])

    result = ccc.process_pressure_loss_conn(part_name, "PressureLossConn", PDM, ctx)

    return SimpleNamespace(result=result, part=part, xytable=xytable,
                           flowcoeff=flowcoeff, dp_table=dp_table,
                           lookups=ccc.doc_gtc.objects.lookups)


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


class TestUsesCdTable:
    """Which components the Cd/XYTable route applies to."""

    def test_filter_with_a_kv_sheet(self, ccc, make_ft_ctx):
        assert ccc.uses_cd_table(make_ft_ctx(kv=True)) is True

    def test_filter_with_a_delta_p_sheet(self, ccc, make_ft_ctx):
        assert ccc.uses_cd_table(make_ft_ctx(kv=False)) is False

    def test_hand_valve_always(self, ccc, make_ft_ctx):
        """`H` needs no detection — its template only has the Cd objects."""
        assert ccc.uses_cd_table(make_ft_ctx(kv=False, short_name="H")) is True

    @pytest.mark.parametrize("short_name", ["F", "WD", "CV", "PV"])
    def test_other_components_stay_on_the_delta_p_route(
            self, ccc, make_ft_ctx, short_name):
        """
        Scope is deliberate: only `H` and `FT` have Cd templates. A sensor
        sheet that happened to carry a lift/Kv table must not be re-routed
        onto objects its template does not contain.
        """
        ctx = make_ft_ctx(kv=True, short_name=short_name)
        assert ccc.uses_cd_table(ctx) is False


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
        assert ccc.uses_cd_table(make_ft_ctx(kv=True)) is True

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
        ccc.root = str(tmp_path)

        gtc, gtm = ccc.find_templates("FT_KV")
        assert gtc.endswith("FT_KV_Template-GTC.gtc")
        assert gtm.endswith("FT_KV_StandAlone.gtm")


# ======================================================================
# What gets written
# ======================================================================

class TestKvFilterWrite:

    def test_lift_and_kv_go_to_the_xytable(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))

        assert run.xytable.attribute_values.written["USER1"][0] == [0.0, 1.0]
        assert run.xytable.attribute_values.written["USER2"][0] == [0.0, 49.5]

    @pytest.mark.parametrize("kv_header", ["KV", "Kv"])
    def test_either_kv_spelling_reaches_user2(self, ccc, make_ft_ctx, kv_header):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True, kv_header=kv_header))
        assert run.xytable.attribute_values.written["USER2"][0] == [0.0, 49.5]

    def test_reference_diameter_is_written_in_mm(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))
        value, unit = run.flowcoeff.attribute_values.written["VREFDIA"]

        assert value == [50]
        assert unit == UNITS["mm"]

    def test_the_delta_p_table_is_left_alone(self, ccc, make_ft_ctx):
        """
        The FT_KV template has no `dp_Table` at all; writing one would mean the
        component had been built from the wrong template pair.
        """
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))

        assert run.dp_table.attribute_values.written == {}
        assert not any(kind == "FlowPDropTableRef" for kind, _ in run.lookups)

    def test_table_columns_carry_no_unit(self, ccc, make_ft_ctx):
        """
        `m^3/h` is a unit `ctx.units` knows, so without the Cd-table branch it
        would be resolved and applied to an XYTable ordinate that is already
        in the unit the table declares.
        """
        _, units = ccc.call_variable_mapping(make_ft_ctx(kv=True), ["ValveFlowRate"])
        assert units["USER2"] == UNITS["No Unit"]

    def test_ploss_data_carries_the_table(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=True))
        assert run.result["USER2"] == [0.0, 49.5]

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

    def test_the_xytable_is_not_touched(self, ccc, make_ft_ctx):
        run = run_pressure_loss(ccc, make_ft_ctx(kv=False))

        assert run.xytable.attribute_values.written == {}
        assert run.flowcoeff.attribute_values.written == {}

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
    A filter has two comparisons. `USER2` in `ploss_data` is the signal: only
    the Cd XYTable write produces it, so it says which route the GTC took
    without threading the resolved template name through three signatures.
    """

    def test_kv_filter_is_checked_on_its_pressure_drop(self, ccc):
        """
        Changed 2026-09: `FT_KV_StandAlone.gtm` gained a `BoundaryFlow` inlet,
        so a Kv filter is now verified the hand-valve way — its Kv imposed as
        the inlet flow and the drop it produces measured against 1 bar.
        """
        chosen = ccc.resolve_comparison("FT", {"USER1": [0.0, 1.0], "USER2": [0.0, 49.5]})
        assert chosen is ccc.calculate_dp_deviation

    def test_a_classic_filter_is_still_fitted(self, ccc):
        """The Δp/flow sheet has no Kv to impose, so it keeps the regression."""
        chosen = ccc.resolve_comparison("FT", {"FLOWF_VFR": [1.0], "DPRP": [10.0]})
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    def test_delta_p_filter_is_fitted(self, ccc):
        chosen = ccc.resolve_comparison("FT", {"FLOWF_VFR": [1.0], "DPRP": [10.0]})
        assert chosen is ccc.calculate_KVs_from_pressure_loss

    @pytest.mark.parametrize("ploss", [None, {}])
    def test_filter_without_ploss_data_falls_back_to_the_fit(self, ccc, ploss):
        """
        A missing table means the GTC write failed; the fit is the documented
        default for `FT` and reports NOT VERIFIED on its own guards.
        """
        assert ccc.resolve_comparison("FT", ploss) is ccc.calculate_KVs_from_pressure_loss

    @pytest.mark.parametrize("short_name, expected", [
        ("H", "calculate_dp_deviation"),      # hand valves moved to the Δp check 2026-09
        ("BV", "calculate_KVs_Value"),
        ("PV", "calculate_KVs_Value"),
        ("SV", "calculate_KVs_Value"),
        ("CV", "calculate_KVs_from_pressure_loss"),
        ("F", "calculate_KVs_from_pressure_loss"),
    ])
    def test_every_other_component_is_unaffected(self, ccc, short_name, expected):
        chosen = ccc.resolve_comparison(short_name, {"USER2": [0.0, 1.0]})
        assert chosen is getattr(ccc, expected)

    def test_unknown_component_returns_none(self, ccc):
        """
        `process_glx_file()` prints "Missing function" on None — it must not
        raise here, or the WD/RV gap becomes an exception at a new place.
        """
        assert ccc.resolve_comparison("WD", None) is None
