# -*- coding: utf-8 -*-
"""Res- block locator (top-level, `inst%Res-x`, nested, ambiguous) and the missing-sensor
report of the sqlite backend. Hermetic: tiny SQLite databases, no GT."""
import json
import logging
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from test_sqlite_res_extractor import SCHEMA                                 # noqa: E402
import test_write_results_sqlite_backend as bsb                              # noqa: E402
from test_write_results_sqlite_backend import sq, run, summary, SENS_P, SENS_T  # noqa: E402,F401
from write_results.Pipeline.Results_Extraction import glx_sqlite as gs        # noqa: E402
from write_results.Pipeline.Results_Extraction import sqlite_res_extractor as sx  # noqa: E402


def make_db(path, partids):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.execute("insert into tblgpcase(case_number,label) values(1,'BoL_100')")
    con.execute("insert into tblsimulationcase values(1,1)")
    for n, pid in enumerate(partids):
        con.execute("insert into tblcaserlt values('userrlt01',?,1,25,?)", (pid, 1.5 + n))
        con.execute("insert into tblgprlt_name_overrides values(?,?,?,?)",
                    (pid, "userrlt01", "PressureInlet_bar", 25))
    con.commit()
    con.close()
    return path


def extract(tmp_path, partids, parts=("Res-V1",), long="AS_AX_PV_201"):
    db = gs.open_glx(make_db(tmp_path / "M.db", partids))
    try:
        return sx.extract_res_results_sqlite(db=db, parts=list(parts),
                                             res_to_long={p: long for p in parts})
    finally:
        db.close()


class TestLocator:
    def test_top_level(self, tmp_path):
        r = extract(tmp_path, ["Res-V1"])
        assert list(r["data"]) == ["Res-V1"]
        assert r["data"]["Res-V1"]["meta"]["res_part"] == "Res-V1"
        assert r["data"]["Res-V1"]["meta"]["resolved_via"] == "top_level"
        assert r["res_problems"] == []

    def test_instance_prefixed_keeps_block_key(self, tmp_path):
        r = extract(tmp_path, ["FX_V1%Res-V1", "FX_V1%Other"])
        assert list(r["data"]) == ["Res-V1"]                       # key stays Res-<short>
        assert r["data"]["Res-V1"]["meta"]["res_part"] == "FX_V1%Res-V1"
        assert r["data"]["Res-V1"]["cases"]                        # values read from that part

    def test_nested(self, tmp_path):
        r = extract(tmp_path, ["a%b%Res-V1"])
        assert r["data"]["Res-V1"]["meta"]["res_part"] == "a%b%Res-V1"

    def test_ambiguous_withheld_and_reported(self, tmp_path):
        r = extract(tmp_path, ["FX_A%Res-V1", "FX_B%Res-V1"])
        assert r["data"] == {}
        (p,) = r["res_problems"]
        assert p["part"] == "Res-V1"
        assert "FX_A%Res-V1" in p["reason"] and "FX_B%Res-V1" in p["reason"]

    def test_top_level_plus_instance_is_ambiguous(self, tmp_path):
        r = extract(tmp_path, ["Res-V1", "FX%Res-V1"])
        assert r["data"] == {} and len(r["res_problems"]) == 1

    def test_suffix_must_be_a_whole_segment(self, tmp_path):
        r = extract(tmp_path, ["FX%XRes-V1", "FX%Res-V10"])
        assert r["data"] == {} and r["res_problems"] == []

    def test_none_found_as_before(self, tmp_path):
        r = extract(tmp_path, ["Res-Other"])
        assert r["data"] == {} and r["res_problems"] == []

    def test_one_part_set_query(self, tmp_path):
        db = gs.open_glx(make_db(tmp_path / "M.db", ["F1%Res-A", "F2%Res-B"]))
        try:
            calls = []
            real = db._con

            class Spy:
                def __getattr__(self, n):
                    return getattr(real, n)

                def execute(self, sql, *a):
                    calls.append(sql)
                    return real.execute(sql, *a)
            db._con = Spy()
            db._parts = None
            for _ in range(5):
                db.parts_ending_with("Res-A")
            assert sum("DISTINCT partid" in c for c in calls) == 1
        finally:
            db.close()

    def test_run_extraction_collects_problems(self, tmp_path):
        db = gs.open_glx(make_db(tmp_path / "M.db", ["A%Res-V1", "B%Res-V1"]))
        try:
            comp = SimpleNamespace(name="AS_AX_PV_201", component_type="PV",
                                   extra={"name_short": "V1"})
            problems = []
            data = sx.run_extraction_sqlite(db, [comp], res_problems=problems)
        finally:
            db.close()
        assert data == {} and [p["part"] for p in problems] == ["Res-V1"]


