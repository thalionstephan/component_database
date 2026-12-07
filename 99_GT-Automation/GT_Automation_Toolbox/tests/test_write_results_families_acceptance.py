"""
Write Results, the four activated populators — acceptance tests for what is STILL wrong.

Each test is `xfail(strict=True, raises=AssertionError)` and names its work package:
  * strict: when the fix lands the test XPASSes and fails the run, so the marker has to
    be removed in that change;
  * raises=AssertionError: only a wrong RESULT counts as the expected failure; a crash or
    a missing file shows up as a real failure.

The expected values come from the fake inputs (write_results_families.py), never from
the code. Gauge pressure is absolute minus 1.0 bar (D-WR-3, ruled); the WP-3 pressure and
precision tests that used to be pinned here are now ordinary tests in test_write_results_wp3.py.

WP-2b (template-header compatibility and project/revision propagation) was accepted by the
owner as a label on 2026-11-02; its tests are ordinary tests in test_write_results_families.py.
What stays here is WP-4: the compressor coolant collision and the mixture output.
"""
import pytest

import write_results_families as fam
from write_results_world import (
    assert_column, general_information, long_name, path_of, run_families_world, sheet_values,
)


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    yield from run_families_world(tmp_path_factory)


def pending(work_package, why):
    return pytest.mark.xfail(strict=True, raises=AssertionError,
                             reason=f"{work_package}: {why}")


def barg(values):
    return tuple(v - 1.0 for v in values)


# ---------------------------------------------------------------- WP-4: collisions and mixtures

class TestCompressorCoolant:
    """The coolant signals of a compressor share position and parameter with the fluid
    signals ('Inlet' + temperature, 'Inlet' + pressure, '' + mass). The extractor keeps the
    FIRST dataset per position and parameter (register I-6), so in this fake, where the
    fluid datasets come first, the coolant ones are dropped. Which one wins in a real
    GLX depends on its dataset order; that has not been seen in a real file."""

    WHY = ("I-19 (WP-4): the extractor keeps the first dataset per position and parameter, so the "
           "coolant signal is lost (I-6)")

    @pending("WP-4", WHY)
    def test_coolant_operating_point_columns(self, ran):
        co = fam.CO_DATA
        assert_column(ran, fam.CO, "OperatingPoints", "Coolant temperature at inlet [C]",
                      co["Coolant_TemperatureInlet_C"][1])
        assert_column(ran, fam.CO, "OperatingPoints", "Coolant mass flow [kg/h]",
                      co["Coolant_MassFlow_kgh"][1])
        assert_column(ran, fam.CO, "OperatingPoints", "Coolant pressure at inlet [barg]",
                      barg(co["Coolant_PressureInlet_bar"][1]))

    @pending("WP-4", WHY)
    def test_coolant_general_information(self, ran):
        info = general_information(path_of(ran, fam.CO))

        assert info["Coolant inlet min temperature"][0] == pytest.approx(30.0)
        assert info["Coolant inlet max temperature"][0] == pytest.approx(32.0)
        assert info["Coolant inlet min pressure"][0] == pytest.approx(2.0 - 1.0)
        assert info["Coolant inlet max pressure"][0] == pytest.approx(2.2 - 1.0)
        assert info["Coolant max mass flow"][0] == pytest.approx(520.0)


def fractions_in(cell, fractions):
    """Every fraction appears in the cell's text. The representation (a number, a string
    like 'N2:0.700; H2:0.300') is not specified yet, so only the information is checked."""
    text = str(cell)
    return all(f"{value:g}" in text for value in fractions)


# component, sheet, header, {(state, op): fractions the cell has to carry}
MIXTURE_CELLS = [
    pytest.param(fam.HT, "OperatingPoints", "Mixture [mole fraction]",
                 {("BoL", "100"): [0.30], ("BoL", "50"): [0.31], ("EoL", "100"): [0.32]}, id="HT"),
    pytest.param(fam.CO, "OperatingPoints", "Mixture [molefraction]",
                 {("BoL", "100"): [0.21, 0.79, 0.001], ("EoL", "100"): [0.19, 0.77, 0.003]}, id="CO"),
    pytest.param(fam.HE, "OperatingPoints-HotSide", "Mixture [mole fraction]",
                 {("BoL", "100"): [0.8, 0.2], ("EoL", "100"): [0.6, 0.4]}, id="HE-hot"),
    pytest.param(fam.HE, "OperatingPoints-ColdSide", "Mixture [mole fraction]",
                 {("BoL", "100"): [0.6, 0.4], ("EoL", "100"): [0.4, 0.6]}, id="HE-cold"),
    pytest.param(fam.CR, "OperatingPoints", "Mixture inlet [mole fraction]",
                 {("BoL", "100"): [0.70, 0.30], ("EoL", "100"): [0.68, 0.32]}, id="CR-inlet"),
    pytest.param(fam.CR, "OperatingPoints", "Mixture outlet [molefraction]",
                 {("BoL", "100"): [0.55, 0.45], ("EoL", "100"): [0.53, 0.47]}, id="CR-outlet"),
]


class TestMixtureOutput:

    @pytest.mark.parametrize("component, sheet, header, expected", MIXTURE_CELLS)
    @pending("WP-4", "I-20: no populator receives the extracted species: the extractor files them under "
                     "case['species'], the orchestrator passes empty fluid information, and the heater/"
                     "compressor look for the names in the parameter map; "
                     "'H2' is not in the extractor's species list")
    def test_the_mixture_cell_carries_the_species_fractions_of_its_case(
            self, ran, component, sheet, header, expected):
        found = sheet_values(path_of(ran, component), sheet)

        for key, fractions in expected.items():
            cell = found.get(key, {}).get(header)
            assert cell is not None and fractions_in(cell, fractions), (
                f"{long_name(component)} {sheet} {key} '{header}': {cell!r}, expected {fractions}")

    @pending("WP-4", "I-20: outlet species have no bucket of their own: 'Outlet-Mixture_N2_molefrac' lands in "
                     "Inlet_Mixture and overwrites the inlet fraction")
    def test_outlet_species_do_not_overwrite_the_inlet_species(self, ran):
        from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

        part = f"Res-{fam.CR[1]}"
        block = extract_res_results(doc=ran.bol_doc, parts=[part],
                                    res_to_long={part: long_name(fam.CR)})["data"][part]

        inlet = block["cases"]["BoL_100"]["species"]["Inlet_Mixture"]
        assert inlet["N2"] == pytest.approx(0.70)

    @pending("WP-4", "I-20: 'H2' is not in the extractor's species list, although the reactor's own signal list "
                     "names 'Inlet-Mixture_H2_molefrac'; the plot is filed as a plain signal instead")
    def test_hydrogen_is_extracted_as_a_species(self, ran):
        from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

        part = f"Res-{fam.CR[1]}"
        block = extract_res_results(doc=ran.bol_doc, parts=[part],
                                    res_to_long={part: long_name(fam.CR)})["data"][part]

        assert block["cases"]["BoL_100"]["species"]["Inlet_Mixture"].get("H2") is not None
