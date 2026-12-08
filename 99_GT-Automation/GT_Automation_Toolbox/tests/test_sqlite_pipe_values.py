# -*- coding: utf-8 -*-
"""Pipe table values read from the pipe's own part in the GLX database (no `Res-` part):
BoL_100 case values at the inlet end, and the held maxima of the time traces (D-WR-5).

Hermetic: a tiny SQLite with the real table and column names, built in tmp_path. No GT.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sensor_values import SCHEMA, jarray                                      # noqa: E402
from write_results.Pipeline.Results_Extraction import glx_sqlite as gs            # noqa: E402
from write_results.Pipeline.Results_Extraction import sqlite_pipe_extractor as sp  # noqa: E402

N = 31
TIME = [round(i * 0.1, 10) for i in range(N)]
PLANTED = 999.0




def set_values(base, changes):
    y = [float(base)] * N
    for (t0, t1), v in changes.items():
        for i, t in enumerate(TIME):
            if t0 - 1e-9 <= t <= t1 + 1e-9:
                y[i] = float(v)
    return y


# case 1 = BoL_100, case 2 = BoL_50
T_FWD = {1: set_values(300, {(0.5, 0.5): 380, (2.0, 2.0): 400, (2.5, 3.0): 330}),
         2: set_values(300, {(1.5, 1.8): 345})}
T_REV_R = {1: set_values(310, {}), 2: set_values(310, {})}      # Pipe-R right end
T_REV_L = {1: set_values(250, {}), 2: set_values(305, {})}      # Pipe-R left end
FLOW = {  # (part, case) -> (favl, favr) in g/s
    ("Pipe-F", 1): (10.0, 20.0), ("Pipe-F", 2): (10.0, 20.0),
    ("Pipe-R", 1): (-10.0, -20.0), ("Pipe-R", 2): (10.0, 20.0),
}


def build_db(path: Path, *, labels=("BoL_100", "BoL_50")):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(0, "dup"), (1, labels[0]), (2, labels[1])])
    con.executemany("insert into tblsimulationcase values(1,?)", [(1,), (2,)])
    rows = []
    for case in (1, 2):
        for part in ("Pipe-F", "Pipe-R"):
            fl, fr = FLOW[(part, case)]
            rows += [("favl", part, case, 80, fl), ("favr", part, case, 80, fr),
                     ("pavl", part, case, 25, 1.0 + case), ("pavr", part, case, 25, 1.5 + case),
                     ("tavl", part, case, 32, 300.0 + case if part == "Pipe-F" else T_REV_L[case][0]),
                     ("tavr", part, case, 32, 310.0 + case if part == "Pipe-F" else 310.0),
                     ("dp_il", part, case, 3, 60.3)]
        rows += [("pav", "Split-1", case, 25, 4.0 + case), ("tav", "Split-1", case, 32, 350.0 + case),
                 ("rhav", "Split-1", case, 66, 5.0)]
        rows += [("userrlt01", "Res-Pipe-F", case, 0, PLANTED), ("userrlt02", "Res-Pipe-R", case, 0, PLANTED)]
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", rows)
    con.execute("insert into tblgprlt_name_overrides values('Res-Pipe-F','userrlt01','Temperature_C',34)")
    # time series on one circuit
    con.execute("insert into tblpartcircuitmapvariable values(1, NULL)")
    parts = ["Pipe-F", "Pipe-R", "Split-1"]
    con.executemany("insert into tblpartcircuitmappart values(?,?)", list(enumerate(parts, 10)))
    ts = []
    for case in (1, 2):
        con.executemany("insert into tblpartcircuitmapparent values(?,?,?,?,NULL)",
                        [(case, 10, 1, 1), (case, 11, 1, 1), (case, 12, 1, 1)])
        con.execute("insert into tblcircuitinfo values(?,?,?,NULL,0,0,0,'')", (case, 1, "FLOW"))
        ts.append(("time", "FLOW", case, 0, jarray(TIME, b"[D")))
        fl, fr = FLOW[("Pipe-F", case)]
        pa = [1.0] * N
        ts += [("favl", "Pipe-F", case, 80, jarray([fl] * N, b"[D")), ("favr", "Pipe-F", case, 80, jarray([fr] * N, b"[D")),
               ("tavl", "Pipe-F", case, 32, jarray(T_FWD[case], b"[D")), ("tavr", "Pipe-F", case, 32, jarray([250.0] * N, b"[D")),
               ("pavl", "Pipe-F", case, 25, jarray(pa, b"[D")), ("pavr", "Pipe-F", case, 25, jarray([0.5] * N, b"[D"))]
        fl, fr = FLOW[("Pipe-R", case)]
        ts += [("favl", "Pipe-R", case, 80, jarray([fl] * N, b"[D")), ("favr", "Pipe-R", case, 80, jarray([fr] * N, b"[D")),
               ("tavl", "Pipe-R", case, 32, jarray(T_REV_L[case], b"[D")), ("tavr", "Pipe-R", case, 32, jarray(T_REV_R[case], b"[D")),
               ("pavl", "Pipe-R", case, 25, jarray([2.0] * N, b"[D")), ("pavr", "Pipe-R", case, 25, jarray([3.0] * N, b"[D"))]
        ts += [("pav", "Split-1", case, 25, jarray([4.0] * N, b"[D")), ("tav", "Split-1", case, 32, jarray([350.0] * N, b"[D"))]
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", ts)
    con.commit()
    con.close()


DAT_HEADER = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)"]
DAT = DAT_HEADER + [
    "1 124077031015 PipeRound obj Pipe-F {11} D1=1",
    "2 124077031015 PipeRound obj Pipe-R {11} D1=1",
    "3 124077031015 FlowSplitTRight obj Split-1 {11} D1=1",
]


class SpyDb:
    """The real database, recording which parts are read."""

    def __init__(self, db):
        self._db, self.read = db, set()

    def case_results(self, partids, names=None):
        partids = list(partids)
        self.read.update(partids)
        return self._db.case_results(partids, names)

    def time_series(self, partid, name, case):
        self.read.add(partid)
        return self._db.time_series(partid, name, case)

    def __getattr__(self, name):
        return getattr(self._db, name)


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "X.db"
    build_db(p)
    d = gs.open_glx(p)
    yield SpyDb(d)
    d.close()


@pytest.fixture
def dat(tmp_path):
    p = tmp_path / "X.dat"
    p.write_bytes(("\r\n".join(DAT) + "\r\n").encode("cp1252"))
    return p


def extract(db, pipes, **kw):
    notes = []
    out = sp.extract_pipe_results_sqlite(db=db, pipes=pipes, notes=notes, **kw)
    return out["pipes"], notes


# ---- held_maximum ------------------------------------------------------
class TestHeldMaximum:
    def hm(self, y, hold=0.2, ignore=1.0, dt=0.1):
        t = [round(i * dt, 10) for i in range(len(y))]
        return sp.held_maximum(t, y, ignore_first_s=ignore, min_hold_s=hold)

    def test_a_single_sample_spike_is_filtered(self):
        y = [0.0] * 20
        y[15] = 9.0
        kept, raw, raw_t = self.hm(y, ignore=0.0)
        assert (kept, raw, raw_t) == (0.0, 9.0, pytest.approx(1.5))

    def test_a_value_held_exactly_for_the_hold_time_is_kept(self):
        y = [0.0] * 20
        y[10:13] = [5.0, 5.0, 5.0]               # t = 1.0 .. 1.2 -> span 0.2
        assert self.hm(y, ignore=0.0)[0] == 5.0

    def test_a_value_held_for_less_than_the_hold_time_is_filtered(self):
        y = [0.0] * 20
        y[10:12] = [5.0, 5.0]                    # t = 1.0 .. 1.1 -> span 0.1 < 0.2
        kept, raw, _ = self.hm(y, ignore=0.0)
        assert kept == 0.0 and raw == 5.0

    def test_the_ignore_window_hides_early_peaks_from_raw_and_kept(self):
        y = [0.0] * 20
        y[3] = 50.0                              # t = 0.3, inside the first second
        kept, raw, _ = self.hm(y, ignore=1.0)
        assert kept == 0.0 and raw == 0.0

    def test_a_trace_shorter_than_the_hold_has_no_valid_window(self):
        kept, raw, _ = self.hm([1.0, 2.0], ignore=0.0, hold=0.5)
        assert kept is None and raw == 2.0

    def test_nothing_after_the_ignore_window(self):
        assert self.hm([1.0] * 5, ignore=10.0) == (None, None, None)

    def test_it_is_not_quadratic_and_agrees_with_brute_force(self):
        import random
        rnd = random.Random(1)
        y = [rnd.random() for _ in range(300)]
        t = [round(i * 0.1, 10) for i in range(300)]
        kept, _, _ = sp.held_maximum(t, y, ignore_first_s=0.0, min_hold_s=0.5)
        brute = max(min(y[i:i + 6]) for i in range(300 - 5))
        assert kept == pytest.approx(brute)


# ---- the pipe table ----------------------------------------------------
class TestBol:
    def test_forward_pipe_reads_the_left_end_of_bol_100(self, db, dat):
        out, notes = extract(db, ["Pipe-F"], dat_path=dat)
        s = out["Pipe-F"]
        assert s["Temperature BoL"] == pytest.approx(301.0 - 273.15)     # tavl of case 1
        assert s["Pressure BoL"] == pytest.approx(2.0)                    # pavl of case 1
        assert s["Massflow BoL"] == pytest.approx(15.0 * 3.6)
        assert s["Diameter"] == pytest.approx(60.3) and s["DN"] == 50
        assert not any("inlet_is_right_end" in n for n in notes)

    def test_reversed_pipe_reads_the_right_end_and_notes_it(self, db, dat):
        out, notes = extract(db, ["Pipe-R"], dat_path=dat)
        s = out["Pipe-R"]
        assert s["Temperature BoL"] == pytest.approx(310.0 - 273.15)     # tavr
        assert s["Pressure BoL"] == pytest.approx(2.5)                   # pavr of case 1 (1.5 + 1)
        assert s["Massflow BoL"] == pytest.approx(-15.0 * 3.6)
        assert [n for n in notes if n.startswith("inlet_is_right_end")] == [
            n for n in notes if "Pipe-R case BoL_100" in n and n.startswith("inlet_is_right_end")]
        assert sum(n.startswith("inlet_is_right_end") for n in notes) >= 1

    def test_flowsplit_has_no_mass_flow(self, db, dat):
        out, notes = extract(db, ["Split-1"], dat_path=dat)
        s = out["Split-1"]
        assert s["Temperature BoL"] == pytest.approx(351.0 - 273.15)
        assert s["Pressure BoL"] == pytest.approx(5.0)
        assert s["Massflow BoL"] is None and s["Max Massflow"] is None
        assert any("Massflow is not available" in n and "Split-1" in n for n in notes)

    def test_without_a_dat_the_part_type_is_inferred(self, db):
        out, _ = extract(db, ["Pipe-F", "Split-1"])
        assert out["Pipe-F"]["Massflow BoL"] == pytest.approx(54.0)
        assert out["Split-1"]["Pressure BoL"] == pytest.approx(5.0)
        assert out["Split-1"]["Massflow BoL"] is None

    def test_missing_bol_100_leaves_none_and_never_takes_another_case(self, tmp_path):
        p = tmp_path / "Y.db"
        build_db(p, labels=("EoL_100", "BoL_50"))
        with gs.open_glx(p) as d:
            out, notes = extract(d, ["Pipe-F"])
        s = out["Pipe-F"]
        assert s["Temperature BoL"] is None and s["Pressure BoL"] is None and s["Massflow BoL"] is None
        assert any("BoL_100" in n for n in notes)
        assert s["Max Temperature"] is not None           # the maxima still use all cases

    def test_unit_and_lookup_rules(self, db, dat):
        out, _ = extract(db, ["pipe-f", "NOPE"], dat_path=dat)           # case-insensitive
        assert out["pipe-f"]["Massflow BoL"] == pytest.approx(54.0)
        assert all(v is None for v in out["NOPE"].values())

    def test_res_parts_are_never_read(self, db, dat):
        out, _ = extract(db, ["Pipe-F", "Pipe-R", "Split-1"], dat_path=dat)
        assert not any(p.lower().startswith("res-") for p in db.read)
        for s in out.values():
            assert PLANTED not in [v for v in s.values() if v is not None]


class TestMax:
    def test_largest_filtered_maximum_over_all_cases_and_excluded_peak_notes(self, db, dat):
        out, notes = extract(db, ["Pipe-F"], dat_path=dat)
        s = out["Pipe-F"]
        # case 1: 380 K at 0.5 s ignored, 400 K spike at 2.0 s excluded, 330 K plateau kept;
        # case 2: 345 K held 0.4 s -> the larger of the two filtered maxima
        assert s["Max Temperature"] == pytest.approx(345.0 - 273.15)
        peaks = [n for n in notes if n.startswith("excluded peak:")]
        assert peaks == ["excluded peak: Pipe-F Temperature case BoL_100 t=2s "
                         f"raw={400.0 - 273.15:.6g} kept={330.0 - 273.15:.6g}"]
        assert s["Max Pressure"] == pytest.approx(1.0)                   # pavl series, constant
        assert s["Max Massflow"] == pytest.approx(54.0)

    def test_the_ignore_window_and_hold_are_settings(self, db, dat):
        out, notes = extract(db, ["Pipe-F"], dat_path=dat, max_ignore_first_s=0.0, max_min_hold_s=0.0)
        # no filter at all: the raw maximum of every case (400 K spike)
        assert out["Pipe-F"]["Max Temperature"] == pytest.approx(400.0 - 273.15)
        assert not any(n.startswith("excluded peak:") for n in notes)
        out2, notes2 = extract(db, ["Pipe-F"], dat_path=dat, max_ignore_first_s=0.0)
        assert out2["Pipe-F"]["Max Temperature"] == pytest.approx(345.0 - 273.15)
        assert [n for n in notes2 if n.startswith("excluded peak:")] == [
            n for n in notes2 if "case BoL_100 t=2s" in n]               # one note per case: its raw maximum

    def test_the_inlet_end_is_chosen_per_case(self, db, dat):
        out, _ = extract(db, ["Pipe-R"], dat_path=dat)
        # case 1 reversed -> right end (310 K constant); case 2 forward -> left end (305 K)
        assert out["Pipe-R"]["Max Temperature"] == pytest.approx(310.0 - 273.15)
        assert out["Pipe-R"]["Max Pressure"] == pytest.approx(3.0)       # case 1 right end; 2.0 in case 2

    def test_defaults_come_from_the_config_constants(self):
        from write_results.Pipeline import config
        assert (config.PIPE_MAX_MIN_HOLD_S, config.PIPE_MAX_IGNORE_FIRST_S) == (0.2, 1.0)

    def test_no_time_series_leaves_the_maxima_empty_with_a_note(self, db, dat, tmp_path):
        out, notes = extract(db, ["Split-1"], dat_path=dat)
        assert out["Split-1"]["Max Temperature"] == pytest.approx(350.0 - 273.15)
        p = tmp_path / "Z.db"
        build_db(p)
        con = sqlite3.connect(p)
        con.execute("delete from tbltimerlt where partid='Split-1'")
        con.commit()
        con.close()
        with gs.open_glx(p) as d:
            out, notes = extract(d, ["Split-1"], dat_path=dat)
        assert out["Split-1"]["Max Temperature"] is None
        assert any("no time series of Temperature" in n for n in notes)


class TestSettings:
    def test_loader_defaults_validation_and_example(self, tmp_path):
        from toolbox.config_loader import load_settings
        s = load_settings(tmp_path / "absent.toml")
        assert (s.pipe_max_min_hold_s, s.pipe_max_ignore_first_s) == (0.2, 1.0)
        t = tmp_path / "s.toml"
        t.write_text('[write_results]\npipe_max_min_hold_s = 0.5\npipe_max_ignore_first_s = 2\n', encoding="utf-8")
        s = load_settings(t)
        assert (s.pipe_max_min_hold_s, s.pipe_max_ignore_first_s) == (0.5, 2.0)
        t.write_text('[write_results]\npipe_max_min_hold_s = -1\npipe_max_ignore_first_s = "x"\n', encoding="utf-8")
        s = load_settings(t)
        assert (s.pipe_max_min_hold_s, s.pipe_max_ignore_first_s) == (0.2, 1.0)
        text = (ROOT / "settings.toml.example").read_text(encoding="utf-8")
        assert "pipe_max_min_hold_s" in text and "pipe_max_ignore_first_s" in text