# ---- orchestrator --------------------------------------------------------
def _warnings(caplog, name="AS_AX_T_999"):
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and r.getMessage().startswith(f"Sensor {name} not found")]


def _planted_sensor_res(world, monkeypatch):
    """The sensor still has a `Res-` part with a planted value; it must never be used."""
    orig = bsb.case_rows

    def rows(case, idx):
        return orig(case, idx) + [("userrlt01", "Res-AX_P_101", case, 25, 777.0)]
    monkeypatch.setattr(bsb, "case_rows", rows)
    folder = world.bol.parent
    world.bol = bsb.make_glx(folder, "BoL", [(1, "BoL_100", 0), (2, "BoL_50", 1)])
    world.eol = bsb.make_glx(folder, "EoL", [(1, "EoL_100", 2)])


class TestSensorsNeverFromRes:
    def test_a_sensor_res_part_is_ignored(self, sq, monkeypatch):
        import openpyxl
        _planted_sensor_res(sq, monkeypatch)
        run(sq, do_pipes=False)
        p = bsb.path_of(sq, SENS_P)
        values = [v for r in openpyxl.load_workbook(p)["OperatingPoints"].iter_rows(
            min_row=2, values_only=True) for v in r[2:] if isinstance(v, (int, float))]
        assert values and not any(abs(v) > 700 for v in values)


class TestMissingSensors:
    def test_warning_once_per_file(self, sq, caplog):
        with caplog.at_level(logging.WARNING):
            run(sq, do_pipes=False)
        msgs = _warnings(caplog)
        assert len(msgs) == 2                                    # BoL and EoL, once each
        assert any("(BoL)" in m for m in msgs) and any("(EoL)" in m for m in msgs)

    def test_dedup_across_component_and_time_series_phases(self, sq, caplog):
        with caplog.at_level(logging.WARNING):
            result = run(sq, do_pipes=False, extract_time_series=True)
        assert len([m for m in _warnings(caplog) if "(BoL)" in m]) == 1
        missing = summary(sq)["missing_sensors"]
        mine = [m for m in missing if m["sensor"] == "AS_AX_T_999"]
        assert len([m for m in mine if m["file"] == "BoL"]) == 1
        assert result.status == "partial"

    def test_summary_list_count_and_section(self, sq):
        result = run(sq, do_pipes=False)
        s = summary(sq)
        assert s["missing_sensors_count"] == len(s["missing_sensors"]) >= 1
        entry = next(m for m in s["missing_sensors"] if m["file"] == "BoL")
        assert set(entry) == {"file", "sensor", "reason", "detail"}
        assert entry["reason"] == "not_in_model"
        diag = (sq.summary_json.parent / "diag.txt").read_text(encoding="utf-8")
        assert f"# Missing sensors ({s['missing_sensors_count']})" in diag
        assert "T_999" in diag
        assert any(e.startswith("missing sensors:") and "T_999" in e for e in result.errors)
        assert result.status == "partial"

    def test_not_supported_type_is_not_missing(self, sq):
        run(sq, do_pipes=False)
        assert all(m["reason"] in ("not_in_model", "ambiguous_match", "no_source")
                   for m in summary(sq)["missing_sensors"])
