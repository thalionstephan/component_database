"""
Write Results WP-3 — one pressure reference, no offset on drops, full precision in cells.

Decision D-WR-3 (owner, ruled): gauge pressure is absolute pressure minus 1.0 bar, for
every component family. The owner's rule for this package: the 1.0 bar belongs ONLY to an
absolute pressure that becomes a gauge pressure; it is never subtracted from a pressure
drop; cells keep the full-precision value and Excel number formats do the display rounding.

The tests are built from the inputs, never from the code: gauge = absolute - 1.0 worked
out here. The pressure inputs of the four-family world carry two decimals so the old
1.01325 offset and the old one-decimal rounding cannot cancel in a displayed value.
"""
import inspect
from pathlib import Path

import openpyxl
import pytest

import write_results_families as fam
import write_results_world as world_mod
from write_results_world import (
    FB_P, FEEDBACK, PU_PIN, PU_POUT, PUMP, PV_PIN, PV_POUT, P_P, SENSOR, VALVE,
    assert_column, build_world, general_information, long_name, op_cell, path_of, run,
)
from write_results.Pipeline.Population import pressure
from write_results.Pipeline.Population import template_populator as tp

PIPELINE = Path(world_mod.__file__).resolve().parents[1] / "write_results" / "Pipeline"
PLACEMENT = world_mod.PLACEMENT


def barg(values):
    return tuple(v - 1.0 for v in values)


def helpers():
    return {
        "map_horizontal_headers":
            lambda ws, labels, *, diag=False: tp.map_horizontal_headers(ws, labels, diag=diag),
        "compute_dp": tp.compute_dp,
        "format_mixture_str": tp.format_mixture_str,
        "parse_case_label": tp.parse_case_label,
        "write_first_page": tp.write_first_page,
    }


def sheet_with_headers(*headers):
    ws = openpyxl.Workbook().active
    for column, text in enumerate(["System state", "Operating point", *headers], 1):
        ws.cell(1, column, text)
    ws.cell(2, 1, "BoL")
    ws.cell(2, 2, 100)
    return ws


# ------------------------------------------------------------------ the shared definition

class TestOneDefinition:

    def test_the_ruled_offset_is_one_bar(self):
        from write_results.Pipeline import config

        assert config.ABS_TO_GAUGE_OFFSET == 1.0

    def test_no_pipeline_module_carries_its_own_offset(self):
        offenders = []
        for path in PIPELINE.rglob("*.py"):
            if "00_Archive" in path.parts or path.name == "pressure.py":
                continue
            if "1.01325" in path.read_text(encoding="utf-8", errors="replace"):
                offenders.append(str(path.relative_to(PIPELINE)))

        assert offenders == []

    def test_only_one_to_barg_is_defined(self):
        definitions = [str(p.relative_to(PIPELINE)) for p in PIPELINE.rglob("*.py")
                       if "00_Archive" not in p.parts
                       and "def to_barg(" in p.read_text(encoding="utf-8", errors="replace")]

        assert definitions == [str(Path("Population") / "pressure.py")]

    def test_to_barg_and_to_bara_are_inverse_and_tolerate_non_numbers(self):
        assert pressure.to_barg(3.0) == pytest.approx(2.0)
        assert pressure.to_bara(2.0) == pytest.approx(3.0)
        assert pressure.to_bara(pressure.to_barg(4.321)) == pytest.approx(4.321)
        assert pressure.to_barg(None) is None
        assert pressure.to_barg("not a number") is None
        assert pressure.to_bara(None) is None

    @pytest.mark.parametrize("label", [
        "PressureInlet_bar", "PressureOutlet_bar", "Pressure_bar", "Coolant_PressureInlet_bar",
        "Inlet-Pressure", "PressureIn_bar"])
    def test_absolute_pressure_labels(self, label):
        assert pressure.is_absolute_pressure(label)
        assert pressure.gauge_if_absolute(label, 3.0) == pytest.approx(2.0)

    @pytest.mark.parametrize("label", [
        "PressureDrop_bar", "PressureLoss_bar", "Coolant_PressureDrop_bar", "MassFlow_kgh",
        "TemperatureInlet_C", "MixtureInlet_molf", "", None])
    def test_everything_else_is_left_exactly_as_it_is(self, label):
        assert not pressure.is_absolute_pressure(label)
        assert pressure.gauge_if_absolute(label, 0.4) == 0.4

    def test_a_value_that_is_not_a_number_is_returned_not_hidden(self):
        assert pressure.gauge_if_absolute("PressureInlet_bar", "n/a") == "n/a"


# ------------------------------------------------------------------ every family, saved workbook

