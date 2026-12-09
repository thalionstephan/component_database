# -*- coding: utf-8 -*-
"""Hermetic tests for write_results/Pipeline/Results_Extraction/glx_sqlite.py (WP-9, S1).

A tiny SQLite with the real table and column names is built in tmp_path and zipped
as `<stem>.db` inside `<stem>.glx`; no GT file is touched.
"""
import os
import re
import sqlite3
import struct
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from write_results.Pipeline.Results_Extraction import glx_sqlite as gs   # noqa: E402
from write_results.Pipeline.Population.units import unit_problem          # noqa: E402
from write_results.Pipeline.Results_Extraction import glx_res_extractor as ext  # noqa: E402


def jarray(values, cls=b"[F"):
    """A Java-serialised float[]/double[] the way GT stores it."""
    code, _ = {b"[F": ("f", 4), b"[D": ("d", 8)}[cls]
    head = (b"\xac\xed\x00\x05ur" + struct.pack(">H", len(cls)) + cls
            + b"\x4e\x0c\x9a\x23\xcc\x00\x00\x02\x00\x00xp")
    return head + struct.pack(">i", len(values)) + struct.pack(f">{len(values)}{code}", *values)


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


def build_db(path: Path) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(1, "EoL_-2"), (0, "EoL_-2"), (3, "BoL_100"), (2, "EoL_0")])
    con.executemany("insert into tblsimulationcase values(1,?)", [(1,), (2,), (3,)])
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", [
        ("pavl", "Pipe-1", 1, 25, 1.5), ("pavl", "Pipe-1", 3, 25, 2.5),
        ("tavl", "Pipe-1", 1, 32, 300.0), ("actvar", "SN_P_1", 3, 0, 7.0),
        ("userrlt01", "Res-A", 3, 0, 9.0), ("pavl", "Other", 1, 25, 5.0),
    ])
    con.executemany("insert into tblgprlt_name_overrides values(?,?,?,?)", [
        ("Res-A", "userrlt01", "MassFlow_kgh", 81), ("Res-A", "userrlt02", "TemperatureInlet_C", 34)])
    con.executemany("insert into tblpartcircuitmapvariable values(?,?)", [(1, None), (2, "pavl")])
    con.executemany("insert into tblpartcircuitmappart values(?,?)",
                    [(10, "Pipe-1"), (11, "SN_P_1"), (12, "Orphan"), (13, "Bad")])
    # Pipe-1: default variable -> circuit 1 (flow axis), variable 'pavl' -> circuit 2.
    con.executemany("insert into tblpartcircuitmapparent values(?,?,?,?,NULL)", [
        (3, 10, 1, 1), (3, 10, 2, 2), (3, 11, 1, 3), (3, 13, 1, 1)])
    con.executemany("insert into tblcircuitinfo values(?,?,?,NULL,0,0,0,'')", [
        (3, 1, "FLOW1"), (3, 2, "FLOW2"), (3, 3, "CTRL")])
    rows = [
        ("time", "FLOW1", 3, 0, jarray([0.0, 1.0, 2.0])),
        ("time", "FLOW2", 3, 0, jarray([0.0, 0.5, 1.0, 1.5])),
        ("time", "CTRL", 3, 0, jarray([0.25, 0.5], b"[D")),
        ("pavl", "Pipe-1", 3, 25, jarray([1.0, 1.5, 2.0, 2.5])),     # axis via variable -> FLOW2
        ("tavl", "Pipe-1", 3, 32, jarray([300.0, 301.0, 302.0])),    # default variable -> FLOW1
        ("actvar", "SN_P_1", 3, 0, jarray([1.0, 2.0], b"[D")),
        ("tavr", "Bad", 3, 32, jarray([1.0, 2.0])),                  # length mismatch vs FLOW1
        ("tavr", "Orphan", 3, 32, jarray([1.0])),                    # no circuit
    ]
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", rows)
    con.commit()
    con.close()


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "Model.db"
    build_db(db)
    glx = tmp_path / "Model.glx"
    with zipfile.ZipFile(glx, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db, "Model.db")
        z.writestr("Model.gtm", "x")
        z.writestr("metadata.txt", "y")
    return tmp_path, glx, db, tmp_path / "cache"


