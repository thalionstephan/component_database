# -*- coding: utf-8 -*-
"""Hermetic tests of the visualization data layer (synthetic MDF, tiny GLX + .dat, pickle)."""
import pickle
import sqlite3
import struct
import zipfile

import numpy as np
import pandas as pd
import pytest

from visualization.core import catalog, compare, export, signals
from visualization.core.gt_source import GtResult, load_gt_pickle
from write_results.Pipeline.Results_Extraction.glx_sqlite import unit_name
from visualization.core.mdf_source import MeasurementSet
from visualization.core.signals import Trace
from visualization.core.states import gt_state_events, state_events


def tr(t, v, name="x", **kw):
    return Trace(name, np.asarray(t, float), np.asarray(v, float), **kw)


# ---- catalog -----------------------------------------------------------
class TestCatalog:
    def test_media_of(self):
        assert catalog.media_of("CAN_h1_2_p_201") == "Air"
        assert catalog.media_of("CAN_h1_x_p_201") == "Others"

    def test_categorize(self):
        c = catalog.categorize_signals([
            "A_h1_2_p_201", "A_h1_2_t_202", "A_h1_2_f_203", "A_h1_2_x_204",
            "A_h1_5_sv_1", "FCMO_x", "ELMO_y", "unrelated", "A_h1_2_p_201"])
        assert c["FCMO"] == ["FCMO_x"] and c["ELMO"] == ["ELMO_y"]
        air = c["H2MO"]["Air"]
        assert air["Sensors"]["Pressure"] == ["A_h1_2_p_201"]       # de-duplicated
        assert air["Sensors"]["Temperature"] == ["A_h1_2_t_202"]
        assert air["Sensors"]["Mass Flow"] == ["A_h1_2_f_203"]
        assert air["Sensors"]["Other"] == ["A_h1_2_x_204"]
        assert c["H2MO"]["Methanol"]["Actuators"] == ["A_h1_5_sv_1"]
        assert "unrelated" not in str(c)

    def test_gt_categorize(self):
        c = catalog.categorize_gt_names(["fx.a", "h1.2.p", "elmo.q", "zzz"])
        assert c["FCMO"] == ["fx.a"] and c["ELMO"] == ["elmo.q"]
        assert c["H2MO"]["Air"] == ["h1.2.p"]

    def test_state_tables(self):
        assert catalog.GT_SIM_STATE_NAME[2] == "20/15/0"
        assert "40/10/0" in catalog.STATE_TOOLTIPS