@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """One run over a world with every family: valve, pump, sensor, feedback (generic
    populator), heater, compressor, heat exchanger, reactor."""
    monkeypatch = pytest.MonkeyPatch()
    world = build_world(tmp_path_factory.mktemp("wp3"), monkeypatch,
                        with_feedback=True, with_families=True)
    try:
        world.result = run(world)
        yield world
    finally:
        monkeypatch.undo()


def assert_cells(world, component, header_contains, expected):
    path = path_of(world, component)
    for (state, op), index in PLACEMENT.items():
        actual = op_cell(path, state, op, header_contains)
        assert actual == pytest.approx(expected[index], abs=1e-9), (
            f"{long_name(component)} {state}/{op} '{header_contains}': {actual!r}, "
            f"expected {expected[index]}")


class TestGaugePressureInEveryFamily:

    def test_valve(self, ran):
        assert_cells(ran, VALVE, "Pressure at inlet", barg(PV_PIN))
        assert_cells(ran, VALVE, "Pressure at outlet", barg(PV_POUT))

    def test_pump(self, ran):
        assert_cells(ran, PUMP, "Pressure inlet", barg(PU_PIN))
        assert_cells(ran, PUMP, "Pressure outlet", barg(PU_POUT))

    def test_sensor(self, ran):
        assert_cells(ran, SENSOR, "Pressure", barg(P_P))

    def test_generic_path_component(self, ran):
        """Type O is filled by the generic populator (D-WR-2); the same writer serves
        tanks, drainers, separators, ion exchangers and power electronics."""
        assert_cells(ran, FEEDBACK, "Pressure", barg(FB_P))

    def test_heater(self, ran):
        assert_column(ran, fam.HT, "OperatingPoints", "Pressure at inlet [barg]",
                      barg(fam.HT_DATA["PressureInlet_bar"][1]))
        assert_column(ran, fam.HT, "OperatingPoints", "Pressure outlet [barg]",
                      barg(fam.HT_DATA["PressureOutlet_bar"][1]))

    def test_compressor(self, ran):
        assert_column(ran, fam.CO, "OperatingPoints", "Pressure at inlet [barg]",
                      barg(fam.CO_DATA["PressureInlet_bar"][1]))
        assert_column(ran, fam.CO, "OperatingPoints", "Pressure at outlet [barg]",
                      barg(fam.CO_DATA["PressureOutlet_bar"][1]))

    @pytest.mark.parametrize("sheet, side, headers", [
        ("OperatingPoints-HotSide", "Hot", fam.HE_HOT_HEADERS),
        ("OperatingPoints-ColdSide", "Cold", fam.HE_COLD_HEADERS)])
    def test_heat_exchanger(self, ran, sheet, side, headers):
        data = fam.HE_HOT if side == "Hot" else fam.HE_COLD
        assert_column(ran, fam.HE, sheet, headers[3], barg(data[f"{side}_PressureInlet_bar"][1]))
        assert_column(ran, fam.HE, sheet, headers[4], barg(data[f"{side}_PressureOutlet_bar"][1]))

    def test_reactor(self, ran):
        assert_column(ran, fam.CR, "OperatingPoints", "Pressure at inlet [barg]",
                      barg(fam.CR_DATA["Inlet-Pressure"][1]))


class TestGeneralInformationPressures:
    """Minimum and maximum inlet or outlet pressure over the cases, as gauge, unrounded."""

    def test_pump(self, ran):
        info = general_information(path_of(ran, PUMP))

        assert info["Fluid inlet min pressure"][0] == pytest.approx(min(PU_PIN) - 1.0, abs=1e-9)

    def test_heater(self, ran):
        info = general_information(path_of(ran, fam.HT))

        assert info["Fluid inlet min pressure"][0] == pytest.approx(3.04 - 1.0, abs=1e-9)
        assert info["Fluid inlet max pressure"][0] == pytest.approx(3.44 - 1.0, abs=1e-9)

    def test_compressor(self, ran):
        info = general_information(path_of(ran, fam.CO))

        assert info["Fluid inlet min pressure"][0] == pytest.approx(1.54 - 1.0, abs=1e-9)
        assert info["Fluid inlet max pressure"][0] == pytest.approx(1.74 - 1.0, abs=1e-9)
        assert info["Fluid outlet min pressure"][0] == pytest.approx(4.54 - 1.0, abs=1e-9)
        assert info["Fluid outlet max pressure"][0] == pytest.approx(4.74 - 1.0, abs=1e-9)

    def test_heat_exchanger_and_reactor(self, ran):
        he = general_information(path_of(ran, fam.HE))
        cr = general_information(path_of(ran, fam.CR))

        assert he["Fluid 1 inlet min pressure"][0] == pytest.approx(5.0 - 1.0, abs=1e-9)
        assert he["Fluid 2 inlet max pressure"][0] == pytest.approx(3.2 - 1.0, abs=1e-9)
        assert cr["Fluid inlet min pressure"][0] == pytest.approx(10.0 - 1.0, abs=1e-9)


