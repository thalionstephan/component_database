"""
WP-R6 -- Excel fill-in: one row index, one label writer, one sheet finder, one issue reporter,
one pressure-drop helper (REFACTORING_PLAN.md, decisions D-RF-3, D-RF-4, settled S-3).

Built from the inputs: the numbers are worked out here, not read back from the code.
"""
import json
from pathlib import Path

import openpyxl
import pytest

from write_results.Pipeline import config, soc
from write_results.Pipeline.Population import (
    compressor_populator, he_populator, heater_populator, reactor_populator,
    sensor_populator, simple_component_populator, valve_populator,
)
from write_results.Pipeline.Population import template_populator as tp
from write_results.Pipeline.Population.pressure import pressure_drop
from write_results.Pipeline.Population.sheet_helpers import (
    GI_SHEET_NAMES, find_sheet, issue_list, label_rows, norm_label, op_row, op_row_index,
    report_issue, report_negative_drop, write_label_values,
)
from write_results.Pipeline.Results_Creation.summary_writer import SummaryWriter

TEMPLATES = (Path(__file__).resolve().parents[1] / "write_results"
             / "01_Template_Process_Data_For_Components")


def helpers():
    return {
        "issues": {"list": []},
        "map_horizontal_headers":
            lambda ws, labels, *, diag=False: tp.map_horizontal_headers(ws, labels, diag=diag),
        "format_mixture_str": tp.format_mixture_str,
        "parse_case_label": tp.parse_case_label,
        "write_first_page": tp.write_first_page,
    }


def op_sheet(*headers, rows=(("BoL", 100),)):
    ws = openpyxl.Workbook().active
    for column, text in enumerate(["System state", "Operating point", *headers], 1):
        ws.cell(1, column, text)
    for i, (state, op) in enumerate(rows, 2):
        ws.cell(i, 1, state)
        ws.cell(i, 2, op)
    return ws


def negative_drops(h):
    return [m for m in h["issues"]["list"] if m.startswith("negdp|")]


# ------------------------------------------------------------------ pressure_drop

class TestPressureDrop:

    def test_inlet_minus_outlet(self):
        assert pressure_drop(3.0, 2.25) == pytest.approx(0.75, abs=1e-12)

    def test_a_direct_value_wins(self):
        assert pressure_drop(3.0, 2.0, direct=0.05) == pytest.approx(0.05, abs=1e-12)

    def test_a_direct_value_that_is_no_number_falls_back(self):
        assert pressure_drop(3.0, 2.0, direct="n/a") == pytest.approx(1.0, abs=1e-12)

    def test_nothing_to_compute_is_none(self):
        assert pressure_drop(None, 2.0) is None
        assert pressure_drop(3.0, None) is None
        assert pressure_drop("x", 2.0) is None

    def test_a_negative_drop_is_not_clamped(self):
        assert pressure_drop(2.0, 2.5) == pytest.approx(-0.5, abs=1e-12)
        assert pressure_drop(2.0, 2.5, direct=-0.125) == pytest.approx(-0.125, abs=1e-12)

    def test_the_old_clamping_helper_is_gone(self):
        assert not hasattr(tp, "compute_dp")


# ------------------------------------------------------------------ S-3 labels

class TestSimplePopulatorFirstPageLabels:
    """S-3: the templates say `Fluid min density` / `Fluid min mass flow`; the simple
    populator wrote `Fluid inlet min ...`, which no template has, so nothing was written."""

    LABELS = ("Fluid min density", "Fluid max density", "Fluid min mass flow", "Fluid max mass flow")

    def test_the_four_labels_are_written_for_a_simple_component(self):
        wb = openpyxl.Workbook()
        gi = wb.active
        gi.title = "GeneralInformation"
        for row, label in enumerate(self.LABELS, 1):
            gi.cell(row, 1, label)
        op = wb.create_sheet("OperatingPoints")
        op.cell(1, 1, "System state")
        op.cell(1, 2, "Operating point")
        component = {
            "meta": {"component_long": "X_1", "name_short": "X_1",
                     "plot_labels": ["DensityInlet_kgm3", "MassFlow_kgh"]},
            "cases": {
                "BoL_100": {"In": {"p": {"signal": "DensityInlet_kgm3", "value": 850.0},
                                   "m": {"signal": "MassFlow_kgh", "value": 120.0}}},
                "EoL_100": {"In": {"p": {"signal": "DensityInlet_kgm3", "value": 910.5},
                                   "m": {"signal": "MassFlow_kgh", "value": 80.25}}},
            },
        }

        simple_component_populator.populate_simple_component(
            wb=wb, component_obj=component, project="P", pid_revision="A", pid_number="1",
            helpers=helpers(), var_to_label=tp.VAR_TO_LABEL, fluid_name_map={})

        values = {gi.cell(r, 1).value: gi.cell(r, 2).value for r in range(1, 5)}
        assert values == {"Fluid min density": 850.0, "Fluid max density": 910.5,
                          "Fluid min mass flow": 80.25, "Fluid max mass flow": 120.0}

    def test_no_populator_uses_the_label_no_template_has(self):
        folder = Path(simple_component_populator.__file__).parent
        for path in folder.glob("*.py"):
            assert "Fluid inlet min density" not in path.read_text(encoding="utf-8-sig")
            assert "Fluid inlet min mass flow" not in path.read_text(encoding="utf-8-sig")


