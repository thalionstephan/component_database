"""
Write Results end to end — the four populators WP-2 made reachable (heater, compressor,
heat exchanger, reactor).

Until WP-2 the dispatch sent these components to the wrong populator or crashed, so no
saved workbook of theirs had ever been checked. `run_pipeline()` now runs over a world
with one component of each family (write_results_families.py): templates whose
OperatingPoints headers are copied from the real ones, and fake BoL / EoL GLX parts.
The saved workbooks are reopened and read back.

This file holds what is true today and has to stay true: dispatch, case placement,
header text, the cells that are filled correctly, and the failures that are reported.
What is still wrong is pinned in test_write_results_families_acceptance.py.

Expected values are worked out from the fake inputs (write_results_families.py), never
from the code. Inputs are (BoL_100, BoL_50, EoL_100); pressures are absolute bar.
"""
import pytest

import write_results_families as fam
import write_results_world as world_mod
from write_results_world import (
    PLACEMENT, assert_column, assert_only_the_three_cases, build_world, general_information,
    long_name, path_of, run, run_families_world, sheet_headers, sheet_values,
)


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """One run over the four-family world, shared by the tests of this module."""
    yield from run_families_world(tmp_path_factory)


class TestDispatchAndCompletion:

    def test_every_family_component_is_saved_and_the_run_is_partial_for_one_known_reason(self, ran):
        """`partial`, not `successful`: the HE template's cold-side `cp inlet [W/(mK)]` is a
        unit that does not fit a specific heat (I-24), and the run says so instead of leaving
        the column silently empty. Nothing else is reported."""
        assert ran.result.components.written == len(fam.FAMILIES) + 3
        assert ran.result.components.failed == 0
        assert ran.result.status == "partial"
        assert len(ran.result.errors) == 1 and "cp inlet [W/(mK)]" in ran.result.errors[0]
        for component in fam.FAMILIES:
            assert path_of(ran, component).exists(), long_name(component)

    @pytest.mark.parametrize("name, component", [
        ("populate_heater", fam.HT), ("populate_compressor", fam.CO),
        ("populate_he", fam.HE), ("populate_reactor", fam.CR)])
    def test_each_family_reaches_its_own_populator_exactly_once(self, ran, name, component):
        assert ran.dispatched[name] == [long_name(component)]

    def test_the_other_components_still_reach_theirs(self, ran):
        assert ran.dispatched["populate_valve"] == [long_name(world_mod.VALVE)]
        assert ran.dispatched["populate_pump"] == [long_name(world_mod.PUMP)]
        assert ran.dispatched["populate_sensor"] == [long_name(world_mod.SENSOR)]
        assert "populate_simple_component" not in ran.dispatched


class TestHeaders:
    """The template's header row is the contract between template and populator: a run
    must never rewrite it."""

    @pytest.mark.parametrize("component, sheet, headers", [
        (fam.HT, "OperatingPoints", fam.HT_HEADERS),
        (fam.CO, "OperatingPoints", fam.CO_HEADERS),
        (fam.HE, "OperatingPoints-HotSide", fam.HE_HOT_HEADERS),
        (fam.HE, "OperatingPoints-ColdSide", fam.HE_COLD_HEADERS),
        (fam.CR, "OperatingPoints", fam.CR_HEADERS)])
    def test_the_saved_header_row_is_the_templates(self, ran, component, sheet, headers):
        assert sheet_headers(path_of(ran, component), sheet) == (
            ["System state", "Operating point"] + list(headers))


