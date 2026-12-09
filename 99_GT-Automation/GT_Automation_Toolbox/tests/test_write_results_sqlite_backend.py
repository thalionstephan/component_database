# -*- coding: utf-8 -*-
"""WP-9 step S4: `run_pipeline(backend="sqlite")` end to end on a tiny GLX, with no GT.

Hermetic: two small GLX files (ZIP holding `<stem>.db` with the real table names) and their
`.dat` files are built in tmp_path; every output path is redirected to tmp_path. No GT-SUITE,
no GTIHOME, no licence: the test unsets GTIHOME and fails if `gtisoft` or the GT-only
extractor modules get imported.
"""
import csv
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import write_results_world as w                                            # noqa: E402
from test_sensor_values import SCHEMA, jarray                              # noqa: E402
from write_results.Pipeline.Results_Extraction import sqlite_pipe_extractor as sp  # noqa: E402

HEADER = ["|* GTSUITE [Version 2026.2]", "| ENCODING: Cp1252(1252)", "SensorConn 1 556 "]
GT_MODULES = ("gtisoft", "gtisoft.core", "gtisoft.core.application",
              "write_results.Pipeline.Results_Extraction.glx_res_pipe_extractor",
              "write_results.Pipeline.Results_Extraction.glx_res_extractor")

PV = ("AS", "AX_PV_201")        # has a connection in the model
PV2 = ("AS", "AX_PV_202")       # has a Res- part but no connection: no geometry
PU = w.PUMP
SENS_P = ("AS", "AX_P_101")     # traced
SENS_F = ("AS", "AX_F_201")     # traced, generic populator
SENS_T = ("AS", "AX_T_999")     # not in the model
COMPONENTS = (PV, PV2, PU, SENS_P, SENS_F, SENS_T)
PIPES = ["PA101", "PB202", "PC303", "PD404"]


# ---- the model (.dat) ----------------------------------------------------
def part(i, tmpl, name):
    return f"{i} 124077031015 {tmpl} obj {name} {{11}} D1=1"


def conn(i, tmpl, frm, to, name, attrs=""):
    return f"{i} 048037004004 {tmpl} def {frm} {to} {name} {{5}} {attrs}"


MODEL = [
    part(1, "PipeRound", "PA101"), part(2, "PipeRound", "Exh-PB202"),
    part(3, "PipeRound", "X-PC303"), part(4, "PipeRound", "Y-PC303"),
    conn(5, "OrificeConn", "1.2", "2.1", "AS_AX_PV_201"),
    part(10, "SignalNode", "SN_PT_AX_P_101"),
    conn(11, "SensorConn", "1.1", "10.1", "S1", "SENSLOC=0.5 unitDef1=25 unitUsr1=25"),
    part(14, "SignalNode", "SN_FT_AX_F_201"),
    conn(15, "SensorConn", "5.1", "14.1", "S3", "SENSLOC=0.5 unitDef1=79 unitUsr1=81"),
]

PIPE_A = {"pavl": (1.0, 25), "pavr": (1.2, 25), "tavl": (300.0, 32), "tavr": (310.0, 32),
          "rhavl": (2.0, 66), "rhavr": (4.0, 66), "favl": (10.0, 80), "favr": (20.0, 80)}
PIPE_B = {"pavl": (0.9, 25), "pavr": (0.8, 25), "tavl": (305.0, 32), "tavr": (306.0, 32),
          "rhavl": (5.0, 66), "rhavr": (6.0, 66), "favl": (30.0, 80), "favr": (40.0, 80)}
ACT_P = (7.5, 8.5, 9.5)          # node actvar (bol100, bol50, eol100); never 999
ACT_F = (360.0, 361.0, 362.0)
PLANTED = 999.0
DIAMETER = {"PA101": (131.7, 120.0), "Exh-PB202": (60.3, 61.0)}   # last case wins


