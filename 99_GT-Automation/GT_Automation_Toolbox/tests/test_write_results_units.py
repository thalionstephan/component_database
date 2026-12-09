"""
Write Results WP-2b correction — a header's unit and the signal's unit are checked before a
value is written.

Matching a header to a signal by the quantity it names (`header_key`, the shared vocabulary)
does not say the units agree. `cp inlet [W/(mK)]` names specific heat and carries a
conductivity unit; `Pressure [bara]` would receive a gauge value. The owner's rule
(2026-11-02): "unit compatibility and conversion must still be checked before writing its
value". What is implemented: a header whose unit does not fit its signal gets NO value and
the run reports it; a dataset whose unit does not fit its plot name is withheld and reported.
A conversion (Pa -> bar, K -> degC, kg/s -> kg/h) is deliberately not done: it is WP-4, and a
convertible-but-different unit is treated like an incompatible one until then.
"""
from pathlib import Path

import openpyxl
import pytest

import write_results_families as fam
import write_results_world as world_mod
from glx_fakes import FakePart, dataset
from write_results.Pipeline.Population import template_populator as tp
from write_results.Pipeline.Population.sheet_helpers import header_key
from write_results.Pipeline.Population.units import (
    bracket_unit, canonical, header_problem, signal_unit, unit_problem,
)
from write_results_world import (
    VALVE, build_world, general_information, op_cell, path_of, run, sheet_values,
)


class TestUnitVocabulary:

    @pytest.mark.parametrize("text, expected", [
        ("C", "degC"), ("°C", "degC"), ("degC", "degC"), ("K", "K"),
        ("bar", "bar"), ("barg", "barg"), ("bara", "bara"), ("mbar", "mbar"), ("Pa", "Pa"),
        ("kg/h", "kg/h"), ("kg/s", "kg/s"), ("m3/h", "m3/h"), ("m^3/h", "m3/h"),
        ("kg/m3", "kg/m3"), ("kg/m^3", "kg/m3"), ("kg/m³", "kg/m3"),
        ("W", "W"), ("kW", "kW"),
        ("J/(kgK)", "J/(kgK)"), ("J/kg-K", "J/(kgK)"), ("W/(mK)", "W/(mK)"),
        ("mole fraction", "fraction"), ("molefraction", "fraction"), ("fraction", "fraction"),
        ("furlong", None), ("", None), (None, None)])
    def test_canonical(self, text, expected):
        assert canonical(text) == expected

    def test_bracket_unit(self):
        assert bracket_unit("Pressure at inlet [barg]") == "barg"
        assert bracket_unit("Temperature [°C]") == "°C"
        assert bracket_unit("Mass flow") is None
        assert bracket_unit(None) is None

    @pytest.mark.parametrize("label, unit", [
        ("PressureInlet_bar", "bar"), ("TemperatureInlet_C", "degC"), ("MassFlow_kgh", "kg/h"),
        ("DensityInlet_kgm3", "kg/m3"), ("Heat_W", "W"), ("cpInlet_JkgK", "J/(kgK)"),
        ("MixtureInlet_molf", "fraction"), ("Inlet-Pressure", None), ("MassFlow_kg_h", None)])
    def test_signal_unit(self, label, unit):
        assert signal_unit(label) == unit


class TestHeaderAgainstSignal:

    @pytest.mark.parametrize("label, header", [
        ("PressureInlet_bar", "Pressure at inlet [barg]"),
        ("PressureDrop_bar", "Pressure drop [bar]"),
        ("Coolant_PressureInlet_bar", "Coolant pressure at inlet [barg]"),
        ("TemperatureInlet_C", "Temperature at inlet [°C]"),
        ("Coolant_TemperatureInlet_C", "Coolant temperature at inlet [C]"),
        ("MassFlow_kgh", "Mass flow [kg/h]"), ("DensityInlet_kgm3", "Density inlet [kg/m3]"),
        ("Heat_W", "Heat [W]"), ("cpInlet_JkgK", "cp inlet [J/(kgK)]"),
        ("MixtureInlet_molf", "Mixture [mole fraction]"), ("MixtureOutlet_molf", "Mixture [molefraction]"),
        ("MassFlow_kgh", "Mass flow")])                       # no unit in the header: nothing to contradict
    def test_a_fitting_header_is_accepted(self, label, header):
        assert header_problem(label, header) is None

    @pytest.mark.parametrize("label, header, fragment", [
        ("PressureInlet_bar", "Pressure at inlet [bara]", "written in barg"),
        ("PressureInlet_bar", "Pressure at inlet [bar]", "written in barg"),
        ("PressureDrop_bar", "Pressure drop [mbar]", "written in bar"),
        ("PressureDrop_bar", "Pressure drop [barg]", "written in bar"),
        ("TemperatureInlet_C", "Temperature [K]", "written in degC"),
        ("MassFlow_kgh", "Mass flow [kg/s]", "written in kg/h"),
        ("Heat_W", "Heat [kW]", "written in W"),
        ("cpInlet_JkgK", "cp inlet [W/(mK)]", "written in J/(kgK)"),
        ("DensityInlet_kgm3", "Density inlet [g/l]", "not recognised")])
    def test_a_header_with_another_unit_is_refused(self, label, header, fragment):
        assert fragment in header_problem(label, header)