class TestHeater:
    HT = fam.HT_DATA

    def test_numbers_land_at_their_own_case(self, ran):
        for header, label in (("Heat [W]", "Heat_W"), ("Mass flow [kg/h]", "MassFlow_kgh"),
                              ("Pressure drop [bar]", "PressureDrop_bar")):
            assert_column(ran, fam.HT, "OperatingPoints", header, self.HT[label][1])
        assert_only_the_three_cases(ran, fam.HT, "OperatingPoints")

    def test_the_pressure_drop_cell_is_the_unconverted_value(self, ran):
        """0.4 bar is a difference, not an absolute pressure. It is right today only
        because the mixture writer overwrites the column afterwards (see the WP-3
        acceptance test that calls the operating-point writer alone)."""
        assert_column(ran, fam.HT, "OperatingPoints", "Pressure drop [bar]", (0.4, 0.4, 0.4))

    def test_general_information(self, ran):
        info = general_information(path_of(ran, fam.HT))

        assert info["Project"][0] == "TestProject"
        assert info["P&ID Revision"][0] == "R1"
        assert info["P&ID Number"][0] == "P1"
        assert info["Fluid inlet min temperature"][0] == pytest.approx(80.0)
        assert info["Fluid inlet max temperature"][0] == pytest.approx(82.0)
        assert info["Fluid min density"][0] == pytest.approx(900.0)
        assert info["Fluid max density"][0] == pytest.approx(902.0)
        assert info["Fluid min mass flow"][0] == pytest.approx(1000.0)
        assert info["Fluid max mass flow"][0] == pytest.approx(1200.0)
        assert info["Fluid max pressure drop"] == (pytest.approx(400.0), "mbar")

    def test_the_general_information_unit_cells_are_not_garbled(self, ran):
        info = general_information(path_of(ran, fam.HT))

        assert info["Fluid inlet min temperature"][1] == "°C"
        assert info["Fluid min mass flow"][1] == "kg/h"


class TestCompressor:
    CO = fam.CO_DATA

    def test_mass_flow_lands_at_its_own_case(self, ran):
        assert_column(ran, fam.CO, "OperatingPoints", "Mass flow [kg/h]", self.CO["MassFlow_kgh"][1])
        assert_only_the_three_cases(ran, fam.CO, "OperatingPoints")

    def test_general_information(self, ran):
        info = general_information(path_of(ran, fam.CO))

        assert info["Project"][0] == "TestProject"
        assert info["P&ID Number"][0] == "P1"
        assert info["Fluid inlet min temperature"][0] == pytest.approx(20.0)
        assert info["Fluid inlet max temperature"][0] == pytest.approx(22.0)
        assert info["Fluid min mass flow"][0] == pytest.approx(200.0)
        assert info["Fluid max mass flow"][0] == pytest.approx(220.0)

    def test_the_coolant_pressure_drop_is_reported_in_mbar(self, ran):
        """0.07 bar -> 70 mbar. The coolant pressure DROP does not collide with a fluid
        pressure in the extractor, so it is the one coolant value that arrives."""
        info = general_information(path_of(ran, fam.CO))

        assert info["Coolant max pressure drop"][0] == pytest.approx(70.0)


