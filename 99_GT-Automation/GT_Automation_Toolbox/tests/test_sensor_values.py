# -*- coding: utf-8 -*-
"""WP-9 step S3 / WP-8 phase 2: sensor result blocks and time series from the GLX database
and the sensor map, with no `Res-` part as a source.

Hermetic: a tiny `.dat` (as in test_sensor_topology) and a tiny SQLite with the real table
and column names (as in test_glx_sqlite) are built in tmp_path. No GT, no licence.
"""
import sqlite3
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from write_results.Pipeline.Results_Extraction import glx_sqlite as gs            # noqa: E402
from write_results.Pipeline.Results_Extraction import sensor_values as sv         # noqa: E402
from write_results.Pipeline.Results_Extraction.sensor_topology import build_sensor_map  # noqa: E402

HEADER = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)", "SensorConn 1 556 "]
DEGC = "°C"


# ---- the model ---------------------------------------------------------
def part(i, tmpl, name):
    return f"{i} 124077031015 {tmpl} obj {name} {{11}} D1=1"


def conn(i, tmpl, frm, to, name, attrs=""):
    return f"{i} 048037004004 {tmpl} def {frm} {to} {name} {{5}} {attrs}"


def sensconn(i, frm, to, name, unit_def, unit_usr, loc="0.5"):
    return conn(i, "SensorConn", frm, to, name,
                f"SENSLOC={loc} unitDef1={unit_def} unitUsr1={unit_usr}")


MODEL = [
    part(1, "PipeRound", "Pipe-A"), part(2, "PipeRound", "Pipe-B"),
    part(20, "ThermalNode", "Burner"), part(30, "FlowSplitTRight", "Split"),
    conn(3, "OrificeConn", "1.2", "2.1", "OrificeC"),
    # P: node on Pipe-A, bar
    part(10, "SignalNode", "SN_PT_RX_P_601"), sensconn(11, "1.1", "10.1", "S1", 25, 25),
    # T: node on Pipe-A, K sensed, degC user unit
    part(12, "SignalNode", "SN_TT_RX_T_501"), sensconn(13, "1.1", "12.1", "S2", 32, 34),
    # F: node on the orifice between Pipe-A (port 2 = right) and Pipe-B (port 1 = left)
    part(14, "SignalNode", "SN_FT_AX_F_201"), sensconn(15, "3.1", "14.1", "S3", 79, 81),
    # T on a ThermalNode: measured only
    part(16, "SignalNode", "SN_TT_RX_T_502"), sensconn(17, "20.1", "16.1", "S4", 32, 34),
    # T whose user unit is bar (a pressure wired to a temperature sensor)
    part(18, "SignalNode", "SN_TT_RX_T_503"), sensconn(19, "1.1", "18.1", "S5", 32, 25),
    # P with a named SensorConn only (no node)
    sensconn(21, "2.1", "30.1", "PT_RX_P_504", 25, 25),
    # G on Pipe-B, no species channels in the database
    part(22, "SignalNode", "SN_AT_RX_G_801"), sensconn(23, "2.1", "22.1", "S6", 265, 265),
    # P whose node has no actvar in the database
    part(24, "SignalNode", "SN_PT_RX_P_602"), sensconn(25, "2.1", "24.1", "S7", 25, 25),
    # F between a pipe and a non-pipe part
    conn(4, "OrificeConn", "2.2", "30.1", "OrificeD"),
    part(26, "SignalNode", "SN_FT_AX_F_202"), sensconn(27, "4.1", "26.1", "S8", 79, 81),
    # T on a ThermalNode with a named SensorConn only: read from the part (tempavg)
    sensconn(28, "20.1", "30.1", "TT_RX_T_505", 32, 34),
    # P on a FlowSplit and on an Accumulator, named SensorConns only
    part(31, "Accumulator", "Accu"),
    sensconn(32, "30.1", "30.1", "PT_RX_P_506", 25, 25), sensconn(33, "31.1", "30.1", "PT_RX_P_507", 25, 25),
]


