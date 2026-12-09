# -*- coding: utf-8 -*-
"""Tests for model_viewer/core/results.py (WP-MV1).

Hermetic part: a tiny SQLite with the real table names is built in tmp_path and zipped
as `<stem>.db` inside `<stem>.glx`. Real-file part: 08_Blower/Pierburg/2032/01_StandAlone/
2032.glx, skipped when absent. All expected values are written by hand.
"""
import sqlite3
import struct
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model_viewer.core import results as rs                                # noqa: E402
from write_results.Pipeline.Results_Extraction import glx_sqlite as gs     # noqa: E402


def jarray(values):
    """A Java-serialised double[] the way GT stores it."""
    head = (b"\xac\xed\x00\x05ur" + struct.pack(">H", 2) + b"[D"
            + b"\x4e\x0c\x9a\x23\xcc\x00\x00\x02\x00\x00xp")
    return head + struct.pack(">i", len(values)) + struct.pack(f">{len(values)}d", *values)


SCHEMA = """
create table tblgpcase(case_number INT, label varchar(255), case_status_id INT, solver_message varchar(255), properties BLOB);
create table tblsimulationcase(simulationid int, casenumber int);
create table tblcaserlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, value float);
create table tblgprlt_name_overrides(part_name varchar(255), rlt_short_name varchar(255), override_rlt_description varchar(255), override_rlt_unitid INT);
create table tbltimerlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, vector mediumblob, col INTEGER, min REAL, max REAL, checksum INTEGER);
create table tblpartcircuitmapvariable(id INTEGER, value TEXT);
create table tblpartcircuitmappart(id INTEGER, value TEXT);
create table tblpartcircuitmapparent(casenumber INTEGER, part INTEGER, variable INTEGER, circuit_number INTEGER, template_id INTEGER);
create table tblcircuitinfo(casenumber INTEGER, circuit_number INTEGER, part TEXT, template_id INTEGER, type INTEGER, decimation_level INTEGER, points_stored INTEGER, template_name TEXT);
"""

QUOTE_PART = "Pipe'1\"; DROP TABLE tblcaserlt;--"


def build_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    # tblsimulationcase stays EMPTY (as in 2032.glx): cases come from the result tables.
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(1, "ign"), (2, "BoL"), (0, "BoL")])
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", [
        ("pavl", "Pipe-1", 1, 25, 1.5), ("pavl", "Pipe-1", 2, 25, 2.5),
        ("tavl", "Pipe-1", 1, 34, 20.0),
        ("circ", "Pipe-1", 1, 0, 1.0),                 # excluded name on a real part
        ("jvol", "Pipe-1", 2, 0, 3.0),                 # excluded name on a real part
        ("pavl", "Other", 1, 25, 5.0),                 # part not in the model
        ("cputime", "GLOBAL", 1, 0, 9.0),              # GLOBAL row
        ("userrlt01", "Res-A", 2, 81, 9.0),
        ("only", QUOTE_PART, 1, 25, 4.0),
    ])
    con.execute("insert into tblgprlt_name_overrides values('Res-A','userrlt01','MassFlow_kgh',81)")
    con.executemany("insert into tblpartcircuitmapvariable values(?,?)", [(1, None)])
    con.executemany("insert into tblpartcircuitmappart values(?,?)", [(10, "Pipe-1")])
    con.execute("insert into tblpartcircuitmapparent values(2,10,1,1,NULL)")
    con.execute("insert into tblcircuitinfo values(2,1,'FLOW1',NULL,0,0,0,'')")
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", [
        ("time", "FLOW1", 2, 0, jarray([0.0, 1.0, 2.0])),
        ("tavl", "Pipe-1", 2, 34, jarray([300.0, 301.0, 302.0])),
        ("time_shifted", "Pipe-1", 2, 0, jarray([1.0, 2.0, 3.0])),     # excluded
        ("tavr", "Other", 2, 34, jarray([1.0, 2.0, 3.0])),             # not in the model
    ])
    con.commit()
    con.close()


