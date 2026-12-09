# -*- coding: utf-8 -*-
"""GUI smoke test of the model viewer window on a synthetic model (withdrawn Tk root).

The .dat is hand-written (main map: pipe + boundary + a compound `Blower` holding `Res-A`);
the .glx is the tiny database of test_model_viewer_results (Pipe-1: pavl 1.5/2.5, tavl 20 in
case 1; time signal tavl of case 2 with 3 points; Res-A: userrlt01 9.0 in case 2).
Skipped when no display is available.
"""
from __future__ import annotations

import time
import tkinter as tk

import pytest

from mv_tk import get_root

from model_viewer.gui.viewer_window import open_viewer, part_role
from model_viewer.gui import palette
from test_model_viewer_results import make_glx

DAT = """\
|* GTSUITE
|===CIRCUITS INFO==============================================================
CircuitsList ------------------------------------------------------------------
|CIRCUIT# CATEGORY
1 Flow "Air"
2 Mechanical "Shaft"
3 Control
|===PARTS MAP==================================================================
PartsList ---------------------------------------------------------------------
|PART# GEODATA TEMPLATE OBJECT NAME CIRCUITS OVERRIDES
10 010010004004 PipeRound Pipe1 Pipe-1 {1}
11 030010004004 BoundaryFlow Flow1 Boundary-1 {1}
12 010030004004 Fan Fan1 Res-A {1 2}
13 020030004004 SignalNode def Sig-1 {3}
SystemMap ---------------------------------------------------------------------
|PART# GEODATA TEMPLATE OBJECT CMP1 CMP2 NAME CIRCUITS OVERRIDES
20 020010003003 OrificeConn def 10.1 11.1 1 {1}
|![(150,200)][(500,200)]
21 020030003003 SensorConn def 12.1 13.1 S {3}
|![][]
|===CASE SPECIFICATIONS========================================================
Parameter_Constants -----------------------------------------------------------
Disc=4 unitDef=0 unitUser=0
End ---------------------------------------------------------------------------
Parameters --------------------------------------------------------------------
???
Speed=1000 unitDef=139 unitUser=139 label="Engine speed"
End ---------------------------------------------------------------------------
|===SUBASSEMBLY SPECIFICATIONS=================================================
<?xml version="1.0" encoding="ISO-8859-1" standalone="no"?>
<subassembly-extension>
    <main>
    </main>
    <sa-component center_x="400" center_y="600" id="99" name="Blower" sa_id="2" size_x="300" size_y="150"/>
    <subassembly id="2" level="2" name="Blower" pa_id="0" size_x="700" size_y="600">
        <part id="12"/>
        <part id="13"/>
        <part-sa-connection center_x="20" center_y="30" comp_id="13" id="90" main-connection-id="20" name="In" size_x="16" size_y="16"/>
    </subassembly>
</subassembly-extension>
"""


@pytest.fixture(scope="module")
def root():
    r = get_root()
    if r is None:
        pytest.skip("no display")
    return r