def comp(name, short, ctype=None):
    return SimpleNamespace(name=name, component_type=ctype or name.split("_")[2],
                           extra={"name_short": short, "pid": short})


COMPONENTS = [
    comp("AS_RX_P_601", "RX_P_601"), comp("AS_RX_T_501", "RX_T_501"),
    comp("AS_AX_F_201", "AX_F_201"), comp("AS_RX_T_502", "RX_T_502"),
    comp("AS_RX_T_503", "RX_T_503"), comp("AS_RX_P_504", "RX_P_504"),
    comp("AS_RX_G_801", "RX_G_801"), comp("AS_RX_P_602", "RX_P_602"),
    comp("AS_AX_F_202", "AX_F_202"), comp("AS_RX_T_505", "RX_T_505"),
    comp("AS_RX_P_506", "RX_P_506"), comp("AS_RX_P_507", "RX_P_507"),
    comp("LT_CX_L_301", "CX_L_301"), comp("PT_ZZ_P_999", "ZZ_P_999"),
    comp("Pipe-A", "Pipe-A", "Pipe"),          # not a sensor name: ignored
]


# ---- the database ------------------------------------------------------
def jarray(values, cls=b"[F"):
    code = {b"[F": "f", b"[D": "d"}[cls]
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

PIPE_A = {"pavl": (1.0, 25), "pavr": (1.2, 25), "tavl": (300.0, 32), "tavr": (310.0, 32),
          "rhavl": (2.0, 66), "rhavr": (4.0, 66), "favl": (10.0, 80), "favr": (20.0, 80)}
PIPE_B = {"pavl": (0.9, 25), "pavr": (0.8, 25), "tavl": (305.0, 32), "tavr": (306.0, 32),
          "rhavl": (5.0, 66), "rhavr": (6.0, 66), "favl": (30.0, 80), "favr": (40.0, 80)}