# ------------------------------------------------------------------ pressure drops are never offset

class TestAPressureDropIsNeverOffset:
    """Each writer is called on its own, so no later writer can hide a conversion."""

    def test_heater(self):
        from write_results.Pipeline.Population import heater_populator as heater

        ws = sheet_with_headers("Pressure drop [bar]")
        heater.write_heater_operating_points(
            ws, rows=[{"State": "BoL", "OP": 100, "PressureDrop_bar": 0.4}], helpers=helpers())

        assert ws.cell(2, 3).value == pytest.approx(0.4, abs=1e-12)

    def test_compressor_coolant_drop_is_only_expressed_in_mbar(self):
        from write_results.Pipeline.Population import compressor_populator as compressor

        ws = sheet_with_headers("Coolant_PressureDrop_bar")
        compressor.write_compressor_operating_points(
            ws, rows=[{"State": "BoL", "OP": 100, "Coolant_PressureDrop_bar": 0.07}],
            helpers=helpers())

        assert ws.cell(2, 3).value == pytest.approx(70.0, abs=1e-9)

    def test_sensor_writer(self):
        from write_results.Pipeline.Population import sensor_populator as sensor

        ws = sheet_with_headers("Pressure inlet [barg]", "Pressure drop [bar]")
        sensor.write_sensor_operating_points(
            ws, rows=[{"State": "BoL", "OperatingPoint": 100,
                       "PressureInlet_bar": 3.0, "PressureDrop_bar": 0.05}],
            index_map={}, helpers=helpers())

        assert ws.cell(2, 3).value == pytest.approx(2.0, abs=1e-12)     # absolute -> gauge
        assert ws.cell(2, 4).value == pytest.approx(0.05, abs=1e-12)    # a drop, untouched

    def test_sensor_statistics_do_not_take_a_drop_for_an_inlet_pressure(self):
        from write_results.Pipeline.Population import sensor_populator as sensor

        component = {"meta": {}, "cases": {"BoL_100": {
            "Inlet": {"pressure": {"signal": "PressureInlet_bar", "value": 3.0}},
            "": {"pressure": {"signal": "PressureDrop_bar", "value": 0.05}}}}}

        _, _, raw = sensor.extract_sensor_operating_points(component, tp.parse_case_label, "FT")
        stats = sensor.compute_sensor_statistics(raw)

        assert stats.p_min_barg == pytest.approx(2.0, abs=1e-12)
        assert stats.p_max_barg == pytest.approx(2.0, abs=1e-12)
        assert stats.dp_max_mbar == pytest.approx(50.0, abs=1e-9)

    @staticmethod
    def generic_component(with_direct_drop):
        signals = {
            "Inlet": {"pressure": {"signal": "PressureInlet_bar", "value": 3.34567, "unit": "bar"}},
            "Outlet": {"pressure": {"signal": "PressureOutlet_bar", "value": 2.84567, "unit": "bar"}},
        }
        labels = ["PressureInlet_bar", "PressureOutlet_bar"]
        if with_direct_drop:
            signals[""] = {"pressure": {"signal": "PressureDrop_bar", "value": 0.05, "unit": "bar"}}
            labels.append("PressureDrop_bar")
        return {"meta": {"plot_labels": labels}, "cases": {"BoL_100": signals}}

    @staticmethod
    def write_generic(component):
        from write_results.Pipeline.Population import simple_component_populator as generic

        op_table = generic._build_operating_points_table(component, tp.parse_case_label)
        ws = sheet_with_headers("Pressure at inlet [barg]", "Pressure at outlet [barg]",
                                "Pressure drop [bar]")
        generic._write_operating_points_horizontal(
            ws, op_table, helpers=helpers(), var_to_label=tp.VAR_TO_LABEL,
            component_obj=component)
        return ws

    def test_generic_writer_with_a_direct_drop(self):
        ws = self.write_generic(self.generic_component(with_direct_drop=True))

        assert ws.cell(2, 3).value == pytest.approx(3.34567 - 1.0, abs=1e-12)
        assert ws.cell(2, 4).value == pytest.approx(2.84567 - 1.0, abs=1e-12)
        assert ws.cell(2, 5).value == pytest.approx(0.05, abs=1e-12)

    def test_generic_writer_computing_the_drop_from_the_absolute_pressures(self):
        ws = self.write_generic(self.generic_component(with_direct_drop=False))

        assert ws.cell(2, 5).value == pytest.approx(0.5, abs=1e-9)      # 3.34567 - 2.84567


