"""
Data correctness (WP-B): a handler that is given bad data must refuse it
(raise), not write template values and report success.

Fakes only, no GT-SUITE; the mapping workbook is generated here with the rows
of the real VariableMapping.xlsx that these handlers read.
"""
import math

import pandas as pd
import pytest

from conftest import FakeDoc, FakeObject, FakePart

UNITS = {"No Unit": "<nounit>", "s": "<s>", "mm": "<mm>", "L": "<L>", "bar": "<bar>",
         "mbar": "<mbar>", "m^3/h": "<m3h>", "kg/h": "<kgh>"}

COLUMNS = ["Variable in Python Script", "Variable Name in Excel Data", "Short Name in GT"]

MAPPING_ROWS = {
    "MappingCV": [
        ("ValveFlowRate", "Volume Flow,Pressure Drop", "Q,DP"),
        ("ActuationPressure", "Actuation Pressure", None),
        ("ValveLiftTime", "Valve Lift Time", "TAU"),
        ("PipeInletDia", "Reference Diameter", "D1"),
        ("PipeOutletDia", "Reference Diameter", "D1"),
    ],
    "MappingWD": [
        ("WDFlowRate", "Volume Flow,Pressure Drop", "FLOWF_VFR,DPRP"),
        ("Volume", "Volumen", "VOL"),
        ("ExpansionDiameter", "Hauptstrom Nennweite", "DIAC"),
        ("MainPipeDia", "Hauptstrom Nennweite", "D1"),
        ("CondensPipeDia", "Kondensat Nennweite", "D1"),
        # Verbatim from the real MappingWD sheet (2026-12-11).
        ("ThresholdOpen", "Threshold close", "THRES1"),
        ("ThresholdClose", "Threshold open", "THRES2"),
        ("OutputHysteresis", "Kondensat Nennweite", "Y2"),
    ],
    "MappingSensor": [
        ("FlowRateSensor", "Volume Flow, Pressure Drop", "FLOWF_VFR,DPRP"),
        ("PipeInletDia", "Reference Diameter", "D1"),
        ("PipeOutletDia", "Reference Diameter", "D1"),
    ],
    "MappingFilter": [
        ("FlowRateFilter", "Volume Flow,Pressure Drop", "FLOWF_VFR, DPRP"),
    ],
    "MappingValve": [
        ("ValveLiftTime", "Valve Lift Time", "TAU"),
        ("ValveFlowRate2", "Mass Flow,Pressure Difference", "MDOT,DP"),
        ("ValveAngle", "Max. valve angle", "THRANG"),
        ("NormallyOpenClose", "Normally Open/Close", None),
        ("PipeInletDia", "Inlet Diameter", "D1"),
        ("PipeOutletDia", "Outlet Diameter", "D1"),
    ],
}


@pytest.fixture(scope="module")
def mapping(tmp_path_factory):
    path = tmp_path_factory.mktemp("wpb_mapping") / "VariableMapping.xlsx"
    with pd.ExcelWriter(path) as writer:
        for sheet, rows in MAPPING_ROWS.items():
            pd.DataFrame(rows, columns=COLUMNS).to_excel(writer, sheet_name=sheet, index=False)
    return str(path)


@pytest.fixture
def make_ctx(mapping):
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    def _make(short_name, df, doc=None):
        run = RunContext(units=UNITS)
        if isinstance(df, list):
            df = pd.DataFrame(df)
        return ProcessingContext(df=df, mapping_path=mapping, short_name=short_name,
                                 units=UNITS, doc=doc, run=run)
    return _make


def table_rows(q_header, dp_header, q_unit, dp_unit, points, head=()):
    rows = [list(r) for r in head] + [[q_header, dp_header, None], [q_unit, dp_unit, None]]
    return rows + [[q, dp, None] for q, dp in points]


# The Gestra 2250 / 4736 table as it stands in CV_Gestra.xlsx (flow, dp in mbar).
GESTRA_2250 = [(0.0, 24.0), (3.1, 25.0), (10.8, 40.0), (50.0, 100.0), (411.3, 200.0), (50.6, 300.0)]


# ======================================================================
# B1: validate_flow_table
# ======================================================================