# ------------------------------------------------------------------ the row index

class TestOpRowIndex:

    def test_state_and_integer_operating_point(self):
        ws = op_sheet(rows=(("BoL", 100), ("BoL", "20"), ("EoL", 100)))
        index = op_row_index(ws)

        assert op_row(index, "BoL", 100) == 2
        assert op_row(index, "BoL", 20) == 3          # the template holds the text "20"
        assert op_row(index, "BoL", "20") == 3        # and a case label may give it as text
        assert op_row(index, "EoL", 100) == 4
        assert op_row(index, "EoL", 20) is None
        assert op_row(index, "BoL", 7) is None

    def test_the_state_ignores_case_and_spacing(self):
        index = op_row_index(op_sheet(rows=(("  BoL ", 100),)))
        assert op_row(index, "bol", 100) == 2

    def test_the_first_row_wins_for_a_repeated_key(self):
        index = op_row_index(op_sheet(rows=(("BoL", 100), ("BoL", 100))))
        assert op_row(index, "BoL", 100) == 2

    def test_rows_without_a_number_or_state_are_not_indexed(self):
        ws = op_sheet(rows=((None, 100), ("BoL", None), ("BoL", "abc"), ("BoL", 5)))
        assert op_row_index(ws) == {("bol", 5): 5}

    def test_the_soc_rows_follow_the_one_assignment(self):
        ws = op_sheet(rows=(("BoL", "SOC-LP"), ("BoL", "SOC-HP"), ("EoL", "SOC-HP")))
        index = op_row_index(ws, soc_rows=True)

        # soc.ASSIGNMENT = {-1: "SOC-LP", -2: "SOC-HP"} (owner ruling 2026-11-03)
        assert op_row(index, "BoL", -1) == 2
        assert op_row(index, "BoL", -2) == 3
        assert op_row(index, "EoL", -2) == 4

    def test_soc_rows_are_left_out_unless_asked_for(self):
        """Register item I-32: only the simple populator writes SoC rows; letting the other
        families fill them waits for the owner, so the default index leaves them out."""
        ws = op_sheet(rows=(("BoL", "SOC-LP"), ("BoL", 100)))
        assert op_row_index(ws) == {("bol", 100): 3}
        assert op_row(op_row_index(ws), "BoL", -1) is None

    def test_undecided_soc_rows_are_not_indexed(self, monkeypatch):
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        index = op_row_index(op_sheet(rows=(("BoL", "SOC-LP"), ("BoL", 100))), soc_rows=True)
        assert index == {("bol", 100): 3}
        assert op_row(index, "BoL", soc.UNASSIGNED) is None

    def test_every_real_template_indexes_all_its_rows(self):
        for path in sorted(TEMPLATES.glob("*.xlsx")):
            wb = openpyxl.load_workbook(path)
            for ws in wb.worksheets:
                if not ws.title.startswith("OperatingPoints"):
                    continue
                rows = [r for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value is not None]
                assert len(op_row_index(ws, soc_rows=True)) == len(rows), (path.name, ws.title)


# ------------------------------------------------------------------ one label writer