# ---- signals -----------------------------------------------------------
class TestSignals:
    def test_slice_inclusive(self):
        s = signals.slice_time(tr([0, 1, 2, 3], [0, 10, 20, 30]), 1, 2)
        assert list(s.time) == [1, 2] and list(s.values) == [10, 20]

    def test_slice_open(self):
        assert len(signals.slice_time(tr([0, 1, 2], [0, 0, 0]), start=1)) == 2

    def test_downsample_limit_and_noop(self):
        t = tr(np.arange(25000), np.arange(25000))
        assert len(signals.downsample(t, 10000)) <= 10000
        small = tr([0, 1], [0, 1])
        assert signals.downsample(small, 10) is small

    def test_moving_average_numbers_and_edges(self):
        t = tr(np.arange(7.0), [0, 0, 0, 9, 0, 0, 0])
        out = signals.moving_average(t, 3.0)       # window of 3 samples
        assert out.values == pytest.approx([0, 0, 3, 3, 3, 0, 0])
        const = signals.moving_average(tr(np.arange(10.0), np.full(10, 5.0)), 4.0)
        assert const.values == pytest.approx(np.full(10, 5.0))   # no zero-padding sag at the ends

    def test_moving_average_window_larger_than_trace(self):
        t = tr([0, 1, 2], [1.0, 2.0, 6.0])
        out = signals.moving_average(t, 10.0)      # kernel of 11 samples > 3
        assert len(out) == 3
        assert out.values == pytest.approx([3.0, 3.0, 3.0])
        partial = signals.moving_average(tr(np.arange(5.0), [0, 1, 2, 3, 10]), 8.0)
        assert len(partial) == 5 and partial.values == pytest.approx(np.full(5, 3.2))

    def test_moving_average_window_equal_to_length(self):
        t = tr(np.arange(5.0), [1, 2, 3, 4, 10])
        out = signals.moving_average(t, 5.0)
        assert len(out) == 5
        assert out.values == pytest.approx([2.0, 2.5, 4.0, 4.75, 17 / 3])

    def test_moving_average_matches_old_convolve_for_small_windows(self):
        rng = np.random.default_rng(7)
        for n, win in [(50, 3.0), (200, 9.0), (31, 15.0), (40, 4.0)]:
            x = rng.normal(size=n)
            t = tr(np.arange(n, dtype=float), x)
            size = max(1, int(round(win)))
            size += size % 2 == 0
            k = np.ones(size)
            old = np.convolve(x, k, mode="same") / np.convolve(np.ones(n), k, mode="same")
            assert signals.moving_average(t, win).values == pytest.approx(old, abs=1e-12)

    def test_moving_average_nan_spreads_over_its_window(self):
        out = signals.moving_average(tr(np.arange(7.0), [1, 1, np.nan, 1, 1, 1, 1]), 3.0)
        assert np.isnan(out.values).tolist() == [False, True, True, True, False, False, False]

    def test_pt1_step_response(self):
        t = tr(np.arange(6.0), [0, 1, 1, 1, 1, 1])
        out = signals.pt1(t, 1.0)                  # alpha = 0.5
        assert out.values == pytest.approx([0, 0.5, 0.75, 0.875, 0.9375, 0.96875])

    def test_pt1_zero_tau_is_identity(self):
        t = tr([0, 1, 2], [3, 1, 2])
        assert signals.pt1(t, 0.0).values == pytest.approx([3, 1, 2])

    def test_shift_and_label(self):
        s = signals.shift(tr([0, 1], [1, 2], unit="bar", source="gt", case="C1"), 10)
        assert list(s.time) == [10, 11]
        assert s.label == "GT: x [C1] [bar]"

    def test_length_mismatch(self):
        with pytest.raises(ValueError):
            Trace("a", [0, 1], [1])


# ---- MDF ---------------------------------------------------------------
def make_mdf(path, with_sub=True, with_step=True):
    from asammdf import MDF, Signal
    t = np.arange(0, 10.0, 1.0)
    mdf = MDF()
    sigs = [Signal(np.array([10, 10, 10, 20, 20, 20, 20, 40, 40, 40]), t, name="MainState"),
            Signal(np.arange(10) * 1.5, t, name="CAN_h1_2_p_201", unit="bar"),
            Signal(np.arange(10) * 2.0, t, name="CAN_h1_2_t_202", unit="degC")]
    if with_sub:
        sigs.append(Signal(np.array([0, 0, 5, 5, 5, 5, 5, 5, 5, 5]), t, name="SubState"))
    if with_step:
        sigs.append(Signal(np.array([0, 0, 0, 0, 0, 7, 7, 7, 7, 7]), t, name="StepState"))
    mdf.append(sigs)
    mdf.save(str(path), overwrite=True)
    mdf.close()
    return path


