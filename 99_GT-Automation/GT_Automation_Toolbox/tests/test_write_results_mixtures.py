"""
Write Results WP-4 (register I-20): the mixture cell of the heater, compressor, heat exchanger
and reactor carries the composition string of its case, `format_mixture_str` text such as
`N2:0.700; H2:0.300`.

The blocks are built with `result_interpreter.build_block` from species datasets (incl. H2
and an outlet bucket), the fluid information with `fluid_info_for`, and the workbooks are the
generated family templates of write_results_families.py (headers copied from the real ones).
Expected strings are worked out from the inputs here, never read back from the code.
"""
import sys
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import write_results_families as fam  # noqa: E402
from write_results.Pipeline.Population.template_populator import populate_templates_from_memory  # noqa: E402
from write_results.Pipeline.Results_Extraction.result_interpreter import build_block, fluid_info_for  # noqa: E402

CASES = ("BoL_100", "BoL_50", "EoL_100")


def entries(data, pick=(0, 1, 2)):
    out = []
    for label, (unit, values) in data.items():
        out.append((label, unit, {CASES[i]: values[i] for i in pick}))
    return out


def species(label_values):
    return [(label, "", {c: v for c, v in zip(CASES, values)}) for label, values in label_values.items()]


HT_SPECIES = {"Mixture_N2_molefrac": (0.70, 0.69, 0.68), "Mixture_H2_molefrac": (0.30, 0.31, 0.32)}
CO_SPECIES = {"Mixture_O2_molefrac": (0.21, 0.20, 0.19), "Mixture_N2_molefrac": (0.79, 0.78, 0.77)}

# family, species datasets, sheet, header, {(state, op): expected text}
CASE_TEXT = [
    pytest.param("HT", fam.HT, fam.HT_DATA, HT_SPECIES, "OperatingPoints", "Mixture [mole fraction]",
                 {("BoL", "100"): "N2:0.700; H2:0.300", ("BoL", "50"): "N2:0.690; H2:0.310",
                  ("EoL", "100"): "N2:0.680; H2:0.320"}, id="HT"),
    pytest.param("CO", fam.CO, fam.CO_DATA, CO_SPECIES, "OperatingPoints", "Mixture [molefraction]",
                 {("BoL", "100"): "N2:0.790; O2:0.210", ("EoL", "100"): "N2:0.770; O2:0.190"}, id="CO"),
    pytest.param("HE", fam.HE, {**fam.HE_HOT, **fam.HE_COLD}, fam.HE_MIXTURE, "OperatingPoints-HotSide",
                 "Mixture [mole fraction]",
                 {("BoL", "100"): "H2Og:0.800; N2:0.200", ("EoL", "100"): "H2Og:0.600; N2:0.400"}, id="HE-hot"),
    pytest.param("HE", fam.HE, {**fam.HE_HOT, **fam.HE_COLD}, fam.HE_MIXTURE, "OperatingPoints-ColdSide",
                 "Mixture [mole fraction]",
                 {("BoL", "100"): "H2Ol:0.600; CoolantWaterGlycol5050:0.400",
                  ("EoL", "100"): "CoolantWaterGlycol5050:0.600; H2Ol:0.400"}, id="HE-cold"),
    pytest.param("CR", fam.CR, fam.CR_DATA, fam.CR_MIXTURE, "OperatingPoints", "Mixture inlet [mole fraction]",
                 {("BoL", "100"): "N2:0.700; H2:0.300", ("EoL", "100"): "N2:0.680; H2:0.320"}, id="CR-inlet"),
    pytest.param("CR", fam.CR, fam.CR_DATA, fam.CR_MIXTURE, "OperatingPoints", "Mixture outlet [molefraction]",
                 {("BoL", "100"): "N2:0.550; H2:0.450", ("EoL", "100"): "N2:0.530; H2:0.470"}, id="CR-outlet"),
]


def populate(tmp_path, name, component, data, spec, fluid_info=True):
    fam.write_family_templates(tmp_path)
    long = f"{component[0]}_{component[1]}"
    block = build_block(f"Res-{component[1]}", long, entries(data) + species(spec),
                        source_file="x.glx", resolved_via="test")
    populate_templates_from_memory(
        data_map={f"Res-{component[1]}": block},
        template_xlsx=str(tmp_path / f"{name}.xlsx"), out_dir=str(tmp_path / "out"),
        project="P", pid_revision="1", pid_number="1",
        fluid_info_by_component_and_case=fluid_info_for({f"Res-{component[1]}": block}) if fluid_info else {},
        diag=False, issues=[])
    return openpyxl.load_workbook(tmp_path / "out" / f"{long}.xlsx"), block


def cells(wb, sheet, header):
    ws = wb[sheet]
    col = next(c for c in range(1, ws.max_column + 1) if str(ws.cell(1, c).value or "").strip() == header)
    return {(str(ws.cell(r, 1).value), str(ws.cell(r, 2).value)): ws.cell(r, col).value
            for r in range(2, ws.max_row + 1)}


@pytest.mark.parametrize("name, component, data, spec, sheet, header, expected", CASE_TEXT)
def test_the_mixture_cell_holds_the_composition_string_of_its_case(
        tmp_path, name, component, data, spec, sheet, header, expected):
    wb, block = populate(tmp_path, name, component, data, spec)
    if name == "CR":
        # outlet and inlet species stay apart in the block (Outlet_Mixture bucket)
        assert block["cases"]["BoL_100"]["species"]["Outlet_Mixture"]["H2"] == pytest.approx(0.45)
    found = cells(wb, sheet, header)
    for key, text in expected.items():
        assert found[key] == text, (name, key)


@pytest.mark.parametrize("name, component, data, spec, sheet, header, expected", CASE_TEXT[:1] + CASE_TEXT[2:3])
def test_without_fluid_information_the_mixture_cells_stay_empty(
        tmp_path, name, component, data, spec, sheet, header, expected):
    wb, _ = populate(tmp_path, name, component, data, spec, fluid_info=False)
    assert all(v is None for v in cells(wb, sheet, header).values())


def test_only_rows_of_the_cases_are_written(tmp_path):
    wb, _ = populate(tmp_path, "HT", fam.HT, fam.HT_DATA, HT_SPECIES)
    written = {k for k, v in cells(wb, "OperatingPoints", "Mixture [mole fraction]").items() if v}
    assert written == {("BoL", "100"), ("BoL", "50"), ("EoL", "100")}