def build_db(path: Path, *, drop_favr_case2=True, node_unit_of_pavl=25, with_res=True,
             with_split=True) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(0, "EoL_0"), (1, "EoL_0"), (2, "BoL_100")])
    con.executemany("insert into tblsimulationcase values(1,?)", [(1,), (2,)])
    rows = []
    for case in (1, 2):
        for part_id, vals in (("Pipe-A", PIPE_A), ("Pipe-B", PIPE_B)):
            for name, (v, u) in vals.items():
                if part_id == "Pipe-A" and name == "favr" and case == 2 and drop_favr_case2:
                    continue
                if part_id == "Pipe-A" and name == "pavl":
                    u = node_unit_of_pavl
                rows.append((name, part_id, case, u, v))
        rows += [("actvar", "SN_PT_RX_P_601", case, 0, 1.1 + case), ("actvar", "SN_TT_RX_T_501", case, 0, 31.0),
                 ("actvar", "SN_FT_AX_F_201", case, 0, 360.0), ("actvar", "SN_TT_RX_T_502", case, 0, 700.0),
                 ("actvar", "SN_TT_RX_T_503", case, 0, 1.5), ("actvar", "SN_FT_AX_F_202", case, 0, 12.0),
                 ("actvar", "SN_AT_RX_G_801", case, 0, 0.5), ("dpav", "OrificeC", case, 25, 0.123)]
        rows += [("tempavg", "Burner", case, 32, 350.0), ("mflav", "OrificeC", case, 80, 100.0),
                 ("pav", "Accu", case, 25, 3.5), ("tav1", "Accu", case, 32, 340.0),
                 ("rhav1", "Accu", case, 66, 9.0)]
        if with_split:
            rows += [("pav", "Split", case, 25, 0.7), ("tav", "Split", case, 32, 320.0),
                     ("rhav", "Split", case, 66, 7.0)]
        if with_res:   # a Res- part with values that must never be used
            rows += [("userrlt01", "Res-RX_P_601", case, 0, 999.0)]
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", rows)
    if with_res:
        con.execute("insert into tblgprlt_name_overrides values('Res-RX_P_601','userrlt01','Pressure_bar',25)")
    # time series: pipes on circuit FLOW (3 points), nodes on CTRL (4 points)
    con.execute("insert into tblpartcircuitmapvariable values(1, NULL)")
    parts = ["Pipe-A", "Pipe-B", "SN_PT_RX_P_601", "SN_FT_AX_F_201"]
    con.executemany("insert into tblpartcircuitmappart values(?,?)", list(enumerate(parts, 10)))
    for case in (1, 2):
        con.executemany("insert into tblpartcircuitmapparent values(?,?,?,?,NULL)", [
            (case, 10, 1, 1), (case, 11, 1, 1), (case, 12, 1, 2), (case, 13, 1, 2)])
        con.executemany("insert into tblcircuitinfo values(?,?,?,NULL,0,0,0,'')",
                        [(case, 1, "FLOW"), (case, 2, "CTRL")])
    ts = []
    for case in (1, 2):
        ts += [("time", "FLOW", case, 0, jarray([0.0, 1.0, 2.0])),
               ("time", "CTRL", case, 0, jarray([0.0, 0.5, 1.0, 1.5], b"[D")),
               ("actvar", "SN_PT_RX_P_601", case, 0, jarray([1.0, 2.0, 3.0, 4.0], b"[D")),
               ("actvar", "SN_FT_AX_F_201", case, 0, jarray([360.0, 361.0, 362.0, 363.0], b"[D"))]
        for pid, base in (("Pipe-A", {"pavl": [1.0, 1.5, 2.0], "pavr": [1.0, 2.5, 4.0],
                                     "tavl": [300.0, 310.0, 320.0], "tavr": [302.0, 312.0, 322.0],
                                     "rhavl": [2.0, 2.0, 2.0], "rhavr": [4.0, 4.0, 4.0],
                                     "favl": [10.0, 10.0, 10.0], "favr": [20.0, 20.0, 20.0]}),
                          ("Pipe-B", {"pavl": [0.5, 1.0, 1.5], "pavr": [0.5, 1.0, 1.5]})):
            for name, vals in base.items():
                unit = {"p": 25, "t": 32, "r": 66, "f": 80}[name[0]]
                if pid == "Pipe-B" and name == "pavl" and case == 1:
                    vals = vals[:2]                     # length differs from the FLOW axis
                ts.append((name, pid, case, unit, jarray(vals)))
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", ts)
    con.commit()
    con.close()


@pytest.fixture
def env(tmp_path):
    dat = tmp_path / "Model.dat"
    dat.write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
    dbp = tmp_path / "Model.db"
    build_db(dbp)
    db = gs.open_glx(dbp)
    yield db, build_sensor_map(dat), dat
    db.close()


def val(block, case, signal):
    """The value of one signal in one case, wherever the block put it."""
    for pm in (block["cases"].get(case) or {}).values():
        for e in pm.values():
            if e["signal"] == signal:
                return e["value"]
    return None


def kinds(report, sensor=None):
    return [r["kind"] for r in report if sensor is None or r["sensor"] == sensor]


@pytest.fixture
def blocks(env):
    db, sm, _ = env
    return sv.sensor_blocks(db, sm, COMPONENTS, source_file="Model.glx")