def case_rows(case, idx):
    """The rows of one database case; `idx` picks the world's (BoL_100, BoL_50, EoL_100) value."""
    rows = []
    for pid, vals in (("PA101", PIPE_A), ("Exh-PB202", PIPE_B)):
        rows += [(n, pid, case, u, v) for n, (v, u) in vals.items()]
    for pid, (d_first, d_last) in DIAMETER.items():
        rows.append(("dp_il", pid, case, 3, d_first if case == 1 else d_last))
    rows += [("actvar", "SN_PT_AX_P_101", case, 0, ACT_P[idx]),
             ("actvar", "SN_FT_AX_F_201", case, 0, ACT_F[idx]),
             ("dia1", "AS_AX_PV_201", case, 3, 10.0), ("dia2", "AS_AX_PV_201", case, 3, 20.0)]
    for res, series in (("AX_PV_201", (("TemperatureInlet_C", w.PV_T, 34), ("PressureInlet_bar", w.PV_PIN, 25),
                                       ("PressureOutlet_bar", w.PV_POUT, 25))),
                        ("AX_PV_202", (("TemperatureInlet_C", w.PV_T, 34), ("PressureInlet_bar", w.PV_PIN, 25),
                                       ("PressureOutlet_bar", w.PV_POUT, 25))),
                        ("AX_PU_301", (("TemperatureInlet_C", w.PU_T, 34), ("PressureInlet_bar", w.PU_PIN, 25),
                                       ("PressureOutlet_bar", w.PU_POUT, 25)))):
        for k, (_label, vals, unit) in enumerate(series, 1):
            rows.append((f"userrlt0{k}", f"Res-{res}", case, 0, vals[idx]))
    # A planted Res- part for the traced sensor: its values must never reach a workbook.
    rows.append(("userrlt01", "Res-AX_P_101", case, 0, PLANTED))
    # Pipe table: Res-<pipe> values, one per label, the case index tells which case is last.
    for pipe, base in (("PA101", 10.0), ("PB202", 20.0), ("PC303", 30.0)):
        for k, label_value in enumerate((base + 1, base + 2, base + 3, base + 4, base + 5, base + 6), 1):
            rows.append((f"userrlt0{k}", f"Res-{pipe}", case, 0, label_value + 0.1 * case))
    rows += [("dp_il", "X-PC303", case, 3, 33.7), ("dp_il", "Y-PC303", case, 3, 42.4)]
    return rows


def build_db(path: Path, cases) -> None:
    """`cases`: [(case number, label, index into the (BoL_100, BoL_50, EoL_100) tuples)]."""
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(0, "dup")] + [(n, label) for n, label, _ in cases])
    con.executemany("insert into tblsimulationcase values(1,?)", [(n,) for n, _, _ in cases])
    rows = []
    for number, _label, idx in cases:
        rows += case_rows(number, idx)
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", rows)
    labels = [("Res-AX_P_101", "userrlt01", "Pressure_bar", 25)]
    for res, names in (("AX_PV_201", (("TemperatureInlet_C", 34), ("PressureInlet_bar", 25), ("PressureOutlet_bar", 25))),
                       ("AX_PV_202", (("TemperatureInlet_C", 34), ("PressureInlet_bar", 25), ("PressureOutlet_bar", 25))),
                       ("AX_PU_301", (("TemperatureInlet_C", 34), ("PressureInlet_bar", 25), ("PressureOutlet_bar", 25)))):
        labels += [(f"Res-{res}", f"userrlt0{k}", name, unit) for k, (name, unit) in enumerate(names, 1)]
    pipe_labels = (("Temperature_C", 34), ("Pressure_bar", 25), ("MassFlow_kgh", 81),
                   ("MaxTemperature_C", 34), ("MaxPressure_bar", 25), ("MaxMassFlow_kgh", 81))
    for pipe in ("PA101", "PB202", "PC303"):
        labels += [(f"Res-{pipe}", f"userrlt0{k}", name, unit) for k, (name, unit) in enumerate(pipe_labels, 1)]
    con.executemany("insert into tblgprlt_name_overrides values(?,?,?,?)", labels)
    # time series of the two sensor nodes on one control circuit
    con.execute("insert into tblpartcircuitmapvariable values(1, NULL)")
    con.executemany("insert into tblpartcircuitmappart values(?,?)",
                    [(10, "SN_PT_AX_P_101"), (11, "SN_FT_AX_F_201")])
    ts = []
    for number, _label, idx in cases:
        con.executemany("insert into tblpartcircuitmapparent values(?,?,?,?,NULL)",
                        [(number, 10, 1, 1), (number, 11, 1, 1)])
        con.execute("insert into tblcircuitinfo values(?,?,?,NULL,0,0,0,'')", (number, 1, "CTRL"))
        ts += [("time", "CTRL", number, 0, jarray([0.0, 0.5, 1.0], b"[D")),
               ("actvar", "SN_PT_AX_P_101", number, 0, jarray([ACT_P[idx], ACT_P[idx] + 1, ACT_P[idx] + 2], b"[D")),
               ("actvar", "SN_FT_AX_F_201", number, 0, jarray([ACT_F[idx], ACT_F[idx] + 1, ACT_F[idx] + 2], b"[D"))]
    con.executemany("insert into tbltimerlt(name,partid,casenumber,unitid,vector) values(?,?,?,?,?)", ts)
    con.commit()
    con.close()