class TestWriteLabelValues:

    def gi(self, *labels):
        ws = openpyxl.Workbook().active
        for row, label in enumerate(labels, 1):
            ws.cell(row, 1, label)
        return ws

    def test_three_tuples_write_value_and_unit(self):
        ws = self.gi("Fluid  MIN density")
        write_label_values(ws, [("fluid min density", 1.234, "kg/m3")])
        assert ws["B1"].value == pytest.approx(1.234, abs=1e-12)
        assert ws["B1"].number_format == "0.0"
        assert ws["C1"].value == "kg/m3"

    def test_two_tuples_leave_the_unit_cell_alone(self):
        ws = self.gi("Project")
        ws["C1"] = "keep"
        write_label_values(ws, [("Project", "P")])
        assert (ws["B1"].value, ws["C1"].value) == ("P", "keep")

    def test_a_label_the_template_lacks_is_skipped(self):
        ws = self.gi("Project")
        write_label_values(ws, [("Nope", 1, "x")])
        assert ws["B1"].value is None

    def test_other_columns(self):
        ws = self.gi("Project")
        write_label_values(ws, [("Project", "P", "u")], value_col=4, unit_col=5)
        assert (ws["D1"].value, ws["E1"].value) == ("P", "u")

    def test_a_repeated_label_is_written_to_its_first_row(self):
        ws = self.gi("Project", "Project")
        write_label_values(ws, [("Project", "P")])
        assert (ws["B1"].value, ws["B2"].value) == ("P", None)

    def test_no_real_template_repeats_a_label(self):
        """What makes first-wins (label_rows) and the old last-wins give the same sheets."""
        for path in sorted(TEMPLATES.glob("*.xlsx")):
            wb = openpyxl.load_workbook(path)
            ws = find_sheet(wb, *GI_SHEET_NAMES)
            labels = [norm_label(ws.cell(r, 1).value) for r in range(1, ws.max_row + 1)
                      if ws.cell(r, 1).value is not None]
            assert len(labels) == len(set(labels)) == len(label_rows(ws)), path.name

    def test_find_sheet(self):
        wb = openpyxl.Workbook()
        wb.active.title = "Info"
        assert find_sheet(wb, *GI_SHEET_NAMES) is wb["Info"]
        assert find_sheet(wb, "Nope") is None


# ------------------------------------------------------------------ one issue reporter

class TestReportIssue:

    def test_appends_kind_and_message(self):
        h = {"issues": {"list": []}}
        report_issue(h, "unit", "text")
        assert h["issues"]["list"] == ["unit|text"]

    def test_creates_the_list_when_it_is_missing(self):
        h = {"issues": {}}
        report_issue(h, "soc", "a")
        assert h["issues"]["list"] == ["soc|a"]
        h = {}
        report_issue(h, "soc", "a")
        assert issue_list(h) == ["soc|a"]

    def test_no_helpers_is_not_an_error(self):
        report_issue(None, "unit", "text")

    def test_the_reactor_reports_a_unit_mismatch_even_without_a_list(self):
        ws = op_sheet("Mass flow [W/(mK)]", "Mass flow [kg/h]")
        h = {"issues": {}, "map_horizontal_headers": None}
        rows = [{"State": "BoL", "OperatingPoint": 100, "MassFlow_kgh": 5.0}]
        reactor_populator.write_reactor_operating_points(ws, rows=rows, index_map={}, helpers=h)
        assert any(m.startswith("unit|") for m in h["issues"]["list"])
        assert ws.cell(2, 4).value == 5.0


# ------------------------------------------------------------------ D-RF-3 negative drop

