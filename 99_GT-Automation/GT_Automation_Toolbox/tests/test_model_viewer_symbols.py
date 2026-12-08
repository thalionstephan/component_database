"""Tests for the model viewer's component symbol library (hand-written expectations)."""

import tkinter

import pytest

from mv_tk import get_root

from model_viewer.gui import symbols
from model_viewer.gui.symbols import (
    ALL_KINDS, CATEGORY_COLOURS, CATEGORY_ORDER, LEGEND_SAMPLES, Symbol,
    draw_legend_swatch, draw_symbol, symbol_for)

# Expected legend category per GT template (written by hand, not computed).
EXPECTED = {
    # parts (counts from the 55 inventoried models)
    "PipeRound": "Pipe", "BoundaryPressure": "Boundary",
    "IfThenElse": "Control", "SignalNode": "Control",
    "MathEquation": "Control", "FirstOrderFilter": "Control",
    "Gain": "Control", "HeatAddition": "Heat transfer", "Switch": "Control",
    "PIDController": "Control", "Sum": "Control", "SignalGenerator": "Control",
    "LookupMD": "Control", "BoundaryFlow": "Boundary",
    "ShaftTurbo": "Mechanical", "SpeedBoundaryRot": "Mechanical",
    "Fan": "Compressor / fan", "Compressor": "Compressor / fan",
    "Limiter": "Control", "MonitorSignal": "Control",
    "FlowSplitGeneral": "Flow split", "Integrator": "Control",
    "Temperature": "Thermal", "FlowSplitTRight": "Flow split",
    "Shaft": "Mechanical", "ThermalNode": "Thermal",
    "RelOperation": "Control", "TimeDelay": "Control", "SignalPass": "Control",
    "Turbine": "Turbine", "MotorGeneratorMap": "Mechanical",
    "MovingAverage": "Control", "Lookup1D": "Control", "Derivative": "Control",
    "RLTCreator": "Result", "BoundaryFlowSpecies": "Boundary",
    "EventManager": "Control", "SignalHold": "Control",
    "Interpolator": "Control", "LogicOperation": "Control",
    # links
    "OrificeConn": "Orifice", "SensorConn": "Sensor",
    "PhantomControlConn": "Other", "ActuatorConn": "Actuator",
    "UnitControlConn": "Other", "ValveActuLiftCdConn": "Valve",
    "SpeedBoundaryConn": "Mechanical", "RigidConn": "Mechanical",
    "PressureLossConn": "Restriction", "PhantomConn": "Other",
    "ConvectionConn": "Heat transfer", "HeatExchangerConn": "Heat exchanger",
    "GearConn": "Mechanical", "ThrottleConn": "Valve", "EjectorConn": "Ejector",
    # GT 2026 templates named by the owner
    "CheckValve": "Check valve", "CheckValvePilotOperated": "Check valve",
    "ValveCheckConn": "Check valve", "ValveCheckSimpleConn": "Check valve",
    "SomethingCheckFoo": "Check valve",
    "COOLHeatExchanger": "Heat exchanger", "MatrixHx": "Heat exchanger",
    "MatrixHxTubeFin": "Heat exchanger", "HxCondenserMain": "Heat exchanger",
    "HxEvapSecondary": "Heat exchanger", "FooHeatExchangerBar": "Heat exchanger",
    "ValveActuLiftAreaCon": "Valve", "BallValveConn": "Valve",
    "ReliefValve": "Valve", "ReducingValve": "Valve", "PoppetValve": "Valve",
    "FlapperValveSimple": "Valve", "ShuttleValveX": "Valve",
    "SequenceValve": "Valve", "ExpansionValveRefrig": "Valve",
    "FluidMechUserValve": "Valve", "SomeNewValveConn": "Valve",
    "OrificeCavitateConn": "Orifice", "MatrixOrificeConn": "Orifice",
    "OrificeFancy": "Orifice", "EffAreaRestriction": "Restriction",
}


@pytest.mark.parametrize("template,category", sorted(EXPECTED.items()))
def test_template_category(template, category):
    assert symbol_for(template).category == category


def test_unknown_template_is_generic():
    sym = symbol_for("Foo")
    assert sym.kind == "generic" and sym.category == "Other"
    assert sym.glyph == "Foo"


@pytest.mark.parametrize("weird", ["", None, 42, "x" * 500])
def test_symbol_for_never_raises(weird):
    assert isinstance(symbol_for(weird), Symbol)


def test_priority_parts_first_in_legend():
    assert CATEGORY_ORDER[:5] == ("Pipe", "Orifice", "Valve", "Check valve",
                                  "Heat exchanger")


