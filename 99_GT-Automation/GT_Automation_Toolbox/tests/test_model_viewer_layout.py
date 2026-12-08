# -*- coding: utf-8 -*-
"""Tests for model_viewer.core.dat_layout. Expected values are written by hand
from the synthetic text below (or from the real 2032/2221 files), never computed
by the code under test."""
from __future__ import annotations

from pathlib import Path

import pytest

from model_viewer.core.dat_layout import Box, read_layout

REPO = Path(__file__).resolve().parents[3]
DAT_2032 = REPO / "08_Blower/Pierburg/2032/01_StandAlone/2032.dat"
DAT_2221 = REPO / "04_Valves/9_ThrottleValve/Rheinmetall/2221/01_Standalone/PV_2221.dat"

SYNTH = """\
|* GTSUITE
|===CIRCUITS INFO==============================================================
CircuitsList ------------------------------------------------------------------
|CIRCUIT# CATEGORY
1 Flow "Air"
2 Mechanical "Shaft"
3 Control
4 Thermal "Heat"
|===PARTS MAP==================================================================
PartsList ---------------------------------------------------------------------
|PART# GEODATA TEMPLATE OBJECT NAME CIRCUITS OVERRIDES
10 043044034034 Fan Fan1 Blower!Fan-A {1 2}
11 010010004004 PipeRound Pipe1 Top-Pipe {1} DIAM='[D1]' LEN=0.5
12 020010004004 SignalNode def Sig {3}
this line is garbage
13 030030004004 BoundaryFlow Flow1 Blower!In {1}
SystemMap ---------------------------------------------------------------------
|PART# GEODATA TEMPLATE OBJECT CMP1 CMP2 NAME CIRCUITS OVERRIDES
20 013013002002 OrificeConn def 11.1 13.2 1 {1}
21 021045004004 SensorConn def 10.1 12.1 Blower!S {3} YINIT=def unitDef1=139
|![(100,200)(110,210)][(300,400)]
21 021045004004 SensorConn def 10.1 11.3 Blower!S {3}
|![][(5,6)]
22 001001001001 PhantomControlConn def 12.1 12.2 22 {3}
23 050050002002 FooConn def 10 11 23 {9}
24 050050002002 RigidConn def 10.2 11.2 24
25 050050002002 ActuatorConn def 10.2 11.2 25 {9}
26 050050002002 OtherConn def 10.2 11.2 26 {4}
|===CASE SPECIFICATIONS========================================================
Parameter_Constants -----------------------------------------------------------
Disc=4 unitDef=0 unitUser=0
Temp=333.15 unitDef=32 unitUser=34 label="Temperature"
End ---------------------------------------------------------------------------
Parameters --------------------------------------------------------------------
???
Speed=1000 unitDef=139 unitUser=139 label="Engine speed"
End ---------------------------------------------------------------------------
Parameters --------------------------------------------------------------------
Hot day
Speed=2000
End ---------------------------------------------------------------------------
|===SUBASSEMBLY SPECIFICATIONS=================================================
<?xml version="1.0" encoding="ISO-8859-1" standalone="no"?>
<subassembly-extension>
    <main>
    </main>
    <sa-component center_x="100" center_y="200" id="99" name="Blower" sa_id="2" size_x="300" size_y="150"/>
    <subassembly id="2" level="2" name="Blower" pa_id="0" size_x="700" size_y="600">
        <part id="10"/>
        <part id="21"/>
        <part-sa-connection center_x="20" center_y="30" comp_id="13" id="90" main-connection-id="20" name="FromPart_1" size_x="16" size_y="16"/>
        <annotations><annotation bg_color="x"/></annotations>
    </subassembly>
</subassembly-extension>
"""


@pytest.fixture
def lay(tmp_path):
    p = tmp_path / "m.dat"
    p.write_text(SYNTH, encoding="cp1252")
    return read_layout(p)


def test_circuits(lay):
    assert lay.circuits == {1: "Flow", 2: "Mechanical", 3: "Control", 4: "Thermal"}


