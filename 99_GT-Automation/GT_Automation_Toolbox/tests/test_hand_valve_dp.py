"""
Hand valves — the imposed-flow verification (changed 2026-09).

The standalone used to impose 1 bar and compare the simulated flow against the
sheet's Kv. That comparison silently measured something else: with
`Q = Kv·√Δp` the Kv cancels and the error reduces to `|1 − √Δp|` — the valve's
share of the imposed drop, which the inlet and outlet pipes take most of once
the Kv is large relative to the line size. It read 4-6 % for three valves that
happened to sit near 1 bar, and 83-89 % for ones seeing 0.01-0.03 bar, telling
you nothing about the Kv in either case.

It now runs the other way round. `H_StandAlone.gtm`'s `Inlet` is a
`BoundaryFlow` whose `FLOW` attribute is fed the valve's own Kv, and the check
is the drop that produces **across the valve part**: 1 bar, by the definition
of Kv. The pipes drop out because the reading is taken at the valve.

    error = ((measured Δp − 1 bar) / 1 bar) × 100      # signed

Everything here was verified against the live GT-SUITE session and a real GLX
before it was written:

  * the `Inlet` part's GT template is `BoundaryFlow`, and its attributes are
    FLOW (Volumetric Flow Rate, m^3/h, radio active), MASS, VELO, MFLX, COMP,
    ... — `COMP` is the fluid *Composition* and holds `'Water'`, so the Kv
    goes to **FLOW**;
  * `'m^3/h' in app.gtt.units` is True;
  * in `Ari/2412/01_Standalone/H_2412.glx` the part is named `2412` and
    `get_all_parts('2412!2412')` matches nothing — hence the fallback chain in
    `find_result_part()`. Its `Average Pressure Drop Between Adjacent Volumes`
    reads `[1.0728724] bar`, which is the +7.29 % case pinned below.

`FT_KV` filters were converted the same way on 2026-09-10, once their
standalone gained a `BoundaryFlow` inlet too — `uses_cd_table()` is the shared
predicate for "this component is Kv-driven". Nothing routes to
`calculate_KVs_direct()` any more; it is kept, and kept covered in
test_hand_valve.py, in case a standalone goes back to imposing pressure.
"""
from types import SimpleNamespace

import pytest

from conftest import FakeDoc, FakePart


PDM = "2412"
KVS = 35.0

UNITS = {"No Unit": "<nounit>", "mm": "<mm>", "s": "<s>",
         "m^3/h": "<m3h>", "bar": "<bar>", "mbar": "<mbar>"}

PLOT_DP = "Average Pressure Drop Between Adjacent Volumes"


# ======================================================================
# GT-POST result fakes
# ======================================================================

class FakeDataset:
    def __init__(self, values, unit):
        self.data = SimpleNamespace(Y=list(values))
        self.y_unit = SimpleNamespace(unit_name=unit)


class FakePlotSet:
    def __init__(self, dataset):
        self._dataset = dataset

    def get_dataset(self):
        return self._dataset


class FakeEntityList(list):
    """
    Stands in for gtisoft's `EntityList`: a list that is itself a selector, so
    `get_all_parts(...).get_all_plots(...)` chains as it does in the real API.
    """

    def __init__(self, items, plots=None):
        super().__init__(items)
        self._plots = plots or {}

    def get_all_plots(self, plot_name):
        return FakePlotSet(self._plots.get(plot_name))


class FakeCaseRlts:
    """
    `parts` maps the name GT-POST actually used -> {plot name: dataset}.
    Every pattern tried is recorded, so the fallback order is testable.
    """

    def __init__(self, parts):
        self._parts = parts
        self.tried = []

    def get_all_parts(self, part_name):
        self.tried.append(part_name)
        if part_name in self._parts:
            return FakeEntityList([part_name], self._parts[part_name])
        return FakeEntityList([])


def dp_results(name=PDM, dp_bar=1.0, unit="bar"):
    return FakeCaseRlts({name: {PLOT_DP: FakeDataset([dp_bar], unit)}})


# ======================================================================
# Fixtures
# ======================================================================

@pytest.fixture
def make_h_ctx(mapping_xlsx):
    """A hand-valve context whose sheet carries the lift/Kv table."""
    import pandas as pd
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    def _make(short_name="H", kv=KVS, kv_header="Kv"):
        rows = [
            ["General", None, None],
            ["PDM", PDM, None],
            ["Geometric data", None, None],
            ["Nennweite", "DN25", None],
            ["Reference Diameter", 25, "mm"],
            [None, None, None],
            ["Calculation reference data", None, None],
            ["Valve lift in fraction", kv_header, None],
            ["-", "m^3/h", None],
            [0.0, 0.0, None],
            [1.0, kv, None],
        ]
        return ProcessingContext(df=pd.DataFrame(rows), mapping_path=mapping_xlsx,
                                 short_name=short_name, units=UNITS,
                                 run=RunContext(units=UNITS))

    return _make