class TestHeatExchanger:
    HOT, COLD = fam.HE_HOT, fam.HE_COLD

    @staticmethod
    def barg(values):
        return tuple(v - 1.0 for v in values)

    @pytest.mark.parametrize("sheet, side, headers", [
        ("OperatingPoints-HotSide", "Hot", fam.HE_HOT_HEADERS),
        ("OperatingPoints-ColdSide", "Cold", fam.HE_COLD_HEADERS)])
    def test_each_side_is_filled_from_its_own_signals(self, ran, sheet, side, headers):
        data = self.HOT if side == "Hot" else self.COLD
        t_in, t_out, heat, rho, mf = (headers[0], headers[1], headers[2], headers[6], headers[9])

        assert_column(ran, fam.HE, sheet, t_in, data[f"{side}_TemperatureInlet_C"][1])
        assert_column(ran, fam.HE, sheet, t_out, data[f"{side}_TemperatureOutlet_C"][1])
        assert_column(ran, fam.HE, sheet, heat, data[f"{side}_Heat_W"][1])
        assert_column(ran, fam.HE, sheet, rho, data[f"{side}_DensityInlet_kgm3"][1])
        assert_column(ran, fam.HE, sheet, mf, data[f"{side}_MassFlow_kgh"][1])
        assert_only_the_three_cases(ran, fam.HE, sheet)

    def test_the_hot_side_never_shows_cold_values(self, ran):
        found = sheet_values(path_of(ran, fam.HE), "OperatingPoints-HotSide")

        assert found[("BoL", "100")]["Temperature inlet [°C]"] == pytest.approx(150.0)
        assert found[("BoL", "100")]["Mass flow [kg/h]"] == pytest.approx(300.0)

    def test_pressures_are_gauge_with_the_ruled_offset(self, ran):
        """The HE populator already takes its offset from config (1.0 bar, D-WR-3)."""
        for sheet, side, headers in (("OperatingPoints-HotSide", "Hot", fam.HE_HOT_HEADERS),
                                     ("OperatingPoints-ColdSide", "Cold", fam.HE_COLD_HEADERS)):
            data = self.HOT if side == "Hot" else self.COLD
            assert_column(ran, fam.HE, sheet, headers[3],
                          self.barg(data[f"{side}_PressureInlet_bar"][1]))
            assert_column(ran, fam.HE, sheet, headers[4],
                          self.barg(data[f"{side}_PressureOutlet_bar"][1]))

    def test_the_pressure_drop_is_the_difference_not_a_gauge_conversion(self, ran):
        assert_column(ran, fam.HE, "OperatingPoints-HotSide", "Pressure drop [bar]", (0.2, 0.2, 0.2))
        assert_column(ran, fam.HE, "OperatingPoints-ColdSide", "Pressure drop [bar]", (0.1, 0.1, 0.1))

    def test_the_hot_side_specific_heat_is_filled(self, ran):
        assert_column(ran, fam.HE, "OperatingPoints-HotSide", "cp inlet [J/(kgK)]",
                      self.HOT["Hot_cpInlet_JkgK"][1])

    def test_the_cold_side_specific_heat_column_stays_blank_today(self, ran):
        """Open question for the template owner, not an expectation: the cold-side header
        reads 'cp inlet [W/(mK)]', a thermal-conductivity unit, while the populator writes
        specific heat under 'cp inlet [J/(kgK)]'. The label never matches, so nothing is
        written. Whether the header or the populator is wrong is not decided."""
        found = sheet_values(path_of(ran, fam.HE), "OperatingPoints-ColdSide")

        assert all("cp inlet [W/(mK)]" not in values for values in found.values())

    def test_general_information_statistics(self, ran):
        info = general_information(path_of(ran, fam.HE))

        # Hot side (fluid 1): inlet T 150..152, inlet p 4.0..4.4 barg, density, mass flow
        assert info["Fluid 1 inlet min temperature"][0] == pytest.approx(150.0)
        assert info["Fluid 1 inlet max temperature"][0] == pytest.approx(152.0)
        assert info["Fluid 1 inlet min pressure"][0] == pytest.approx(4.0)
        assert info["Fluid 1 inlet max pressure"][0] == pytest.approx(4.4)
        assert info["Fluid 1 min density"][0] == pytest.approx(2.5)
        assert info["Fluid 1 max density"][0] == pytest.approx(2.7)
        assert info["Fluid 1 min mass flow"][0] == pytest.approx(300.0)
        assert info["Fluid 1 max mass flow"][0] == pytest.approx(320.0)
        assert info["Fluid 1 max pressure drop"] == (pytest.approx(200.0), "mbar")
        # Cold side (fluid 2)
        assert info["Fluid 2 inlet min temperature"][0] == pytest.approx(40.0)
        assert info["Fluid 2 inlet max temperature"][0] == pytest.approx(42.0)
        assert info["Fluid 2 inlet min pressure"][0] == pytest.approx(2.0)
        assert info["Fluid 2 inlet max pressure"][0] == pytest.approx(2.2)
        assert info["Fluid 2 max pressure drop"] == (pytest.approx(100.0), "mbar")

    def test_worst_case_values_use_the_configured_offsets(self, ran):
        """config: +-30 degC and +-3 bar around the inlet extremes."""
        info = general_information(path_of(ran, fam.HE))

        assert info["Fluid 1 inlet min worst case temperature"][0] == pytest.approx(150.0 - 30.0)
        assert info["Fluid 1 inlet max worst case temperature"][0] == pytest.approx(152.0 + 30.0)
        assert info["Fluid 1 inlet min worst case pressure"][0] == pytest.approx(4.0 - 3.0)
        assert info["Fluid 1 inlet max worst case pressure"][0] == pytest.approx(4.4 + 3.0)
        assert info["Fluid 2 inlet min worst case temperature"][0] == pytest.approx(40.0 - 30.0)
        assert info["Fluid 2 inlet max worst case pressure"][0] == pytest.approx(2.2 + 3.0)

    def test_the_fluid_names_are_the_first_species_token_of_each_side(self, ran):
        """Pinned, not endorsed: the species token ('H2Og'), not a fluid name ('Water'),
        reaches the sheet, because FLUID_CODE_MAP is keyed by the digits '1'..'9'. The
        phase-transition check only knows 'water' and 'methanol', so it always answers
        'No'. Fluid-column interpretation is WP-4, still open."""
        info = general_information(path_of(ran, fam.HE))

        assert info["Fluid 1"][0] == "H2Og"
        assert info["Fluid 2"][0] == "H2Ol"
        assert info["Fluid 1 phase transition"][0] == "No"


