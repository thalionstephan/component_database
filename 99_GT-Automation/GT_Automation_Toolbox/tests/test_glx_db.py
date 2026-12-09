# -*- coding: utf-8 -*-
"""Hermetic tests for toolbox/glx_db.py, the one GLX reader (WP-R3).

Tiny SQLite databases with the real table names are built in tmp_path; no GT file is touched.
"""
import os
import sqlite3
import sys
import threading
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from toolbox import glx_db                                                    # noqa: E402
from write_results.Pipeline import soc                                        # noqa: E402
from write_results.Pipeline.Results_Extraction import glx_sqlite as old       # noqa: E402

SCHEMA = """
create table tblgpcase(case_number INT, label varchar(255), case_status_id INT, solver_message varchar(255), properties BLOB);
create table tblsimulationcase(simulationid int, casenumber int);
create table tblcaserlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, value float);
create table tblgprlt_name_overrides(part_name varchar(255), rlt_short_name varchar(255), override_rlt_description varchar(255), override_rlt_unitid INT);
create table tbltimerlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, vector mediumblob, col INTEGER, min REAL, max REAL, checksum INTEGER);
"""


def build_db(path: Path, simulation_cases=(1, 2)) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(0, "EoL_0"), (1, "EoL_0"), (2, "BoL_100"), (3, "ign"), (4, None)])
    con.executemany("insert into tblsimulationcase values(1,?)", [(n,) for n in simulation_cases])
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", [
        ("pavl", "Pipe-1", 1, 25, 1.0), ("pavl", "Pipe-1", 2, 25, 2.0),
        ("pavl", "Pipe-1", 3, 25, 3.0), ("pavl", "Pipe-1", 4, 25, 4.0),
        ("pavl", "Pipe-1", 5, 25, 5.0),
    ])
    con.execute("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values('x','P',6,0,NULL)")
    con.commit()
    con.close()


def open_db(tmp_path, simulation_cases=(1, 2)):
    db = tmp_path / "M.db"
    build_db(db, simulation_cases)
    return glx_db.open_glx(db)


# ---- cases ---------------------------------------------------------------
class TestCases:
    def test_cases_come_from_tblsimulationcase(self, tmp_path):
        with open_db(tmp_path) as g:
            assert g.cases() == {1: "EoL_0", 2: "BoL_100"}

    def test_empty_tblsimulationcase_falls_back_to_result_tables(self, tmp_path):
        with open_db(tmp_path, simulation_cases=()) as g:
            # numbers from tblcaserlt UNION tbltimerlt; "ign", NULL and unknown -> "Case N"
            assert g.cases() == {1: "EoL_0", 2: "BoL_100", 3: "Case 3", 4: "Case 4",
                                 5: "Case 5", 6: "Case 6"}

    def test_fallback_labels_are_strings_in_case_number_order(self, tmp_path):
        with open_db(tmp_path, simulation_cases=()) as g:
            c = g.cases()
            assert list(c) == sorted(c)
            assert all(isinstance(v, str) for v in c.values())


# ---- the one case-label rule ---------------------------------------------
class TestCaseLabel:
    CASES = {1: "EoL_0", 2: "BoL_50", 3: "BoL_100"}

    @pytest.mark.parametrize("x", [-2, -1, 1, 2, 3, 1.0, 2.4, "3", " 2 ", 99, 0, "abc"])
    def test_rule(self, x):
        s = str(x).strip()
        try:
            i = int(round(float(s)))
        except Exception:
            expected = s
        else:
            expected = soc.extraction_label(i) or (
                self.CASES[int(s)] if s.isdigit() and int(s) in self.CASES else self.CASES.get(i, s))
        assert glx_db.map_case_label(x, self.CASES) == expected

    def test_soc_numbers_are_named_first(self, monkeypatch):
        monkeypatch.setattr(soc, "ASSIGNMENT", {-1: "SOC-LP", -2: "SOC-HP"})
        assert glx_db.map_case_label(-1, {-1: "EoL_-1"}) == soc.extraction_label(-1) == "SoC-LP"
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        assert glx_db.map_case_label(-1, {}) == "-1"

    def test_case_labels_for_a_db_and_for_a_map(self, tmp_path):
        with open_db(tmp_path) as g:
            assert glx_db.case_labels(g) == {1: "EoL_0", 2: "BoL_100"}
        assert glx_db.case_labels({7: "A"}) == {7: "A"}

    def test_the_extractors_use_this_rule(self):
        from write_results.Pipeline.Results_Extraction import sqlite_res_extractor as sx
        assert sx.map_case_label is glx_db.map_case_label


# ---- part search (last token after underscore) -----------------------------
class TestLastToken:
    @pytest.mark.parametrize("text,tok", [
        ("MassFlow_kgh", "kgh"), ("Temperature_C", "C"), ("a_b_bar", "bar"),
        ("Flow_m^3/h", "m^3/h"), ("NoUnderscore", None), ("", None), (None, None),
        ("Name_ (x)", "(x)"), ("tail_ ", ""),
    ])
    def test_token(self, text, tok):
        assert glx_db.last_token_after_underscore(text) == tok

    def test_the_extractors_share_it(self):
        from write_results.Pipeline.Results_Extraction import sqlite_res_extractor as sx
        assert sx._last_token_after_underscore is glx_db.last_token_after_underscore