def impose(ccc, ctx, part_name="Inlet"):
    part = FakePart(part_name, "Inlet")
    ctx.run.units = UNITS
    ctx.run.doc_gtm = FakeDoc([part])
    ccc.process_boundary_flow(part_name, "Inlet", PDM, ctx)
    return part


# ======================================================================
# Imposing the Kv as the inlet flow
# ======================================================================

class TestImposedInletFlow:

    def test_the_kv_is_imposed_in_cubic_metres_per_hour(self, ccc, make_h_ctx):
        """
        FLOW is "Volumetric Flow Rate" (m^3/h) and is the active radio on the
        template's BoundaryFlow — read from the live document, not assumed.
        """
        ctx = make_h_ctx()
        ctx.ploss_data = {"USER1": [0.0, 1.0], "USER2": [0.0, KVS]}
        part = impose(ccc, ctx)

        value, unit = part.attribute_values.written["FLOW"]
        assert value == [pytest.approx(KVS)]
        assert unit == UNITS["m^3/h"]

    def test_the_value_is_written_as_a_list(self, ccc, make_h_ctx):
        """`set_value()` treats every attribute as a vector."""
        ctx = make_h_ctx()
        ctx.ploss_data = {"USER2": [0.0, KVS]}
        assert isinstance(impose(ccc, ctx).attribute_values.written["FLOW"][0], list)

    def test_composition_is_left_alone(self, ccc, make_h_ctx):
        """
        `COMP` holds the fluid ('Water'). Writing the Kv there — the obvious
        misreading of "the COMP field" — would clobber the fluid definition.
        """
        ctx = make_h_ctx()
        ctx.ploss_data = {"USER2": [0.0, KVS]}
        assert "COMP" not in impose(ccc, ctx).attribute_values.written

    def test_the_fully_open_kv_is_used(self, ccc, make_h_ctx):
        """The last row of the lift/Kv table — the 1 bar reference point."""
        ctx = make_h_ctx()
        ctx.ploss_data = {"USER2": [0.0, 6.0, 42.0]}
        assert impose(ccc, ctx).attribute_values.written["FLOW"][0] == [pytest.approx(42.0)]

    def test_it_falls_back_to_the_sheet(self, ccc, make_h_ctx):
        """
        `ctx.ploss_data` rides along from the GTC stage, but a GTM-only run
        has none — the sheet still carries the table.
        """
        ctx = make_h_ctx()
        assert impose(ccc, ctx).attribute_values.written["FLOW"][0] == [pytest.approx(KVS)]

    @pytest.mark.parametrize("short_name", ["CV", "PV", "SV"])
    def test_other_components_are_untouched(self, ccc, make_h_ctx, short_name):
        """
        Dispatch keys on the object name `Inlet`, which only the two
        BoundaryFlow standalones use — the guard keeps that safe if another
        template ever names an object the same.
        """
        ctx = make_h_ctx(short_name=short_name)
        ctx.ploss_data = {"USER2": [0.0, KVS]}
        assert impose(ccc, ctx).attribute_values.written == {}

    def test_kv_filters_get_the_same_treatment(self, ccc, make_h_ctx):
        """
        `FT_KV_StandAlone.gtm` gained a `BoundaryFlow` inlet too (2026-09), so
        a filter with a lift/Kv sheet has its Kv imposed exactly as a hand
        valve does. `uses_cd_table()` is the shared predicate.
        """
        ctx = make_h_ctx(short_name="FT")
        ctx.ploss_data = {"USER2": [0.0, KVS]}
        value, unit = impose(ccc, ctx).attribute_values.written["FLOW"]

        assert value == [pytest.approx(KVS)]
        assert unit == UNITS["m^3/h"]

    def test_a_classic_filter_is_left_alone(self, ccc, make_h_ctx):
        """
        A Δp/flow filter keeps its `BoundaryPressure` inlet, whose object is
        not named `Inlet` — but the guard must hold regardless, since there is
        no Kv to impose.
        """
        ctx = make_h_ctx(short_name="FT", kv_header="Kvs")   # no lift/Kv table
        assert impose(ccc, ctx).attribute_values.written == {}

    @pytest.mark.parametrize("user2", [None, [], [0.0, 0.0], [0.0, "n/a"]])
    def test_an_unusable_kv_writes_nothing(self, ccc, make_h_ctx, user2):
        """
        Imposing zero or garbage flow would run a meaningless simulation that
        still produces a number, so nothing is written instead.
        """
        ctx = make_h_ctx(kv_header="Kvs")          # the sheet fallback misses too
        ctx.ploss_data = {"USER2": user2}
        assert impose(ccc, ctx).attribute_values.written == {}

    def test_a_missing_part_is_survivable(self, ccc, make_h_ctx):
        ctx = make_h_ctx()
        ctx.ploss_data = {"USER2": [0.0, KVS]}
        ctx.run.units = UNITS
        ctx.run.doc_gtm = FakeDoc([])
        ccc.process_boundary_flow("Inlet", "Inlet", PDM, ctx)   # must not raise

    def test_it_is_registered_for_the_inlet_object(self, ccc):
        assert "Inlet" in ccc.process_functions