class TestMdf:
    def test_channels_trace_states(self, tmp_path):
        p = make_mdf(tmp_path / "a.mf4")
        with MeasurementSet([p, tmp_path / "missing.mf4"]) as ms:
            assert len(ms.problems) == 1 and "missing.mf4" in ms.problems[0]   # collected, not raised
            assert "CAN_h1_2_p_201" in ms.channels()
            t = ms.trace("CAN_h1_2_p_201")
            assert t.unit == "bar" and len(t) == 10 and t.values[2] == 3.0
            assert ms.trace("nope") is None
            ev = ms.state_events()
        names = [e["Name"] for e in ev]
        assert names == ["10/0/0", "10/5/0", "20/5/0", "20/5/7", "40/5/7"]
        assert ev[0]["Start Time"] == 0 and ev[0]["End Time"] == 2 and ev[0]["Duration"] == 2
        assert ev[-1]["End Time"] == 9                       # last state runs to the end

    def test_missing_sub_and_step_count_as_zero(self, tmp_path):
        p = make_mdf(tmp_path / "b.mf4", with_sub=False, with_step=False)
        with MeasurementSet([p]) as ms:
            assert [e["Name"] for e in ms.state_events()] == ["10/0/0", "20/0/0", "40/0/0"]

    def test_find_is_deterministic(self, tmp_path):
        p = make_mdf(tmp_path / "c.mf4")
        with MeasurementSet([p]) as ms:
            assert ms.find("mainstate") == "MainState"
            assert ms.find("zzz") is None

    def test_no_state_signals(self):
        assert state_events(None, None, None) == []

    def test_state_alignment_by_time(self):
        main = (np.array([0, 2, 4.0]), np.array([1, 2, 2]))
        sub = (np.array([0, 1, 2, 3, 4.0]), np.array([0, 0, 0, 9, 9]))   # other time base
        names = [e["Name"] for e in state_events(main, sub)]
        assert names == ["1/0/0", "2/0/0", "2/9/0"]


# ---- GT pickle ---------------------------------------------------------
class TestPickle:
    def test_load(self, tmp_path):
        data = {"PT_AX_P_201": {"time": [0, 1, 2], "value": [1, 2, 3], "unit": "bar"},
                "bad": {"time": [0, 1], "value": [1]},
                "state_machine": {"time": [0, 1, 2, 3], "value": [1, 1, 2, 99]}}
        p = tmp_path / "gt.pkl"
        p.write_bytes(pickle.dumps(data))
        r = load_gt_pickle(p)
        assert list(r.traces) == ["PT_AX_P_201"]
        assert r.traces["PT_AX_P_201"].unit == "bar" and r.traces["PT_AX_P_201"].source == "gt"
        assert [e["Name"] for e in r.states][0] == "0/0/0"
        assert len(r.problems) == 1

    def test_unknown_state(self):
        ev = gt_state_events([0, 1, 2], [1, 99, 99])
        assert [e["Name"] for e in ev] == ["0/0/0", "Unknown State 99"]


# ---- GT from a GLX -----------------------------------------------------
def jarray(values, cls=b"[F"):
    code = {b"[F": "f", b"[D": "d"}[cls]
    head = (b"\xac\xed\x00\x05ur" + struct.pack(">H", len(cls)) + cls
            + b"\x4e\x0c\x9a\x23\xcc\x00\x00\x02\x00\x00xp")
    return head + struct.pack(">i", len(values)) + struct.pack(f">{len(values)}{code}", *values)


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

DAT = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)", "SensorConn 1 556 ",
       "<subassembly name='x'>",
       "1 124077031015 PipeRound obj Pipe-1 {11} D1=1",
       "2 124077031015 SignalNode obj SN_PT_AX_P_201 {11} D1=1",
       "3 124077031015 SignalNode obj SN_TT_AX_T_202 {11} D1=1",
       "4 048037004004 SensorConn def 1.1 2.1 S1 {5} SENSLOC=0.5 unitDef1=25 unitUsr1=25",
       "5 048037004004 SensorConn def 1.1 3.1 S2 {5} SENSLOC=0.5 unitDef1=32 unitUsr1=34"]