# ---- last value ----------------------------------------------------------
class TestLastValue:
    def test_last_case_with_a_value(self):
        per = {1: (1.0, 0), 2: (2.0, 0), 3: (None, 0)}
        assert glx_db.last_case_value(per, [1, 2, 3]) == 2.0

    def test_follows_the_case_order_not_the_numbers(self):
        per = {1: (1.0, 0), 2: (2.0, 0)}
        assert glx_db.last_case_value(per, [2, 1]) == 1.0

    def test_none_when_nothing(self):
        assert glx_db.last_case_value({}, [1, 2]) is None
        assert glx_db.last_case_value({1: (None, 0)}, [1]) is None


# ---- query / threads -----------------------------------------------------
class TestQuery:
    def test_query_runs_on_the_one_connection(self, tmp_path):
        with open_db(tmp_path) as g:
            assert g.query("SELECT COUNT(*) FROM tblcaserlt") == [(5,)]

    def test_query_from_another_thread(self, tmp_path):
        with open_db(tmp_path) as g:
            out = []
            t = threading.Thread(target=lambda: out.append(g.query("SELECT 1")))
            t.start(); t.join()
            assert out == [[(1,)]]


# ---- re-export -------------------------------------------------------------
class TestReexport:
    def test_old_path_is_the_same_objects(self):
        for name in ("GlxDb", "GlxError", "TimeSeries", "open_glx", "unit_name", "UNIT_NAMES",
                     "decode_java_array", "default_cache_dir", "map_case_label", "case_labels",
                     "last_token_after_underscore", "last_case_value", "_chunks", "_extract"):
            assert getattr(old, name) is getattr(glx_db, name), name


# ---- the model viewer opens ONE connection ---------------------------------
class TestSingleConnection:
    def test_model_results_uses_one_sqlite_connection(self, tmp_path, monkeypatch):
        from model_viewer.core import results as rs
        db = tmp_path / "Model.db"
        build_db(db, simulation_cases=())
        glx = tmp_path / "Model.glx"
        with zipfile.ZipFile(glx, "w") as z:
            z.write(db, "Model.db")
        real = sqlite3.connect
        calls = []

        def counting(*a, **k):
            calls.append(a)
            return real(*a, **k)

        monkeypatch.setattr(sqlite3, "connect", counting)
        with rs.ModelResults(glx, ["Pipe-1", "P"], cache_dir=tmp_path / "c", keep=False) as m:
            assert [c.number for c in m.cases()] == [1, 2, 3, 4, 5, 6]   # fallback via the one db
            m.case_results("Pipe-1")
            m.signal_names("Pipe-1")
        assert len(calls) == 1


class TestCacheIdentity:
    @staticmethod
    def _glx(folder: Path, value: int) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        db = folder / "Model.db"
        con = sqlite3.connect(db)
        con.execute("create table t(v int)")
        con.execute("insert into t values(?)", (value,))
        con.commit()
        con.close()
        glx = folder / "Model.glx"
        with zipfile.ZipFile(glx, "w") as z:
            z.write(db, "Model.db")
        db.unlink()
        return glx

    @staticmethod
    def _value(path: Path) -> int:
        con = sqlite3.connect(path)
        try:
            return con.execute("select v from t").fetchone()[0]
        finally:
            con.close()

    def test_same_stem_size_mtime_different_path_do_not_share_cache(self, tmp_path):
        a = self._glx(tmp_path / "a", 111)
        b = self._glx(tmp_path / "b", 222)
        assert a.stat().st_size == b.stat().st_size
        os.utime(a, ns=(10**18, 10**18))
        os.utime(b, ns=(10**18, 10**18))
        assert a.stat().st_mtime_ns == b.stat().st_mtime_ns
        cache = tmp_path / "cache"
        with glx_db.open_glx(a, cache_dir=cache) as ga:
            pa = ga.db_path
            va = self._value(pa)
        with glx_db.open_glx(b, cache_dir=cache) as gb:
            pb = gb.db_path
            vb = self._value(pb)
        assert (va, vb) == (111, 222)
        assert pa.parent != pb.parent
        assert pa.parent.name.startswith("Model_") and len(pa.parent.name) == len("Model_") + 16

    def test_reopening_the_same_file_reuses_the_cache(self, tmp_path):
        a = self._glx(tmp_path / "a", 111)
        cache = tmp_path / "cache"
        with glx_db.open_glx(a, cache_dir=cache) as g1:
            p1 = g1.db_path
        stamp = p1.stat().st_mtime_ns
        with glx_db.open_glx(a, cache_dir=cache) as g2:
            assert g2.db_path == p1
        assert p1.stat().st_mtime_ns == stamp
        assert len(list(cache.iterdir())) == 1