def pump(root, cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def model(tmp_path):
    dat = tmp_path / "Model.dat"
    dat.write_text(DAT, encoding="cp1252")
    glx = make_glx(tmp_path)                       # Model.glx next to Model.dat
    return dat, glx, tmp_path / "cache"


def test_viewer_end_to_end(root, model):
    dat, glx, cache = model
    v = open_viewer(root, dat, cache_dir=cache, keep=False)     # glx found next to the .dat
    try:
        assert v.title() == "Model.dat"
        assert pump(root, lambda: v.results_ready and v.has_results_loaded)
        assert v.worker_alive()
        assert "Results loaded: 2 case(s)" in v.status.get()
        # Parts without results are known (Boundary-1, Sig-1 have none), those with are not.
        assert v._no_results == {"Boundary-1", "Sig-1"}

        # select a part: case results table (hand-written expectations)
        v.select_part("10")
        assert pump(root, lambda: len(v.case_tree.get_children()) == 2)
        rows = [v.case_tree.item(i, "values") for i in v.case_tree.get_children()]
        assert [r[:2] for r in rows] == [("pavl", "bar"), ("tavl", "°C")]
        assert [r[3:] for r in rows] == [("1.5", "2.5"), ("20", "")]
        heads = [v.case_tree.heading(c, "text") for c in v.case_tree["columns"]]
        assert heads == ["Name", "Unit", "Description", "Case 1", "BoL"]
        assert v.signal_list.get(0, "end") == ("tavl [°C]",)

        # plot case 2 of tavl: 3 points, label with case label
        v.plot([("tavl", 2)])
        assert pump(root, lambda: len(v.plot_lines()) == 1)
        (line,) = v.plot_lines()
        assert len(line.get_xdata()) == 3 and list(line.get_ydata()) == [300.0, 301.0, 302.0]
        assert line.get_label() == "tavl [°C] \u2013 BoL"
        assert v.side.plot_area.axes()[0].get_xlabel() == "Time [s]"

        # roles
        assert part_role(v.layout.parts["11"], v.layout.circuits) == "boundary"
        assert part_role(v.layout.parts["13"], v.layout.circuits) == "control"
        assert part_role(v.layout.parts["12"], v.layout.circuits) == "flow"

        # compound: main map shows it; entering shows its part, a port; up returns
        assert v.container == ""
        v.select_container("Blower")
        assert v.map.selection == ("cont", "Blower")
        assert "Parts inside: 2" in v.side.info.get("1.0", "end")
        v.enter("Blower")
        assert v.container == "Blower" and ("part", "12") in v.map._boxes
        assert [p.id for p in v.map._ports] == ["90"]
        v.select_part("12")
        assert pump(root, lambda: len(v.case_tree.get_children()) == 1)
        assert v.case_tree.item(v.case_tree.get_children()[0], "values")[:3] == ("userrlt01", "kg/h", "MassFlow_kgh")
        v.up()
        assert v.container == ""
        # the main-map link to the compound is routed to the compound's box
        assert "20#0" in v.map._lines

        # find jumps into the compound
        assert v.find("res-a") == "12" and v.container == "Blower"

        # case setup window opens without error
        v.show_case_setup()
    finally:
        worker = v.worker
        v.destroy()
    assert worker is not None and not worker.alive()


def test_map_only_without_glx(root, tmp_path):
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        assert v.status.get() == "no results file"
        assert v.worker is None
        v.select_part("10")                         # must not raise without results
        assert v.map.selection == ("part", "10")
    finally:
        v.destroy()


def test_unreadable_model_does_not_crash(root, tmp_path):
    bad = tmp_path / "Bad.dat"
    bad.write_text("nothing useful\n", encoding="cp1252")
    v = open_viewer(root, bad)
    try:
        root.update()
        assert v.status.get().startswith("Cannot read model")
    finally:
        v.destroy()


# ---------------------------------------------------------------------------
# MV2: legend, empty-state summary, selection highlighting
# ---------------------------------------------------------------------------
def _legend_texts(v):
    cv = v.map
    # swatches may carry glyph text ("P"); the entry labels are the left-anchored ones
    return [cv.itemcget(i, "text") for i in cv.find_withtag("legend")
            if cv.type(i) == "text" and cv.itemcget(i, "anchor") == "w"]


def test_legend_lists_present_categories_and_toggles(root, tmp_path):
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        # Main map: PipeRound (Pipe), the orifice link icon (Orifice), BoundaryFlow (Boundary),
        # the compound; one flow wire.  Hand-written expectation, CATEGORY_ORDER order.
        cats, wires = v.map.legend_entries()
        assert cats == ["Pipe", "Orifice", "Boundary", "Subassembly"]
        assert wires == ["Flow"]
        assert _legend_texts(v) == ["Legend", "Pipe", "Orifice", "Boundary", "Subassembly", "Flow"]
        # Inside the compound: the fan, the signal node, the sensor icon; one signal wire.
        v.enter("Blower")
        cats, wires = v.map.legend_entries()
        assert cats == ["Compressor / fan", "Sensor", "Control"]
        assert wires == ["Signal"]
        v.up()
        # the toggle hides and shows it
        v.legend_button.invoke()
        assert not v.legend_var.get() and not v.map.find_withtag("legend")
        v.legend_button.invoke()
        assert v.legend_var.get() and v.map.find_withtag("legend")
        # a click inside the panel selects nothing
        x0, y0, x1, y1 = v.map._legend_rect
        v.map.select(("part", "10"), notify=False)
        v.map._on_click(type("E", (), {"x": x0 + 20, "y": y1 - 5})())
        assert v.map.selection == ("part", "10")
    finally:
        v.destroy()


def test_empty_state_summary_and_update(root, model):
    dat, glx, cache = model
    v = open_viewer(root, dat, cache_dir=cache, keep=False)
    try:
        text = v.side.info.get("1.0", "end")
        assert "Model.dat" in text and "Parts: 4" in text and "Connections: 2" in text
        assert "Subassemblies: 1" in text and "Cases: 1" in text
        assert "Click a component on the map to see its results." in text
        assert pump(root, lambda: v.results_ready)
        assert "Results: loaded 2 cases" in v.side.info.get("1.0", "end")
        v.select_part("10")
        assert "Click a component" not in v.side.info.get("1.0", "end")
        v.map.select(None)
        assert "Click a component" in v.side.info.get("1.0", "end")
    finally:
        v.destroy()


def test_no_results_summary(root, tmp_path):
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        assert "Results: no results file" in v.side.info.get("1.0", "end")
    finally:
        v.destroy()


def test_selection_marks_connected_wires(root, tmp_path):
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        cv = v.map
        assert not cv.find_withtag("selwire")
        v.select_part("10")                          # Pipe-1 is the start of link 20
        items = cv.find_withtag("selwire")
        assert len(items) == 1
        assert cv.itemcget(items[0], "fill") == palette.SELECT_COLOUR and float(cv.itemcget(items[0], "width")) == 1.5
        # the part at the other end (Boundary-1) is outlined lightly, the selected one in red
        outlines = sorted(cv.itemcget(i, "outline") for i in cv.find_withtag("sel"))
        assert outlines == sorted([palette.SELECT_COLOUR, palette.SELECT_LIGHT])
        v.map.select(None)
        assert not cv.find_withtag("selwire") and not cv.find_withtag("sel")
        # the connection icon has no permanent label; its tooltip names it
        assert cv.tooltip_text(("link", "20#0")) == "1 · OrificeConn"
        assert cv.tooltip_text(("part", "10")) == "Pipe-1 · PipeRound"
    finally:
        v.destroy()


def test_symbol_drawn_small_and_hit_test_follows_it(root, tmp_path):
    """A 340x340 GT box draws a 36x36 symbol; the old box corner no longer selects it."""
    import dataclasses
    from model_viewer.core.dat_layout import Box
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        cv = v.map
        cv.legend_visible = False
        part = v.layout.parts["11"]                       # BoundaryFlow on the main map
        v.layout.parts["11"] = dataclasses.replace(part, box=Box(400, 400, 340, 340))
        cv.scale, cv.ox, cv.oy = 1.0, 0.0, 0.0
        cv.redraw()
        item = [i for i in cv.find_withtag("part:11") if cv.type(i) == "oval"]
        assert item
        xs = [c for i in item for c in cv.coords(i)[0::2]]
        ys = [c for i in item for c in cv.coords(i)[1::2]]
        assert max(xs) - min(xs) <= 36 + 1 and max(ys) - min(ys) <= 36 + 1
        assert min(xs) >= 400 - 18 - 1 and max(xs) <= 400 + 18 + 1
        assert cv.hit(400, 400) == ("part", "11")
        assert cv.hit(400 - 160, 400 - 160) is None       # old box corner
        d = cv._drawn[("part", "11")]
        assert (d.w, d.h) == (36, 36)
        # scale 0.4: the 340 box is 136 px on screen, the symbol drops to the 22 px floor
        cv.scale = 0.4
        cv.redraw()
        d = cv._drawn[("part", "11")]
        assert abs(d.w * 0.4 - 22) < 1e-6 and abs(d.h * 0.4 - 22) < 1e-6
        assert cv.hit(160, 160) == ("part", "11")         # screen px of world (400, 400)
        assert cv.hit(160 + 30, 160) is None              # outside the 22 px symbol
    finally:
        v.destroy()


def test_pipe_and_caps(root, tmp_path):
    from model_viewer.core.dat_layout import Box
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        cv = v.map
        cv.scale = 1.0
        b = cv._symbol_box(Box(0, 0, 340, 40), "PipeRound")
        assert (b.w, b.h) == (340, 10)
        b = cv._symbol_box(Box(0, 0, 40, 340), "PipeRound")
        assert (b.w, b.h) == (10, 340)
        assert cv._symbol_box(Box(0, 0, 340, 340), "Sum").w == 28
        assert cv._symbol_box(Box(0, 0, 340, 340), "OrificeConn", True).w == 24
        assert cv._symbol_box(Box(0, 0, 340, 340), "Compressor").w == 36
        # a tiny GT box: the floor (22 px) wins
        assert cv._symbol_box(Box(0, 0, 20, 20), "Compressor").w == 22
        # scale 0.4: screen px = world * 0.4; caps shrink to the floors
        cv.scale = 0.4
        sc = 0.4
        b = cv._symbol_box(Box(0, 0, 850, 100), "PipeRound")   # 340 x 40 px on screen
        assert (round(b.w * sc, 6), round(b.h * sc, 6)) == (340, 5)   # 10*0.4=4 -> floor 5
        assert round(cv._symbol_box(Box(0, 0, 850, 850), "Compressor").w * sc, 6) == 22
        assert round(cv._symbol_box(Box(0, 0, 850, 850), "Sum").w * sc, 6) == 18
        assert round(cv._symbol_box(Box(0, 0, 850, 850), "OrificeConn", True).w * sc, 6) == 16
        # large zoom: capped at the maxima (40 / 30 / 26 px) and 10 px pipes
        cv.scale = 3.0
        assert round(cv._symbol_box(Box(0, 0, 340, 340), "Compressor").w * 3.0, 6) == 40
        assert round(cv._symbol_box(Box(0, 0, 340, 340), "Sum").w * 3.0, 6) == 30
        assert round(cv._symbol_box(Box(0, 0, 340, 340), "OrificeConn", True).w * 3.0, 6) == 26
        assert round(cv._symbol_box(Box(0, 0, 340, 40), "PipeRound").h * 3.0, 6) == 10
    finally:
        v.destroy()


# ---------------------------------------------------------------------------
# map de-clutter: hidden labels, tooltips, wires through moved icons, legend
# ---------------------------------------------------------------------------
def test_hidden_label_keeps_tooltip_and_port_has_one(root, tmp_path):
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        cv = v.map
        cv.scale, cv.ox, cv.oy = 0.04, 5.0, 5.0              # far too small for permanent labels
        cv.redraw()
        assert cv._labels == {} and not any(cv._spots.values())
        assert "Pipe-1" in cv.tooltip_text(("part", "10"))
        assert cv.tooltip_text(("port", "In")) == "In · Boundary port"
        v.enter("Blower")                                    # level with the "In" port square
        cv.scale = 1.0
        cv.redraw()
        port = next(p for p in cv._ports)
        x, y = cv._pt(port.box.cx, port.box.cy)
        assert cv._port_at(x, y) == ("port", port.name)
        assert cv.hit(x, y) is None                          # ports stay unselectable
    finally:
        v.destroy()


def test_wire_runs_through_the_resolved_icon_and_legend_redraws(root, tmp_path):
    from model_viewer.core.dat_layout import Box
    dat = tmp_path / "Solo.dat"
    dat.write_text(DAT, encoding="cp1252")
    v = open_viewer(root, dat)
    try:
        root.update()
        cv = v.map
        key = next(k for k in cv._lines if cv._wire_links[k].icon is not None)
        old = cv._drawn[("link", key)]
        moved = Box(old.cx + 7.0, old.cy, old.w, old.h)
        cv._drawn[("link", key)] = moved
        cv._route_links()                                    # as after the icon slid
        assert (moved.cx, moved.cy) in cv._lines[key]
        assert cv._drawn[("link", key)] == moved
        # every placed label lies clear of the legend panel, also after collapsing it
        for _ in range(2):
            cv.redraw()
            lg = cv._legend_box()
            assert all(b[2] <= lg[0] or b[0] >= lg[2] or b[3] <= lg[1] or b[1] >= lg[3]
                       for b in cv._label_boxes.values())
            cv.legend_collapsed = not cv.legend_collapsed
        cv.set_legend_visible(False)
        assert cv._legend_box() is None and not cv.find_withtag("legend")
    finally:
        v.destroy()