def make_glx(tmp_path: Path) -> Path:
    db = tmp_path / "Model.db"
    build_db(db)
    glx = tmp_path / "Model.glx"
    with zipfile.ZipFile(glx, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db, "Model.db")
        z.writestr("Model.gtm", "x")
        z.writestr("metadata.txt", "y")
    return glx


PARTS = ["Pipe-1", "Res-A", "GLOBAL", QUOTE_PART, "Empty"]


@pytest.fixture
def mr(tmp_path):
    glx = make_glx(tmp_path)
    with rs.ModelResults(glx, PARTS, cache_dir=tmp_path / "cache", keep=False) as m:
        yield m


# ---- units -------------------------------------------------------------
class TestUnits:
    def test_glx_sqlite_spelling_wins(self):
        assert rs.unit_text(34) == "°C"
        assert rs.unit_text("34") == "°C"

    def test_gt_table_name(self):
        # 139 is not in glx_sqlite.UNIT_NAMES; GT's table calls it RPM.
        assert 139 not in gs.UNIT_NAMES
        assert rs.unit_text(139) == "RPM"
        assert rs.unit_category(139) == "ANGULAR VELOCITY"

    def test_unknown_id_is_its_number(self):
        assert rs.unit_text(99999) == "99999"
        assert rs.unit_category(99999) == ""
        assert rs.unit_text("bogus") == "bogus"
        assert rs.unit_category(None) == ""

    def test_vendored_table_shape(self):
        from model_viewer.core.gt_units import UNITS
        assert len(UNITS) == 753
        assert UNITS[25][0] and all(len(v) == 2 for v in UNITS.values())
        assert list(UNITS) == sorted(UNITS)


# ---- hermetic model ----------------------------------------------------
class TestSynthetic:
    def test_cases_fall_back_to_result_tables(self, mr):
        # 'ign' -> "Case 1"; case 2 keeps 'BoL'; case 0 only exists in tblgpcase.
        assert [(c.number, c.label) for c in mr.cases()] == [(1, "Case 1"), (2, "BoL")]

    def test_case_results_filtered_sorted_with_units(self, mr):
        r = mr.case_results("Pipe-1")
        assert [x.name for x in r] == ["pavl", "tavl"]
        pavl, tavl = r
        assert (pavl.unit, pavl.values, pavl.description) == ("bar", {1: 1.5, 2: 2.5}, "")
        assert (tavl.unit, tavl.values) == ("°C", {1: 20.0})

    def test_part_not_in_model_is_empty(self, mr):
        assert mr.case_results("Other") == [] and mr.signal_names("Other") == []
        assert mr.series("Other", "tavr", 2) is None
        assert not mr.has_results("Other")

    def test_global_is_empty(self, mr):
        assert mr.case_results("GLOBAL") == []      # cputime is excluded anyway
        assert not mr.has_results("GLOBAL")

    def test_user_rlt_description(self, mr):
        (res,) = mr.case_results("Res-A")
        assert (res.name, res.unit, res.description, res.values) == ("userrlt01", "kg/h", "MassFlow_kgh", {2: 9.0})

    def test_signal_names_unit_and_filter(self, mr):
        assert mr.signal_names("Pipe-1") == [("tavl", "°C")]

    def test_series_with_circuit_axis(self, mr):
        ts = mr.series("Pipe-1", "tavl", 2)
        assert ts.time == [0.0, 1.0, 2.0] and ts.values == [300.0, 301.0, 302.0]
        assert mr.series("Pipe-1", "tavl", 1) is None
        assert mr.series("Pipe-1", "time_shifted", 2) is None     # excluded

    def test_has_results(self, mr):
        assert mr.has_results("Pipe-1") and mr.has_results("Res-A")
        assert not mr.has_results("Empty")

    def test_skipped_is_the_glxdb_dict(self, mr):
        assert mr.skipped is mr._db.skipped

    def test_close_closes_the_connection_and_removes_cache(self, tmp_path):
        glx = make_glx(tmp_path)
        m = rs.ModelResults(glx, PARTS, cache_dir=tmp_path / "c2", keep=False)
        m.cases()
        db_path = m._db.db_path
        assert m._db._con is not None and db_path.exists()
        m.close()
        assert m._db._con is None and not db_path.exists()
        m.close()                                                   # idempotent