# ---- Java arrays -------------------------------------------------------
class TestDecode:
    def test_float32_roundtrip(self):
        assert gs.decode_java_array(jarray([0.5, -2.0, 4.25])) == [0.5, -2.0, 4.25]

    def test_float64_roundtrip(self):
        assert gs.decode_java_array(jarray([0.1, 1e300], b"[D")) == [0.1, 1e300]

    def test_empty_array(self):
        assert gs.decode_java_array(jarray([])) == []

    def test_accepts_memoryview_and_bytearray(self):
        assert gs.decode_java_array(memoryview(jarray([1.0]))) == [1.0]
        assert gs.decode_java_array(bytearray(jarray([1.0]))) == [1.0]

    def test_bad_header(self):
        with pytest.raises(gs.GlxError, match="header"):
            gs.decode_java_array(b"not java at all")

    def test_unsupported_class(self):
        blob = jarray([1], b"[F").replace(b"[F", b"[I")
        with pytest.raises(gs.GlxError, match="unsupported"):
            gs.decode_java_array(blob)

    def test_count_larger_than_data(self):
        blob = jarray([1.0, 2.0])[:-4]           # last element cut off
        with pytest.raises(gs.GlxError, match="claims"):
            gs.decode_java_array(blob)

    def test_negative_count(self):
        blob = bytearray(jarray([1.0]))
        i = blob.index(b"xp") + 2
        blob[i:i + 4] = struct.pack(">i", -1)
        with pytest.raises(gs.GlxError, match="claims"):
            gs.decode_java_array(bytes(blob))

    def test_missing_end_marker_and_truncated_count(self):
        with pytest.raises(gs.GlxError, match="marker"):
            gs.decode_java_array(b"\xac\xed\x00\x05ur\x00\x02[F\x01\x02")
        with pytest.raises(gs.GlxError, match="count"):
            gs.decode_java_array(b"\xac\xed\x00\x05ur\x00\x02[Fxp\x00")


# ---- units -------------------------------------------------------------
class TestUnits:
    def test_table_values(self):
        assert [gs.unit_name(i) for i in (0, 25, 32, 81, 265, 130)] == ["", "bar", "K", "kg/h", "fraction", "J/kg-K"]

    def test_unknown_id_keeps_number(self):
        assert gs.unit_name(9999) == "9999"
        assert gs.unit_name("bogus") == "bogus"

    def test_celsius_is_what_the_pipeline_expects(self):
        # id 34 must pass unit_problem for a Temperature_C label and map to 'temperature'.
        u = gs.unit_name(34)
        assert u == "\u00b0C"
        assert unit_problem("TemperatureInlet_C", u) is None
        assert ext._param_from_unit(u) == "temperature"

    def test_other_units_pass_their_labels(self):
        assert unit_problem("PressureInlet_bar", gs.unit_name(25)) is None
        assert unit_problem("MassFlow_kgh", gs.unit_name(81)) is None
        assert unit_problem("DensityInlet_kgm3", gs.unit_name(66)) is None
        assert unit_problem("VolumeFlow_m3h", gs.unit_name(70)) is None
        assert ext._param_from_unit(gs.unit_name(66)) == "density"