# ------------------------------------------------------------------ full precision, display format

class TestFullPrecisionWithDisplayFormat:

    def test_the_generic_operating_point_cell_keeps_every_digit(self):
        ws = TestAPressureDropIsNeverOffset.write_generic(
            TestAPressureDropIsNeverOffset.generic_component(with_direct_drop=True))

        cell = ws.cell(2, 3)
        assert cell.value == pytest.approx(2.34567, abs=1e-12)           # not 2.3
        assert cell.number_format == "0.0"                                # shown to one decimal

    def test_a_general_information_number_keeps_every_digit(self):
        ws = openpyxl.Workbook().active
        ws["A1"] = "Fluid min density"

        tp.write_first_page(ws, [("Fluid min density", 1.234, "kg/m³")])

        assert ws["B1"].value == pytest.approx(1.234, abs=1e-12)          # not 1.2
        assert ws["B1"].number_format == "0.0"
        assert ws["C1"].value == "kg/m³"

    def test_a_number_format_the_template_already_has_is_kept(self):
        ws = openpyxl.Workbook().active
        ws["A1"] = "Fluid min density"
        ws["B1"].number_format = "0.000"

        tp.write_first_page(ws, [("Fluid min density", 1.23456, "")])

        assert ws["B1"].number_format == "0.000"
        assert ws["B1"].value == pytest.approx(1.23456, abs=1e-12)

    def test_text_is_written_as_text_with_no_number_format(self):
        ws = openpyxl.Workbook().active
        ws["A1"] = "Fluid"

        tp.write_first_page(ws, [("Fluid", "Air", "")])

        assert ws["B1"].value == "Air"
        assert ws["B1"].number_format == "General"

    def test_the_heater_mixture_fraction_keeps_every_digit(self):
        from write_results.Pipeline.Population import heater_populator as heater

        ws = sheet_with_headers("Mixture_MeOHl_molefraction")
        heater.write_heater_mixtures(
            ws, rows=[{"State": "BoL", "OP": 100, "Mixture_MeOHl_molefraction": 0.1234567}],
            helpers=helpers())

        assert ws.cell(2, 3).value == pytest.approx(0.1234567, abs=1e-12)  # not 0.1235
        assert ws.cell(2, 3).number_format == "0.0000"

    def test_the_compressor_mixture_fraction_keeps_every_digit(self):
        from write_results.Pipeline.Population import compressor_populator as compressor

        ws = sheet_with_headers("Mixture_O2_molefrac")
        compressor.write_compressor_mixtures(
            ws, rows=[{"State": "BoL", "OP": 100, "Mixture_O2_molefrac": 0.2134567}],
            helpers=helpers())

        assert ws.cell(2, 3).value == pytest.approx(0.2134567, abs=1e-12)
        assert ws.cell(2, 3).number_format == "0.0000"

    def test_the_generic_first_page_gets_unrounded_gauge_pressures(self):
        """The generic populator's own GeneralInformation min/max inlet pressure: gauge,
        full precision (it used to subtract 1.01325 and round to one decimal)."""
        from write_results.Pipeline.Population import simple_component_populator as generic

        wb = openpyxl.Workbook()
        info = wb.active
        info.title = "GeneralInformation"
        info["A1"] = "Fluid inlet min pressure"
        info["A2"] = "Fluid inlet max pressure"
        wb.create_sheet("OperatingPoints")
        component = {"meta": {"plot_labels": ["Pressure_bar"]}, "cases": {
            "BoL_100": {"": {"pressure": {"signal": "Pressure_bar", "value": 3.34567}}},
            "BoL_50": {"": {"pressure": {"signal": "Pressure_bar", "value": 5.67891}}}}}

        generic.populate_simple_component(
            wb=wb, component_obj=component, project="P", pid_revision="R", pid_number="N",
            helpers=helpers(), var_to_label=tp.VAR_TO_LABEL, fluid_name_map={},
            fluid_info_by_component_and_case={})

        assert info["B1"].value == pytest.approx(3.34567 - 1.0, abs=1e-12)
        assert info["B2"].value == pytest.approx(5.67891 - 1.0, abs=1e-12)

    def test_the_compressor_density_in_the_saved_workbook(self, ran):
        info = general_information(path_of(ran, fam.CO))

        assert info["Fluid min density"][0] == pytest.approx(1.234, abs=1e-12)
        assert info["Fluid max density"][0] == pytest.approx(1.456, abs=1e-12)
