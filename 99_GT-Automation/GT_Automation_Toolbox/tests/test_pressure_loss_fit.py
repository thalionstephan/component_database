"""
The Δp/flow comparison — `calculate_KVs_from_pressure_loss()` (`F`, `FT`, `CV`).

The supplier Δp column was converted with a hardcoded `dp_val / 1000.0` and an
`# assume mbar` comment. 88 sheets in the database are mbar, but two are `Pa`
(FFT `006.002.0001`, MannHummel `006.002.0002`) and one is `bar` (CV Ruck
`003.020.0124`). For those the entire Δp axis was 100x / 1000x off, and that
one line produced two symptoms at once:

  * `k = Σ(q·√dp)/Σdp` scales by √s — 10x low for a Pa sheet, 31.6x high for a
    bar sheet — so the expected flow, and the reported error, exploded;
  * the simulated Δp fell outside the mis-scaled range, so
    `[WARNING] Δp outside Excel range → extrapolation` fired at the same time.

Which is why "the error explodes whenever it extrapolates" was the reported
symptom. Extrapolation was never the cause: with the exponent pinned at 0.5,
`Q = k·√Δp` is monotonic and extrapolates smoothly. An exploding error that
coincides with that warning is the fingerprint of a scale error on the Δp axis.

Fixed 2026-09: the unit the sheet declares is read back (`resolve_excel_dp_unit()`)
and routed through `convert_pressure_to_bar()`, the same converter every other
comparison already uses. Verified on the real workbooks — k for the Pa sheets
went 2706.9 → 27069.4, the bar sheet 15792.0 → 499.4, and both mbar sheets
were unchanged to four decimals.

The **flow** column had the same bug in a worse form: no conversion at all,
so it was implicitly m³/h. 67 sheets are — but 10 are `L/min` and one is `L/h`.
Reading L/min as m³/h makes the supplier flow 16.67x too large, which reported
94.0% error on components that were fine; L/h is 1000x -> 99.9%. That, not the
models, is what the 80-100% cluster in the QA sheet was: MannHummel 94.44%,
Schwer 94.01%, Siemens 96.83%, Schwer (L/h) 99.84%. `convert_flow_to_m3h()`
gained L/min and L/h, and both columns now go through their converter.

The sharpest property here is unit-independence: one physical curve, written
in any combination of those units, must produce the same fit and the same
error.
"""
from types import SimpleNamespace

import pandas as pd
import pytest


PDM = "006.002.0001"

# One physical curve: Q = 40 * sqrt(dp[bar]).
CURVE_BAR = ((0.01, 4.0), (0.04, 8.0), (0.09, 12.0))
TRUE_K = 40.0

# Same curve, same order, expressed in each unit the database uses.
IN_UNIT = {
    "mbar": [(dp * 1000.0, q) for dp, q in CURVE_BAR],
    "Pa":   [(dp * 100000.0, q) for dp, q in CURVE_BAR],
    "bar":  [(dp, q) for dp, q in CURVE_BAR],
}

UNITS = {"No Unit": "<nounit>", "mm": "<mm>", "m^3/h": "<m3h>",
         "mbar": "<mbar>", "bar": "<bar>", "Pa": "<Pa>"}


# ======================================================================
# Supplier sheet + GT-POST result fakes
# ======================================================================

def build_ploss_sheet(unit="mbar", points=None, flow_unit="m^3/h",
                      dp_header="Pressure Drop", include_unit_row=True):
    """
    A Δp/flow supplier sheet, shaped like Ari `003.037.0013`: the table block
    is `Volume Flow` / `Pressure Drop` with a unit row underneath.
    """
    points = points if points is not None else IN_UNIT[unit]
    rows = [
        ["General", None, None],
        ["PDM", PDM, None],
        ["Geometric data", None, None],
        ["Nennweite", "DN40", None],
        ["Reference Diameter", 40, "mm"],
        [None, None, None],
        ["Calculation reference data", None, None],
        ["Volume Flow", dp_header, None],
    ]
    if include_unit_row:
        rows.append([flow_unit, unit, None])
    else:
        rows.append([None, None, None])
    rows += [[q, dp, None] for dp, q in points]
    return pd.DataFrame(rows)


class FakeDataset:
    def __init__(self, values, unit):
        self.data = SimpleNamespace(Y=list(values))
        self.y_unit = SimpleNamespace(unit_name=unit)


class FakePlot:
    def __init__(self, dataset):
        self._dataset = dataset

    def get_dataset(self):
        return self._dataset