# ---- extraction / cache ------------------------------------------------
class TestOpen:
    def test_extracts_to_keyed_cache_and_opens(self, env):
        _, glx, _, cache = env
        with gs.open_glx(glx, cache_dir=cache) as g:
            # keyed by path, size, mtime and archive member (review P1: no cross-file reuse)
            assert g.db_path.parent.parent == cache and g.db_path.name == "Model.db"
            assert re.fullmatch(r"Model_[0-9a-f]{16}", g.db_path.parent.name)
            assert g.db_path.is_file()
            assert g.source_file == str(glx) and isinstance(g.source_file, str)
            assert g.cases()

    def test_second_open_reuses_cache(self, env):
        _, glx, _, cache = env
        with gs.open_glx(glx, cache_dir=cache) as g:
            p = g.db_path
        mtime = p.stat().st_mtime_ns
        with gs.open_glx(glx, cache_dir=cache) as g:
            assert g.db_path == p
        assert p.stat().st_mtime_ns == mtime

    def test_changed_glx_gets_new_key(self, env):
        _, glx, _, cache = env
        with gs.open_glx(glx, cache_dir=cache) as g:
            first = g.db_path
        with zipfile.ZipFile(glx, "a") as z:
            z.writestr("extra.txt", "more")
        os.utime(glx, ns=(1, 2))
        with gs.open_glx(glx, cache_dir=cache) as g:
            assert g.db_path != first

    def test_wrong_size_cache_is_re_extracted(self, env):
        _, glx, db, cache = env
        with gs.open_glx(glx, cache_dir=cache) as g:
            p = g.db_path
        p.write_bytes(b"short")
        with gs.open_glx(glx, cache_dir=cache) as g:
            assert p.stat().st_size == db.stat().st_size
            assert g.cases()

    def test_crashed_extraction_is_never_reused(self, env):
        _, glx, db, cache = env
        with gs.open_glx(glx, cache_dir=cache) as g:
            p = g.db_path
        p.unlink()
        part = p.with_name("Model.db.part")
        part.write_bytes(b"half")                     # a crash left only this
        with gs.open_glx(glx, cache_dir=cache) as g:
            assert g.cases()
        assert not part.exists()

    def test_failed_extraction_leaves_no_final_file(self, env, monkeypatch):
        _, glx, _, cache = env

        def boom(src, dst):
            raise OSError("disk full")
        monkeypatch.setattr(gs.os, "replace", boom)
        with pytest.raises(OSError):
            gs.open_glx(glx, cache_dir=cache)
        assert not list(cache.rglob("*.db")) and not list(cache.rglob("*.part"))

    def test_keep_false_deletes_only_on_close(self, env):
        _, glx, _, cache = env
        g = gs.open_glx(glx, cache_dir=cache, keep=False)
        p = g.db_path
        assert p.exists()
        g.close()
        assert not p.exists() and not p.parent.exists()
        g.close()                                      # idempotent

    def test_keep_true_keeps(self, env):
        _, glx, _, cache = env
        with gs.open_glx(glx, cache_dir=cache, keep=True) as g:
            p = g.db_path
        assert p.exists()

    def test_member_fallback_single_db(self, tmp_path):
        db = tmp_path / "x.db"
        build_db(db)
        glx = tmp_path / "Renamed.glx"
        with zipfile.ZipFile(glx, "w") as z:
            z.write(db, "Other.db")
        with gs.open_glx(glx, cache_dir=tmp_path / "c") as g:
            assert g.cases()

    def test_ambiguous_members_rejected(self, tmp_path):
        glx = tmp_path / "A.glx"
        with zipfile.ZipFile(glx, "w") as z:
            z.writestr("x.db", "1")
            z.writestr("y.db", "2")
        with pytest.raises(gs.GlxError):
            gs.open_glx(glx, cache_dir=tmp_path / "c")

    def test_plain_db_is_opened_in_place_and_not_deleted(self, env):
        _, _, db, cache = env
        g = gs.open_glx(db, cache_dir=cache, keep=False)
        assert g.db_path == db and not cache.exists()
        g.close()
        assert db.exists()

    def test_not_a_zip_and_missing(self, tmp_path):
        bad = tmp_path / "bad.glx"
        bad.write_bytes(b"nope")
        with pytest.raises(gs.GlxError):
            gs.open_glx(bad, cache_dir=tmp_path / "c")
        with pytest.raises(gs.GlxError):
            gs.open_glx(tmp_path / "missing.glx")

    def test_default_cache_dir_from_localappdata(self, monkeypatch, tmp_path):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        assert gs.default_cache_dir() == tmp_path / "GT_Automation_Toolbox" / "glx_cache"

    def test_empty_cache_dir_uses_default(self, env, monkeypatch):
        tmp, glx, _, _ = env
        monkeypatch.setenv("LOCALAPPDATA", str(tmp / "lad"))
        with gs.open_glx(glx, cache_dir="") as g:
            assert str(g.db_path).startswith(str(tmp / "lad"))

    def test_read_only_and_glx_untouched(self, env):
        tmp, glx, _, cache = env
        before = (glx.stat().st_size, glx.stat().st_mtime_ns, sorted(set(os.listdir(tmp)) - {"cache"}))
        with gs.open_glx(glx, cache_dir=cache) as g:
            with pytest.raises(sqlite3.OperationalError):
                g._con.execute("create table t(a)")
            with pytest.raises(sqlite3.OperationalError):
                g._con.execute("delete from tblgpcase")
        after = (glx.stat().st_size, glx.stat().st_mtime_ns, sorted(set(os.listdir(tmp)) - {"cache"}))
        assert before == after