# ---- adversarial -------------------------------------------------------
class TestAdversarial:
    def test_part_name_with_sql_quotes(self, mr):
        r = mr.case_results(QUOTE_PART)
        assert [(x.name, x.values) for x in r] == [("only", {1: 4.0})]
        assert mr.signal_names(QUOTE_PART) == []
        assert mr.series(QUOTE_PART, "x", 1) is None
        # the table still exists
        assert mr.case_results("Pipe-1")

    def test_non_zip_file(self, tmp_path):
        bad = tmp_path / "bad.glx"
        bad.write_bytes(b"not a zip")
        with pytest.raises(gs.GlxError):
            rs.ModelResults(bad, PARTS, cache_dir=tmp_path / "c")

    def test_missing_file(self, tmp_path):
        with pytest.raises(gs.GlxError):
            rs.ModelResults(tmp_path / "nope.glx", PARTS, cache_dir=tmp_path / "c")


# ---- real file ---------------------------------------------------------
GLX_2032 = Path(__file__).resolve().parents[3] / "08_Blower" / "Pierburg" / "2032" / "01_StandAlone" / "2032.glx"
FAN = "HydrogenRecirculationBlower!Pierburg-ARB"


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    if not GLX_2032.is_file():
        pytest.skip("2032.glx not available")
    cache = tmp_path_factory.mktemp("glxcache")
    # GLOBAL is deliberately listed too: its rows must still be free of excluded names.
    with rs.ModelResults(GLX_2032, [FAN, "GLOBAL"], cache_dir=cache, keep=False) as m:
        yield m


@pytest.fixture(scope="module")
def real_model_only(tmp_path_factory):
    if not GLX_2032.is_file():
        pytest.skip("2032.glx not available")
    cache = tmp_path_factory.mktemp("glxcache2")
    with rs.ModelResults(GLX_2032, [FAN], cache_dir=cache, keep=False) as m:
        yield m


@pytest.mark.skipif(not GLX_2032.is_file(), reason="2032.glx not available")
class TestReal2032:

    def test_five_cases(self, real):
        assert len(real.cases()) == 5

    def test_fan_case_result(self, real):
        by = {r.name: r for r in real.case_results(FAN)}
        pia = by["fan-pia"]
        assert pia.values[1] == pytest.approx(2.0282987864866873, abs=1e-9)
        assert pia.unit == "bar"

    def test_fan_series(self, real):
        ts = real.series(FAN, "fan-rpma", 1)
        assert len(ts.time) == len(ts.values) == 495
        assert ts.values[0] == pytest.approx(23729.0996, abs=1e-3)
        assert ts.values[-1] == pytest.approx(24978.0, abs=1e-3)
        assert ts.time[0] == 2.0 and ts.time[-1] == 1000.0

    def test_global_is_empty_when_not_a_model_part(self, real_model_only):
        assert real_model_only.case_results("GLOBAL") == []
        assert real_model_only.signal_names("GLOBAL") == []
        assert not real_model_only.has_results("GLOBAL")

    def test_no_excluded_name_for_global_and_fan(self, real):
        for part in ("GLOBAL", FAN):
            assert not {r.name for r in real.case_results(part)} & rs.EXCLUDED_NAMES
            assert not {n for n, _ in real.signal_names(part)} & rs.EXCLUDED_NAMES
        assert not {r.name for r in real.case_results(FAN)} & rs.EXCLUDED_NAMES
        assert not {n for n, _ in real.signal_names(FAN)} & rs.EXCLUDED_NAMES