def test_parts_and_geodata(lay):
    f = lay.parts["10"]
    assert f.box == Box(860, 880, 340, 340)
    assert (f.name, f.label, f.template, f.obj) == ("Blower!Fan-A", "Fan-A", "Fan", "Fan1")
    assert f.circuits == (1, 2)
    assert lay.parts["11"].overrides == "DIAM='[D1]' LEN=0.5"
    assert lay.parts["11"].name == "Top-Pipe"


def test_membership_xml_then_prefix_then_main(lay):
    assert lay.parts["10"].container == "Blower"      # XML <part>
    assert lay.parts["13"].container == "Blower"      # not in XML list: name prefix
    assert lay.parts["11"].container == ""            # no prefix, empty <main>
    assert lay.parts["12"].container == ""
    assert {p.id for p in lay.parts_in("Blower")} == {"10", "13"}
    assert {p.id for p in lay.parts_in("")} == {"11", "12"}


def test_link_container_same_container_ends_win_over_missing_prefix(tmp_path):
    # Link 27 has no `Sub!` prefix and is not in an XML <part> list, but both end parts
    # (10 and 13) sit in Blower -> Blower (rule 2). Link 23 joins Blower to main -> main.
    text = SYNTH.replace(
        "26 050050002002 OtherConn def 10.2 11.2 26 {4}\n",
        "26 050050002002 OtherConn def 10.2 11.2 26 {4}\n"
        "27 050050002002 PhantomControlConn def 10.1 13.1 27 {3}\n")
    p = tmp_path / "m2.dat"
    p.write_text(text, encoding="cp1252")
    lay2 = read_layout(p)
    by_id = {lk.id: lk for lk in lay2.links}
    assert by_id["27"].container == "Blower"
    assert by_id["21"].container == "Blower"      # rule 1/3 unchanged
    assert by_id["23"].container == ""            # ends in different containers
    assert by_id["22"].container == ""            # both ends in main


def test_malformed_part_line_goes_to_problems(lay):
    assert any("garbage" in p for p in lay.problems)
    assert len(lay.parts) == 4


def test_links_bends_and_repeated_id(lay):
    keys = [lk.key for lk in lay.links]
    assert keys[:3] == ["20#0", "21#0", "21#1"]
    a, b = lay.links[1], lay.links[2]
    assert a.bends_from == [(100, 200), (110, 210)]
    assert a.bends_to == [(300, 400)]
    assert b.bends_from == [] and b.bends_to == [(5, 6)]
    assert (a.from_id, a.from_port, a.to_id, a.to_port) == ("10", "1", "12", "1")
    assert (b.to_id, b.to_port) == ("11", "3")
    assert a.icon == Box(420, 900, 40, 40)
    assert a.attrs == {"YINIT": "def", "unitDef1": "139"}
    assert a.label == "S" and a.name == "Blower!S"
    assert a.container == b.container == "Blower"
    assert lay.links[0].container == ""


def test_port_may_be_missing(lay):
    lk = next(x for x in lay.links if x.id == "23")
    assert (lk.from_id, lk.from_port, lk.to_id, lk.to_port) == ("10", "", "11", "")


def test_no_icon(lay):
    ph = next(x for x in lay.links if x.id == "22")
    assert ph.icon is None


def test_kinds(lay):
    kind = {lk.key: lk.kind for lk in lay.links}
    assert kind["20#0"] == "flow"        # circuit 1 Flow
    assert kind["21#0"] == "signal"      # circuit 3 Control
    assert kind["22#0"] == "signal"
    assert kind["23#0"] == "flow"        # circuit 9 unknown, template FooConn
    assert kind["24#0"] == "mechanical"  # no circuits, template RigidConn
    assert kind["25#0"] == "signal"      # unknown circuit, template ActuatorConn
    assert kind["26#0"] == "thermal"     # other category word, lower-cased


def test_links_of_and_links_in(lay):
    assert {lk.key for lk in lay.links_of("12")} == {"21#0", "22#0"}
    assert [lk.key for lk in lay.links_in("")][0] == "20#0"
    assert {lk.key for lk in lay.links_in("Blower")} == {"21#0", "21#1"}