# ---- queries -----------------------------------------------------------
@pytest.fixture
def g(env):
    _, glx, _, cache = env
    with gs.open_glx(glx, cache_dir=cache) as db:
        yield db


class TestThreads:
    """The Visualization tab opens a result in one worker thread, reads it from later
    workers and closes it on the Tk thread; sqlite3 refuses that by default."""

    def test_open_in_one_thread_read_in_another_close_in_a_third(self, env):
        import threading
        _, glx, _, cache = env
        box = {}

        def run(fn):
            t = threading.Thread(target=lambda: box.update(fn()))
            t.start()
            t.join()

        run(lambda: {"db": gs.open_glx(glx, cache_dir=cache)})
        run(lambda: {"cases": box["db"].cases(),
                     "parts": box["db"].parts_like("*"),
                     "series": box["db"].time_series("Pipe-1", "pavl", 1)})
        box["db"].close()
        assert box["cases"] == {1: "EoL_-2", 2: "EoL_0", 3: "BoL_100"}
        assert "Pipe-1" in box["parts"]


class TestQueries:
    def test_cases_exclude_dataless_case_zero_and_are_ordered(self, g):
        assert g.cases() == {1: "EoL_-2", 2: "EoL_0", 3: "BoL_100"}
        assert list(g.cases()) == [1, 2, 3]

    def test_case_results_only_requested(self, g):
        r = g.case_results(["Pipe-1"], ["pavl", "tavl"])
        assert r == {"Pipe-1": {"pavl": {1: (1.5, 25), 3: (2.5, 25)}, "tavl": {1: (300.0, 32)}}}

    def test_case_results_all_names_and_unknown_part(self, g):
        r = g.case_results(["SN_P_1", "Nope"])
        assert r == {"SN_P_1": {"actvar": {3: (7.0, 0)}}}

    def test_case_results_empty_inputs(self, g):
        assert g.case_results([]) == {}
        assert g.case_results(["Pipe-1"], []) == {}

    def test_case_results_batches_beyond_sqlite_limit(self, tmp_path):
        db = tmp_path / "big.db"
        build_db(db)
        con = sqlite3.connect(db)
        rows = [(f"r{i}", f"P{i}", 3, 0, float(i)) for i in range(1500)]
        con.executemany("insert into tblcaserlt values(?,?,?,?,?)", rows)
        con.commit()
        con.close()
        names = [f"r{j}" for j in range(1500)] + ["r0"]    # duplicates are tolerated
        with gs.open_glx(db) as big:
            r = big.case_results([f"P{i}" for i in range(1500)], names)
            assert len(r) == 1500 and r["P1499"]["r1499"][3] == (1499.0, 0)
            assert len(big.case_results([f"P{i}" for i in range(1500)])) == 1500

    def test_parts_and_wildcards(self, g):
        assert g.has_part("Res-A") and not g.has_part("Res-B")
        assert g.parts_like("Res-%") == ["Res-A"]
        assert g.parts_like("SN_P_1") == ["SN_P_1"]
        assert g.parts_like("SN_P_%") == ["SN_P_1"]
        assert g.parts_like("S_") == []                 # '_' is literal, not a wildcard
        assert g.parts_like("%") == ["Other", "Pipe-1", "Res-A", "SN_P_1"]

    def test_rlt_labels(self, g):
        assert g.rlt_labels(["Res-A", "Res-X"]) == {"Res-A": {
            "userrlt01": ("MassFlow_kgh", 81), "userrlt02": ("TemperatureInlet_C", 34)}}

    def test_part_set_is_cached(self, g):
        g.has_part("Pipe-1")
        first = g._parts
        g.has_part("Other")
        assert g._parts is first