class TestNegativeDropIsWrittenAndReported:
    """The value is not clamped anywhere; every negative drop is listed."""

    def test_report_negative_drop_only_for_a_negative_drop(self):
        h = helpers()
        report_negative_drop(h, "PressureDrop_bar", "BoL", 100, 0.2)
        report_negative_drop(h, "PressureDrop_bar", "BoL", 100, None)
        report_negative_drop(h, "PressureInlet_bar", "BoL", 100, -3.0)
        assert h["issues"]["list"] == []
        report_negative_drop(h, "Pressure drop [bar]", "EoL", 20, -0.125)
        assert h["issues"]["list"] == ["negdp|EoL OP 20 (Pressure drop [bar])|-0.125"]

    def test_simple_populator_computed_drop(self):
        component = {"meta": {"plot_labels": ["PressureInlet_bar", "PressureOutlet_bar",
                                              "PressureDrop_bar"]},
                     "cases": {"BoL_100": {
                         "I": {"p": {"signal": "PressureInlet_bar", "value": 2.0}},
                         "O": {"p": {"signal": "PressureOutlet_bar", "value": 2.5}}}}}
        ws = op_sheet("Pressure at inlet [barg]", "Pressure at outlet [barg]", "Pressure drop [bar]")
        table = simple_component_populator._build_operating_points_table(
            component, tp.parse_case_label)
        h = helpers()

        simple_component_populator._write_operating_points_horizontal(
            ws, table, helpers=h, var_to_label=tp.VAR_TO_LABEL, component_obj=component)

        assert ws.cell(2, 5).value == pytest.approx(-0.5, abs=1e-12)
        assert negative_drops(h) == ["negdp|BoL OP 100 (PressureDrop_bar)|-0.5"]

    def test_simple_populator_direct_drop(self):
        component = {"meta": {"plot_labels": ["PressureDrop_bar"]},
                     "cases": {"BoL_100": {"I": {"p": {"signal": "PressureDrop_bar",
                                                       "value": -0.0625}}}}}
        ws = op_sheet("Pressure drop [bar]")
        table = simple_component_populator._build_operating_points_table(
            component, tp.parse_case_label)
        h = helpers()

        simple_component_populator._write_operating_points_horizontal(
            ws, table, helpers=h, var_to_label=tp.VAR_TO_LABEL, component_obj=component)

        assert ws.cell(2, 3).value == pytest.approx(-0.0625, abs=1e-12)
        assert len(negative_drops(h)) == 1

    def test_valve(self):
        rows = [{"State": "BoL", "OperatingPoint": 100, "PressureDrop_bar": -0.25}]
        ws = op_sheet("Pressure drop [bar]")
        h = helpers()

        valve_populator.write_valve_operating_points(ws, rows=rows, index_map={}, helpers=h)

        assert ws.cell(2, 3).value == pytest.approx(-0.25, abs=1e-12)
        assert negative_drops(h) == ["negdp|BoL OP 100 (PressureDrop_bar)|-0.25"]

    def test_valve_extractor_computes_the_drop_without_clamping(self):
        component = {"cases": {"BoL_100": {"P": {
            "a": {"signal": "PressureInlet_bar", "value": 2.0},
            "b": {"signal": "PressureOutlet_bar", "value": 2.75}}}}}

        rows, _, stats = valve_populator.extract_valve_operating_points(
            component, tp.parse_case_label)

        assert rows[0]["PressureDrop_bar"] == pytest.approx(-0.75, abs=1e-12)
        assert stats["dps"] == [pytest.approx(-0.75, abs=1e-12)]

    def test_sensor(self):
        rows = [{"State": "BoL", "OperatingPoint": 100, "PressureDrop_bar": -0.5}]
        ws = op_sheet("Pressure drop [bar]")
        h = helpers()
        h["map_horizontal_headers"] = (
            lambda w, labels, *, diag=False: {3: "PressureDrop_bar"})

        sensor_populator.write_sensor_operating_points(ws, rows=rows, index_map={}, helpers=h)

        assert ws.cell(2, 3).value == pytest.approx(-0.5, abs=1e-12)
        assert len(negative_drops(h)) == 1

    def test_sensor_extractor_computes_the_drop_without_clamping(self):
        component = {"cases": {"BoL_100": {"P": {
            "a": {"signal": "PressureInlet_bar", "value": 2.0},
            "b": {"signal": "PressureOutlet_bar", "value": 2.5}}}}}

        rows, _, stats = sensor_populator.extract_sensor_operating_points(
            component, tp.parse_case_label, "FT")

        assert rows[0]["PressureDrop_bar"] == pytest.approx(-0.5, abs=1e-12)
        assert stats["dp"] == [pytest.approx(-0.5, abs=1e-12)]

    def test_heater(self):
        rows = [{"State": "BoL", "OP": 100, "PressureDrop_bar": -0.5}]
        ws = op_sheet("Pressure drop [bar]")
        h = helpers()

        heater_populator.write_heater_operating_points(ws, rows=rows, helpers=h)

        assert ws.cell(2, 3).value == pytest.approx(-0.5, abs=1e-12)
        assert len(negative_drops(h)) == 1

    def test_compressor_coolant_drop_is_reported_in_bar_and_written_in_mbar(self):
        rows = [{"State": "BoL", "OP": 100, "Coolant_PressureDrop_bar": -0.5}]
        ws = op_sheet("Coolant pressure drop [mbar]")
        h = helpers()
        h["map_horizontal_headers"] = (
            lambda w, labels, *, diag=False: {3: "Coolant_PressureDrop_bar"})

        compressor_populator.write_compressor_operating_points(ws, rows=rows, helpers=h)

        assert ws.cell(2, 3).value == pytest.approx(-500.0, abs=1e-9)
        assert negative_drops(h) == ["negdp|BoL OP 100 (Coolant_PressureDrop_bar)|-0.5"]

    def test_heat_exchanger_both_sides(self):
        hot = op_sheet("Pressure drop [bar]")
        cold = op_sheet("Pressure drop [bar]")
        row = {"System state": "BoL", "Operating point": "100", "Pressure drop [bar]": -0.1}
        h = helpers()

        he_populator.write_operating_points(hot, cold, [dict(row)], [dict(row)], h)

        assert hot.cell(2, 3).value == pytest.approx(-0.1, abs=1e-12)
        assert cold.cell(2, 3).value == pytest.approx(-0.1, abs=1e-12)
        assert len(negative_drops(h)) == 2

    def test_heat_exchanger_extractor_does_not_clamp(self):
        case = {"Hot-Inlet": {"pressure": {"value": 2.0}}, "Hot-Outlet": {"pressure": {"value": 2.5}},
                "Cold-Inlet": {"pressure": {"value": 3.0}}, "Cold-Outlet": {"pressure": {"value": 2.5}}}

        hot, cold = he_populator.extract_op_data({"cases": {"BoL_100": case}})

        assert hot[0]["Pressure drop [bar]"] == pytest.approx(-0.5, abs=1e-12)
        assert cold[0]["Pressure drop [bar]"] == pytest.approx(0.5, abs=1e-12)

    def test_reactor_lists_the_negative_case(self):
        wb = openpyxl.Workbook()
        wb.active.title = "GeneralInformation"
        wb.active.cell(1, 1, "Fluid max pressure drop")
        wb.create_sheet("OperatingPoints")
        component = {"meta": {"component_long": "RX_CR_1", "name_short": "CR_1"},
                     "cases": {"BoL_100": {"P": {
                         "a": {"signal": "PressureInlet_bar", "value": 2.0},
                         "b": {"signal": "PressureOutlet_bar", "value": 2.5}}}}}
        h = helpers()

        reactor_populator.populate_reactor(
            wb=wb, component_obj=component, project="P", pid_revision="A", pid_number="1",
            helpers=h, var_to_label=tp.VAR_TO_LABEL, fluid_name_map={},
            fluid_info_by_component_and_case={})

        assert wb["GeneralInformation"]["B1"].value == pytest.approx(-500.0, abs=1e-9)   # mbar
        assert negative_drops(h) == ["negdp|BoL OP 100 (PressureDrop_bar)|-0.5"]