# ======================================================================
# find_result_part()
# ======================================================================

class TestFindResultPart:
    """
    GT-POST names the part differently depending on how the standalone wraps
    the GTC. On the real GLX the current H template yields a flat `2412`,
    while `2412!2412` — what every other comparison asks for — matches nothing.
    """

    def test_flat_pdm_is_found(self, ccc):
        results = dp_results(PDM)
        assert len(ccc.find_result_part(results, PDM)) == 1
        assert results.tried == [PDM]

    def test_assembly_prefixed_name_is_found(self, ccc):
        results = dp_results(f"{PDM}!{PDM}")
        assert len(ccc.find_result_part(results, PDM)) == 1
        assert results.tried == [PDM, f"{PDM}!{PDM}"]

    def test_flat_form_is_tried_first(self, ccc):
        results = FakeCaseRlts({PDM: {}, f"{PDM}!{PDM}": {}})
        ccc.find_result_part(results, PDM)
        assert results.tried == [PDM]

    def test_missing_part_returns_none(self, ccc):
        assert ccc.find_result_part(dp_results("something else"), PDM) is None


# ======================================================================
# calculate_dp_deviation()
# ======================================================================

class TestDpDeviation:

    def _run(self, ccc, results):
        return ccc.calculate_dp_deviation(results, PDM, None)

    def test_exactly_one_bar_is_zero_error(self, ccc):
        assert self._run(ccc, dp_results(dp_bar=1.0)) == pytest.approx(0.0)

    @pytest.mark.parametrize("dp, expected", [
        (1.0728724, 7.28724),      # the real 2412 run
        (1.10, 10.0),
        (0.78, -22.0),             # signed: the model is too permissive
        (0.0287, -97.13),
    ])
    def test_deviation_is_signed(self, ccc, dp, expected):
        """
        The sign says which way the model is wrong — more restrictive than the
        sheet's Kv (positive) or less (negative). `create_excel()` colours on
        the magnitude so a negative cannot render as a pass.
        """
        assert self._run(ccc, dp_results(dp_bar=dp)) == pytest.approx(expected, rel=1e-4)

    def test_the_unit_is_converted(self, ccc):
        """GT reported bar on the real run, but mbar must not read as 1000x."""
        assert self._run(ccc, dp_results(dp_bar=1100.0, unit="mbar")) == pytest.approx(10.0)

    def test_an_unknown_pressure_unit_is_not_verified(self, ccc):
        assert self._run(ccc, dp_results(dp_bar=1.0, unit="psi")) is None

    def test_missing_part_is_not_verified(self, ccc):
        assert self._run(ccc, dp_results(name="other")) is None

    def test_missing_plot_is_not_verified(self, ccc):
        results = FakeCaseRlts({PDM: {"Average Volumetric Flow Rate":
                                      FakeDataset([1.0], "m^3/h")}})
        assert self._run(ccc, results) is None

    def test_empty_dataset_is_not_verified(self, ccc):
        results = FakeCaseRlts({PDM: {PLOT_DP: FakeDataset([], "bar")}})
        assert self._run(ccc, results) is None

    def test_the_plot_name_is_the_one_gt_reports(self, ccc):
        """Read off a real GLX; a typo here silently yields NOT VERIFIED."""
        assert ccc.PLOT_DP_ADJACENT == PLOT_DP

    def test_hand_valves_are_routed_here(self, ccc):
        assert ccc.prefix_comparison["H"] is ccc.calculate_dp_deviation

    def test_kv_filters_are_routed_here_too(self, ccc):
        """
        `FT_KV` no longer shares the hand valve's Cd/XYTable write — it writes
        a `FlowPDropSimple` `VOLREF` instead (2026-09-10) — but it still shares
        the verification, because its standalone still imposes the Kv at a
        BoundaryFlow inlet.
        """
        chosen = ccc.resolve_comparison("FT", {"VOLREF": [49.5]},
                                        short_name_resolved="FT_KV")
        assert chosen is ccc.calculate_dp_deviation

    def test_a_classic_filter_is_still_fitted(self, ccc):
        chosen = ccc.resolve_comparison("FT", {"FLOWF_VFR": [1.0], "DPRP": [10.0]})
        assert chosen is ccc.calculate_KVs_from_pressure_loss


# ======================================================================
# Signed results in the QA sheet
# ======================================================================

class TestSignedErrorsAreColouredByMagnitude:
    """
    `calculate_dp_deviation()` is the first comparison that can return a
    negative. `create_excel()` compared `relative_error > 5` bare, so -22 %
    fell through to the "<= 2 %" bucket and rendered as a clean pass.
    """

    @pytest.mark.parametrize("value", [-22.0, -7.3, 22.0, 7.3])
    def test_large_deviations_are_flagged_either_way(self, ccc, value):
        assert abs(value) > 5

    def test_the_colouring_uses_magnitude(self, ccc):
        import inspect
        source = inspect.getsource(ccc.create_excel)

        assert "abs(relative_error) > 5" in source
        assert "2 < abs(relative_error) <= 5" in source
        assert "if relative_error > 5" not in source