class FakeResultPart:
    """
    Note the API shape: this comparison uses `get_part()` / `get_plot()`, while
    calculate_KVs_direct() and calculate_KVs_Value() use
    `get_all_parts()` / `get_all_plots()`. Both are gtisoft APIs; the fakes
    follow whichever the function under test calls.
    """

    def __init__(self, plots):
        self._plots = plots

    def get_plot(self, name):
        return self._plots.get(name)


class FakeCaseResults:
    def __init__(self, plots):
        self._plots = plots
        self.requested_parts = []

    def get_part(self, part_name):
        self.requested_parts.append(part_name)
        return FakeResultPart(self._plots)


FLOW_PLOT = "Average Volumetric Flow Rate"
DP_PLOT = "Average Pressure Drop Between Adjacent Volumes"


def make_results(q_sim=8.0, dp_sim_bar=0.04):
    return FakeCaseResults({
        FLOW_PLOT: FakePlot(FakeDataset([q_sim], "m^3/h")),
        DP_PLOT: FakePlot(FakeDataset([dp_sim_bar], "bar")),
    })


# ======================================================================
# Fixtures
# ======================================================================

@pytest.fixture
def write_sheet(tmp_path):
    def _write(frame, name="FT_Supplier.xlsx"):
        path = tmp_path / name
        frame.to_excel(path, sheet_name=PDM, index=False, header=False)
        return str(path)

    return _write


def ploss_for(unit, short_name="FT"):
    """`ploss_data` as the GTC stage produces it: raw sheet values, no units."""
    dp_col = [dp for dp, _ in IN_UNIT[unit]]
    q_col = [q for _, q in IN_UNIT[unit]]
    if short_name == "CV":
        return {"Q": q_col, "DP": dp_col}
    return {"FLOWF_VFR": q_col, "DPRP": dp_col}


def dp_unit(ccc, book, mapping, short_name="FT"):
    return ccc.resolve_excel_column_unit(book, PDM, mapping, short_name,
                                         ccc.DP_GT_KEYS, ccc.DEFAULT_DP_UNIT)


def flow_unit(ccc, book, mapping, short_name="FT"):
    return ccc.resolve_excel_column_unit(book, PDM, mapping, short_name,
                                         ccc.FLOW_GT_KEYS, ccc.DEFAULT_FLOW_UNIT)


def run_comparison(ccc, book, ploss, short_name="FT", results=None, mapping=None):
    ccc.UNITS = UNITS
    return ccc.calculate_KVs_from_pressure_loss(
        results if results is not None else make_results(),
        PDM, book, mapping, short_name, ploss)


# ======================================================================
# resolve_excel_dp_unit()
# ======================================================================

class TestReadingTheDeltaPUnit:

    @pytest.mark.parametrize("unit", ["mbar", "Pa", "bar"])
    def test_unit_is_read_from_the_sheet(self, ccc, write_sheet, mapping_xlsx, unit):
        book = write_sheet(build_ploss_sheet(unit=unit))
        assert dp_unit(ccc, book, mapping_xlsx) == unit

    def test_the_column_is_found_by_gt_key_not_position(self, ccc):
        """
        The Excel label comes from the same mapping row the write used, paired
        by GT key (`DP`/`DPRP`) rather than by the order of the comma lists —
        so re-ordering a mapping row cannot silently read the flow column's
        unit as a pressure.
        """
        assert "DPRP" in ccc.DP_GT_KEYS and "DP" in ccc.DP_GT_KEYS

    def test_missing_unit_cell_falls_back_to_mbar(self, ccc, write_sheet,
                                                  mapping_xlsx, capsys):
        """
        Defensive only — every sheet in the database has a unit cell. mbar is
        the house convention and what the old code assumed, so falling back
        keeps such a sheet behaving as it always did, with a warning.
        """
        book = write_sheet(build_ploss_sheet(include_unit_row=False))
        unit = dp_unit(ccc, book, mapping_xlsx)

        assert unit == ccc.DEFAULT_DP_UNIT == "mbar"
        assert "assuming mbar" in capsys.readouterr().out

    def test_mapping_without_a_dp_column_returns_none(self, ccc, write_sheet,
                                                      mapping_xlsx):
        """`MappingH` has no Δp column at all — the caller then falls back."""
        book = write_sheet(build_ploss_sheet())
        assert dp_unit(ccc, book, mapping_xlsx, short_name="H") is None


# ======================================================================
# Unit-independence of the fit
# ======================================================================