class TestValidateFlowTable:

    def test_accepts_a_cv_table_with_a_crack_start(self, ccc):
        ccc.validate_flow_table([24, 25, 40, 100], [0, 3.1, 10.8, 50], "ok")

    def test_accepts_a_plateau_in_dp(self, ccc):
        ccc.validate_flow_table([10, 10, 20], [0, 5, 9], "step")

    def test_rejects_the_gestra_2250_table_at_index_5(self, ccc):
        dp = [d for _, d in GESTRA_2250]
        q = [f for f, _ in GESTRA_2250]
        with pytest.raises(ValueError) as exc:
            ccc.validate_flow_table(dp, q, "2250")
        text = str(exc.value)
        assert "point 5" in text and "411.3" in text and "50.6" in text and "2250" in text

    @pytest.mark.parametrize("dp, q, fragment", [
        ([1, 2], [0], "points but"),
        ([1], [1], "at least 2"),
        ([], [], "at least 2"),
        ([1, float("nan")], [0, 1], "point 1 is not finite"),
        ([1, 2], [0, float("inf")], "point 1 is not finite"),
        ([1, -2], [0, 1], "point 1 is negative"),
        ([1, 2], [-1, 1], "point 0 is negative"),
        ([1, 2, 3], [0, 5, 5], "flow does not increase at point 2"),
        ([1, 3, 2], [0, 1, 2], "pressure drop decreases at point 2"),
        ([1, "x"], [0, 1], "point 1 is not numeric"),
    ])
    def test_rejects(self, ccc, dp, q, fragment):
        with pytest.raises(ValueError, match=fragment):
            ccc.validate_flow_table(dp, q, "t")


# ======================================================================
# B1: handlers use it
# ======================================================================

class TestCheckValveRefusesBadTable:

    def _ctx(self, make_ctx, points):
        head = [["Actuation Pressure", 24, "mbar"]]
        df = table_rows("Volume Flow", "Pressure Drop", "m^3/h", "mbar", points, head)
        part = FakePart("2250", "CheckValve")
        part.plots = {}
        doc = FakeDoc([part], [FakeObject("CheckValve", "cv")])
        ctx = make_ctx("CV", df)
        ctx.run.doc_gtc = doc
        return ctx, part

    def test_2250_table_raises_and_nothing_is_written(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, GESTRA_2250)
        with pytest.raises(ValueError, match="flow does not increase at point 5"):
            ccc.process_check_valve("2250", "cv", "2250", ctx)
        assert part.attribute_values.copy_calls == []

    def test_a_good_table_is_written(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, GESTRA_2250[:5])
        ccc.process_check_valve("2250", "cv", "2250", ctx)
        assert len(part.attribute_values.written["DP"][0]) == 5 + 8

    def test_missing_table_raises(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, [])
        ctx.df = pd.DataFrame([["Actuation Pressure", 24, "mbar"]])
        with pytest.raises(ValueError, match="no Volume Flow"):
            ccc.process_check_valve("2250", "cv", "2250", ctx)

    def test_the_wrapped_handler_records_the_error(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, GESTRA_2250)
        ccc.process_functions["CheckValve"]("2250", "cv", "2250", ctx)
        assert ctx.run.part_errors and "flow does not increase" in ctx.run.part_errors[0][2]


class TestPressureLossRefusesBadTable:

    def _run(self, ccc, ctx):
        part = FakePart("Template", "PressureLossConn", {"PLOSSREF": ("dp_Table", None)})
        table = FakeObject("FlowPDropTableRef", "dp_Table")
        ctx.run.doc_gtc = FakeDoc([part], [table])
        return table, lambda: ccc.process_pressure_loss_conn("Template", "PressureLossConn", "P1", ctx)

    def test_empty_table_raises_and_nothing_is_written(self, ccc, make_ctx):
        ctx = make_ctx("FT", [["Nennweite", "DN50", None]])
        table, call = self._run(ccc, ctx)
        with pytest.raises(ValueError, match="no usable Volume Flow"):
            call()
        assert table.attribute_values.copy_calls == []

    def test_header_without_data_raises(self, ccc, make_ctx):
        ctx = make_ctx("FT", table_rows("Volume Flow", "Pressure Drop", "m^3/h", "mbar", []))
        table, call = self._run(ccc, ctx)
        with pytest.raises(ValueError):
            call()

    def test_non_monotone_wd_table_raises(self, ccc, make_ctx):
        ctx = make_ctx("WD", table_rows("Volume Flow", "Pressure Drop", "m^3/h", "mbar",
                                        [(1, 10), (2, 20), (1.5, 30)]))
        table, call = self._run(ccc, ctx)
        with pytest.raises(ValueError, match="flow does not increase at point 2"):
            call()
        assert table.attribute_values.copy_calls == []

    def test_good_sensor_table_is_written_and_returned(self, ccc, make_ctx):
        ctx = make_ctx("F", table_rows("Volume Flow", "Pressure Drop", "m^3/h", "mbar",
                                       [(1, 10), (2, 20), (3, 35)]))
        table, call = self._run(ccc, ctx)
        result = call()
        assert result["FLOWF_VFR"] == [1.0, 2.0, 3.0]
        assert table.attribute_values.written["DPRP"][0] == [10.0, 20.0, 35.0]