class TestReactor:
    CR = fam.CR_DATA

    @staticmethod
    def barg(values):
        return tuple(v - 1.0 for v in values)

    def test_the_filled_columns_land_at_their_own_case(self, ran):
        for header, label in (("Volume flow [m3/h]", "VolumeFlow_m3h"),
                              ("Heat [W]", "Heat_W"),
                              ("Fluid density at inlet [kg/m3]", "DensityInlet_kgm3")):
            assert_column(ran, fam.CR, "OperatingPoints", header, self.CR[label][1])
        assert_only_the_three_cases(ran, fam.CR, "OperatingPoints")

    def test_the_inlet_pressure_is_gauge_with_the_ruled_offset(self, ran):
        """The reactor populator already takes its offset from config (1.0 bar, D-WR-3)."""
        assert_column(ran, fam.CR, "OperatingPoints", "Pressure at inlet [barg]",
                      self.barg(self.CR["Inlet-Pressure"][1]))

    def test_general_information(self, ran):
        info = general_information(path_of(ran, fam.CR))

        assert info["Project"][0] == "TestProject"
        assert info["P&ID Revision"][0] == "R1"
        assert info["P&ID Number"][0] == "P1"
        assert info["Fluid inlet min temperature"][0] == pytest.approx(200.0)
        assert info["Fluid inlet max temperature"][0] == pytest.approx(210.0)
        assert info["Fluid inlet min pressure"][0] == pytest.approx(10.0 - 1.0)
        assert info["Fluid inlet max pressure"][0] == pytest.approx(11.0 - 1.0)
        assert info["Fluid min density"][0] == pytest.approx(7.1)
        assert info["Fluid max density"][0] == pytest.approx(7.3)
        assert info["Fluid min mass flow"][0] == pytest.approx(400.0)
        assert info["Fluid max mass flow"][0] == pytest.approx(420.0)

    def test_the_maximum_pressure_drop_is_in_mbar_from_the_absolute_difference(self, ran):
        """(10.0 - 9.5) bar = 500 mbar; a difference, so no gauge offset applies."""
        info = general_information(path_of(ran, fam.CR))

        assert info["Fluid max pressure drop"][0] == pytest.approx(500.0)

    def test_the_second_density_column_stays_blank_today(self, ran):
        """Open question for the template owner, not an expectation: the template has two
        density columns, 'Fluid density at inlet' (filled) and 'Density inlet'. Nothing in
        the reactor populator writes the second one, and what it should hold (outlet
        density? the same value?) is not stated anywhere."""
        found = sheet_values(path_of(ran, fam.CR), "OperatingPoints")

        assert all("Density inlet [kg/m3]" not in values for values in found.values())

    def test_the_reactor_writes_only_column_b_of_general_information(self, ran):
        """The unit text the template carries in column C is left as it is."""
        info = general_information(path_of(ran, fam.CR))

        assert info["Fluid inlet min temperature"][1] == "°C"
        assert info["Fluid max pressure drop"][1] == "mbar"