class TestOnePhysicalCurveInAnyUnit:
    """
    The property the bug violated: the same curve written in mbar, Pa or bar
    describes the same component and must produce the same answer.
    """

    @pytest.mark.parametrize("unit", ["mbar", "Pa", "bar"])
    def test_error_is_zero_when_the_simulation_sits_on_the_curve(
            self, ccc, write_sheet, mapping_xlsx, unit):
        book = write_sheet(build_ploss_sheet(unit=unit))
        # Q = 40*sqrt(0.04) = 8.0 exactly
        result = run_comparison(ccc, book, ploss_for(unit), mapping=mapping_xlsx)

        assert result == pytest.approx(0.0, abs=1e-6)

    @pytest.mark.parametrize("unit", ["mbar", "Pa", "bar"])
    def test_a_known_deviation_reads_the_same_in_every_unit(
            self, ccc, write_sheet, mapping_xlsx, unit):
        """10 % high flow must report 10 %, whatever the sheet's unit."""
        book = write_sheet(build_ploss_sheet(unit=unit))
        result = run_comparison(ccc, book, ploss_for(unit),
                                results=make_results(q_sim=8.8), mapping=mapping_xlsx)

        assert result == pytest.approx(10.0, rel=1e-6)

    def test_pa_and_bar_no_longer_explode(self, ccc, write_sheet, mapping_xlsx):
        """
        The regression in numbers: dividing a Pa column by 1000 makes `k` 10x
        too small, which reported ~900 % on a component that is actually spot
        on; a bar column makes it 31.6x too large, reporting ~97 %.
        """
        for unit in ("Pa", "bar"):
            book = write_sheet(build_ploss_sheet(unit=unit))
            result = run_comparison(ccc, book, ploss_for(unit), mapping=mapping_xlsx)
            assert result < 1.0, f"{unit} sheet still mis-scaled: {result:.1f} %"

    def test_mbar_sheets_are_unchanged(self, ccc, write_sheet, mapping_xlsx):
        """
        88 of 91 sheets are mbar and none of their numbers may move: mbar is
        what the old `/1000.0` did, so this is the no-op guard.
        """
        book = write_sheet(build_ploss_sheet(unit="mbar"))
        result = run_comparison(ccc, book, ploss_for("mbar"), mapping=mapping_xlsx)

        assert result == pytest.approx(0.0, abs=1e-6)

    def test_check_valves_use_their_own_gt_keys(self, ccc, write_sheet, mapping_xlsx):
        """`CV` reads `Q`/`DP` from ploss_data where `FT`/`F` read FLOWF_VFR/DPRP."""
        book = write_sheet(build_ploss_sheet(unit="mbar"), name="CV_Supplier.xlsx")
        result = run_comparison(ccc, book, ploss_for("mbar", "CV"),
                                short_name="CV", mapping=mapping_xlsx)

        assert result == pytest.approx(0.0, abs=1e-6)


class TestUnsupportedUnit:

    def test_a_unit_the_converter_cannot_handle_is_not_verified(
            self, ccc, write_sheet, mapping_xlsx, capsys):
        """
        Guessing is what caused the original bug, so an unknown unit reports
        NOT VERIFIED rather than a number computed on an assumption.
        """
        book = write_sheet(build_ploss_sheet(unit="psi",
                                             points=IN_UNIT["mbar"]))
        result = run_comparison(ccc, book, ploss_for("mbar"), mapping=mapping_xlsx)

        assert result is None
        assert "Unsupported" in capsys.readouterr().out


class TestExtrapolationItself:
    """
    With the exponent pinned at 0.5 the law is monotonic, so extrapolating is
    not in itself dangerous — worth pinning, because that is what makes an
    exploding error while extrapolating a reliable unit-scale symptom.
    """

    @pytest.mark.parametrize("dp_sim, q_sim", [
        (0.0025, 2.0),      # a quarter of the lowest fitted Δp
        (0.36, 24.0),       # four times the highest
    ])
    def test_extrapolating_a_correct_component_reports_no_error(
            self, ccc, write_sheet, mapping_xlsx, dp_sim, q_sim, capsys):
        book = write_sheet(build_ploss_sheet(unit="mbar"))
        result = run_comparison(ccc, book, ploss_for("mbar"),
                                results=make_results(q_sim=q_sim, dp_sim_bar=dp_sim),
                                mapping=mapping_xlsx)

        assert result == pytest.approx(0.0, abs=1e-6)
        assert "extrapolation" in capsys.readouterr().out

    def test_the_fit_recovers_the_true_coefficient(self, ccc, write_sheet,
                                                   mapping_xlsx, capsys):
        book = write_sheet(build_ploss_sheet(unit="Pa"))
        run_comparison(ccc, book, ploss_for("Pa"), mapping=mapping_xlsx)

        out = capsys.readouterr().out
        assert f"{TRUE_K:.5f}" in out, f"expected k = {TRUE_K} in:\n{out}"