# ======================================================================
# B3 / B4 / B5: pipe inlet and outlet
# ======================================================================

class TestPipeDiameters:

    def _gtm_ctx(self, make_ctx, rows):
        part = FakePart("Inlet_Pipe", "PipeRound")
        gtm = FakeDoc([part])
        ctx = make_ctx("CV", rows, doc=gtm)
        ctx.run.doc_gtm = gtm
        ctx.run.doc_gtc = None      # closed in the GTM stage
        return ctx, part

    def test_inlet_uses_ctx_doc_in_the_gtm_stage(self, ccc, make_ctx):
        ctx, part = self._gtm_ctx(make_ctx, [["Reference Diameter", "DN25", None]])
        ccc.process_pipe_inlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.written["D1"] == (
            [pytest.approx(ccc.convert_dn_to_mm("DN25"))], UNITS["mm"])

    def test_dn_is_written_in_mm_with_the_mm_unit_inlet_and_outlet(self, ccc, make_ctx):
        for handler in (ccc.process_pipe_inlet, ccc.process_pipe_outlet):
            ctx, part = self._gtm_ctx(make_ctx, [["Reference Diameter", "DN50", None]])
            handler("Inlet_Pipe", "PipeRound", "S", ctx)
            value, unit = part.attribute_values.written["D1"]
            assert unit == UNITS["mm"] and unit != UNITS["No Unit"]
            assert value == [pytest.approx(ccc.convert_dn_to_mm("DN50"))]

    def test_numeric_mm_value_gets_the_mm_unit(self, ccc, make_ctx):
        ctx, part = self._gtm_ctx(make_ctx, [["Reference Diameter", 40, "mm"]])
        ccc.process_pipe_outlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.written["D1"] == ([40.0], UNITS["mm"])

    def test_nan_diameter_is_not_written_and_template_value_is_kept(self, ccc, make_ctx, capsys):
        ctx, part = self._gtm_ctx(make_ctx, [["Reference Diameter", float("nan"), "mm"]])
        ccc.process_pipe_inlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.copy_calls == []
        assert "template pipe diameter kept" in capsys.readouterr().out

    def test_nan_from_the_helper_is_never_a_diameter(self, ccc):
        for bad in (float("nan"), "nan", 0, -5, "", None, "G3/8 G1/2"):
            assert ccc._valid_diameter_mm(bad) is None
        assert ccc._valid_diameter_mm("DN25") == ccc.convert_dn_to_mm("DN25")

    def test_no_diameter_anywhere_skips_with_a_warning(self, ccc, make_ctx, capsys):
        ctx, part = self._gtm_ctx(make_ctx, [["Something", 1, None]])
        ccc.process_pipe_inlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.copy_calls == []
        assert "template pipe diameter kept" in capsys.readouterr().out

    def test_blank_nennweite_fallback_skips(self, ccc, make_ctx):
        ctx, part = self._gtm_ctx(make_ctx, [["Nennweite", float("nan"), None]])
        ccc.process_pipe_outlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.copy_calls == []

    def test_nennweite_fallback_writes_mm(self, ccc, make_ctx):
        ctx, part = self._gtm_ctx(make_ctx, [["Nennweite", "DN25", None]])
        ccc.process_pipe_inlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.written["D1"] == (
            [pytest.approx(ccc.convert_dn_to_mm("DN25"))], UNITS["mm"])

    def test_unconvertible_designation_raises(self, ccc, make_ctx):
        ctx, part = self._gtm_ctx(make_ctx, [["Reference Diameter", "G3/8 G1/2", None]])
        with pytest.raises(ValueError, match="not a usable port size"):
            ccc.process_pipe_inlet("Inlet_Pipe", "PipeRound", "S", ctx)
        assert part.attribute_values.copy_calls == []


# ======================================================================
# B6: water drainer pipes
# ======================================================================