class TestMixtureOutputToday:
    """No mixture cell is written for any family today, although the extractor does
    capture the species. The cause is one chain: the extractor routes every
    '..._<species>_molefrac' plot into case['species'] and never into the parameter
    map; the heater and compressor look for those names in the parameter map; the
    reactor and the HE need fluid information the orchestrator always passes empty.
    Pinned here as the present state; the expected output is the acceptance file's."""

    @pytest.mark.parametrize("component, sheet, header", [
        (fam.HT, "OperatingPoints", "Mixture [mole fraction]"),
        (fam.CO, "OperatingPoints", "Mixture [molefraction]"),
        (fam.HE, "OperatingPoints-HotSide", "Mixture [mole fraction]"),
        (fam.HE, "OperatingPoints-ColdSide", "Mixture [mole fraction]"),
        (fam.CR, "OperatingPoints", "Mixture inlet [mole fraction]"),
        (fam.CR, "OperatingPoints", "Mixture outlet [molefraction]")])
    def test_the_mixture_column_is_empty(self, ran, component, sheet, header):
        found = sheet_values(path_of(ran, component), sheet)

        assert all(header not in values for values in found.values())

    def test_the_species_are_in_the_extracted_block(self, ran):
        """What is lost is lost after extraction, not in it."""
        from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

        extracted = extract_res_results(doc=ran.bol_doc, parts=[f"Res-{fam.CR[1]}"],
                                        res_to_long={f"Res-{fam.CR[1]}": long_name(fam.CR)})
        block = extracted["data"][f"Res-{fam.CR[1]}"]

        species = block["cases"]["BoL_100"]["species"]["Inlet_Mixture"]
        assert "N2" in species


class TestAnHeWithoutSpeciesIsAReportedFailure:
    """populate_he() names its fluids from the first species of each side and indexes
    the list without checking it. A block without species therefore fails; the failure
    is reported, which is what matters here (the message is not a good one)."""

    def test_the_component_fails_loudly_and_the_others_are_written(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fam, "HE_MIXTURE", {})
        world = build_world(tmp_path, monkeypatch, with_families=True)

        try:
            run(world)
        except Exception as exc:                       # partial runs return, failed ones raise
            pytest.fail(f"a single failed component must not abort the run: {exc!r}")

        import pandas as pd
        failed = pd.read_excel(world.failed_xlsx)
        assert list(failed["component_name_short"]) == [fam.HE[1]]
        assert list(failed["reason"]) == ["population_error"]
        assert not path_of(world, fam.HE).exists()
        for component in (fam.HT, fam.CO, fam.CR):
            assert path_of(world, component).exists()


# ---------------------------------------------------------------------------------- WP-2b

def barg(values):
    return tuple(v - 1.0 for v in values)


