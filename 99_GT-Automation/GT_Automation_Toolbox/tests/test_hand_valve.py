"""
Hand valves (`H`) — the Cd/XYTable path through Component Creation.

A hand valve is the odd one out. It has no actuator, so no NO/NC state, no
opening time and no `Gain` equation; and its supplier sheet carries a
lift/Kv table rather than the Δp/flow curve every other pressure-loss
component is fitted against. That table is written into the GTC template's
`XYTable` object (`Cd-Table_values`) instead of a `FlowPDropTableRef`, and the
simulation is verified by comparing the flow at Δp = 1 bar straight against the
last Kv in the table.

There is no `process_hand_valve()` and no `"HandValve"` entry in
`process_functions`: `H` is carried entirely by `ctx.short_name` branches
inside `call_variable_mapping()` and `process_pressure_loss_conn()`, plus the
one `prefix_comparison["H"]` entry. Those branches sit in functions whose main
job is something else, which is exactly why they are easy to break from an
unrelated edit — hence this file.

The sheet layout used here is the real one (Heco `003.020.0263`), not an
invented shape: a two-column `Valve lift in fraction` / `Kv` block with a unit
row between the header and the data.
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from conftest import FakeDoc, FakeObject, FakePart


PDM = "003.020.0263"

# The lift/Kv pair from Heco 003.020.0263: shut, and fully open at 12.946 m³/h.
KVS = 12.946108
LIFT_KV = ((0.0, 0.0), (1.0, KVS))

FLOW_PLOT = "Average Volumetric Flow Rate"
DP_PLOT = "Average Pressure Drop Between Adjacent Volumes"

# ctx.units for these tests deliberately CONTAINS the units the H sheet uses
# ("m^3/h", "mm"). With a units dict that didn't, every lookup would fall back
# to 'No Unit' on its own and the H unit-stripping tests would pass whether the
# H branch existed or not.
H_UNITS = {
    "No Unit": "<nounit>",
    "mm": "<mm>",
    "m^3/h": "<m3h>",
    "bar": "<bar>",
    "s": "<s>",
}


# ======================================================================
# Supplier sheet + GT result fakes
# ======================================================================

def build_hand_valve_df(lift_kv=LIFT_KV,
                        nennweite="DN32",
                        reference_diameter=32,
                        reference_unit="mm",
                        lift_header="Valve lift in fraction",
                        kv_header="Kv",
                        lift_unit="-",
                        kv_unit="m^3/h",
                        trailing_blank=False):
    """
    A hand-valve PDM sheet, shaped like the real workbooks: label/value/unit
    down the left for the single values, then a two-column table block at the
    bottom whose header row is followed by a unit row and then the data.
    """
    rows = [
        ["General", None, None],
        ["PDM", PDM, None],
        ["Supplier", "Heco", None],
        ["Comment", "Manual ball valve", None],
        [None, None, None],
        ["Geometric data", None, None],
        ["Type", "HS", None],
        ["Nennweite", nennweite, None],
        ["Reference Diameter", reference_diameter, reference_unit],
        [None, None, None],
        ["Calculation reference data", None, None],
        [lift_header, kv_header, None],
        [lift_unit, kv_unit, None],
    ]
    rows += [[lift, kv, None] for lift, kv in lift_kv]
    if trailing_blank:
        rows += [[None, None, None], [99.0, 99.0, None]]
    return pd.DataFrame(rows)


class FakeDataset:
    """A GT-POST plot dataset: `.data.Y` values plus `.y_unit.unit_name`."""

    def __init__(self, values, unit):
        self.data = SimpleNamespace(Y=list(values))
        self.y_unit = SimpleNamespace(unit_name=unit)


class FakePlotSet:
    def __init__(self, dataset):
        self._dataset = dataset

    def get_dataset(self):
        return self._dataset


class FakePartResults:
    def __init__(self, plots):
        self._plots = plots

    def get_all_plots(self, plot_name):
        # A missing plot yields a handle whose dataset is None — the shape the
        # comparison functions' `if ... is None` guards are written against.
        return FakePlotSet(self._plots.get(plot_name))


class FakeCaseResults:
    """Stands in for a GT-POST case-results handle, recording part lookups."""

    def __init__(self, plots):
        self._plots = plots
        self.requested_parts = []

    def get_all_parts(self, part_name):
        self.requested_parts.append(part_name)
        return FakePartResults(self._plots)


def make_results(flow=(KVS, "m^3/h"), dp=(1.0, "bar")):
    """`flow`/`dp` are (value, unit) pairs; None means the plot is absent."""
    plots = {}
    if flow is not None:
        plots[FLOW_PLOT] = FakeDataset([flow[0]], flow[1])
    if dp is not None:
        plots[DP_PLOT] = FakeDataset([dp[0]], dp[1])
    return FakeCaseResults(plots)


def ploss(user1=(0.0, 1.0), user2=(0.0, KVS)):
    """The `ploss_data` handed from the GTC stage to the comparison stage."""
    data = {}
    if user1 is not None:
        data["USER1"] = list(user1)
    if user2 is not None:
        data["USER2"] = list(user2)
    return data


# ======================================================================
# Fixtures / helpers
# ======================================================================

@pytest.fixture
def make_h_ctx(mapping_xlsx):
    """Factory for a ProcessingContext over a synthetic hand-valve sheet."""
    from component_creation.core.component_creation_core import ProcessingContext

    def _make(**kwargs):
        return ProcessingContext(
            df=build_hand_valve_df(**kwargs),
            mapping_path=mapping_xlsx,
            short_name="H",
            units=H_UNITS,
        )

    return _make


def run_pressure_loss(ccc, ctx, part_name="Template",
                      with_xytable=True, with_flowcoeff=True):
    """
    Drive process_pressure_loss_conn() over a stand-in H template.

    The real GTC template contains exactly one `PressureLossConn` part (named
    `Template` until it is renamed) plus the two objects the H branch writes
    into: the `XYTable` holding the lift/Kv values and the `FlowCoefficient`
    holding the reference diameter.
    """
    part = FakePart(part_name, "PressureLossConn", {"PLOSSREF": ("Flow", None)})

    xytable = FakeObject("XYTable", "Cd-Table_values") if with_xytable else None
    flowcoeff = FakeObject("FlowCoefficient", "Cd-Table") if with_flowcoeff else None
    objects = [o for o in (xytable, flowcoeff) if o is not None]

    ccc.UNITS = H_UNITS
    ccc.doc_gtc = FakeDoc([part], objects)

    result = ccc.process_pressure_loss_conn(part_name, "PressureLossConn", PDM, ctx)

    return SimpleNamespace(
        result=result,
        part=part,
        xytable=xytable,
        flowcoeff=flowcoeff,
        lookups=ccc.doc_gtc.objects.lookups,
    )


# ======================================================================
# Routing — how an H component reaches the H code at all
# ======================================================================

class TestHandValveRouting:

    def test_component_key_maps_to_the_hand_valve_folder(self, ccc):
        assert ccc.component_type_path("7") == ("7_HandValves", "H", "HandValve")

    def test_gui_checkbox_agrees_with_the_core_mapping(self, ccc):
        """
        The GUI's checkbox key and `component_type_path()` are two separate
        tables that have to agree, and nothing but this test says so.
        """
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import ComponentTab

        key = "7"
        assert ComponentTab._COMPONENT_MAP[key] == ccc.component_type_path(key)[1]

    def test_hand_valves_are_off_by_default(self, ccc):
        """Documented, not desired: only PV/SV/PCV are pre-ticked."""
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import ComponentTab

        assert "7" not in ComponentTab._DEFAULT_SELECTED

    def test_there_is_no_dedicated_process_function(self, ccc):
        """
        `H` is dispatched by OBJECT type, not by component type: the template's
        part is a `PressureLossConn`. Pinned so that adding a `"HandValve"` key
        (which the `component_type_path()` triple invites) is a deliberate move
        rather than a silent no-op — nothing dispatches on that name.
        """
        assert "HandValve" not in ccc.process_functions
        assert "PressureLossConn" in ccc.process_functions

    def test_comparison_uses_the_direct_kv_route(self, ccc):
        """
        Changed 2026-09. The standalone now imposes the Kv as the inlet flow
        and the check is the pressure drop it produces, so `H` no longer uses
        the flow-at-1-bar comparison — nor either Δp/flow regression, since a
        hand-valve sheet has a single Kv per lift and no curve to fit.
        """
        assert ccc.prefix_comparison["H"] is ccc.calculate_dp_deviation
        assert ccc.prefix_comparison["H"] is not ccc.calculate_KVs_direct

    def test_hand_valve_never_switches_to_the_ball_valve_template(
            self, ccc, tmp_path):
        """
        Heco's own sheet calls the part a "Manual ball valve" and hand valves
        commonly are ball valves — but `H` has its own template carrying the
        Cd/XYTable objects, and the BV template has none of them, so the
        PV/SV → BV template routing must not extend to `H`.

        The sheet here carries a populated `"Max. valve angle"` row, i.e. the
        exact trigger, and the PV assertion proves it really is one: the same
        workbook routes a PV to the BV template and leaves an H alone.
        """
        sheet = build_hand_valve_df()
        sheet.loc[len(sheet)] = ["Max. valve angle", 90.0, None]

        book = tmp_path / "H_Supplier.xlsx"
        sheet.to_excel(book, sheet_name=PDM, index=False, header=False)

        assert ccc.resolve_short_name(str(book), PDM, "H") == "H"
        assert ccc.resolve_short_name(str(book), PDM, "PV") == "BV"


# ======================================================================
# call_variable_mapping() — sheet selection and units
# ======================================================================

class TestMappingSheetSelection:

    def test_h_resolves_the_lift_kv_table(self, ccc, make_h_ctx):
        attributes, _ = ccc.call_variable_mapping(make_h_ctx(), ["ValveFlowRate"])

        assert attributes["USER1"] == [0.0, 1.0]
        assert attributes["USER2"] == [0.0, pytest.approx(KVS)]

    def test_the_valve_sheet_could_not_have_supplied_that(self, ccc, make_h_ctx):
        """
        Guard for the test above: `ValveFlowRate` exists only on `MappingH`, so
        resolving USER1/USER2 proves the sheet selection ran — reading
        `MappingValve` instead yields nothing at all.
        """
        ctx = make_h_ctx()
        ctx.short_name = "SV"                     # forces MappingValve

        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveFlowRate"])
        assert attributes == {}

    def test_reference_diameter_resolves(self, ccc, make_h_ctx):
        attributes, _ = ccc.call_variable_mapping(
            make_h_ctx(), ["ValveReferenceDia"])
        assert attributes["VREFDIA"] == [32]


class TestHandValveUnitsAreStripped:
    """
    For `H` every mapped value is tagged `No Unit`, unconditionally and before
    any other unit handling. The lift column is dimensionless and the Kv column
    is an XY-table ordinate: GT-SUITE takes both as raw numbers, so passing the
    sheet's `m^3/h` through would have GT scale values that are already in the
    unit the table expects.
    """

    def test_kv_column_carries_no_unit(self, ccc, make_h_ctx):
        _, units = ccc.call_variable_mapping(make_h_ctx(), ["ValveFlowRate"])

        assert units["USER2"] == H_UNITS["No Unit"]
        assert units["USER1"] == H_UNITS["No Unit"]

    def test_the_sheet_really_does_name_a_known_unit(self, ccc, make_h_ctx):
        """
        Guard for the test above. `m^3/h` is a unit `ctx.units` knows, so
        without the H branch it would be resolved rather than falling through
        to the unknown-unit default — which is what makes the assertion above
        able to fail.
        """
        ctx = make_h_ctx()
        ctx.short_name = "CV"                     # any non-H component
        value, unit = ccc.get_excel_table(ctx, "Kv")

        assert unit == "m^3/h"
        assert unit in ctx.units

    def test_reference_diameter_is_unitless_here_too(self, ccc, make_h_ctx):
        """
        The `mm` on the Reference Diameter row is dropped as well — the
        blanket H rule doesn't exempt it. That is only safe because
        process_pressure_loss_conn() re-applies `UNITS['mm']` explicitly at the
        write site instead of using this dict (pinned in TestXYTableWrite).
        """
        _, units = ccc.call_variable_mapping(
            make_h_ctx(), ["ValveReferenceDia"])
        assert units["VREFDIA"] == H_UNITS["No Unit"]


# ======================================================================
# get_excel_table() on the hand-valve block
# ======================================================================

class TestTableBlockIsReadAsPairedColumns:
    """
    The lift/Kv block is one header row spanning two columns, so both columns
    are found by the same scan and must come back index-aligned — USER1[i] and
    USER2[i] are one point of the same curve.
    """

    def test_columns_are_parallel_lists(self, ccc, make_h_ctx):
        ctx = make_h_ctx(lift_kv=((0.0, 0.0), (0.5, 6.0), (1.0, KVS)))

        lift, _ = ccc.get_excel_table(ctx, "Valve lift in fraction")
        kv, _ = ccc.get_excel_table(ctx, "Kv")

        assert lift == [0.0, 0.5, 1.0]
        assert kv == [0.0, 6.0, pytest.approx(KVS)]

    def test_unit_row_is_not_read_as_data(self, ccc, make_h_ctx):
        """The row under the header holds `-` / `m^3/h`, not a lift point."""
        lift, unit = ccc.get_excel_table(make_h_ctx(), "Valve lift in fraction")

        assert unit == "-"
        assert lift == [0.0, 1.0]

    def test_reading_stops_at_the_first_blank_row(self, ccc, make_h_ctx):
        ctx = make_h_ctx(trailing_blank=True)

        lift, _ = ccc.get_excel_table(ctx, "Valve lift in fraction")
        assert lift == [0.0, 1.0]


# ======================================================================
# process_pressure_loss_conn() — the H branch
# ======================================================================

class TestXYTableWrite:

    def test_lift_and_kv_are_written_to_the_xytable(self, ccc, make_h_ctx):
        run = run_pressure_loss(ccc, make_h_ctx())
        written = run.xytable.attribute_values.written

        assert written["USER1"][0] == [0.0, 1.0]
        assert written["USER2"][0] == [0.0, pytest.approx(KVS)]

    def test_values_are_written_as_floats(self, ccc, make_h_ctx):
        """
        Cells arrive from pandas as whatever the workbook held. The XY table
        takes numbers, so both columns are coerced before the write.
        """
        run = run_pressure_loss(ccc, make_h_ctx(lift_kv=(("0", "0"), ("1", "8"))))
        written = run.xytable.attribute_values.written

        assert written["USER1"][0] == [0.0, 1.0]
        assert written["USER2"][0] == [0.0, 8.0]
        assert all(isinstance(v, float) for v in written["USER2"][0])

    def test_no_flow_pdrop_table_is_consulted(self, ccc, make_h_ctx):
        """
        The `FlowPDropTableRef` route is the other components' path and the H
        template has no such object — reaching for it would abort the write
        with `[ERROR] FlowPDropTableRef not found` and leave the valve at its
        template default.
        """
        run = run_pressure_loss(ccc, make_h_ctx())

        assert ("XYTable", "Cd-Table_values") in run.lookups
        assert not any(kind == "FlowPDropTableRef" for kind, _ in run.lookups)
        assert "flowtype" not in run.xytable.attribute_values.written

    def test_reference_diameter_is_written_in_mm(self, ccc, make_h_ctx):
        """
        The one value that keeps a unit, applied at the write site rather than
        taken from call_variable_mapping()'s (blanket `No Unit`) dict.
        """
        run = run_pressure_loss(ccc, make_h_ctx())
        value, unit = run.flowcoeff.attribute_values.written["VREFDIA"]

        assert value == [32]
        assert unit == H_UNITS["mm"]

    def test_reference_diameter_given_as_dn_is_converted(self, ccc, make_h_ctx):
        run = run_pressure_loss(
            ccc, make_h_ctx(reference_diameter="DN32", reference_unit=None))
        value, unit = run.flowcoeff.attribute_values.written["VREFDIA"]

        assert value == [37.2]                    # DIN 2448 bore for DN32
        assert unit == H_UNITS["mm"]

    @pytest.mark.parametrize("part_name", ["Template", PDM])
    def test_part_ends_up_named_after_the_pdm(self, ccc, make_h_ctx, part_name):
        """
        Not cosmetic: `calculate_KVs_direct()` addresses the simulated part as
        `f"{PDM}!{PDM}"`, so a part left called `Template` produces no flow
        dataset and the component silently reports NOT VERIFIED.
        (`creating_gtc_model()` renames `Template` before dispatch too — this
        pins the end state regardless of which name arrives.)
        """
        run = run_pressure_loss(ccc, make_h_ctx(), part_name=part_name)
        assert run.part.part_name == PDM

    def test_the_table_is_returned_as_ploss_data(self, ccc, make_h_ctx):
        """
        The return value is what `creating_gtc_model()` captures and hands to
        the comparison stage — it is the only route by which the supplier's Kv
        reaches `calculate_KVs_direct()`.
        """
        run = run_pressure_loss(ccc, make_h_ctx())

        assert run.result["USER2"] == [0.0, pytest.approx(KVS)]

    def test_missing_xytable_object_aborts_without_writing(self, ccc, make_h_ctx):
        run = run_pressure_loss(ccc, make_h_ctx(), with_xytable=False)

        assert run.result is None
        assert run.flowcoeff.attribute_values.written == {}

    def test_missing_kv_column_writes_no_half_table(self, ccc, make_h_ctx):
        """
        A lift column without its Kv column would otherwise write USER1 and
        leave USER2 at the template's placeholder — a valve that looks
        configured and flows like the template.

        Mutation note: flipping the `VLift is None or Kv is None` guard to
        `and` does NOT fail this test, and that is not a gap. Both columns are
        coerced to float before either is written, so the missing one raises
        first and the write never starts — two defences for one contract. This
        pins the contract (nothing written, `None` returned); it takes removing
        both — flipping the guard *and* moving the coercion into the
        `set_value()` calls — to produce an actual half table, which does fail
        it.
        """
        run = run_pressure_loss(ccc, make_h_ctx(kv_header="Kvs"))

        assert run.result is None
        assert run.xytable.attribute_values.written == {}

    def test_missing_reference_diameter_still_writes_the_table(
            self, ccc, make_h_ctx):
        """
        VREFDIA is written first and its failure is contained: losing the
        reference diameter must not cost the whole Kv curve.
        """
        run = run_pressure_loss(
            ccc, make_h_ctx(reference_diameter=None, reference_unit=None))

        assert run.result["USER2"] == [0.0, pytest.approx(KVS)]
        assert "VREFDIA" not in run.flowcoeff.attribute_values.written


# ======================================================================
# calculate_KVs_direct()
# ======================================================================

class TestKvsDirectComparison:
    """
    NOTE (2026-09): nothing routes here any more. Hand valves moved to the
    imposed-flow check (test_hand_valve_dp.py) on the 9th, and `FT_KV` filters
    followed on the 10th once their standalone also gained a BoundaryFlow
    inlet. The function is kept, and kept covered, because a standalone that
    goes back to imposing pressure would need it again - it is the correct
    comparison for that case, provided the component really sees 1 bar.

    Kv is by definition the volumetric flow at 1 bar, so the simulated flow IS
    the simulated Kv and no curve fit is needed - the whole comparison is
    |Q_sim - Kv| / Kv. Note what that assumes, and what caught out the hand
    valves: that the component really does see 1 bar.
    """

    def _run(self, ccc, results, ploss_data=None):
        return ccc.calculate_KVs_direct(
            results, PDM, None, ploss_data=ploss(**(ploss_data or {})))

    def test_matching_flow_gives_zero_error(self, ccc):
        assert self._run(ccc, make_results()) == pytest.approx(0.0)

    def test_error_is_a_percentage_of_the_supplier_kv(self, ccc):
        result = self._run(ccc, make_results(flow=(11.0, "m^3/h")),
                           ploss_data={"user2": (0.0, 10.0)})
        assert result == pytest.approx(10.0)

    def test_flow_unit_is_converted_before_comparing(self, ccc):
        """GT-POST may report L/s; the supplier's Kv is always m³/h."""
        result = self._run(ccc, make_results(flow=(KVS / 3.6, "L/s")))
        assert result == pytest.approx(0.0)

    def test_unknown_flow_unit_is_not_guessed(self, ccc):
        assert self._run(ccc, make_results(flow=(KVS, "gpm"))) is None

    def test_kvs_is_taken_from_the_last_table_row(self, ccc):
        """
        The table runs shut → fully open, so the Kv to compare against is the
        LAST entry. Reading the first would take the shut row (Kv = 0) and
        every hand valve would come back unverified.
        """
        assert self._run(ccc, make_results()) == pytest.approx(0.0)
        assert ploss()["USER2"][0] == 0.0          # states why [-1] matters

    def test_the_part_is_addressed_as_pdm_bang_pdm(self, ccc):
        """
        The flow and the Δp plot are read from the same part handle, which is
        the part process_pressure_loss_conn() renamed.
        """
        results = make_results()
        self._run(ccc, results)

        assert set(results.requested_parts) == {f"{PDM}!{PDM}"}

    def test_missing_flow_plot_is_unverified_not_zero(self, ccc):
        assert self._run(ccc, make_results(flow=None)) is None

    def test_missing_pressure_plot_is_unverified(self, ccc):
        """
        Without Δp there is nothing to say the flow was measured at 1 bar, so
        the comparison is meaningless rather than merely unchecked.
        """
        assert self._run(ccc, make_results(dp=None)) is None

    @pytest.mark.parametrize("flow, dp", [
        ((0.0, "m^3/h"), (1.0, "bar")),
        ((-5.0, "m^3/h"), (1.0, "bar")),
        ((KVS, "m^3/h"), (0.0, "bar")),
        ((KVS, "m^3/h"), (-1.0, "bar")),
    ])
    def test_unphysical_results_are_rejected(self, ccc, flow, dp):
        assert self._run(ccc, make_results(flow=flow, dp=dp)) is None

    def test_missing_ploss_data_is_unverified(self, ccc):
        """
        i.e. the GTC stage failed to write the table. The component must not
        report a number that was never compared against anything.
        """
        assert ccc.calculate_KVs_direct(
            make_results(), PDM, None, ploss_data=None) is None

    @pytest.mark.parametrize("user2", [None, ()])
    def test_empty_kv_column_is_unverified(self, ccc, user2):
        assert self._run(ccc, make_results(),
                         ploss_data={"user2": user2}) is None

    def test_zero_kv_is_unverified_rather_than_infinite_error(self, ccc):
        assert self._run(ccc, make_results(),
                         ploss_data={"user2": (0.0, 0.0)}) is None

    def test_off_design_pressure_warns_but_still_reports(self, ccc, capsys):
        """
        The comparison assumes Δp = 1 bar. A simulation that settled elsewhere
        is flagged — the number is no longer a Kv — but is still returned, so
        the QA sheet shows a value plus a warning rather than a bare gap.
        """
        result = self._run(ccc, make_results(dp=(2.0, "bar")))

        assert result == pytest.approx(0.0)
        assert "physically inconsistent" in capsys.readouterr().out

    @pytest.mark.parametrize("dp_bar", [0.85, 1.0, 1.15])
    def test_pressure_within_tolerance_does_not_warn(self, ccc, capsys, dp_bar):
        self._run(ccc, make_results(dp=(dp_bar, "bar")))
        assert "physically inconsistent" not in capsys.readouterr().out

    def test_pressure_unit_is_converted(self, ccc, capsys):
        """1000 mbar is 1 bar — reading it as 1000 would trip the warning."""
        self._run(ccc, make_results(dp=(1000.0, "mbar")))
        assert "physically inconsistent" not in capsys.readouterr().out