class TestWaterDrainerPipes:
    ROWS = [["Kondensat Nennweite", "DN10", None], ["Hauptstrom Nennweite", "DN150", None]]

    PARTS = [("Main-Inlet.Pipe", "Main", "DN150"), ("Main-Outlet-Pipe", "Main", "DN150"),
             ("Condensate-Inlet-Pipe-1", "Condensate", "DN10"),
             ("Condensate-Outlet-Pipe", "Condensate", "DN10")]

    def test_pipes_are_chosen_by_object_name(self, ccc, make_ctx):
        parts = [FakePart(p, o) for p, o, _ in self.PARTS]
        ctx = make_ctx("WD", self.ROWS)
        ctx.run.doc_gtc = FakeDoc(parts)
        for part, (name, obj, dn) in zip(parts, self.PARTS):
            ccc.process_pipe_wd(name, obj, "1254898", ctx)
            value, unit = part.attribute_values.written["D1"]
            assert value == [pytest.approx(ccc.convert_dn_to_mm(dn))]
            assert unit == UNITS["mm"]
        assert ccc.convert_dn_to_mm("DN150") != ccc.convert_dn_to_mm("DN10")

    def test_other_objects_are_left_alone(self, ccc, make_ctx):
        part = FakePart("Pipe", "Whatever")
        ctx = make_ctx("WD", self.ROWS)
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_pipe_wd("Pipe", "Whatever", "1254898", ctx)
        assert part.attribute_values.copy_calls == []

    def test_an_unconvertible_value_raises(self, ccc, make_ctx):
        part = FakePart("Main-Inlet.Pipe", "Main")
        ctx = make_ctx("WD", [["Hauptstrom Nennweite", "DN20/DN25", None]])
        ctx.run.doc_gtc = FakeDoc([part])
        with pytest.raises(ValueError, match="not a usable port size"):
            ccc.process_pipe_wd("Main-Inlet.Pipe", "Main", "1", ctx)
        assert part.attribute_values.copy_calls == []

    def test_a_missing_value_raises(self, ccc, make_ctx):
        part = FakePart("Main-Inlet.Pipe", "Main")
        ctx = make_ctx("WD", [["Hauptstrom Nennweite", None, None]])
        ctx.run.doc_gtc = FakeDoc([part])
        with pytest.raises(ValueError, match="no pipe diameter"):
            ccc.process_pipe_wd("Main-Inlet.Pipe", "Main", "1", ctx)


# ======================================================================
# B7 / B8: mapping and table readers
# ======================================================================

class TestCallVariableMapping:

    @pytest.mark.parametrize("cell", ["-", "", "  ", "nan", float("nan"), None])
    def test_placeholder_cells_count_as_missing(self, ccc, make_ctx, cell):
        ctx = make_ctx("CV", [["Valve Lift Time", cell, "s"]])
        attributes, units = ccc.call_variable_mapping(ctx, ["ValveLiftTime"])
        assert attributes == {} and units == {}

    def test_non_numeric_text_is_treated_as_missing(self, ccc, make_ctx, capsys):
        ctx = make_ctx("CV", [["Valve Lift Time", "tbd", "s"]])
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveLiftTime"])
        assert attributes == {}
        assert "[ERROR]" in capsys.readouterr().out

    def test_numeric_text_becomes_a_number_and_designations_pass(self, ccc, make_ctx):
        ctx = make_ctx("CV", [["Valve Lift Time", "0,5", "s"], ["Reference Diameter", "DN25", None]])
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveLiftTime", "PipeInletDia"])
        assert attributes == {"TAU": [0.5], "D1": ["DN25"]}

    def test_a_mapping_row_without_gt_name_is_skipped(self, ccc, make_ctx):
        ctx = make_ctx("CV", [["Actuation Pressure", 24, "mbar"]])
        attributes, _ = ccc.call_variable_mapping(ctx, ["ActuationPressure"])
        assert attributes == {}


class TestHeaderOnTheLastRow:

    def test_get_excel_table(self, ccc, make_ctx):
        ctx = make_ctx("CV", [["Something", 1, None], ["Volume Flow", "Pressure Drop", None]])
        assert ccc.get_excel_table(ctx, "Volume Flow") == ([], None)

    def test_get_attribute_value_and_unit(self, ccc, make_ctx):
        ctx = make_ctx("CV", [["Something", 1, None], ["Volume Flow", "Pressure Drop", None]])
        assert ccc.get_attribute_value_and_unit(ctx, "Volume Flow", "ValveFlowRate") == ([], None)

    def test_call_variable_mapping_treats_it_as_missing(self, ccc, make_ctx):
        ctx = make_ctx("CV", [["Volume Flow", "Pressure Drop", None]])
        attributes, _ = ccc.call_variable_mapping(ctx, ["ValveFlowRate"])
        assert attributes == {}