class TestSummaryListsNegativeDrops:

    def writer(self, tmp_path):
        return SummaryWriter(tmp_path / "s.json", tmp_path / "f.xlsx", tmp_path / "d.txt")

    def test_own_heading_and_count(self, tmp_path):
        summary = self.writer(tmp_path)
        summary.add_negative_pressure_drops([
            ("RX_1", "negdp|BoL OP 100 (PressureDrop_bar)|-0.5"),
            ("RX_1", "negdp|BoL OP 100 (PressureDrop_bar)|-0.5"),          # a repeat counts once
            ("PV_2", "negdp|EoL OP 20 (PressureDrop_bar)|-0.125"),
            ("PV_2", "unit|something else"),                                   # not ours
        ])
        summary.write_diagnostics_txt()
        summary.write_summary_json()

        text = (tmp_path / "d.txt").read_text(encoding="utf-8")
        assert "# Negative pressure drops (2):" in text
        assert "RX_1 BoL OP 100 (PressureDrop_bar): -0.5 bar" in text
        data = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
        assert data["negative_pressure_drops_count"] == 2
        assert data["negative_pressure_drops"][1] == {
            "component": "PV_2", "case": "EoL OP 20 (PressureDrop_bar)", "value": -0.125}

    def test_nothing_negative_leaves_no_heading_and_no_field(self, tmp_path):
        summary = self.writer(tmp_path)
        summary.add_negative_pressure_drops([("PV_2", "unit|x")])
        summary.write_diagnostics_txt()
        summary.write_summary_json()

        assert "Negative pressure drops" not in (tmp_path / "d.txt").read_text(encoding="utf-8")
        data = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
        assert "negative_pressure_drops_count" not in data