class TestDatasetAgainstItsPlotName:

    @pytest.mark.parametrize("label, unit", [
        ("PressureInlet_bar", "bar"), ("TemperatureInlet_C", "C"), ("cpInlet_JkgK", "J/kg-K"),
        ("MassFlow_kgh", "kg/h"), ("DensityInlet_kgm3", "kg/m^3"),
        ("Inlet-Pressure", "bar"),                     # no unit in the name: nothing to compare
        ("PressureInlet_bar", None)])                   # no unit on the dataset: nothing to compare
    def test_agreement_or_nothing_to_compare(self, label, unit):
        assert unit_problem(label, unit) is None

    @pytest.mark.parametrize("label, unit", [
        ("PressureInlet_bar", "Pa"), ("PressureInlet_bar", "mbar"), ("TemperatureInlet_C", "K"),
        ("MassFlow_kgh", "kg/s"), ("Heat_W", "kW")])
    def test_a_different_unit_is_a_problem(self, label, unit):
        assert "expected in" in unit_problem(label, unit)


def sheet(*headers):
    ws = openpyxl.Workbook().active
    for column, text in enumerate(["System state", "Operating point", *headers], 1):
        ws.cell(1, column, text)
    return ws


class TestTheSharedHeaderMap:

    def test_a_header_with_another_unit_is_not_matched_and_the_reason_is_kept(self):
        ws = sheet("Pressure [bara]", "Temperature [°C]")
        issues = []

        matched = tp.map_horizontal_headers(ws, ["Pressure_bar", "Temperature_C"], issues=issues)

        assert matched == {4: "Temperature_C"}
        assert len(issues) == 1 and "bara" in issues[0]

    def test_without_an_issues_list_it_still_refuses(self):
        ws = sheet("Pressure [bara]")

        assert tp.map_horizontal_headers(ws, ["Pressure_bar"]) == {}


class TestReactorHeaders:

    def write(self, header, issues):
        from write_results.Pipeline.Population import reactor_populator as reactor

        ws = sheet(header)
        ws.cell(2, 1, "BoL")
        ws.cell(2, 2, "100")
        reactor.write_reactor_operating_points(
            ws, rows=[{"State": "BoL", "OperatingPoint": "100", "Outlet-Temperature": 250.0}],
            index_map={}, helpers={"map_horizontal_headers": lambda *a, **k: {}, "issues": {"list": issues}})
        return ws.cell(2, 3).value

    def test_a_fitting_unit_is_written(self):
        issues = []

        assert self.write("Temperature outlet [°C]", issues) == 250.0
        assert issues == []

    def test_a_kelvin_header_gets_no_celsius_value(self):
        issues = []

        assert self.write("Temperature outlet [K]", issues) is None
        assert len(issues) == 1 and "written in degC" in issues[0]


# ------------------------------------------------------------------ in a run

@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch, with_families=True)


class TestInTheRun:

    def test_a_template_header_in_the_wrong_unit_gets_no_value_and_the_run_says_so(self, world):
        path = world.templates / "HT.xlsx"
        wb = openpyxl.load_workbook(path)
        ws = wb["OperatingPoints"]
        for column in range(3, ws.max_column + 1):
            if ws.cell(1, column).value == "Pressure at inlet [barg]":
                ws.cell(1, column, "Pressure at inlet [bara]")
        wb.save(path)

        result = run(world)

        filled = {h for values in sheet_values(path_of(world, fam.HT), "OperatingPoints").values() for h in values}
        assert "Pressure at inlet [bara]" not in filled
        assert "Pressure outlet [barg]" in filled                       # the others are untouched
        assert result.status == "partial"
        assert any("bara" in e and "AS_AX_HT_401" in e for e in result.errors), result.errors

    def test_a_dataset_in_another_unit_is_withheld_and_reported(self, world):
        bol_valve = next(p for p in world.bol_doc._rlt._parts if p.entity_name == "Res-AX_PV_201")
        next(ds for ds in bol_valve._folders[0]._datasets
             if ds.parent.entity_name == "PressureInlet_bar").y_unit.unit_name = "Pa"

        result = run(world)

        info = op_cell(path_of(world, VALVE), "BoL", "100", "Fluid inlet temperature")
        assert info == pytest.approx(world_mod.PV_T[0])                  # the other signals still land
        assert op_cell(path_of(world, VALVE), "BoL", "100", "Pressure at inlet") is None
        assert result.status == "partial"
        assert any("PressureInlet_bar" in e and "Pa" in e for e in result.errors), result.errors

    def test_the_hes_cold_side_cp_header_is_reported_not_silently_empty(self, world):
        result = run(world)

        assert any("cp inlet [W/(mK)]" in e and "AS_AX_HE_601" in e for e in result.errors), result.errors

    def test_the_four_families_with_fitting_units_report_nothing_else(self, world):
        result = run(world)

        assert len(result.errors) == 1                                    # only the known HE header


# ------------------------------------------------------------------ the real templates

REAL = Path(world_mod.__file__).resolve().parents[1] / "write_results" / "01_Template_Process_Data_For_Components"


@pytest.mark.skipif(not REAL.is_dir(), reason="the real templates are not on this machine")
class TestRealTemplates:

    def test_no_real_header_the_vocabulary_matches_has_a_unit_problem_except_the_known_one(self):
        problems = {}
        for path in sorted(REAL.glob("*.xlsx")):
            wb = openpyxl.load_workbook(path)
            for ws in wb.worksheets:
                if "Operating" not in ws.title:
                    continue
                for column in range(3, ws.max_column + 1):
                    header = ws.cell(1, column).value
                    label = tp.VAR_TO_LABEL.get(header_key(header)) if header else None
                    if label and header_problem(label, header):
                        problems.setdefault(path.name, []).append(str(header))

        assert problems == {"HE.xlsx": ["cp inlet [W/(mK)]"]}                # register I-24