class TestTemplateHeaderCompatibility:
    """WP-2b. The header text of the real templates is the contract; the expected cells
    below are worked out from the fake inputs, not from the code."""

    def test_heater_temperatures_density_and_specific_heat(self, ran):
        ht = fam.HT_DATA
        assert_column(ran, fam.HT, "OperatingPoints", "Temperature at inlet [\u00b0C]",
                      ht["TemperatureInlet_C"][1])
        assert_column(ran, fam.HT, "OperatingPoints", "Density at inlet [kg/m3]",
                      ht["DensityInlet_kgm3"][1])
        assert_column(ran, fam.HT, "OperatingPoints", "cp at inlet [J/(kgK)]",
                      ht["cpInlet_JkgK"][1])

    def test_compressor_temperature_and_density(self, ran):
        co = fam.CO_DATA
        assert_column(ran, fam.CO, "OperatingPoints", "Temperature at inlet [\u00b0C]",
                      co["TemperatureInlet_C"][1])
        assert_column(ran, fam.CO, "OperatingPoints", "Density at inlet [kg/m3]",
                      co["DensityInlet_kgm3"][1])

    def test_the_compressor_writer_matches_the_real_coolant_headers(self):
        """The coolant columns stay empty in a run until WP-4 (the extractor loses the
        signals), so the header match is checked on the writer alone: given the values, the
        real header wordings reach them, the pressure as gauge."""
        import openpyxl
        from write_results.Pipeline.Population import compressor_populator as compressor
        from write_results.Pipeline.Population import template_populator as tp

        ws = openpyxl.Workbook().active
        headers = ["System state", "Operating point", "Coolant temperature at inlet [C]",
                   "Coolant pressure at inlet [barg]", "Coolant mass flow [kg/h]"]
        for column, text in enumerate(headers, 1):
            ws.cell(1, column, text)
        ws.cell(2, 1, "BoL")
        ws.cell(2, 2, 100)
        row = {"State": "BoL", "OP": 100, "Coolant_TemperatureInlet_C": 30.0,
               "Coolant_PressureInlet_bar": 2.0, "Coolant_MassFlow_kgh": 500.0}

        compressor.write_compressor_operating_points(
            ws, rows=[row], helpers={"map_horizontal_headers":
                                     lambda sheet, labels, *, diag=False:
                                     tp.map_horizontal_headers(sheet, labels, diag=diag)})

        assert [ws.cell(2, c).value for c in (3, 4, 5)] == pytest.approx([30.0, 1.0, 500.0])

    def test_reactor_temperatures_and_outlet_pressure(self, ran):
        cr = fam.CR_DATA
        assert_column(ran, fam.CR, "OperatingPoints", "Fluid inlet temperature [\u00b0C]",
                      cr["Inlet-Temperature"][1])
        assert_column(ran, fam.CR, "OperatingPoints", "Temperature outlet [\u00b0C]",
                      cr["Outlet-Temperature"][1])
        assert_column(ran, fam.CR, "OperatingPoints", "Pressure outlet [barg]",
                      barg(cr["PressureOutlet_bar"][1]))

    def test_the_reactors_of_the_current_model_are_read_by_their_real_signal_names(self):
        """RX_CR_601 / 602 (PipeDiams.glx) say TemperatureInlet_C, TemperatureOutlet_C,
        PressureInlet_bar, PressureOutlet_bar; RX_CR_101 / 102 say PressureOutlet (unit bar).
        The populator was written for Inlet-Temperature, Inlet-Pressure, Outlet-Temperature."""
        from write_results.Pipeline.Population import reactor_populator as reactor
        from write_results.Pipeline.Population.template_populator import parse_case_label

        def entry(signal, value):
            return {"": {"x": {"signal": signal, "value": value}}}

        component = {"meta": {}, "cases": {"BoL_100": {
            "Inlet": {"temperature": {"signal": "TemperatureInlet_C", "value": 300.0},
                      "pressure": {"signal": "PressureInlet_bar", "value": 12.0}},
            "Outlet": {"temperature": {"signal": "TemperatureOutlet_C", "value": 340.0},
                       "pressure": {"signal": "PressureOutlet", "value": 11.5}}}}}

        rows, _, stats = reactor.extract_reactor_operating_points(component, parse_case_label)

        row = rows[0]
        assert (row["Inlet-Temperature"], row["Outlet-Temperature"]) == (300.0, 340.0)
        assert (row["Inlet-Pressure"], row["PressureOutlet_bar"]) == (12.0, 11.5)
        assert stats["press_in"] == [12.0] and stats["press_out"] == [11.5]

    def test_the_reactor_aliases_are_exactly_these_four(self):
        """Documented one-to-one mappings, read from PipeDiams.glx (2026-11-02). Anything
        else added here has to be added to this test with its evidence."""
        from write_results.Pipeline.Population import reactor_populator as reactor

        assert reactor.REACTOR_SIGNAL_ALIASES == {
            "TemperatureInlet_C": "Inlet-Temperature",
            "TemperatureOutlet_C": "Outlet-Temperature",
            "PressureInlet_bar": "Inlet-Pressure",
            "PressureOutlet": "PressureOutlet_bar",
        }

    @staticmethod
    def reactor_case(**signals):
        """One case; each keyword is a GLX signal name -> value (names with a hyphen are
        passed through `**{...}`)."""
        return {"meta": {}, "cases": {"BoL_100": {
            "Inlet": {f"p{i}": {"signal": name, "value": value}
                      for i, (name, value) in enumerate(signals.items())}}}}

    def test_an_old_and_a_current_name_with_different_values_collide_and_nothing_is_written(self):
        """If both generations of a name occur and disagree, neither is trusted."""
        from write_results.Pipeline.Population import reactor_populator as reactor
        from write_results.Pipeline.Population.template_populator import parse_case_label

        component = self.reactor_case(**{"Inlet-Temperature": 301.0, "TemperatureInlet_C": 300.0})
        issues = []

        rows, _, stats = reactor.extract_reactor_operating_points(component, parse_case_label, issues=issues)

        assert rows[0]["Inlet-Temperature"] is None
        assert stats["temps"] == []
        assert len(issues) == 1 and issues[0].startswith("collision|Inlet-Temperature")

    def test_an_old_and_a_current_name_with_the_same_value_are_not_a_collision(self):
        from write_results.Pipeline.Population import reactor_populator as reactor
        from write_results.Pipeline.Population.template_populator import parse_case_label

        component = self.reactor_case(**{"Inlet-Temperature": 300.0, "TemperatureInlet_C": 300.0})
        issues = []

        rows, _, stats = reactor.extract_reactor_operating_points(component, parse_case_label, issues=issues)

        assert rows[0]["Inlet-Temperature"] == 300.0 and stats["temps"] == [300.0]
        assert issues == []

    def test_the_collision_reaches_the_run_report(self):
        from write_results.Pipeline.orchestrator import population_issue_messages

        messages = population_issue_messages([("AS_RX_CR_601", "collision|Inlet-Temperature is given by "
                                               "['Inlet-Temperature', 'TemperatureInlet_C'] with different values")])

        assert messages[0].startswith("signal collision, no value written: Inlet-Temperature")
        assert "AS_RX_CR_601" in messages[0]

    def test_an_untagged_reason_keeps_its_text_in_the_report(self):
        from write_results.Pipeline.orchestrator import population_issue_messages

        assert population_issue_messages([("A", "something plain"), ("B", "something plain")]) == [
            "something plain (2 component(s): A, B)"]

    def test_the_unit_text_in_a_header_does_not_decide_the_match(self):
        """'[degC]', '[\u00b0C]' and '[C]' name the same column; the quantity does."""
        from write_results.Pipeline.Population import reactor_populator as reactor

        assert reactor.header_key("Fluid inlet temperature [degC]") == reactor.header_key(
            "Fluid inlet temperature [\u00b0C]")

    def test_a_template_with_a_differently_worded_pressure_header_is_still_filled(self):
        """The real CR template says 'Pressure outlet'; the reactor's own table used to say
        'Pressure at outlet'. Either wording must reach the same column."""
        from write_results.Pipeline.Population import reactor_populator as reactor
        import openpyxl

        for wording in ("Pressure outlet [barg]", "Pressure at outlet [barg]"):
            ws = openpyxl.Workbook().active
            for column, text in enumerate(["System state", "Operating point", wording], 1):
                ws.cell(1, column, text)
            ws.cell(2, 1, "BoL")
            ws.cell(2, 2, "100")
            reactor.write_reactor_operating_points(
                ws, rows=[{"State": "BoL", "OperatingPoint": "100", "PressureOutlet_bar": 9.5}],
                index_map={}, helpers={"map_horizontal_headers": lambda *a, **k: {}})

            assert ws.cell(2, 3).value == pytest.approx(8.5), wording


