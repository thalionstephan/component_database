# -*- coding: utf-8 -*-
"""State names of FiniteStateManager / EventManager parts: .dat tables, labels, events,
confirmation against the .gtm inside a GLX, and the GtResult view."""
import sqlite3
import struct
import zipfile

import numpy as np
import pytest

from toolbox import gt_dat
from toolbox.gt_dat import DatModel, StateTable
from toolbox.gt_model import confirm_state_lists
from visualization.core.gt_source import GtResult
from visualization.core.states import numbered_state_events

DAT_TEXT = "\n".join([
    "| ENCODING: Cp1252(1252)",
    "PartsList ------------------------------",
    "10 034049021325 FiniteStateManager Main Main-1 {5}",
    "11 034049021325 FiniteStateManager Det Det-1 {5}",
    "12 034049021325 EventManager Hyst Hysteresis-1-1!Hyst-1 {5}",
    "13 034049021325 EventManager NoTable Orphan-1 {5}",
    "14 034049021325 PipeRound pipe Pipe-1 {5}",
    "FiniteStateManager ------------------------------------------------------------",
    "|NAME WORKFLOW_CHOICE %103 STATEDESC OUTPUT1",
    " $ Main",
    "# 4",
    "% Idle 0 ign",
    "% Wait 0 ign",
    '% "Heat & Cool" 0 ign',
    "% Wait 1 ign",
    "# 1",
    "% t1 cond 1 2",
    "STATEDESC_1:1> ign <",
    "|++++++++++++++++++++++++++++++",
    ' $ Det "Updated Workflow"',
    "# 2",
    '% "Two Words" 0 ign',
    "% B 0 ign",
    "EventManager ------------------------------------------------------------------",
    "|NAME EVENTDESC EVENTCRIT",
    " $ Hyst",
    'EVENTDESC:5> Initilization "Transition to LT" "Transition to UP"',
    ' "Below LT" "Above UT" <',
    'EVENTCRIT:5> "=time > 0.01" a b c d <',
    "",
])


@pytest.fixture
def model():
    return DatModel.from_text(DAT_TEXT)


class TestStateTables:
    def test_tables_per_object(self, model):
        t = model.state_tables
        assert t["Main"] == StateTable("Main", "FiniteStateManager",
                                       ("Idle", "Wait", "Heat & Cool", "Wait"))
        assert t["Det"].names == ("Two Words", "B")
        assert t["Hyst"].template == "EventManager"
        assert t["Hyst"].names == ("Initilization", "Transition to LT", "Transition to UP",
                                   "Below LT", "Above UT")
        assert model.state_tables is model.state_tables      # cached

    def test_parts_including_compound_names(self, model):
        m = model.state_machines
        assert set(m) == {"Main-1", "Det-1", "Hysteresis-1-1!Hyst-1"}   # Orphan-1: no table
        assert m["Hysteresis-1-1!Hyst-1"] is model.state_tables["Hyst"]

    def test_wrong_count_leaves_object_out(self):
        text = "FiniteStateManager ----------\n $ A\n# 3\n% x 0\n% y 0\n"
        assert DatModel.from_text(text).state_tables == {}
        text = "EventManager ----------\n $ A\nEVENTDESC:3> a b <\n"
        assert DatModel.from_text(text).state_tables == {}

    def test_no_state_sections(self):
        m = DatModel.from_text("PartsList -----\n")
        assert m.state_tables == {} and m.state_machines == {}

    def test_templates_constant(self):
        assert gt_dat.STATE_TEMPLATES == ("FiniteStateManager", "EventManager")


class TestLabel:
    T = StateTable("o", "FiniteStateManager", ("Idle", "Wait"))

    def test_in_range(self):
        assert self.T.label(2) == "2 Wait"
        assert self.T.label(2.0) == "2 Wait"
        assert self.T.label(np.float64(1.0)) == "1 Idle"
        assert self.T.label(2 + 1e-12) == "2 Wait"

    def test_out_of_range(self):
        assert self.T.label(3) == "3 (not in the state list)"
        assert self.T.label(0) == "0 (not in the state list)"

    def test_non_integer_shown_as_is(self):
        assert self.T.label(1.5) == "1.5"
        assert self.T.label(float("nan")) == "nan"
        assert self.T.label("x") == "x"