# ------------------------------------------------------------------ D-RF-4 worst case

class TestSensorWorstCaseMargins:

    def test_constants_hold_the_ruled_values(self):
        assert config.SENSOR_WORST_CASE_TEMP_OFFSET == 50.0
        assert config.SENSOR_WORST_CASE_PRESSURE_OFFSET == 5.0
        assert config.WORST_CASE_TEMP_OFFSET == 30.0 and config.WORST_CASE_PRESSURE_OFFSET == 3.0

    def test_the_written_values_are_max_plus_the_margins(self):
        stats = sensor_populator.compute_sensor_statistics({
            "temps": [20.0, 40.0], "press": [3.0, 4.5], "dens": [], "mflow": [], "dp": []})

        triples = dict(sensor_populator.build_sensor_general_info_triples(
            component_obj={"meta": {"component_long": "FT_1"}}, sensor_stats=stats, project="P",
            pid_revision="A", pid_number="1", fluid_name_map={},
            fluid_info_by_component_and_case={}, sensor_type="FT"))

        assert triples["Fluid inlet max worst case temperature"] == pytest.approx(90.0, abs=1e-12)
        assert triples["Fluid inlet min worst case temperature"] == pytest.approx(20.0, abs=1e-12)
        assert triples["Fluid inlet max worst case pressure"] == pytest.approx(3.5 + 5.0, abs=1e-12)

    def test_a_changed_constant_changes_the_value(self, monkeypatch):
        monkeypatch.setattr(sensor_populator, "SENSOR_WORST_CASE_TEMP_OFFSET", 10.0)
        stats = sensor_populator.compute_sensor_statistics({
            "temps": [20.0], "press": [], "dens": [], "mflow": [], "dp": []})

        triples = dict(sensor_populator.build_sensor_general_info_triples(
            component_obj={"meta": {"component_long": "FT_1"}}, sensor_stats=stats, project="P",
            pid_revision="A", pid_number="1", fluid_name_map={},
            fluid_info_by_component_and_case={}, sensor_type="FT"))

        assert triples["Fluid inlet max worst case temperature"] == pytest.approx(30.0, abs=1e-12)


# ----------------------------------------------------------------------
# D-RF-3 through the whole run: a negative pressure drop is listed in the process
# summary and does not make the run partial.
# ----------------------------------------------------------------------

class TestNegativeDropsInTheRun:

    def test_a_negative_drop_reaches_the_summary_and_the_run_stays_successful(self, tmp_path, monkeypatch):
        from write_results.Pipeline import orchestrator
        from write_results.Pipeline.Population.sheet_helpers import report_negative_drop
        from write_results.Pipeline.run_result import SUCCESSFUL
        from write_results_world import build_world, run

        world = build_world(tmp_path, monkeypatch)
        real = orchestrator.populate_templates_from_memory

        def populate_and_report(*args, **kwargs):
            (component,) = kwargs["data_map"]
            if component.endswith("PU_301"):
                # What a populator does on a negative drop: report it through the shared helper.
                helpers = {"issues": {"list": []}}
                report_negative_drop(helpers, "Pressure drop [bar]", "BoL", 2, -0.25)
                kwargs["issues"].extend((component, i) for i in helpers["issues"]["list"])
            return real(*args, **kwargs)

        monkeypatch.setattr(orchestrator, "populate_templates_from_memory", populate_and_report)

        result = run(world)

        assert result.status == SUCCESSFUL
        assert not any("negative" in e or "negdp" in e for e in result.errors)
        data = json.loads(world.summary_json.read_text(encoding="utf-8"))
        assert data["negative_pressure_drops_count"] == 1
        (drop,) = data["negative_pressure_drops"]
        assert drop["component"].endswith("PU_301") and drop["value"] == pytest.approx(-0.25)
        assert "BoL OP 2" in drop["case"]

    def test_negative_drops_give_no_error_message(self):
        from write_results.Pipeline.orchestrator import population_issue_messages

        assert population_issue_messages([("A", "negdp|BoL OP 1 (Pressure drop)|-0.1")]) == []