def test_containers_ports_main_size(lay):
    sub = lay.containers["Blower"]
    assert (sub.sa_id, sub.parent, sub.width, sub.height, sub.component_id) == ("2", "", 700, 600, "99")
    assert sub.box_on_parent == Box(100, 200, 300, 150)
    main = lay.containers[""]
    assert (main.name, main.parent, main.box_on_parent) == ("", "", None)
    # Hand-computed extents (px): the widest main-map item is the icon of links 23..26
    # (GEODATA 050050002002 -> centre (1000,1000), size 20x20) -> edge 1010, +100 margin.
    # Part 11 (edge 220), part 12 (420), icon 20 (270) and the compound box (250/275) are smaller.
    assert main.width == 1110
    assert main.height == 1110
    assert [c.name for c in lay.children("")] == ["Blower"]
    assert lay.children("Blower") == []
    (port,) = lay.ports
    assert (port.id, port.container, port.inner_part_id, port.main_link_id, port.name) == \
        ("90", "Blower", "13", "20", "FromPart_1")
    assert port.box == Box(20, 30, 16, 16)


def test_parameters(lay):
    assert [(p.name, p.value, p.unit_id, p.label) for p in lay.constants] == [
        ("Disc", "4", 0, ""), ("Temp", "333.15", 34, "Temperature")]
    assert [(c.number, c.label) for c in lay.cases] == [(1, ""), (2, "Hot day")]
    p = lay.cases[0].params[0]
    assert (p.name, p.value, p.unit_id, p.label) == ("Speed", "1000", 139, "Engine speed")
    q = lay.cases[1].params[0]
    assert (q.value, q.unit_id, q.label) == ("2000", None, "")


def test_invalid_xml_puts_everything_in_main(tmp_path):
    p = tmp_path / "m.dat"
    p.write_text(SYNTH.replace("</subassembly-extension>", ""), encoding="cp1252")
    lay = read_layout(p)
    assert all(x.container == "" for x in lay.parts.values())
    assert set(lay.containers) == {""}
    assert any("XML" in x for x in lay.problems)


def test_missing_xml(tmp_path):
    p = tmp_path / "m.dat"
    p.write_text(SYNTH.split("|===SUBASSEMBLY")[0], encoding="cp1252")
    lay = read_layout(p)
    assert all(x.container == "" for x in lay.parts.values())
    assert any("XML" in x for x in lay.problems)


def test_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_layout(tmp_path / "nope.dat")
    e = tmp_path / "e.dat"
    e.write_bytes(b"")
    with pytest.raises(ValueError):
        read_layout(e)


# ------------------------------------------------------------------ real files
@pytest.mark.skipif(not DAT_2032.exists(), reason="2032.dat not available")
def test_real_2032():
    lay = read_layout(DAT_2032)
    c = lay.containers["HydrogenRecirculationBlower"]
    assert c.box_on_parent == Box(960, 280, 568, 190)
    assert (c.width, c.height) == (2100, 2040)
    p = lay.parts["65752"]
    assert p.name == "HydrogenRecirculationBlower!Pierburg-ARB" and p.template == "Fan"
    assert p.container == "HydrogenRecirculationBlower"
    lk = next(x for x in lay.links if x.id == "65739")
    assert lk.bends_from == []
    assert lk.bends_to == [(540, 700), (540, 490)]
    assert [x.key for x in lay.links if x.id == "65751"] == ["65751#0", "65751#1"]
    assert len(lay.cases) == 5
    sp = next(x for x in lay.cases[0].params if x.name == "EngineSpeed")
    assert sp.value == "24978"
    assert len([x for x in lay.ports if x.container == "HydrogenRecirculationBlower"]) == 5
    assert lay.parts["65723"].container == ""
    control = [x for x in lay.links if 65770 <= int(x.id) <= 65775]
    assert control
    assert {x.container for x in control} == {"HydrogenRecirculationBlower"}


@pytest.mark.skipif(not DAT_2221.exists(), reason="PV_2221.dat not available")
def test_real_2221_empty_main():
    lay = read_layout(DAT_2221)
    assert lay.parts["65579"].container == ""            # Inlet, listed in <main>
    assert lay.parts["65609"].container == "ValveBlock"  # listed in the subassembly
    assert lay.parts["65617"].container == "ValveBlock"
    assert lay.containers["ValveBlock"].box_on_parent == Box(500, 240, 233, 234)