# ======================================================================
# B9: safety valve
# ======================================================================

class TestSafetyValve:

    def _ctx(self, make_ctx, act):
        rows = [["Actuation Pressure", act, "bar"]] + table_rows(
            "Mass Flow", "Pressure Difference", "kg/h", "bar", [(0, 0.5), (10, 1.5), (20, 3.0)])
        part = FakePart("RV", "ReliefValve")
        ctx = make_ctx("RV", rows)
        ctx.run.doc_gtc = FakeDoc([part])
        return ctx, part

    def test_nan_actuation_pressure_raises(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, float("nan"))
        with pytest.raises(ValueError, match="Actuation Pressure"):
            ccc.process_safety_valve("RV", "ReliefValve", "RV1", ctx)
        assert part.attribute_values.copy_calls == []

    def test_flow_below_cracking_is_masked(self, ccc, make_ctx):
        ctx, part = self._ctx(make_ctx, 1.0)
        ccc.process_safety_valve("RV", "ReliefValve", "RV1", ctx)
        assert part.attribute_values.written["MDOT"][0] == [0.0, 10.0, 20.0]


# ======================================================================
# B10: switch valve signal constant
# ======================================================================

class TestSwitchValveSignalConstant:

    def _run(self, ccc, make_ctx, short, nono):
        part = FakePart("SignalGenerator", "SignalGenerator")
        ctx = make_ctx(short, [["Max. valve angle", 90.0, None], ["Normally Open/Close", nono, None]])
        ctx.run.doc_gtm = FakeDoc([part], [])
        ccc.process_signal_generator("SignalGenerator", "SignalGenerator", "2297", ctx)
        return part.attribute_values.written["NAMXYT"][0]

    def test_normally_open_sv_is_commanded_with_zero(self, ccc, make_ctx):
        assert self._run(ccc, make_ctx, "SV", "NO") == [0.0]

    def test_normally_closed_sv_is_commanded_with_one(self, ccc, make_ctx):
        assert self._run(ccc, make_ctx, "SV", "NC") == [1.0]

    def test_the_command_through_the_gain_equation_opens_the_valve_fully(self, ccc, make_ctx):
        # '=(1-open)*angle' (NO) and '=open*angle' (NC) must both give the full angle.
        assert (1 - self._run(ccc, make_ctx, "SV", "NO")[0]) * 90 == 90
        assert self._run(ccc, make_ctx, "SV", "NC")[0] * 90 == 90


# ======================================================================
# B11: water drainer volume
# ======================================================================

class TestFlowSplitVolume:

    def _run(self, ccc, make_ctx, volume, unit):
        part = FakePart("FlowSplit", "FlowSplitGeneral")
        ctx = make_ctx("WD", [["Volumen", volume, unit], ["Hauptstrom Nennweite", "DN150", None]])
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_flowsplit_wd("FlowSplit", "FlowSplitGeneral", "1", ctx)
        return part.attribute_values.written

    @pytest.mark.parametrize("unit, factor", [
        ("l", 1.0), ("L", 1.0), ("Liter", 1.0), ("m^3", 1000.0), ("m3", 1000.0),
        ("cm^3", 0.001), ("ml", 0.001), (None, 1.0)])
    def test_volume_is_converted_to_litres(self, ccc, make_ctx, unit, factor):
        written = self._run(ccc, make_ctx, 5.0, unit)
        assert written["VOL"] == ([pytest.approx(5.0 * factor)], UNITS["L"])

    def test_the_characteristic_length_follows_the_litres(self, ccc, make_ctx):
        written = self._run(ccc, make_ctx, 0.005, "m^3")      # 5 l
        r_mm = ((3 * 0.005) / (4 * math.pi)) ** (1 / 3) * 1000
        assert written["DX"][0] == [pytest.approx(r_mm)]

    def test_unknown_unit_raises(self, ccc, make_ctx):
        part = FakePart("FlowSplit", "FlowSplitGeneral")
        ctx = make_ctx("WD", [["Volumen", 5.0, "gal"], ["Hauptstrom Nennweite", "DN150", None]])
        ctx.run.doc_gtc = FakeDoc([part])
        with pytest.raises(ValueError, match="gal"):
            ccc.process_flowsplit_wd("FlowSplit", "FlowSplitGeneral", "1", ctx)
        assert part.attribute_values.written == {}

    def test_a_failing_write_is_not_swallowed(self, ccc, make_ctx):
        class Boom(FakePart):
            def __init__(self):
                super().__init__("FlowSplit", "FlowSplitGeneral")

        part = Boom()

        def fail(*a, **k):
            raise RuntimeError("SetValueError")

        part.attribute_values.__class__ = type("AV", (type(part.attribute_values),), {
            "__getitem__": lambda self, key: type("A", (), {"set_value": fail})()})
        ctx = make_ctx("WD", [["Volumen", 5.0, "l"], ["Hauptstrom Nennweite", "DN150", None]])
        ctx.run.doc_gtc = FakeDoc([part])
        with pytest.raises(RuntimeError, match="SetValueError"):
            ccc.process_flowsplit_wd("FlowSplit", "FlowSplitGeneral", "1", ctx)