class TestHeatExchangerIdentityIsTheRuns:
    """WP-2b. populate_he() used to write the config constants ('Nazara', 'V02',
    'PipeDiams') and the component name as the P&ID number. Every other populator, and the
    earlier real outputs (P&ID Number '00' for HE as for BV, CO and CR), write the values of
    the run."""

    @pytest.mark.parametrize("field, expected", [
        ("Project", "TestProject"), ("P&ID Revision", "R1"), ("P&ID Number", "P1"),
        ("Simulation file name", "BoL, EoL")])
    def test_general_information_identity(self, ran, field, expected):
        info = general_information(path_of(ran, fam.HE))

        assert info[field][0] == expected

    def test_a_second_run_with_other_values_writes_those(self, tmp_path, monkeypatch):
        world = build_world(tmp_path, monkeypatch, with_families=True)

        run(world, project="OtherProject", pid_revision="R9", pid_number="N77")

        info = general_information(path_of(world, fam.HE))
        assert (info["Project"][0], info["P&ID Revision"][0], info["P&ID Number"][0]) == (
            "OtherProject", "R9", "N77")


# Every header of the four-family world that stays empty, with the finding and work package
# that explain it. A header that is empty and NOT listed fails the test (a silent gap); a
# header that is listed and gets filled fails it too, so the list cannot go stale.
EXPLAINED_EMPTY = {
    (fam.HT, "OperatingPoints"): {
        "Mixture [mole fraction]": "I-20 WP-4: no populator receives the extracted species",
        "Temperature at outlet [\u00b0C]": "I-30: the real heater has no outlet-temperature signal, "
                                         "reported unavailable",
    },
    (fam.CO, "OperatingPoints"): {
        "Mixture [molefraction]": "I-20 WP-4: no populator receives the extracted species",
        "Coolant heat [W]": "I-23: no source signal is identified for it, reported unavailable",
        "Coolant temperature at inlet [C]": "I-19 WP-4: lost to the first-wins collision",
        "Coolant pressure at inlet [barg]": "I-19 WP-4: lost to the first-wins collision",
        "Coolant mass flow [kg/h]": "I-19 WP-4: lost to the first-wins collision",
    },
    (fam.HE, "OperatingPoints-HotSide"): {
        "Mixture [mole fraction]": "I-20 WP-4: no populator receives the extracted species",
    },
    (fam.HE, "OperatingPoints-ColdSide"): {
        "Mixture [mole fraction]": "I-20 WP-4: no populator receives the extracted species",
        "cp inlet [W/(mK)]": "I-24: the header names a conductivity unit; label or quantity "
                             "not established, so no signal is mapped",
    },
    (fam.CR, "OperatingPoints"): {
        "Mixture inlet [mole fraction]": "I-20 WP-4: no populator receives the extracted species",
        "Mixture outlet [molefraction]": "I-20 WP-4: no populator receives the extracted species",
        "Density inlet [kg/m3]": "I-25: second density column, side/position/meaning not "
                                 "established, so it is not copied from the first",
    },
}


class TestNoColumnIsSilentlyEmpty:

    @pytest.mark.parametrize("component, sheet", list(EXPLAINED_EMPTY), ids=lambda v: str(v))
    def test_every_empty_header_is_explained_and_every_explained_one_is_empty(self, ran, component, sheet):
        headers = sheet_headers(path_of(ran, component), sheet)[2:]
        filled = {h for values in sheet_values(path_of(ran, component), sheet).values() for h in values}

        empty = {h for h in headers if h not in filled}

        assert empty == set(EXPLAINED_EMPTY[(component, sheet)])
