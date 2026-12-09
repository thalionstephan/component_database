# -*- coding: utf-8 -*-
"""WP-R2: the one `.dat` parser (`toolbox.gt_dat`) and "read once per run".

Hermetic: tiny `.dat` excerpts written to tmp_path (Cp1252, CRLF, as GT writes them);
the parsed-once checks use the hand-built SQLite of test_sensor_values. No GT-SUITE.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from toolbox import gt_dat                                                    # noqa: E402
from toolbox.gt_dat import (                                                  # noqa: E402
    DatModel, parse_attrs, parse_record, read_dat_text, last_segment,
    split_endpoint, split_instance,
)

HEADER = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)", "SensorConn 1 556 "]


def part(i, tmpl, name, circ="{11}", ov="D1=1"):
    return f"{i} 124077031015 {tmpl} obj {name} {circ} {ov}".rstrip()


def conn(i, tmpl, frm, to, name, attrs="SENSLOC=0.5 unitDef1=25 unitUsr1=25"):
    return f"{i} 048037004004 {tmpl} def {frm} {to} {name} {{5}} {attrs}".rstrip()


def write(tmp_path, *lines, name="m.dat"):
    p = tmp_path / name
    p.write_bytes(("\r\n".join(HEADER + list(lines)) + "\r\n").encode("cp1252"))
    return p


# ---- text helpers ------------------------------------------------------
def test_endpoint_split_with_and_without_port():
    assert split_endpoint("65986.20") == ("65986", "20")
    assert split_endpoint("65986") == ("65986", "")
    assert split_endpoint("") == ("", "")


def test_instance_names():
    assert split_instance("inst%Res-x") == ("inst", "Res-x")
    assert split_instance("a%b%x") == ("a%b", "x")
    assert split_instance("plain") == ("", "plain")
    assert last_segment("a%b%x") == "x" and last_segment("plain") == "plain"


def test_attrs_with_quotes_and_repeats():
    a = parse_attrs("""TEMP='[Init-Air:1&273.15]' NAME="two words" SENSLOC=0.5 unitUsr1=25 unitUsr1=26""")
    assert a["TEMP"] == "[Init-Air:1&273.15]"
    assert a["NAME"] == "two words"
    assert a["SENSLOC"] == "0.5"
    assert a["unitUsr1"] == "26"            # a repeated key keeps its last value
    assert parse_attrs("") == {} and parse_attrs(None) == {}


def test_encoding_comes_from_the_header(tmp_path):
    p = tmp_path / "e.dat"
    p.write_bytes("| ENCODING: Cp1252(1252)\r\nname \xb0C\r\n".encode("cp1252"))
    assert "\xb0C" in read_dat_text(p)
    p.write_bytes(b"| ENCODING: Cp1250(1250)\r\n\xb3\r\n")
    assert "ł" in read_dat_text(p)       # cp1250 0xB3 is l-stroke
    with pytest.raises(OSError):
        read_dat_text(tmp_path / "missing.dat")


# ---- the record parser -------------------------------------------------
def test_part_record():
    r = parse_record(part(7, "PipeRound", "Sub%Pipe-1", "{2 3}", "TEMP='[a b]' X=1"))
    assert (r.id, r.template, r.name, r.conn) == ("7", "PipeRound", "Sub%Pipe-1", False)
    assert r.obj == "obj" and r.geo == "124077031015"
    assert r.circuits == (2, 3)
    assert r.attrs == {"TEMP": "[a b]", "X": "1"}
    assert r.from_id == r.to_id == ""


def test_connection_record_is_taken_from_the_template():
    r = parse_record(conn(9, "SensorConn", "65986.20", "65945.1", "S%5"))
    assert r.conn and r.name == "S%5"
    assert (r.from_id, r.from_port, r.to_id, r.to_port) == ("65986", "20", "65945", "1")
    assert r.attrs["unitUsr1"] == "25" and r.circuits == (5,)


def test_connection_with_missing_ports():
    r = parse_record(conn(9, "OrificeConn", "4", "5", "1", ""))
    assert (r.from_id, r.from_port, r.to_id, r.to_port) == ("4", "", "5", "")


def test_part_without_a_name_and_part_with_only_circuits():
    r = parse_record("5 124077031015 SignalNode obj")
    assert r is not None and r.name == ""
    r = parse_record("5 124077031015 SignalNode obj {9}")
    assert r.name == "" and r.circuits == (9,)


@pytest.mark.parametrize("line", [
    "", "|PART# GEODATA TEMPLATE", "SensorConn 1 556 ", "12 3456 PipeRound obj x",   # geo not 12 digits
    "5 124077031015 PipeRound",                                                        # fewer than 4 fields
    "5 124077031015 OrificeConn def 1.1 2.1",                                          # connection without a name
])
def test_not_a_record(line):
    assert parse_record(line) is None


def test_forcing_the_kind_overrides_the_template():
    assert parse_record("1 124077031015 PipeRound obj P", conn=True) is None   # no CMP1 CMP2 NAME
    r = parse_record(conn(2, "OrificeConn", "1.1", "2.1", "n"), conn=False)
    assert not r.conn and r.name == "1.1"


# ---- the model ---------------------------------------------------------
@pytest.fixture
def model(tmp_path):
    p = write(
        tmp_path,
        part(1, "PipeRound", "Pipe-A"), part(2, "PipeRound", "Sub%Pipe-B"),
        part(10, "SignalNode", "SN_PT_RX_P_601"),
        conn(11, "SensorConn", "1.1", "10.1", "S1"),
        conn(11, "SensorConn", "1.1", "2.1", "S1-again", "SENSLOC=0.7 unitUsr1=32"),   # repeated id
        conn(3, "OrificeConn", "1.2", "2.1", "OrificeC", ""),
        "this line is not a record", "12 not-geo foo",
    )
    return DatModel.load(p)


def test_first_record_wins_and_repeats_are_kept(model):
    assert [r.id for r in model.records].count("11") == 2
    assert model.get("11").name == "S1"
    assert len(model.items) == len(model.records) - 1
    assert model.get("nope") is None


def test_part_views(model):
    assert model.part_name("2") == "Sub%Pipe-B" and model.part_template("2") == "PipeRound"
    assert model.part_name("zzz") == "" and model.part_template("zzz") == ""
    assert model.templates_by_name()["Pipe-A"] == "PipeRound"
    assert "S1" not in model.templates_by_name()               # connections are not parts


def test_conn_ends_with_the_l_r_mapping(model):
    up, down = model.conn_ends("3")
    assert up == ("Pipe-A", "PipeRound", "r")        # "1.2": part 1, port 2 -> right end
    assert down == ("Sub%Pipe-B", "PipeRound", "l")  # "2.1": part 2, port 1 -> left end
    assert model.conn_ends("999") is None
    assert model.conn_ends("11")[0][2] == "l"


def test_conn_ends_of_a_missing_part(tmp_path):
    m = DatModel.load(write(tmp_path, conn(3, "OrificeConn", "98.1", "99.2", "x", "")))
    assert m.conn_ends("3") == (("", "", None), ("", "", None))


def test_inbound_connections(model):
    assert [r.id for r in model.inbound("10")] == ["11"]
    both = model.inbound("2")                                    # SensorConn (repeat) + Orifice
    assert [r.id for r in both] == ["11", "3"]
    assert [r.id for r in model.inbound("2", {"OrificeConn"})] == ["3"]
    assert model.inbound("1") == []


def test_attribute_lookup(model):
    assert model.attr("11", "unitUsr1") == "25"
    assert model.attr("11", "SENSLOC") == "0.5"
    assert model.attr("11", "nothing") is None and model.attr("nope", "unitUsr1") is None
    assert model.user_unit("11") == 25 and model.user_unit("3") is None
    assert model.user_unit("nope") is None


def test_dat_items_view(model):
    items = model.dat_items()
    assert items["11"] == ("SensorConn", "S1", "1", "10")
    assert items["1"] == ("PipeRound", "Pipe-A", "", "")


def test_coerce_returns_the_same_model(model, tmp_path):
    assert DatModel.coerce(model) is model
    assert DatModel.coerce(tmp_path / "m.dat").items.keys() == model.items.keys()


def test_sections_are_split_lazily(tmp_path):
    text = "\n".join(["PartsList -------------------------------------------",
                      part(1, "PipeRound", "A"),
                      "|===NEXT=====", "Parameters -----------------------------------------", "x=1",
                      "Parameters -----------------------------------------", "y=2"])
    m = DatModel.from_text(text)
    assert len(m.sections["PartsList"]) == 1 and len(m.sections["Parameters"]) == 2
    assert m.sections["Parameters"][1] == ["y=2"]


# ---- layout reader on the same parser -----------------------------------
LAYOUT = [
    "CircuitsList ---------------------------------------------------------",
    "1 Flow", "2 Control",
    "PartsList -----------------------------------------------------------",
    "|PART# GEODATA TEMPLATE OBJECT NAME CIRCUITS OVERRIDES",
    "1 010010002002 PipeRound def Pipe-A {1} TEMP='[x y]'",
    "2 020010002002 PipeRound def Pipe-B {1}",
    "2 020010002002 PipeRound def Pipe-B-dup {1}",
    "garbage in the parts list",
    "SystemMap ------------------------------------------------------------",
    "|PART# GEODATA TEMPLATE OBJECT CMP1 CMP2 NAME CIRCUITS OVERRIDES",
    "5 015010002002 OrificeConn def 1.2 2.1 c1 {1} K='a b'",
    "|![][(300,200)]",
    "6 001001001001 SensorConn def 1 2 s1 {2} unitUsr1=25",
    "7 015010002002 OrificeConn def 1.2",
]


def test_layout_is_built_on_the_shared_parser(tmp_path):
    from model_viewer.core.dat_layout import read_layout
    lay = read_layout(write(tmp_path, *LAYOUT))
    assert sorted(lay.parts) == ["1", "2"]
    assert lay.parts["1"].overrides == "TEMP='[x y]'" and lay.parts["1"].circuits == (1,)
    assert [lk.key for lk in lay.links] == ["5#0", "6#0"]
    assert lay.links[0].attrs == {"K": "a b"} and lay.links[0].bends_to == [(300.0, 200.0)]
    assert lay.links[1].icon is None and lay.links[1].kind == "signal"
    assert lay.links[1].from_port == "" and lay.links[1].to_id == "2"
    msgs = " | ".join(lay.problems)
    assert "duplicate part id 2" in msgs
    assert "PartsList: malformed line 'garbage in the parts list'" in msgs
    assert "SystemMap: malformed line '7 015010002002 OrificeConn def 1.2'" in msgs


def test_layout_accepts_a_loaded_model_without_rereading(tmp_path, monkeypatch):
    from model_viewer.core.dat_layout import read_layout
    m = DatModel.load(write(tmp_path, *LAYOUT))

    def boom(*_a, **_k):
        raise AssertionError("the file was read again")
    monkeypatch.setattr(gt_dat, "read_dat_text", boom)
    lay = read_layout(m)
    assert lay.path == m.path and len(lay.parts) == 2


def test_old_private_names_still_import():
    from write_results.Pipeline.Results_Extraction import sensor_topology as st
    from write_results.Pipeline.Results_Extraction.sensor_values import _Dat
    from model_viewer.core import dat_layout
    assert st._read_text is read_dat_text and st._endpoint is split_endpoint
    items, records = st._parse("\n".join([part(1, "PipeRound", "A"), part(1, "PipeRound", "B")]))
    assert items["1"].name == "A" and len(records) == 2
    assert st._split_instance("a%b") == "a"
    assert dat_layout._port_split("3.4") == ("3", "4")
    assert _Dat("").error                                         # unreadable: error, no raise


def test_dat_wrapper_reports_unreadable_file(tmp_path):
    from write_results.Pipeline.Results_Extraction.sensor_values import _Dat
    d = _Dat(str(tmp_path / "gone.dat"))
    assert d.error.startswith("FileNotFoundError") and d.conn_ends("1") is None
    assert d.user_unit("1") is None


# ---- parsed once per run -----------------------------------------------
@pytest.fixture
def reads(monkeypatch):
    """The paths `gt_dat.read_dat_text` is called with."""
    calls = []
    real = gt_dat.read_dat_text

    def spy(path):
        calls.append(str(path))
        return real(path)
    monkeypatch.setattr(gt_dat, "read_dat_text", spy)
    return calls


def test_the_dat_is_read_once_per_glx_in_a_run(tmp_path, monkeypatch, reads):
    from test_sensor_values import COMPONENTS, HEADER as H, MODEL, build_db
    from write_results.Pipeline import orchestrator as orch
    from write_results.Pipeline.Results_Extraction import glx_sqlite as gs
    from write_results.Pipeline.Results_Extraction import sqlite_pipe_extractor as sp
    from write_results.Pipeline.Results_Extraction import sensor_values as sv

    glx = tmp_path / "Model.glx"
    (tmp_path / "Model.dat").write_bytes(("\r\n".join(H + MODEL) + "\r\n").encode("cp1252"))
    dbp = tmp_path / "Model.db"
    build_db(dbp)
    db = gs.open_glx(dbp)
    monkeypatch.setattr(orch, "open_glx", lambda *a, **k: db)

    sq = orch._SqliteRun()
    sq.open(str(glx), None)
    assert len(reads) == 1 and isinstance(sq.model_bol, DatModel)
    assert sq.map_bol.dat is sq.model_bol

    orch._extract_sqlite(sq, "BoL", COMPONENTS, str(glx))              # Res + valves + sensors
    sv.sensor_timeseries(sq.db_bol, sq.map_bol, COMPONENTS, case_mode="all")
    sp.extract_pipe_results_sqlite(db=sq.db_bol, pipes=["Pipe-A"], notes=[],
                                   dat_path=sq.model_bol)               # S-5: with the model
    assert len(reads) == 1, reads
    db.close()


def test_the_pipe_extractor_takes_part_types_from_the_model(tmp_path):
    from write_results.Pipeline.Results_Extraction import sqlite_pipe_extractor as sp
    m = DatModel.load(write(tmp_path, part(1, "PipeRound", "Pipe-A"),
                            part(2, "OrificeConn", "Odd")))
    notes = []
    assert sp._templates(m, notes)["Pipe-A"] == "PipeRound" and notes == []
    assert sp._templates(None, notes) == {} and sp._templates("", notes) == {}
    assert sp._templates(tmp_path / "gone.dat", notes) == {}
    assert notes and "not readable" in notes[0]


def test_visualization_source_reads_the_dat_once(tmp_path, monkeypatch, reads):
    from test_sensor_values import HEADER as H, MODEL, build_db
    from visualization.core import gt_source
    from write_results.Pipeline.Results_Extraction import glx_sqlite as gs

    (tmp_path / "Model.dat").write_bytes(("\r\n".join(H + MODEL) + "\r\n").encode("cp1252"))
    dbp = tmp_path / "Model.db"
    build_db(dbp)
    db = gs.open_glx(dbp)
    monkeypatch.setattr(gt_source.glx_sqlite, "open_glx", lambda *a, **k: db)
    g = gt_source.GtResult(tmp_path / "Model.glx")
    g.sensors()
    assert len(reads) == 1, reads
    g.close()