def make_glx(folder: Path, stem: str, cases, with_dat=True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    db = folder / f"{stem}.db"
    build_db(db, cases)
    glx = folder / f"{stem}.glx"
    with zipfile.ZipFile(glx, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(db, f"{stem}.db")
        z.writestr("metadata.txt", "x")
    db.unlink()
    if with_dat:
        (folder / f"{stem}.dat").write_bytes(("\r\n".join(HEADER + MODEL) + "\r\n").encode("cp1252"))
    return glx


# ---- the world -----------------------------------------------------------
def write_pid(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Index", "Functional Unit", "Description", "P&ID Component Number",
               "Type", "Media", "Component Position"])
    for i, (unit, pid) in enumerate(COMPONENTS, 1):
        ws.append([i, unit, "generated", pid, "x", "Air Ambient", "NC"])
    wb.save(path)


def write_piping(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name"] + [f"c{i}" for i in range(1, 18)])
    for pipe in PIPES:
        ws.append([pipe] + [None] * 17)
    wb.save(path)


@pytest.fixture
def sq(tmp_path, monkeypatch):
    import write_results.Pipeline.orchestrator as orch
    from toolbox import excel_cache

    monkeypatch.delenv("GTIHOME", raising=False)
    for name in GT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)

    world = w.World()
    world.orch = orch
    world.templates = tmp_path / "templates"
    world.output = tmp_path / "filled"
    world.pipes_out = tmp_path / "pipes"
    world.summary_json = tmp_path / "summary" / "pipeline_summary.json"
    world.time_series = tmp_path / "time_series"
    world.cache = tmp_path / "cache"
    world.pid = tmp_path / "pid.xlsx"
    world.piping = tmp_path / "piping.xlsx"
    w.write_templates(world.templates)
    headers = ["Mass flow [kg/h]", f"Temperature inlet [{w.DEGREE_C}]", "Pressure inlet [barg]",
               "Pressure outlet [barg]", "Pressure drop [bar]", "Density inlet [kg/m3]"]
    w._template(world.templates / "F.xlsx", {**w.GENERAL_COMMON, 9: "Nominal diameter", 11: "Fluid"}, headers)
    write_pid(world.pid)
    write_piping(world.piping)

    for name, value in (("PID_EXCEL", world.pid), ("TEMPLATE_DIR", world.templates),
                        ("PIPING_EXCEL", world.piping), ("OUTPUT_DIR", world.output),
                        ("OUTPUT_PIPES_DIR", world.pipes_out), ("OUTPUT_TIME_SERIES", world.time_series),
                        ("SUMMARY_JSON", world.summary_json),
                        ("FAILED_XLSX", tmp_path / "summary" / "failed.xlsx"),
                        ("DIAG_TXT", tmp_path / "summary" / "diag.txt"),
                        ("GLX_CACHE_DIR", str(world.cache)), ("GLX_CACHE_KEEP", False)):
        monkeypatch.setattr(orch, name, value)
    excel_cache.clear()

    world.bol = make_glx(tmp_path / "glx", "BoL", [(1, "BoL_100", 0), (2, "BoL_50", 1)])
    world.eol = make_glx(tmp_path / "glx", "EoL", [(1, "EoL_100", 2)])
    return world


def run(world, **kw):
    kw.setdefault("glx_bol", str(world.bol))
    kw.setdefault("glx_eol", str(world.eol))
    kw.setdefault("project", "T")
    kw.setdefault("pid_revision", "R1")
    kw.setdefault("pid_number", "P1")
    kw.setdefault("backend", "sqlite")
    return world.orch.run_pipeline(**kw)


def path_of(world, comp):
    return world.output / f"{comp[0]}_{comp[1]}.xlsx"


def summary(world):
    return json.loads(world.summary_json.read_text(encoding="utf-8"))


# ---- tests ---------------------------------------------------------------
class TestComponents:
    def test_runs_without_gt(self, sq):
        run(sq, do_pipes=False)
        assert not any(name in sys.modules for name in GT_MODULES)

    def test_counts_and_partial_outcome(self, sq):
        result = run(sq, do_pipes=False)
        assert result.components.written == 5 and result.components.failed == 1
        assert result.status == "partial"
        assert any("valve geometry not found" in e for e in result.errors)
        assert any("not_in_model" in e for e in result.errors)

    def test_sensor_cells_come_from_the_trace_not_a_res_part(self, sq):
        run(sq, do_pipes=False)
        p = path_of(sq, SENS_P)
        assert w.op_cell(p, "BoL", "100", "Pressure") == pytest.approx(ACT_P[0] - 1.0)
        assert w.op_cell(p, "BoL", "50", "Pressure") == pytest.approx(ACT_P[1] - 1.0)
        assert w.op_cell(p, "EoL", "100", "Pressure") == pytest.approx(ACT_P[2] - 1.0)
        # secondary values are read at the pipe's inlet end (flow >= 0: left end): tavl 300 K
        assert w.op_cell(p, "BoL", "100", "Temperature") == pytest.approx(300.0 - 273.15)
        values = [v for r in openpyxl.load_workbook(p)["OperatingPoints"].iter_rows(min_row=2, values_only=True)
                  for v in r[2:] if isinstance(v, (int, float))]
        assert values and not any(abs(v) > 900 for v in values)

    def test_the_traced_flow_sensor_is_written(self, sq):
        run(sq, do_pipes=False)
        f = path_of(sq, SENS_F)
        assert f.exists()
        assert w.op_cell(f, "BoL", "100", "Mass flow") == pytest.approx(ACT_F[0])

    def test_a_sensor_without_a_block_fails_with_the_reason(self, sq):
        run(sq, do_pipes=False)
        failed = summary(sq)["failed_components"] if "failed_components" in summary(sq) else None
        text = json.dumps(summary(sq))
        assert "AS_AX_T_999" in text and "not_in_model" in text
        assert not path_of(sq, SENS_T).exists()
        assert failed is None or all(f.get("reason") != "population_error" for f in failed)

    def test_valve_geometry_only_with_a_matching_connection(self, sq, monkeypatch):
        seen = {}
        real = sq.orch.populate_templates_from_memory

        def spy(*, data_map, **kw):
            for key, block in data_map.items():
                seen[key] = block["meta"].get("valve") or {}
            return real(data_map=data_map, **kw)
        monkeypatch.setattr(sq.orch, "populate_templates_from_memory", spy)
        run(sq, do_pipes=False)
        assert seen["Res-AX_PV_201"]["upstream_diameter"] == 10.0
        assert seen["Res-AX_PV_201"]["downstream_diameter"] == 20.0
        assert seen["Res-AX_PV_202"] == {}

    def test_summary_carries_sensor_trace_and_valve_not_found(self, sq):
        run(sq, do_pipes=False)
        s = summary(sq)
        assert s["backend"] == "sqlite"
        assert {e["valve"] for e in s["valve_not_found"]} == {"AS_AX_PV_202"}
        assert any(e["kind"] == "not_in_model" and e["sensor"] == "AS_AX_T_999" for e in s["sensor_trace"])
        assert "sensor_map_problems" in s

    def test_eol_and_bol_use_their_own_database(self, sq):
        run(sq, do_pipes=False)
        pu = path_of(sq, PU)
        assert w.op_cell(pu, "EoL", "100", "Temperature") == pytest.approx(w.PU_T[2])
        assert w.op_cell(pu, "BoL", "50", "Temperature") == pytest.approx(w.PU_T[1])

    def test_a_missing_dat_is_a_fatal_error_with_a_clear_message(self, sq):
        sq.bol.with_suffix(".dat").unlink()
        with pytest.raises(FileNotFoundError, match="No .dat next to the GLX"):
            run(sq, do_pipes=False)
        assert not list(sq.cache.rglob("*.db"))      # nothing is left open or unpacked
        assert summary(sq)["status"] == "failed"

    def test_an_unknown_backend_is_a_failed_run(self, sq):
        with pytest.raises(ValueError, match="backend"):
            run(sq, backend="bogus", do_pipes=False)

    def test_the_default_backend_comes_from_the_setting(self, sq, monkeypatch):
        monkeypatch.setattr(sq.orch, "EXTRACTION_BACKEND", "sqlite")
        monkeypatch.delenv("GTIHOME", raising=False)
        result = sq.orch.run_pipeline(glx_bol=str(sq.bol), glx_eol=str(sq.eol), do_pipes=False,
                                      project="T", pid_revision="R", pid_number="P")
        assert result.components.written == 5


class TestLifecycle:
    def test_the_cache_is_deleted_when_keep_is_false(self, sq):
        run(sq, do_pipes=False)
        assert not list(sq.cache.rglob("*.db"))

    def test_the_cache_is_kept_when_keep_is_true(self, sq, monkeypatch):
        monkeypatch.setattr(sq.orch, "GLX_CACHE_KEEP", True)
        run(sq, do_pipes=False)
        assert len(list(sq.cache.rglob("*.db"))) == 2

    def test_databases_are_closed_when_the_run_fails_midway(self, sq, monkeypatch):
        def broken(*a, **k):
            raise RuntimeError("extraction broke")
        monkeypatch.setattr(sq.orch, "run_extraction_sqlite", broken)
        with pytest.raises(RuntimeError, match="extraction broke"):
            run(sq, do_pipes=False)
        assert not list(sq.cache.rglob("*.db"))
        assert summary(sq)["status"] == "failed"

    def test_databases_are_closed_when_the_run_is_cancelled(self, sq):
        from toolbox.progress import OperationCancelled

        def cancel(step, total, msg):
            if "Writing" in msg:
                raise OperationCancelled()
        with pytest.raises(OperationCancelled):
            run(sq, do_pipes=False, progress_callback=cancel)
        assert not list(sq.cache.rglob("*.db"))


class TestPipes:
    def test_pipe_table_values(self, sq):
        run(sq, do_components=False, do_pipes=True)
        ws = openpyxl.load_workbook(sq.pipes_out / "piping_filled.xlsx").active
        rows = {ws.cell(r, 1).value: [ws.cell(r, c).value for c in range(1, 18)] for r in range(2, ws.max_row + 1)}
        a = rows["PA101"]
        # BoL_100 (case 1) read from the pipe part itself: mean flow (10+20)/2 g/s >= 0 -> left end.
        # The planted Res-PA101 values (11.1 ... 16.1) are never read.
        assert a[11] == pytest.approx(300.0 - 273.15) and a[12] == pytest.approx(1.0)
        assert a[13] == pytest.approx(15.0 * 3.6)
        assert a[14] is None and a[15] is None and a[16] is None      # no time traces in this fake
        assert a[5] == pytest.approx(120.0) and a[4] == 125          # last case dp_il; DN by inner diameter (D-RF-2): 120 mm is nearest DN125 (131.7), not DN100 (107.1)
        assert rows["PB202"][5] == pytest.approx(61.0)               # found by its suffix `Exh-PB202`

    def test_ambiguous_and_missing_diameters_are_reported(self, sq):
        result = run(sq, do_components=False, do_pipes=True)
        s = summary(sq)
        assert any("PC303" in n and "end with the name" in n for n in s["pipe_notes"])
        assert any(e.startswith("pipe table:") for e in result.errors)

    def test_extractor_structure_and_map_dn(self, sq):
        import write_results.Pipeline.orchestrator as orch
        from write_results.Pipeline.Results_Extraction.glx_sqlite import open_glx
        with open_glx(sq.bol, sq.cache, True) as db:
            out = sp.extract_pipe_results_sqlite(db=db, pipes=["pa101", "NOPE1"])
        assert set(out) == {"pipes"}
        store = out["pipes"]["pa101"]
        assert set(store) == {"Temperature BoL", "Pressure BoL", "Massflow BoL", "Max Temperature",
                              "Max Pressure", "Max Massflow", "Diameter", "DN"}
        assert store["Temperature BoL"] == pytest.approx(300.0 - 273.15)   # case-insensitive part match
        assert all(v is None for v in out["pipes"]["NOPE1"].values())
        assert sp.map_dn(131.7) == 125 and sp.map_dn(None) is None


class TestTimeSeries:
    def test_csv_for_a_p_and_an_f_sensor(self, sq):
        result = run(sq, do_components=False, do_pipes=False, extract_time_series=True,
                     ts_case_mode="all")
        files = sorted(p.name for p in sq.time_series.rglob("*.csv"))
        assert any("AX_P_101" in f for f in files), files
        assert any("AX_F_201" in f for f in files), files
        p_csv = next(p for p in sq.time_series.rglob("*.csv")
                     if "AX_P_101" in p.name and "BoL_100" in str(p) and "Pressure" in p.name)
        rows = list(csv.reader(p_csv.open(encoding="utf-8")))
        assert len(rows) == 4 and float(rows[1][1]) == pytest.approx(ACT_P[0])
        assert result.time_series.written >= 2
        # the sensor with no data is reported as today
        assert any("AS_AX_T_999" in e and "no time series" in e for e in result.errors)