class TestEvents:
    T = StateTable("o", "FiniteStateManager", ("Idle", "Wait", "Run"))

    def test_changes_and_last_to_end(self):
        ev = numbered_state_events([0, 1, 2, 3, 4], [1, 1, 3, 3, 2], self.T)
        assert [(e["Name"], e["Start Time"], e["End Time"], e["Duration"]) for e in ev] == [
            ("1 Idle", 0.0, 2.0, 2.0), ("3 Run", 2.0, 4.0, 2.0)]   # trailing 1-sample state: no duration

    def test_out_of_list_and_empty(self):
        ev = numbered_state_events([0, 1, 2], [7, 7, 7], self.T)
        assert [e["Name"] for e in ev] == ["7 (not in the state list)"]
        assert numbered_state_events([], [], self.T) == []


# ------------------------------------------------------------------ the .gtm check
def make_glx(path, gtm=b"<x/>", name="m.gtm"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("m.db", "x")
        if gtm is not None:
            z.writestr(name, gtm)
    return path


GTM = ('<?xml version="1.0" encoding="ISO-8859-1"?><model>'
       '<part id="p1" name="Main-1" o_id="7" t_id="1"/>'
       '<part id="p2" name="Det-1" o_id="8" t_id="1"/>'
       '<part id="p3" name="Lost-1" o_id="99" t_id="1"/>'
       '<part id="p4" name="Hyst &amp; Co-1" o_id="9" t_id="1"/>'
       '<object id="o7" name="Main" t_id="1"><va a_id="1"><![CDATA[c1|c2]]></va>'
       '<va a_id="2"><![CDATA[Idle|Wait|Heat & Cool|Wait]]></va></object>'
       '<object id="o8" name="Det" t_id="1"><va a_id="1"><![CDATA[Other|List]]></va></object>'
       '<object id="o9" name="Hyst" t_id="1"><va a_id="1" text="A|B &amp; C"/></object>'
       '</model>').encode("iso-8859-1")


class TestConfirm:
    LISTS = {"Main-1": ["Idle", "Wait", "Heat & Cool", "Wait"],
             "Det-1": ["Two Words", "B"],
             "Lost-1": ["a"], "Absent-1": ["a"],
             "Hyst & Co-1": ["A", "B & C"]}

    def test_match_no_match_missing(self, tmp_path):
        g = make_glx(tmp_path / "a.glx", GTM, "Model.GTM")      # entry name case-insensitive
        assert confirm_state_lists(g, self.LISTS) == {
            "Main-1": True, "Det-1": False, "Lost-1": None, "Absent-1": None, "Hyst & Co-1": True}

    def test_no_gtm_entry(self, tmp_path):
        g = make_glx(tmp_path / "a.glx", None)
        assert confirm_state_lists(g, self.LISTS) == {k: None for k in self.LISTS}

    def test_not_a_zip_or_missing_file(self, tmp_path):
        p = tmp_path / "a.glx"
        p.write_bytes(b"not a zip")
        assert confirm_state_lists(p, self.LISTS) == {k: None for k in self.LISTS}
        assert confirm_state_lists(tmp_path / "none.glx", {"a": ["x"]}) == {"a": None}
        assert confirm_state_lists(p, {}) == {}


# ------------------------------------------------------------------ GtResult
def jarray(values):
    head = (b"\xac\xed\x00\x05ur" + struct.pack(">H", 2) + b"[D"
            + b"\x4e\x0c\x9a\x23\xcc\x00\x00\x02\x00\x00xp")
    return head + struct.pack(">i", len(values)) + struct.pack(f">{len(values)}d", *values)


SCHEMA = """
create table tblgpcase(case_number INT, label varchar(255), case_status_id INT, solver_message varchar(255), properties BLOB);
create table tblsimulationcase(simulationid int, casenumber int);
create table tblcaserlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, value float);
create table tbltimerlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, vector mediumblob, col INTEGER, min REAL, max REAL, checksum INTEGER);
create table tblpartcircuitmapvariable(id INTEGER, value TEXT);
create table tblpartcircuitmappart(id INTEGER, value TEXT);
create table tblpartcircuitmapparent(casenumber INTEGER, part INTEGER, variable INTEGER, circuit_number INTEGER, template_id INTEGER);
create table tblcircuitinfo(casenumber INTEGER, circuit_number INTEGER, part TEXT, template_id INTEGER, type INTEGER, decimation_level INTEGER, points_stored INTEGER, template_name TEXT);
"""


@pytest.fixture
def glx(tmp_path):
    db = tmp_path / "Model.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    con.execute("insert into tblgpcase(case_number,label) values(1,'C1')")
    con.execute("insert into tblsimulationcase values(1,1)")
    con.executemany("insert into tblpartcircuitmappart values(?,?)",
                    [(1, "Main-1"), (2, "Det-1"), (3, "Pipe-1")])
    con.executemany("insert into tblpartcircuitmapparent values(1,?,1,1,NULL)", [(1,), (2,), (3,)])
    con.execute("insert into tblcircuitinfo values(1,1,'FLOW1',NULL,0,0,0,'')")
    rows = [("time", "FLOW1", jarray([0, 1, 2, 3])),
            ("activevent", "Main-1", jarray([1, 1, 3, 3])),     # 3 = "Heat & Cool"
            ("activevent", "Det-1", jarray([1, 2, 9, 9])),      # 9 > 2 states
            ("lasttrans", "Main-1", jarray([0, 0, 1, 1]))]
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,1,0,?)", rows)
    con.commit()
    con.close()
    g = tmp_path / "Model.glx"
    gtm = ('<model><part name="Main-1" o_id="7"/><object id="o7"><va><![CDATA[Idle|Wait|Heat & Cool|Wait]]></va></object>'
           '<part name="Det-1" o_id="8"/><object id="o8"><va><![CDATA[x|y]]></va></object></model>')
    with zipfile.ZipFile(g, "w") as z:
        z.write(db, "Model.db")
        z.writestr("Model.gtm", gtm.encode("iso-8859-1"))
    (tmp_path / "Model.dat").write_bytes(DAT_TEXT.encode("cp1252"))
    return g, tmp_path / "cache"


