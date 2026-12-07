"""
Write Results — WP-2: identity, merge and dispatch.

Ordinary tests of what WP-2 fixed (the register's settled scope):
  * block metadata survives the BoL/EoL merge, with a defined conflict policy;
  * a component's identity comes from the component list, and its TYPE decides
    which populator runs, not substrings of its name;
  * the GLX source is a plain file name and path, never a GT document object;
  * the header helpers have one explicit contract, and the populators use it;
  * the unit literals are the real characters;
  * type O (feedback) is filled from O.xlsx through the generic populator;
  * saved workbooks hold the independently specified values.

It also pins what is DELIBERATELY unchanged, because the decision is still open:
lifecycle filtering (register group A: a case name found in both files is still
taken from the later one) and the fate of OPU/S/B (group B: OPU stays a
`missing_template` failure).

Run with an explicit base temp directory on this machine:
    pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import importlib
import json
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pytest

from glx_fakes import FakeGlxDoc, FakePart, dataset
from write_results_world import (
    COMPONENTS, DEGREE_C, FB_T, FEEDBACK, OPU, PUMP, PU_T, PV_PIN, PV_POUT, PV_T, P_P, P_T,
    SENSOR, VALVE, build_world, long_name, op_cell, run, saved_files,
)

PLACEMENT = {("BoL", "100"): 0, ("BoL", "50"): 1, ("EoL", "100"): 2}


def barg(values):
    return tuple(v - 1.0 for v in values)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch)


@pytest.fixture
def fb_world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch, with_feedback=True)


@pytest.fixture
def extractor(monkeypatch, tmp_path, fake_gtisoft):
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    return importlib.import_module("write_results.Pipeline.Results_Extraction.glx_res_extractor")


def block(cases=None, **meta):
    return {"cases": cases or {}, "meta": meta}


# ======================================================================
# The merge keeps block metadata
# ======================================================================

class TestMergeKeepsMeta:

    def merge(self, *sources):
        from write_results.Pipeline.orchestrator import merge_glx_data
        return merge_glx_data(*sources)

    def test_a_blocks_meta_survives(self):
        merged = self.merge({"Res-A": block({"BoL_100": {}}, component_long="AS_A", plot_labels=["P"])})

        assert merged["Res-A"]["meta"]["component_long"] == "AS_A"
        assert merged["Res-A"]["meta"]["plot_labels"] == ["P"]
        assert "meta_conflicts" not in merged["Res-A"]["meta"]

    def test_a_property_the_sources_disagree_on_is_withheld_and_listed(self):
        """Not 'the first wins': two files that give different fail positions do not
        describe the same component, and a picked value would be a guess. The full
        policy and its tests are in test_write_results_lifecycle.py."""
        merged = self.merge({"Res-A": block(fail_position="NC")},
                            {"Res-A": block(fail_position="NO")})

        meta = merged["Res-A"]["meta"]
        assert "fail_position" not in meta
        assert meta["meta_conflicts"] == ["fail_position"]

    def test_plot_labels_are_united_in_order_and_positions_sorted(self):
        merged = self.merge({"Res-A": block(plot_labels=["P", "T"], positions=["Outlet"])},
                            {"Res-A": block(plot_labels=["T", "Rho"], positions=["Inlet"])})

        meta = merged["Res-A"]["meta"]
        assert meta["plot_labels"] == ["P", "T", "Rho"]
        assert meta["positions"] == ["Inlet", "Outlet"]

    def test_an_empty_valve_is_filled_from_the_other_source(self):
        merged = self.merge({"Res-A": block(valve={})}, {"Res-A": block(valve={"d": 15})})

        assert merged["Res-A"]["meta"]["valve"] == {"d": 15}

    def test_the_source_files_are_collected(self):
        merged = self.merge({"Res-A": block(source_file="BoL.glx")},
                            {"Res-A": block(source_file="EoL.glx")})

        meta = merged["Res-A"]["meta"]
        assert meta["source_file"] == "BoL.glx"
        assert meta["source_files"] == ["BoL.glx", "EoL.glx"]

    def test_merging_does_not_alias_the_sources(self):
        first = {"Res-A": block(valve={"d": 15}, plot_labels=["P"])}

        merged = self.merge(first)
        merged["Res-A"]["meta"]["valve"]["d"] = 0
        merged["Res-A"]["meta"]["plot_labels"].append("X")

        assert first["Res-A"]["meta"]["valve"] == {"d": 15}
        assert first["Res-A"]["meta"]["plot_labels"] == ["P"]



# ======================================================================
# The source is a plain name and path
# ======================================================================

class TestSourceFileIsPlain:

    def extract(self, extractor, **kwargs):
        doc = FakeGlxDoc(["BoL_100"], [FakePart("Res-P1", [dataset("Pressure_bar", [1], [2.0])])])
        return extractor.extract_res_results(doc=doc, parts=["Res-P1"], **kwargs)["data"]["Res-P1"]["meta"]

    def test_the_extractor_stores_the_file_name_and_path_as_strings(self, extractor):
        meta = self.extract(extractor, source_file=r"C:\runs\260513\BoL.glx")

        assert meta["source_file"] == "BoL.glx"
        assert meta["source_path"] == r"C:\runs\260513\BoL.glx"

    def test_the_whole_meta_is_json_serialisable(self, extractor):
        meta = self.extract(extractor, source_file="BoL.glx")

        json.dumps(meta)                # a document object in it would raise

    def test_without_a_source_no_document_object_is_stored(self, extractor):
        meta = self.extract(extractor)

        assert "source_file" not in meta
        json.dumps(meta)


# ======================================================================
# One explicit contract for the header lookups
# ======================================================================

def op_sheet(*headers):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["System state", "Operating point", *headers])
    return ws


def real_helpers():
    """What populate_templates_from_memory() hands the populators."""
    import write_results.Pipeline.Population.template_populator as tp
    return {"map_horizontal_headers":
            lambda ws, labels, *, diag=False: tp.map_horizontal_headers(ws, labels, diag=diag)}


class TestSheetHelpers:

    def test_header_text_columns_returns_the_text_as_written(self):
        from write_results.Pipeline.Population.sheet_helpers import header_text_columns

        ws = op_sheet(f"Fluid inlet temperature [{DEGREE_C}]", None, "Pressure at inlet [barg]")

        assert header_text_columns(ws) == {
            f"Fluid inlet temperature [{DEGREE_C}]": 3, "Pressure at inlet [barg]": 5}

    def test_canonical_columns_goes_through_the_shared_helper_with_its_real_signature(self):
        from write_results.Pipeline.Population.sheet_helpers import canonical_columns

        ws = op_sheet(f"Temperature [{DEGREE_C}]", "Pressure [barg]")

        assert canonical_columns(ws, real_helpers(), ["Temperature_C", "Pressure_bar"]) == {
            "Temperature_C": 3, "Pressure_bar": 4}

    def test_canonical_columns_without_helpers_is_empty(self):
        from write_results.Pipeline.Population.sheet_helpers import canonical_columns

        assert canonical_columns(op_sheet("Pressure [barg]"), None, ["Pressure_bar"]) == {}

    def test_label_rows_normalises_case_and_spaces(self):
        from write_results.Pipeline.Population.sheet_helpers import label_rows, norm_label

        ws = openpyxl.Workbook().active
        ws["A2"], ws["A3"], ws["A5"] = "Fluid  inlet MIN temperature", "Project", "Project"

        rows = label_rows(ws)

        assert rows[norm_label("fluid inlet min temperature")] == 2
        assert rows["project"] == 3                  # the first occurrence wins


class TestPopulatorsUseTheContract:

    def test_valve_wrapper_reads_the_template_headers(self):
        from write_results.Pipeline.Population.valve_populator import (
            VALVE_RESULT_TO_LABEL, get_header_map_for_sheet,
        )

        ws = op_sheet(*[VALVE_RESULT_TO_LABEL[k] for k in ("TemperatureInlet_C", "PressureInlet_bar")])

        columns = get_header_map_for_sheet(ws, real_helpers())

        assert columns == {VALVE_RESULT_TO_LABEL["TemperatureInlet_C"]: 3,
                           VALVE_RESULT_TO_LABEL["PressureInlet_bar"]: 4}

    def test_sensor_wrapper_maps_canonical_labels(self):
        from write_results.Pipeline.Population.sensor_populator import get_header_map_for_sheet

        ws = op_sheet("Pressure [barg]", f"Temperature [{DEGREE_C}]")

        assert get_header_map_for_sheet(ws, real_helpers(), ["Pressure_bar", "Temperature_C"]) == {
            "Pressure_bar": 3, "Temperature_C": 4}

    @pytest.mark.parametrize("module", ["reactor_populator", "he_populator"])
    def test_reactor_and_he_wrappers_read_the_template_headers(self, module):
        wrapper = importlib.import_module(
            f"write_results.Pipeline.Population.{module}").get_header_map_for_sheet

        assert wrapper(op_sheet("Mass flow [kg/h]"), real_helpers()) == {"Mass flow [kg/h]": 3}

    def test_pump_writes_temperature_and_pressure_and_no_longer_crashes(self):
        from write_results.Pipeline.Population.pump_populator import write_pump_operating_points

        ws = op_sheet(f"Temperature inlet [{DEGREE_C}]", "Pressure inlet [barg]")
        ws.append(["BoL", 100])

        write_pump_operating_points(
            ws, rows=[{"State": "BoL", "OP": 100, "TemperatureInlet_C": 20.0, "PressureInlet_bar": 3.0}],
            helpers=real_helpers())

        assert ws.cell(2, 3).value == 20.0
        assert ws.cell(2, 4).value is not None             # the offset is WP-3's

    def test_heater_writes_temperature(self):
        from write_results.Pipeline.Population.heater_populator import write_heater_operating_points

        ws = op_sheet(f"Temperature inlet [{DEGREE_C}]")
        ws.append(["EoL", 50])

        write_heater_operating_points(
            ws, rows=[{"State": "EoL", "OP": 50, "TemperatureInlet_C": 55.0}], helpers=real_helpers())

        assert ws.cell(2, 3).value == 55.0

    def test_compressor_writes_temperature(self):
        from write_results.Pipeline.Population.compressor_populator import write_compressor_operating_points

        ws = op_sheet(f"Temperature inlet [{DEGREE_C}]")
        ws.append(["BoL", 100])

        write_compressor_operating_points(
            ws, rows=[{"State": "BoL", "OP": 100, "TemperatureInlet_C": 60.0}], helpers=real_helpers())

        assert ws.cell(2, 3).value == 60.0

    def test_the_mixture_writers_write_instead_of_silently_skipping(self):
        from write_results.Pipeline.Population.compressor_populator import write_compressor_mixtures
        from write_results.Pipeline.Population.heater_populator import write_heater_mixtures

        for writer, label, value in ((write_compressor_mixtures, "Mixture_O2_molefrac", 0.2112),
                                     (write_heater_mixtures, "Mixture_MeOHl_molefraction", 0.5)):
            ws = op_sheet(label)
            ws.append(["BoL", 100])

            writer(ws, rows=[{"State": "BoL", "OP": 100, label: value}], helpers=real_helpers())

            assert ws.cell(2, 3).value == pytest.approx(value), label


# ======================================================================
# Unit literals are the real characters
# ======================================================================

class TestUnitLiterals:

    def test_the_real_degree_c_unit_is_classified_as_temperature(self, extractor):
        assert extractor._param_from_unit(DEGREE_C) == "temperature"

    def test_a_plain_c_unit_still_is(self, extractor):
        assert extractor._param_from_unit("C") == "temperature"

    def test_the_suffix_map_yields_the_real_degree_c(self, extractor):
        assert extractor._UNIT_SUFFIX_MAP["c"] == DEGREE_C
        assert extractor._param_from_unit(extractor._UNIT_SUFFIX_MAP["c"]) == "temperature"

    def test_the_specific_heat_unit_with_a_middle_dot_is_known(self, extractor):
        assert extractor._param_from_unit("J/kg\u00b7K") == "specific_heat"

    def test_no_label_or_unit_table_keeps_a_double_encoded_character(self, extractor):
        from write_results.Pipeline.Population.valve_populator import VALVE_RESULT_TO_LABEL

        text = " ".join(list(VALVE_RESULT_TO_LABEL.values()) + list(extractor.PARAM_BY_UNIT)
                        + list(extractor._UNIT_SUFFIX_MAP.values()))

        assert "\u00c2" not in text

    def test_the_valve_temperature_label_equals_the_real_template_header(self):
        from write_results.Pipeline.Population.valve_populator import VALVE_RESULT_TO_LABEL

        assert VALVE_RESULT_TO_LABEL["TemperatureInlet_C"] == f"Fluid inlet temperature [{DEGREE_C}]"

    def test_the_he_temperature_labels_are_the_real_headers(self):
        source = open(importlib.import_module(
            "write_results.Pipeline.Population.he_populator").__file__, encoding="utf-8-sig").read()

        assert f"Temperature inlet [{DEGREE_C}]" in source
        assert "\u00c2\u00b0" not in source


# ======================================================================
# Dispatch is by the component's type
# ======================================================================

def minimal_template(path):
    wb = openpyxl.Workbook()
    wb.active.title = "GeneralInformation"
    wb.create_sheet("OperatingPoints")
    wb.save(path)


class TestDispatchByType:

    @pytest.fixture
    def dispatch(self, tmp_path, monkeypatch):
        """Run populate_templates_from_memory() for one component and say which
        populator was chosen. The populators are spies that do not call through."""
        import write_results.Pipeline.Population.template_populator as tp

        chosen = []
        for name, label in (("populate_he", "he"), ("populate_reactor", "reactor"),
                            ("populate_compressor", "compressor"), ("populate_heater", "heater"),
                            ("populate_pump", "pump"), ("populate_valve", "valve"),
                            ("populate_sensor", "sensor"),
                            ("populate_simple_component", "generic")):
            monkeypatch.setattr(tp, name, lambda *, _l=label, **kw: chosen.append(_l))

        template = tmp_path / "T.xlsx"
        minimal_template(template)

        def run_one(meta):
            chosen.clear()
            tp.populate_templates_from_memory(
                data_map={"Res-X": {"cases": {}, "meta": meta}},
                template_xlsx=str(template), out_dir=str(tmp_path / "out"),
                project="p", pid_revision="r", pid_number="n", diag=False)
            return chosen[0]

        return run_one

    @pytest.mark.parametrize("ctype, expected", [
        ("HE", "he"), ("CR", "reactor"), ("CO", "compressor"), ("HT", "heater"), ("PU", "pump"),
        ("PV", "valve"), ("BV", "valve"), ("CV", "valve"), ("P", "sensor"), ("FT", "sensor"),
        ("T", "sensor"), ("O", "generic"), ("TK", "generic"), ("WS", "generic"),
    ])
    def test_the_type_decides(self, dispatch, ctype, expected):
        assert dispatch({"component_type": ctype, "component_long": "AS_AX_X_1",
                         "name_short": "AX_X_1"}) == expected

    @pytest.mark.parametrize("long_name_, ctype, expected", [
        # "CO" is the functional-unit code of every component of that unit:
        ("CO_AX_PV_201", "PV", "valve"),
        # the feedback valve OCO contains "CO":
        ("AS_AX_OCO_201", "O", "generic"),
        # "PU" is inside OPU and "HE" inside any name that has it:
        ("AS_AX_BV_THE_1", "BV", "valve"),
        ("CR_AX_P_101", "P", "sensor"),
    ])
    def test_a_name_substring_does_not_misroute_a_component(self, dispatch, long_name_, ctype, expected):
        assert dispatch({"component_type": ctype, "component_long": long_name_,
                         "name_short": long_name_.split("_", 1)[1]}) == expected

    def test_without_a_type_the_old_name_detectors_are_still_the_fallback(self, dispatch):
        """Pinned: a caller that supplies no type gets the previous behaviour."""
        assert dispatch({"component_long": "AS_AX_PU_301", "name_short": "AX_PU_301"}) == "pump"
        assert dispatch({"component_long": "AS_AX_TK_301", "name_short": "TK_301"}) == "generic"


# ======================================================================
# End to end: identity, populators and saved cell values
# ======================================================================

def cells(world, component, header, expected):
    path = world.output / f"{long_name(component)}.xlsx"
    for (state, op), index in PLACEMENT.items():
        actual = op_cell(path, state, op, header)
        assert actual == pytest.approx(expected[index]), (
            f"{long_name(component)} {state}/{op} '{header}': {actual!r}, expected {expected[index]}")


class TestEndToEnd:

    def test_workbooks_carry_the_components_long_name(self, world):
        run(world)

        assert saved_files(world) == sorted(f"{long_name(c)}.xlsx" for c in COMPONENTS)

    def test_each_component_reaches_its_own_populator(self, world, monkeypatch):
        import write_results.Pipeline.Population.template_populator as tp

        calls = []
        for kind, attribute in (("valve", "populate_valve"), ("pump", "populate_pump"),
                                ("sensor", "populate_sensor"),
                                ("generic", "populate_simple_component")):
            monkeypatch.setattr(tp, attribute, lambda *, _kind=kind, **kw: calls.append(_kind))

        run(world)

        assert sorted(calls) == ["pump", "sensor", "valve"]

    def test_each_component_knows_its_identity_and_its_meta_is_plain(self, world, monkeypatch):
        import write_results.Pipeline.Population.template_populator as tp

        seen = {}
        for attribute in ("populate_valve", "populate_pump", "populate_sensor"):
            monkeypatch.setattr(tp, attribute,
                                lambda **kw: seen.update({kw["component_obj"]["meta"]["component_long"]:
                                                          kw["component_obj"]["meta"]}))

        run(world)

        assert set(seen) == {long_name(c) for c in COMPONENTS}
        valve = seen[long_name(VALVE)]
        assert (valve["name_short"], valve["component_type"], valve["raw_type"], valve["pid"]) == (
            "AX_PV_201", "PV", "PV", "AX_PV_201")
        assert valve["source_files"] == ["BoL.glx", "EoL.glx"]
        json.dumps(valve)                              # nothing but plain values

    def test_valve_operating_points_hold_the_specified_values_per_case(self, world):
        run(world)

        cells(world, VALVE, "Fluid inlet temperature", PV_T)
        cells(world, VALVE, "Pressure at inlet", barg(PV_PIN))
        cells(world, VALVE, "Pressure at outlet", barg(PV_POUT))
        cells(world, VALVE, "Pressure drop", tuple(i - o for i, o in zip(PV_PIN, PV_POUT)))

    def test_pump_temperatures_hold_the_specified_values_per_case(self, world):
        run(world)

        cells(world, PUMP, "Temperature inlet", PU_T)

    def test_sensor_operating_points_hold_the_specified_values_per_case(self, world):
        run(world)

        cells(world, SENSOR, "Pressure", barg(P_P))
        cells(world, SENSOR, "Temperature", P_T)

    def test_a_case_a_component_does_not_have_stays_empty(self, world):
        """EoL has one case (EoL_100); the EoL_50 row must not receive BoL data."""
        run(world)

        path = world.output / f"{long_name(VALVE)}.xlsx"
        assert op_cell(path, "EoL", "50", "Pressure at inlet") is None

    def test_the_general_information_is_filled_for_the_valve(self, world):
        run(world)

        ws = openpyxl.load_workbook(world.output / f"{long_name(VALVE)}.xlsx")["GeneralInformation"]
        values = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
        assert values["Project"] == "TestProject"
        assert values["P&ID Revision"] == "R1"
        assert values["P&ID Number"] == "P1"

    def test_the_run_is_successful_with_no_failed_component(self, world):
        result = run(world)

        assert result.status == "successful"
        assert result.components.failed == 0


class TestFeedbackTypeO:
    """Decision D-WR-2: type O is filled from O.xlsx through the generic populator."""

    def test_a_feedback_valve_gets_a_workbook_built_from_o_xlsx(self, fb_world):
        run(fb_world)

        assert f"{long_name(FEEDBACK)}.xlsx" in saved_files(fb_world)

    def test_its_operating_points_are_filled_and_its_source_file_named(self, fb_world):
        run(fb_world)
        path = fb_world.output / f"{long_name(FEEDBACK)}.xlsx"

        for (state, op), index in PLACEMENT.items():
            assert op_cell(path, state, op, "Temperature") == pytest.approx(FB_T[index])
        ws = openpyxl.load_workbook(path)["GeneralInformation"]
        values = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
        assert values["Simulation file name"] == "BoL.glx"

    def test_it_is_not_sent_to_the_valve_populator_which_skips_feedback_valves(
            self, fb_world, monkeypatch):
        import write_results.Pipeline.Population.template_populator as tp

        seen = []
        real = tp.populate_valve
        monkeypatch.setattr(tp, "populate_valve",
                            lambda **kw: seen.append(kw["component_obj"]["meta"]["component_type"]) or real(**kw))

        run(fb_world)

        assert "O" not in seen


class TestDeferredDecisionsAreExplicit:
    """Behaviour pinned on purpose: OPU reported as missing_template is the group B ruling
    (2026-12-07, "report them"); the EoL time series from the BoL document is WP-6, not done yet."""

    def test_opu_stays_a_missing_template_failure_group_b(self, fb_world):
        result = run(fb_world)

        failed = pd.read_excel(fb_world.failed_xlsx)
        assert list(failed["reason"]) == ["missing_template"]
        assert list(failed["component_name_short"]) == [OPU[1]]
        assert result.status == "partial"
        assert result.components.as_dict() == {
            "requested": 5, "written": 4, "skipped": 0, "failed": 1, "unprocessed": 0}

    def test_the_eol_time_series_is_still_read_from_the_bol_document_group_a(
            self, fb_world, monkeypatch):
        seen = []
        monkeypatch.setattr(fb_world.orch, "extract_sensor_timeseries",
                            lambda *, doc, sensor_names, case_mode: seen.append(doc.label) or {})
        monkeypatch.setattr(fb_world.orch, "write_sensor_timeseries_csvs", lambda data, *, base_dir: None)

        run(fb_world, extract_time_series=True, ts_case_mode="eol")

        assert seen == ["BoL"]