# ---- blocks ------------------------------------------------------------
class TestBlocks:
    def test_keys_are_res_short_and_only_supported_sensors_get_one(self, blocks):
        b, rep = blocks
        assert sorted(b) == ["Res-AX_F_201", "Res-AX_F_202", "Res-RX_G_801", "Res-RX_P_504",
                             "Res-RX_P_506", "Res-RX_P_507", "Res-RX_P_601", "Res-RX_P_602",
                             "Res-RX_T_501", "Res-RX_T_502", "Res-RX_T_503", "Res-RX_T_505"]
        assert "not_supported_type" in kinds(rep, "LT_CX_L_301")
        assert "not_in_model" in kinds(rep, "PT_ZZ_P_999")

    def test_meta_identity_and_trace(self, blocks):
        m = blocks[0]["Res-RX_P_601"]["meta"]
        assert (m["resolved_via"], m["sensor_node"], m["sensed_part"], m["found_via"]) == (
            "sensor_trace", "SN_PT_RX_P_601", "Pipe-A", "direct")
        assert (m["component"], m["component_long"], m["source_file"]) == (
            "Res-RX_P_601", "AS_RX_P_601", "Model.glx")

    def test_pressure_sensor_measured_is_actvar_secondaries_are_the_pipe_mean(self, blocks):
        b = blocks[0]["Res-RX_P_601"]
        assert val(b, "EoL_0", "Pressure_bar") == pytest.approx(2.1)         # actvar 1.1 + case
        assert val(b, "BoL_100", "Pressure_bar") == pytest.approx(3.1)
        # Pipe-A flows forward (mean 15 g/s): the inlet is the left end, not the mean of both
        assert val(b, "EoL_0", "Temperature_C") == pytest.approx(300.0 - 273.15)
        assert val(b, "EoL_0", "Density_kgm3") == pytest.approx(2.0)
        assert val(b, "EoL_0", "MassFlow_kg/h") == pytest.approx(15.0 * 3.6)
        assert b["meta"]["plot_labels"] == ["Pressure_bar", "Temperature_C", "Density_kgm3",
                                            "MassFlow_kg/h"]

    def test_the_res_part_is_never_read(self, blocks):
        b = blocks[0]["Res-RX_P_601"]
        assert 999.0 not in [e["value"] for c in b["cases"].values() for pm in c.values()
                             for e in pm.values()]

    def test_temperature_sensor_labels_and_order(self, blocks):
        b = blocks[0]["Res-RX_T_501"]
        assert b["meta"]["plot_labels"] == ["Temperature_C", "Density_kgm3", "MassFlow_kg/h",
                                            "Pressure_bar"]
        assert val(b, "EoL_0", "Temperature_C") == 31.0
        assert val(b, "EoL_0", "Pressure_bar") == pytest.approx(1.0)          # pavl (inlet)

    def test_flow_sensor_uses_the_ends_touching_the_connection(self, blocks):
        b, rep = blocks
        f = b["Res-AX_F_201"]
        assert f["meta"]["plot_labels"] == ["MassFlow_kgh", "TemperatureInlet_C", "DensityInlet_kgm3",
                                            "PressureInlet_bar", "PressureOutlet_bar",
                                            "PressureDrop_bar"]
        assert f["meta"]["found_via"] == "direct" and f["meta"]["sensed_part"] == "OrificeC"
        assert val(f, "EoL_0", "MassFlow_kgh") == 360.0
        assert val(f, "EoL_0", "TemperatureInlet_C") == pytest.approx(310.0 - 273.15)  # Pipe-A, r
        assert val(f, "EoL_0", "DensityInlet_kgm3") == pytest.approx(4.0)               # tavr/rhavr
        assert val(f, "EoL_0", "PressureInlet_bar") == pytest.approx(1.2)               # pavr
        assert val(f, "EoL_0", "PressureOutlet_bar") == pytest.approx(0.9)              # Pipe-B, l
        assert val(f, "EoL_0", "PressureDrop_bar") == pytest.approx(0.3)
        assert val(f, "EoL_0", "PressureDrop_bar") != 0.123                              # dpav is not used

    def test_flow_sensor_next_to_a_flowsplit_reads_its_single_volume(self, blocks):
        b, rep = blocks
        f = b["Res-AX_F_202"]
        assert val(f, "EoL_0", "PressureInlet_bar") == pytest.approx(0.8)   # Pipe-B, port 2 = r (touching end)
        assert val(f, "EoL_0", "PressureOutlet_bar") == pytest.approx(0.7)  # Split pav
        assert val(f, "EoL_0", "PressureDrop_bar") == pytest.approx(0.1)
        assert val(f, "EoL_0", "MassFlow_kgh") == 12.0                       # the node's actvar

    def test_flow_sensor_without_node_reads_the_connection_mflav(self, env):
        db, sm, _ = env
        sm.sensors["FT_AX_F_201"].node = ""
        b, rep = sv.sensor_blocks(db, sm, COMPONENTS, source_file="x")
        assert val(b["Res-AX_F_201"], "EoL_0", "MassFlow_kgh") == pytest.approx(100.0 * 3.6)
        assert "measured_from_part" in kinds(rep, "AS_AX_F_201")

    def test_flowsplit_neighbour_missing_from_the_database_is_reported(self, tmp_path):
        dat = tmp_path / "Model.dat"
        dat.write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "Model.db"
        build_db(dbp, with_split=False)
        with gs.open_glx(dbp) as db:
            b, rep = sv.sensor_blocks(db, build_sensor_map(dat), COMPONENTS, source_file="x")
        f = b["Res-AX_F_202"]
        assert "PressureOutlet_bar" not in f["meta"]["plot_labels"]
        assert "PressureDrop_bar" not in f["meta"]["plot_labels"]
        assert "part_not_in_results" in kinds(rep, "AS_AX_F_202")

    def test_thermal_node_keeps_the_measured_value_and_reports_the_missing_quantities(self, blocks):
        b, rep = blocks
        t = b["Res-RX_T_502"]
        assert t["meta"]["plot_labels"] == ["Temperature_C"] and val(t, "EoL_0", "Temperature_C") == 700.0
        r = [x for x in rep if x["sensor"] == "AS_RX_T_502" and x["kind"] == "quantity_not_available"]
        assert len(r) == 3 and "secondary_unavailable" not in kinds(rep, "AS_RX_T_502")

    def test_thermal_node_without_node_reads_tempavg(self, blocks):
        t = blocks[0]["Res-RX_T_505"]
        assert val(t, "EoL_0", "Temperature_C") == pytest.approx(350.0 - 273.15)
        assert t["meta"]["plot_labels"] == ["Temperature_C"]

    def test_flowsplit_and_accumulator_values_and_no_mass_flow(self, blocks):
        b, rep = blocks
        s = b["Res-RX_P_506"]
        assert val(s, "EoL_0", "Pressure_bar") == pytest.approx(0.7)
        assert val(s, "EoL_0", "Temperature_C") == pytest.approx(320.0 - 273.15)
        assert val(s, "EoL_0", "Density_kgm3") == pytest.approx(7.0)
        assert val(s, "EoL_0", "MassFlow_kg/h") is None
        assert "MassFlow_kg/h" not in s["meta"]["plot_labels"]
        a = b["Res-RX_P_507"]
        assert val(a, "EoL_0", "Pressure_bar") == pytest.approx(3.5)
        assert val(a, "EoL_0", "Temperature_C") == pytest.approx(340.0 - 273.15)
        assert val(a, "EoL_0", "Density_kgm3") == pytest.approx(9.0)
        for sens in ("AS_RX_P_506", "AS_RX_P_507"):
            assert any(x["kind"] == "quantity_not_available" and "MassFlow" in x["detail"]
                       for x in rep if x["sensor"] == sens)

    def test_reversed_flow_reads_the_right_end(self, tmp_path):
        dat = tmp_path / "Model.dat"
        dat.write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "Model.db"
        build_db(dbp, drop_favr_case2=False)
        con = sqlite3.connect(dbp)
        con.execute("update tblcaserlt set value=-30 where partid='Pipe-A' and name='favl' and casenumber=2")
        con.execute("update tblcaserlt set value=-20 where partid='Pipe-A' and name='favr' and casenumber=2")
        con.commit()
        con.close()
        with gs.open_glx(dbp) as db:
            b, rep = sv.sensor_blocks(db, build_sensor_map(dat), COMPONENTS, source_file="x")
        p = b["Res-RX_P_601"]
        assert val(p, "BoL_100", "Temperature_C") == pytest.approx(310.0 - 273.15)   # tavr
        assert val(p, "BoL_100", "Density_kgm3") == pytest.approx(4.0)               # rhavr
        assert val(p, "BoL_100", "MassFlow_kg/h") == pytest.approx(-25.0 * 3.6)
        assert val(p, "EoL_0", "Temperature_C") == pytest.approx(300.0 - 273.15)     # still forward
        rev = [x for x in rep if x["kind"] == "inlet_is_right_end" and x["sensor"] == "AS_RX_P_601"]
        assert len(rev) == 1 and "BoL_100" in rev[0]["detail"] and "Pipe-A" in rev[0]["detail"]

    def test_unknown_flow_means_unknown_inlet_values_omitted(self, blocks):
        b, rep = blocks       # Pipe-A has no favr in case 2
        p = b["Res-RX_P_601"]
        assert val(p, "BoL_100", "Temperature_C") is None and val(p, "BoL_100", "Density_kgm3") is None
        assert val(p, "EoL_0", "Temperature_C") is not None
        assert "inlet_unknown" in kinds(rep, "AS_RX_P_601")

    def test_unit_mismatch_is_passed_through_and_reported(self, blocks):
        b, rep = blocks
        assert val(b["Res-RX_T_503"], "EoL_0", "Temperature_C") == 1.5
        r = [x for x in rep if x["kind"] == "unit_mismatch_passthrough"]
        assert [x["sensor"] for x in r] == ["AS_RX_T_503"] and "bar" in r[0]["detail"]

    def test_named_conn_sensor_is_computed_from_the_part_and_reported(self, blocks):
        b, rep = blocks
        p = b["Res-RX_P_504"]
        assert p["meta"]["found_via"] == "named_conn" and p["meta"]["sensor_node"] == ""
        assert val(p, "EoL_0", "Pressure_bar") == pytest.approx(0.9)          # Pipe-B inlet (left, flow >= 0)
        assert "measured_from_part" in kinds(rep, "AS_RX_P_504")

    def test_node_without_actvar_falls_back_to_the_part(self, blocks):
        b, rep = blocks
        assert val(b["Res-RX_P_602"], "EoL_0", "Pressure_bar") == pytest.approx(0.9)
        assert "measured_from_part" in kinds(rep, "AS_RX_P_602")

    def test_gas_sensor_has_pipe_values_and_reports_the_species(self, blocks):
        b, rep = blocks
        g = b["Res-RX_G_801"]
        assert g["meta"]["plot_labels"] == ["TemperatureIn_C", "PressureIn_bar", "DensityIn_kgm3"]
        assert val(g, "EoL_0", "PressureIn_bar") == pytest.approx(0.9)
        assert "species_unavailable" in kinds(rep, "AS_RX_G_801")

    def test_a_missing_value_is_omitted_not_invented(self, blocks):
        b = blocks[0]["Res-RX_P_601"]
        assert val(b, "EoL_0", "MassFlow_kg/h") == pytest.approx(54.0)
        # Pipe-A has no favr in case 2: mean flow is not computed from favl alone.
        assert val(b, "BoL_100", "MassFlow_kg/h") is None
        assert val(b, "BoL_100", "Pressure_bar") is not None

    def test_populator_labels_land_in_their_signal_field(self, blocks):
        b = blocks[0]["Res-RX_P_601"]
        sigs = {e["signal"] for c in b["cases"].values() for pm in c.values() for e in pm.values()}
        assert {"Pressure_bar", "Temperature_C", "Density_kgm3"} <= sigs
        assert b["meta"].get("unit_issues") is None

    def test_unexpected_database_unit_omits_and_reports(self, tmp_path):
        dat = tmp_path / "Model.dat"
        dat.write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "Model.db"
        build_db(dbp, node_unit_of_pavl=23)              # Pa, not bar
        with gs.open_glx(dbp) as db:
            b, rep = sv.sensor_blocks(db, build_sensor_map(dat), COMPONENTS, source_file="x")
        assert val(b["Res-RX_T_501"], "EoL_0", "Pressure_bar") is None
        assert val(b["Res-RX_T_501"], "EoL_0", "Temperature_C") == 31.0
        assert "unit_unexpected" in kinds(rep, "AS_RX_T_501")

    def test_ambiguous_tail_is_reported_not_guessed(self, tmp_path):
        dat = tmp_path / "A.dat"
        lines = [part(1, "PipeRound", "P"), part(10, "SignalNode", "SN_PT_RX_P_601"),
                 sensconn(11, "1.1", "10.1", "S1", 25, 25),
                 part(12, "SignalNode", "SN_PTZ_RX_P_601"), sensconn(13, "1.1", "12.1", "S2", 25, 25)]
        dat.write_bytes(("\r\n".join(HEADER + lines) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "A.db"
        build_db(dbp)
        with gs.open_glx(dbp) as db:
            b, rep = sv.sensor_blocks(db, build_sensor_map(dat), [comp("AS_RX_P_601", "RX_P_601")],
                                      source_file="x")
        assert b == {} and kinds(rep) == ["ambiguous_match"]

    def test_exact_name_wins_over_the_tail(self, tmp_path):
        dat = tmp_path / "A.dat"
        lines = [part(1, "PipeRound", "Pipe-A"), part(10, "SignalNode", "SN_PT_RX_P_601"),
                 sensconn(11, "1.1", "10.1", "S1", 25, 25),
                 part(12, "SignalNode", "SN_PTZ_RX_P_601"), sensconn(13, "1.1", "12.1", "S2", 25, 25)]
        dat.write_bytes(("\r\n".join(HEADER + lines) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "A.db"
        build_db(dbp)
        with gs.open_glx(dbp) as db:
            b, rep = sv.sensor_blocks(db, build_sensor_map(dat), [comp("PT_RX_P_601", "RX_P_601")],
                                      source_file="x")
        assert list(b) == ["Res-RX_P_601"] and b["Res-RX_P_601"]["meta"]["sensor_node"] == "SN_PT_RX_P_601"

    def test_no_dat_file_still_gives_measured_values_and_reports_the_ends(self, env, tmp_path):
        db, sm, _ = env
        sm.source_file = str(tmp_path / "gone.dat")
        b, rep = sv.sensor_blocks(db, sm, COMPONENTS, source_file="x")
        assert val(b["Res-AX_F_201"], "EoL_0", "MassFlow_kgh") == 360.0
        assert "PressureInlet_bar" not in b["Res-AX_F_201"]["meta"]["plot_labels"]
        assert "secondary_unavailable" in kinds(rep, "AS_AX_F_201")

    def test_reversed_case_flow_picks_the_right_end_for_the_whole_series(self, tmp_path):
        dat = tmp_path / "Model.dat"
        dat.write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
        dbp = tmp_path / "Model.db"
        build_db(dbp, drop_favr_case2=False)
        con = sqlite3.connect(dbp)
        con.execute("update tblcaserlt set value=-30 where partid='Pipe-A' and name='favl' and casenumber=2")
        con.execute("update tblcaserlt set value=-20 where partid='Pipe-A' and name='favr' and casenumber=2")
        con.commit()
        con.close()
        with gs.open_glx(dbp) as db:
            ts, rep = sv.sensor_timeseries(db, build_sensor_map(dat), COMPONENTS)
        assert ts["BoL_100"]["AS_RX_P_601"]["Temperature_C"]["y"] == pytest.approx(
            [302.0 - 273.15, 312.0 - 273.15, 322.0 - 273.15])                  # tavr
        assert ts["EoL_0"]["AS_RX_P_601"]["Temperature_C"]["y"][0] == pytest.approx(300.0 - 273.15)
        assert [r["kind"] for r in rep if r["kind"] == "inlet_is_right_end"
                and r["sensor"] == "AS_RX_P_601"] == ["inlet_is_right_end"]


# ---- time series -------------------------------------------------------
class TestTimeSeries:
    def test_format_and_keys(self, env):
        db, sm, _ = env
        ts, rep = sv.sensor_timeseries(db, sm, COMPONENTS)
        assert sorted(ts) == ["BoL_100", "EoL_0"]
        sig = ts["BoL_100"]["AS_RX_P_601"]["Pressure_bar"]
        assert set(sig) == {"x", "y", "x_unit", "y_unit"}
        assert (sig["x_unit"], sig["y_unit"]) == ("s", "bar")
        assert sig["x"] == [0.0, 0.5, 1.0, 1.5] and sig["y"] == [1.0, 2.0, 3.0, 4.0]

    def test_secondaries_are_the_inlet_end_and_the_mean_flow(self, env):
        db, sm, _ = env
        # Pipe-A flows forward in the case-averaged values (favl 10, favr 20) -> left end
        ts, rep = sv.sensor_timeseries(db, sm, COMPONENTS)
        s = ts["EoL_0"]["AS_RX_P_601"]
        assert s["Temperature_C"]["x"] == [0.0, 1.0, 2.0] and s["Temperature_C"]["y_unit"] == DEGC
        # BoL_100: Pipe-A has no favr, the inlet end is unknown, the series is omitted
        assert "Temperature_C" not in ts["BoL_100"]["AS_RX_P_601"]
        assert "inlet_unknown" in kinds(rep, "AS_RX_P_601")
        assert s["Temperature_C"]["y"] == pytest.approx([300.0 - 273.15, 310.0 - 273.15, 320.0 - 273.15])
        assert s["Density_kgm3"]["y"] == pytest.approx([2.0] * 3)
        assert s["MassFlow_kg/h"]["y"] == pytest.approx([54.0] * 3)
        assert s["MassFlow_kg/h"]["y_unit"] == "kg/h"

    def test_case_mode_filters_like_the_gt_post_extractor(self, env):
        db, sm, _ = env
        assert list(sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="bol100")[0]) == ["BoL_100"]
        assert list(sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="eol")[0]) == ["EoL_0"]
        assert sorted(sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="bol")[0]) == ["BoL_100"]

    def test_flow_sensor_series_and_pressure_drop(self, env):
        db, sm, _ = env
        s = sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="bol100")[0]["BoL_100"]["AS_AX_F_201"]
        assert s["MassFlow_kgh"]["y"] == [360.0, 361.0, 362.0, 363.0]
        assert s["PressureInlet_bar"]["y"] == pytest.approx([1.0, 2.5, 4.0])     # Pipe-A pavr
        assert s["PressureOutlet_bar"]["y"] == pytest.approx([0.5, 1.0, 1.5])    # Pipe-B pavl
        assert s["PressureDrop_bar"]["y"] == pytest.approx([0.5, 1.5, 2.5])

    def test_axis_mismatch_is_omitted_and_reported_once(self, env):
        db, sm, _ = env
        ts, rep = sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="eol")
        f = ts["EoL_0"]["AS_AX_F_201"]
        assert "PressureOutlet_bar" not in f and "PressureDrop_bar" not in f   # Pipe-B pavl is short
        assert "PressureInlet_bar" in f
        bad = [r for r in rep if r["kind"] == "time_axis_mismatch" and r["sensor"] == "AS_AX_F_201"]
        assert len(bad) >= 1

    def test_sensors_without_series_are_absent_not_empty(self, env):
        db, sm, _ = env
        ts, rep = sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="bol100")
        assert "AS_RX_T_502" not in ts["BoL_100"] and "LT_CX_L_301" not in ts["BoL_100"]
        assert "no_value" in kinds(rep, "AS_RX_T_502")

    def test_output_goes_through_the_csv_writer(self, env, tmp_path):
        from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import (
            write_sensor_timeseries_csvs)
        db, sm, _ = env
        ts, _ = sv.sensor_timeseries(db, sm, COMPONENTS, case_mode="bol100")
        out = write_sensor_timeseries_csvs(ts, base_dir=tmp_path / "ts")
        assert out.written > 0 and out.failed == []