class TestTimeSeries:
    def test_default_variable_axis(self, g):
        ts = g.time_series("Pipe-1", "tavl", 3)
        assert ts.time == [0.0, 1.0, 2.0] and ts.values == [300.0, 301.0, 302.0]
        assert (ts.unitid, ts.time_unit, ts.circuit) == (32, "s", "FLOW1")

    def test_variable_matching_result_name_wins(self, g):
        ts = g.time_series("Pipe-1", "pavl", 3)
        assert ts.circuit == "FLOW2" and len(ts.time) == 4

    def test_float64_values_and_axis(self, g):
        ts = g.time_series("SN_P_1", "actvar", 3)
        assert ts.time == [0.25, 0.5] and ts.values == [1.0, 2.0] and ts.circuit == "CTRL"

    def test_length_mismatch_is_none_with_reason(self, g):
        assert g.time_series("Bad", "tavr", 3) is None
        reason = g.skipped[("Bad", "tavr", 3)]
        assert "3 points" in reason and "2" in reason

    def test_no_circuit_is_none_with_reason(self, g):
        assert g.time_series("Orphan", "tavr", 3) is None
        assert "circuit" in g.skipped[("Orphan", "tavr", 3)]

    def test_missing_result_is_none_without_reason(self, g):
        assert g.time_series("Pipe-1", "nothing", 3) is None
        assert not g.skipped

    def test_other_case_is_none(self, g):
        assert g.time_series("Pipe-1", "tavl", 1) is None

    def test_missing_time_row_reported(self, g):
        g._con.close()
        # the connection is read-only: rebuild a db without the CTRL time row instead
        db = g.db_path.with_name("notime.db")
        db.write_bytes(g.db_path.read_bytes())
        con = sqlite3.connect(db)
        con.execute("delete from tbltimerlt where name='time' and partid='CTRL'")
        con.commit()
        con.close()
        with gs.open_glx(db) as h:
            assert h.time_series("SN_P_1", "actvar", 3) is None
            assert "no 'time' row" in h.skipped[("SN_P_1", "actvar", 3)]

    def test_time_series_names(self, g):
        assert g.time_series_names("Pipe-1", 3) == ["pavl", "tavl"]
        assert g.time_series_names("Pipe-1", 1) == []


# ---- settings ----------------------------------------------------------
class TestSettings:
    def test_defaults(self, tmp_path):
        from toolbox.config_loader import load_settings
        s = load_settings(tmp_path / "absent.toml")
        assert s.glx_cache_dir == "" and s.glx_cache_keep is True

    def test_read_from_write_results_section(self, tmp_path):
        from toolbox.config_loader import load_settings
        t = tmp_path / "s.toml"
        t.write_text('[write_results]\nglx_cache_dir = "D:/cache"\nglx_cache_keep = false\n', encoding="utf-8")
        s = load_settings(t)
        assert s.glx_cache_dir == "D:/cache" and s.glx_cache_keep is False

    def test_example_documents_the_keys(self):
        text = (ROOT / "settings.toml.example").read_text(encoding="utf-8")
        assert "[write_results]" in text and "glx_cache_dir" in text and "glx_cache_keep" in text

    def test_config_exposes_them(self):
        from write_results.Pipeline import config
        assert hasattr(config, "GLX_CACHE_DIR") and hasattr(config, "GLX_CACHE_KEEP")