# ======================================================================
# B12: supplier-level failures
# ======================================================================

class TestSupplierFailureHasNoWorkbookRow:

    def test_popup_result_but_no_row(self, ccc, tmp_path, monkeypatch):
        import openpyxl
        from component_creation.core.run_context import RunContext
        monkeypatch.chdir(tmp_path)
        (tmp_path / "PV_x.xlsx").write_text("fake")
        run = RunContext(supplier_folder_path=str(tmp_path), supplier_name="Sup",
                         overwrite="yes", component_type_folder="1_ProportionalValves")

        def boom(path):
            raise PermissionError("locked")

        monkeypatch.setattr(ccc.pd, "ExcelFile", boom)
        monkeypatch.setattr(ccc, "_cleanup_after_component", lambda run: None)
        ccc.creating_model_sequence(run, "PV", "ProportionalValve", None, 1,
                                    progress_callback=lambda *a: None, current=1, total=1)
        assert run.results[0]["pdm"] == "PV_x.xlsx"
        assert run.results[0]["error"] == "ERROR: PermissionError: locked"
        path = tmp_path / ccc.simulation_result_excel
        if path.exists():
            rows = openpyxl.load_workbook(path)["1_ProportionalValves"].iter_rows(values_only=True)
            assert not [r for r in rows if r[0] == "PV_x.xlsx"]

    def test_a_component_failure_still_gets_its_row(self, ccc, tmp_path, monkeypatch):
        import openpyxl
        from component_creation.core.run_context import RunContext
        monkeypatch.chdir(tmp_path)
        run = RunContext(supplier_name="Sup", component_type_folder="1_ProportionalValves")
        monkeypatch.setattr(ccc, "_cleanup_after_component", lambda run: None)
        ccc._component_failed(run, "S1", "PV", ValueError("bad"))
        assert run.results[0]["pdm"] == "S1"
        rows = openpyxl.load_workbook(tmp_path / ccc.simulation_result_excel)[
            "1_ProportionalValves"].iter_rows(values_only=True)
        assert [r for r in rows if r[0] == "S1"]


class TestWaterDrainerHysteresis:
    """Routed by the template's object name "Hysteresis-1"; sheet 1254898 values."""
    ROWS = [["Threshold open", 0.75, "frac"], ["Threshold close", 0.1, "frac"],
            ["Kondensat Nennweite", "DN10", None]]

    def _run(self, ccc, make_ctx):
        part = FakePart("Hysteresis", "Hysteresis-1")
        ctx = make_ctx("WD", self.ROWS)
        ctx.run.doc_gtc = FakeDoc([part])
        ccc.process_functions["Hysteresis-1"]("Hysteresis", "Hysteresis-1", "1254898", ctx)
        return ctx, part.attribute_values.written

    def test_the_template_object_name_is_routed(self, ccc):
        assert "Hysteresis-1" in ccc.process_functions
        assert "Hysteresis" not in ccc.process_functions

    def test_thresholds_are_written_as_the_mapping_pairs_them(self, ccc, make_ctx):
        ctx, written = self._run(ccc, make_ctx)
        assert written["THRES1"][0] == [pytest.approx(0.1)]   # "Threshold close"
        assert written["THRES2"][0] == [pytest.approx(0.75)]  # "Threshold open"
        assert ctx.run.part_errors == []

    def test_y2_is_not_written_from_the_pipe_size_row(self, ccc, make_ctx):
        _, written = self._run(ccc, make_ctx)
        assert "Y2" not in written