def test_every_category_has_colour_and_sample():
    assert len(set(CATEGORY_ORDER)) == len(CATEGORY_ORDER)
    for cat in CATEGORY_ORDER:
        assert cat in CATEGORY_COLOURS and len(CATEGORY_COLOURS[cat]) == 2
        assert cat in LEGEND_SAMPLES
        assert LEGEND_SAMPLES[cat].category == cat
    assert set(CATEGORY_COLOURS) == set(CATEGORY_ORDER) == set(LEGEND_SAMPLES)


def test_every_expected_category_is_known():
    assert set(EXPECTED.values()) <= set(CATEGORY_ORDER)


# --------------------------------------------------------------------------
# drawing on a real (withdrawn) Tk root
# --------------------------------------------------------------------------

@pytest.fixture(scope="module")
def canvas():
    root = get_root()
    if root is None:
        pytest.skip("no display available for Tk")
    cv = tkinter.Canvas(root, width=400, height=400)
    cv.pack()
    yield cv
    cv.destroy()


def _kind_symbols():
    """One symbol per distinct kind (glyph-bearing variants included)."""
    seen = {}
    for sym in list(symbols._EXACT.values()) + list(LEGEND_SAMPLES.values()):
        seen.setdefault((sym.kind, sym.glyph), sym)
    seen[("generic", "Foo")] = symbol_for("Foo")
    return list(seen.values())


def test_all_kinds_covered():
    assert {s.kind for s in _kind_symbols()} == set(ALL_KINDS)


def _inside(cv, item, box):
    x0, y0, x1, y1 = box
    c = cv.coords(item)
    xs, ys = c[0::2], c[1::2]
    if cv.type(item) == "text":
        xs, ys = c[:1], c[1:2]
    return (min(xs) >= x0 - 1 and max(xs) <= x1 + 1
            and min(ys) >= y0 - 1 and max(ys) <= y1 + 1)


@pytest.mark.parametrize("w,h", [(100, 60), (20, 20), (2, 2), (60, 340), (340, 40)])
@pytest.mark.parametrize("sym", _kind_symbols(), ids=lambda s: f"{s.kind}-{s.glyph}")
def test_draw_symbol_inside_rect_and_tagged(canvas, sym, w, h):
    box = (30, 40, 30 + w, 40 + h)
    ids = draw_symbol(canvas, sym, *box, tags=("t1", "sel"), label_template="Foo")
    try:
        assert len(ids) >= 1
        for i in ids:
            tags = canvas.gettags(i)
            assert "t1" in tags and "sel" in tags
            assert _inside(canvas, i, box), (canvas.type(i), canvas.coords(i))
    finally:
        for i in ids:
            canvas.delete(i)


def test_draw_symbol_accepts_scale_and_reversed_rect(canvas):
    ids = draw_symbol(canvas, symbol_for("Fan"), 140, 140, 40, 40, tags="x", scale=3.0)
    assert ids and all("x" in canvas.gettags(i) for i in ids)


def test_text_skipped_when_tiny(canvas):
    ids = draw_symbol(canvas, symbol_for("PIDController"), 0, 0, 20, 10, tags="t")
    assert all(canvas.type(i) != "text" for i in ids)
    ids = draw_symbol(canvas, symbol_for("PIDController"), 0, 0, 130, 40, tags="t")
    assert any(canvas.type(i) == "text" for i in ids)


@pytest.mark.parametrize("cat", CATEGORY_ORDER)
def test_legend_swatch_for_every_sample(canvas, cat):
    ids = draw_legend_swatch(canvas, LEGEND_SAMPLES[cat], 10, 10, 24, tags=("lg",))
    assert ids and all("lg" in canvas.gettags(i) for i in ids)
    assert all(_inside(canvas, i, (10, 10, 34, 34)) for i in ids)


def test_palette_is_muted_and_flow_path_is_blue():
    from model_viewer.gui.symbols import CATEGORY_COLOURS
    for outline, fill in CATEGORY_COLOURS.values():
        assert fill == "#FFFFFF"
    assert CATEGORY_COLOURS["Valve"][0] == "#2F5D8A"
    assert CATEGORY_COLOURS["Control"][0] == "#9AA5B1"
    assert CATEGORY_COLOURS["Boundary"][0] == "#3E4C59"


def test_orifice_is_black_ring_white_inside(canvas):
    # owner's ruling 2026-12-08: orifice = circle, black outer line, white inside
    ids = draw_symbol(canvas, symbol_for("OrificeConn"), 0, 0, 24, 24, tags=("o",))
    assert len(ids) == 1 and canvas.type(ids[0]) == "oval"
    assert canvas.itemcget(ids[0], "outline") == "#000000"
    assert canvas.itemcget(ids[0], "fill") == "#FFFFFF"


def test_pipe_swatch_is_a_thin_bar(canvas):
    from model_viewer.gui.symbols import draw_legend_swatch
    ids = draw_legend_swatch(canvas, symbol_for("PipeRound"), 0, 0, 16, tags="s")
    ys = [c for i in ids for c in canvas.coords(i)[1::2]]
    assert max(ys) - min(ys) <= 10