@pytest.fixture
def glx(tmp_path):
    db = tmp_path / "Model.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)", [(1, "BoL_100"), (0, "BoL_100"), (2, "EoL_0")])
    con.executemany("insert into tblsimulationcase values(1,?)", [(1,), (2,)])
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", [
        ("actvar", "SN_PT_AX_P_201", 1, 0, 2.0), ("actvar", "SN_TT_AX_T_202", 1, 0, 3.0)])
    con.executemany("insert into tblpartcircuitmappart values(?,?)", [(10, "SN_PT_AX_P_201"), (11, "SN_TT_AX_T_202")])
    con.executemany("insert into tblpartcircuitmapparent values(?,?,?,?,NULL)",
                    [(1, 10, 1, 1), (1, 11, 1, 1), (2, 10, 1, 1)])
    con.executemany("insert into tblcircuitinfo values(?,?,?,NULL,0,0,0,'')", [(1, 1, "FLOW1"), (2, 1, "FLOW1")])
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", [
        ("time", "FLOW1", 1, 0, jarray([0.0, 1.0, 2.0])),
        ("time", "FLOW1", 2, 0, jarray([0.0, 1.0])),
        ("actvar", "SN_PT_AX_P_201", 1, 0, jarray([1.0, 2.0, 3.0])),
        ("actvar", "SN_PT_AX_P_201", 2, 0, jarray([5.0, 6.0])),
        # temperature sensor node exists but has no actvar in case 1 -> unreadable
    ])
    con.execute("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values('x','SN_TT_AX_T_202',1,0,?)",
                (jarray([1.0, 2.0, 3.0]),))
    con.commit()
    con.close()
    g = tmp_path / "Model.glx"
    with zipfile.ZipFile(g, "w") as z:
        z.write(db, "Model.db")
        z.writestr("Model.gtm", "x")
    (tmp_path / "Model.dat").write_bytes(("\r\n".join(DAT) + "\r\n").encode("cp1252"))
    return g, tmp_path / "cache"


class TestGtResult:
    def test_cases_sensors_trace(self, glx):
        g, cache = glx
        with GtResult(g, cache_dir=cache, keep=False) as r:
            assert r.cases() == ["BoL_100", "EoL_0"]
            sens = {s.name: s for s in r.sensors()}
            assert set(sens) == {"PT_AX_P_201", "TT_AX_T_202"}
            assert sens["PT_AX_P_201"].sensor_type == "P"
            t = r.trace("PT_AX_P_201", "BoL_100")
            assert t.unit == "bar" and t.source == "gt" and t.case == "BoL_100"
            assert list(t.values) == [1, 2, 3] and list(t.time) == [0, 1, 2]
            assert len(r.trace("PT_AX_P_201", 2)) == 2          # case by number
            assert r.trace("TT_AX_T_202", "BoL_100") is None     # no actvar: nothing invented
            assert r.trace("nope", "BoL_100") is None
            assert r.trace("PT_AX_P_201", "zzz") is None
            assert sens["TT_AX_T_202"].unit == unit_name(34)      # the SensorConn user unit
            assert len(r.problems) >= 3

    def test_no_dat_gives_problem_not_crash(self, glx):
        g, cache = glx
        g.with_suffix(".dat").unlink()
        with GtResult(g, cache_dir=cache, keep=False) as r:
            assert r.sensors() == []
            assert any("sensor list unavailable" in p for p in r.problems)