class TestGtResultStates:
    def test_machines_sorted_and_confirmed(self, glx):
        g, cache = glx
        with GtResult(g, cache_dir=cache, keep=False) as r:
            ms = r.state_machines()
            assert [(m.part, m.n_states, m.confirmed) for m in ms] == [
                ("Main-1", 4, True), ("Det-1", 2, False)]       # no series: Hysteresis, Orphan left out
            assert ms[0].template == "FiniteStateManager" and ms[0].names[2] == "Heat & Cool"
            assert any("Det-1" in p and "not in the model" in p for p in r.problems)

    def test_states(self, glx):
        g, cache = glx
        with GtResult(g, cache_dir=cache, keep=False) as r:
            ev = r.states("C1", "Main-1")
            assert [e["Name"] for e in ev] == ["1 Idle", "3 Heat & Cool"]
            assert ev[0]["End Time"] == 2.0 and ev[1]["End Time"] == 3.0
            r.states(1, "Det-1")
            assert any("activevent up to 9" in p for p in r.problems)
            assert r.states(1, "Pipe-1") == []                  # not a state machine

    def test_dat_parsed_once(self, glx, monkeypatch):
        g, cache = glx
        calls = []
        real = DatModel.load.__func__
        monkeypatch.setattr(DatModel, "load", classmethod(lambda cls, p: calls.append(p) or real(cls, p)))
        with GtResult(g, cache_dir=cache, keep=False) as r:
            r.sensors()
            r.state_machines()
            r.states(1, "Main-1")
            r.state_machines()
        assert len(calls) == 1

    def test_no_dat(self, glx):
        g, cache = glx
        g.with_suffix(".dat").unlink()
        with GtResult(g, cache_dir=cache, keep=False) as r:
            assert r.state_machines() == []
            assert r.states(1, "Main-1") == []
            assert any("state names unavailable" in p for p in r.problems)