# ======================================================================
# The flow column — same bug, one column over
# ======================================================================

# The same curve again, with the FLOW column in each unit the sheets use.
FLOW_FACTOR = {"m^3/h": 1.0, "L/min": 1 / 0.06, "L/h": 1000.0}


def build_flow_unit_sheet(flow_unit_name):
    """The mbar curve with its flow column expressed in `flow_unit_name`."""
    points = [(dp, q * FLOW_FACTOR[flow_unit_name]) for dp, q in IN_UNIT["mbar"]]
    return build_ploss_sheet(unit="mbar", points=points,
                             flow_unit=flow_unit_name), points


class TestFlowColumnUnits:

    @pytest.mark.parametrize("unit_name", ["m^3/h", "L/min", "L/h"])
    def test_flow_unit_is_read_from_the_sheet(self, ccc, write_sheet,
                                              mapping_xlsx, unit_name):
        sheet, _ = build_flow_unit_sheet(unit_name)
        assert flow_unit(ccc, write_sheet(sheet), mapping_xlsx) == unit_name

    @pytest.mark.parametrize("unit_name", ["m^3/h", "L/min", "L/h"])
    def test_one_curve_in_any_flow_unit_gives_the_same_error(
            self, ccc, write_sheet, mapping_xlsx, unit_name):
        """
        The property the missing conversion violated. L/min reported 94 % and
        L/h 99.9 % on a component sitting exactly on its own curve.
        """
        sheet, points = build_flow_unit_sheet(unit_name)
        book = write_sheet(sheet)
        ploss = {"FLOWF_VFR": [q for _, q in points],
                 "DPRP": [dp for dp, _ in points]}

        result = run_comparison(ccc, book, ploss, mapping=mapping_xlsx)
        assert result == pytest.approx(0.0, abs=1e-6)

    @pytest.mark.parametrize("unit_name, factor", [("L/min", 0.06), ("L/h", 0.001)])
    def test_converter_factors(self, ccc, unit_name, factor):
        """1 L/min = 0.06 m³/h; 1 L/h = 0.001 m³/h."""
        assert ccc.convert_flow_to_m3h(1.0, unit_name) == pytest.approx(factor)
        assert ccc.convert_flow_to_m3h(1.0, unit_name.lower()) == pytest.approx(factor)

    def test_previously_supported_flow_units_are_unchanged(self, ccc):
        assert ccc.convert_flow_to_m3h(1.0, "L/s") == pytest.approx(3.6)
        assert ccc.convert_flow_to_m3h(1.0, "m^3/s") == pytest.approx(3600.0)
        assert ccc.convert_flow_to_m3h(2.5, "m^3/h") == pytest.approx(2.5)

    def test_unsupported_flow_unit_is_not_verified(self, ccc, write_sheet,
                                                   mapping_xlsx, capsys):
        sheet, points = build_flow_unit_sheet("m^3/h")
        sheet.iloc[8, 0] = "gpm"                       # the flow unit cell
        book = write_sheet(sheet)
        ploss = {"FLOWF_VFR": [q for _, q in points],
                 "DPRP": [dp for dp, _ in points]}

        assert run_comparison(ccc, book, ploss, mapping=mapping_xlsx) is None
        assert "Unsupported flow unit" in capsys.readouterr().out

    def test_both_columns_can_be_wrong_at_once(self, ccc, write_sheet, mapping_xlsx):
        """
        FFT 006.002.0001 and MannHummel 006.002.0002 are L/min *and* Pa; CV
        Ruck 003.020.0124 is L/min *and* bar. Fixing only the Δp column would
        have left them ~94 % out.
        """
        points = [(dp * 100000.0, q / 0.06) for dp, q in CURVE_BAR]   # Pa + L/min
        sheet = build_ploss_sheet(unit="Pa", points=points, flow_unit="L/min")
        book = write_sheet(sheet)
        ploss = {"FLOWF_VFR": [q for _, q in points],
                 "DPRP": [dp for dp, _ in points]}

        assert run_comparison(ccc, book, ploss, mapping=mapping_xlsx) == pytest.approx(0.0, abs=1e-6)