# ---- compare -----------------------------------------------------------
class TestCompare:
    def test_pairs_by_type_and_number(self):
        c = compare.suggest_pairs(["CAN_h1_2_p_201", "CAN_h1_2_t_202"], ["PT_AX_P_201", "TT_AX_T_202", "PT_RX_P_999"])
        assert [(x.measurement, x.gt) for x in c] == [("CAN_h1_2_p_201", "PT_AX_P_201"),
                                                      ("CAN_h1_2_t_202", "TT_AX_T_202")]
        assert not any(x.tied for x in c)

    def test_ties_are_listed_and_flagged(self):
        c = compare.suggest_pairs(["m_h1_2_p_201"], ["PT_AX_P_201", "PT_RX_P_201"])
        assert len(c) == 2 and all(x.tied for x in c)             # no auto-pick

    def test_subsystem_breaks_tie(self):
        c = compare.suggest_pairs(["ax_h1_2_p_201"], ["PT_AX_P_201", "PT_RX_P_201"])
        assert c[0].gt == "PT_AX_P_201" and c[0].subsystem_match and c[0].score > c[1].score
        assert not c[0].tied and not c[1].tied

    def test_type_mismatch_not_paired(self):
        assert compare.suggest_pairs(["m_h1_2_t_201"], ["PT_AX_P_201"]) == []

    def test_window_stats(self):
        s = compare.window_stats(tr([0, 1, 2, 3], [1, 5, 3, 100]), 1, 2)
        assert s == {"mean": 4.0, "min": 3.0, "max": 5.0, "count": 2}
        assert compare.window_stats(tr([0], [1]), 5, 6)["count"] == 0

    def test_difference_overlap_only(self):
        a = tr([0, 1, 2, 3, 4], [10, 10, 10, 10, 10], "m", unit="bar")
        b = tr([1.5, 3.5], [0, 2], "g", unit="bar", source="gt")
        d = compare.difference(a, b)
        assert list(d.time) == [2, 3]                       # only where b exists
        assert d.values == pytest.approx([10 - 0.5, 10 - 1.5])
        assert d.source == "derived"

    def test_difference_converts_kpa_to_bar_basis(self):
        a = tr([0, 1], [100, 100], "m", unit="kPa")
        b = tr([0, 1], [1, 1], "g", unit="bar", source="gt")
        d = compare.difference(a, b)
        assert d.values == pytest.approx([0, 0]) and d.unit == "kPa"

    def test_difference_converts_mbar_and_degc_k(self):
        d = compare.difference(tr([0], [2], unit="bar"), tr([0], [500], unit="mbar"))
        assert d.values == pytest.approx([1.5])
        d = compare.difference(tr([0], [20], unit="degC"), tr([0], [273.15], unit="K"))
        assert d.values == pytest.approx([20.0])

    def test_difference_same_canonical_spelling_is_plain(self):
        d = compare.difference(tr([0], [5], unit="degC"), tr([0], [2], unit="°C"))
        assert d.values == pytest.approx([3.0]) and d.unit == "degC"

    def test_difference_incompatible_units_raise(self):
        with pytest.raises(compare.UnitMismatch, match="kPa.*degC|degC.*kPa"):
            compare.difference(tr([0], [1], "m", unit="kPa"), tr([0], [1], "g", unit="degC"))
        assert issubclass(compare.UnitMismatch, ValueError)

    def test_difference_gauge_vs_absolute_is_refused(self):
        for ua, ub in (("barg", "bar"), ("bar", "bara"), ("barg", "bara")):
            with pytest.raises(compare.UnitMismatch):
                compare.difference(tr([0], [1], unit=ua), tr([0], [1], unit=ub))

    def test_difference_unitless_side_unchanged(self):
        d = compare.difference(tr([0], [5], unit="bar"), tr([0], [2]))
        assert d.values == pytest.approx([3.0]) and d.unit == "bar"
        d = compare.difference(tr([0], [5]), tr([0], [2], unit="kPa"))
        assert d.values == pytest.approx([3.0])

    def test_difference_no_overlap(self):
        assert len(compare.difference(tr([0, 1], [1, 1]), tr([5, 6], [1, 1]))) == 0


# ---- export ------------------------------------------------------------
class TestExport:
    def test_xlsx_and_csv_round_trip(self, tmp_path):
        a = tr([0, 1, 2], [1, 2, 3], "a", unit="bar")
        b = tr([1, 2, 3], [10, 20, 30], "b", source="gt", case="C1")
        x = export.export_traces([a, b], tmp_path / "o.xlsx")
        df = pd.read_excel(x)
        assert list(df.columns) == ["Time [s]", "MDF: a [bar]", "GT: b [C1]"]
        assert list(df["Time [s]"]) == [0, 1, 2, 3]
        assert df["MDF: a [bar]"].tolist()[:3] == [1, 2, 3] and pd.isna(df["MDF: a [bar]"].iloc[3])
        c = export.export_traces([a, b], tmp_path / "o.csv")
        df2 = pd.read_csv(c)
        assert df2["GT: b [C1]"].dropna().tolist() == [10, 20, 30]

    def test_duplicate_labels_made_unique(self, tmp_path):
        a = tr([0, 1], [1, 2], "a")
        f = export.to_frame([a, a])
        assert len(set(f.columns)) == 2

    def test_bad_suffix(self, tmp_path):
        with pytest.raises(ValueError):
            export.export_traces([tr([0], [1])], tmp_path / "o.txt")
