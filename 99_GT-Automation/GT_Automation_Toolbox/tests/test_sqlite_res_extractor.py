# -*- coding: utf-8 -*-
"""Hermetic tests for write_results/Pipeline/Results_Extraction/sqlite_res_extractor.py
(WP-9, S2).

The key test expresses ONE scenario twice: as a fake GT-POST document fed to
`extract_res_results`, and as a hermetic SQLite (real table/column names) fed to
`extract_res_results_sqlite`; the `data` must be equal (the `created` timestamp aside).
Neither side touches GT; the GT side is the fake of tests/glx_fakes.py, so the proof is
for that shape of tree, not for GT-POST itself.
"""
import importlib
import logging
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from glx_fakes import FakeGlxDoc, FakePart, FakeFolder, dataset            # noqa: E402
from write_results.Pipeline.Results_Extraction import glx_sqlite as gs      # noqa: E402
from write_results.Pipeline.Results_Extraction import sqlite_res_extractor as sx  # noqa: E402

DEG = "\u00b0C"

SCHEMA = """
create table tblgpcase(case_number INT, label varchar(255), case_status_id INT, solver_message varchar(255), properties BLOB);
create table tblsimulationcase(simulationid int, casenumber int);
create table tblcaserlt(name varchar(200), partid varchar(200), casenumber int, unitid INTEGER, value float);
create table tblgprlt_name_overrides(part_name varchar(255), rlt_short_name varchar(255), override_rlt_description varchar(255), override_rlt_unitid INT);
"""

UNIT_IDS = {"": 0, "kg/h": 81, "bar": 25, DEG: 34, "Pa": 23, "fraction": 265, "W": 102,
            "kg/m^3": 66, "K": 32, "mm": 3}

CASE_NAMES = ["EoL_0", "BoL_50", "BoL_100"]        # case numbers 1..3

# part -> (long name, "Res part under this id", [(label, unit, {case number: value})])
SCENARIO = {
    "Res-AS_V": ("AS_AX_PV_201", "Res-AS_V", [
        ("MassFlow_kgh", "kg/h", {1: 10.0, 2: 20.0, 3: 30.0}),
        ("PressureInlet_bar", "bar", {1: 1.5, 2: 2.5, 3: 3.5, -1: 9.0, -2: 8.0}),
        ("PressureOutlet_bar", "bar", {1: 1.0, 2: 2.0, 3: 3.0}),
        ("PressureDrop_bar", "bar", {1: 0.5, 2: 0.5, 3: 0.5}),       # second bar signal
        ("TemperatureInlet_C", DEG, {1: 20.0, 2: 21.0, 3: 22.0}),
        ("Density_kgm3", "", {1: 1.1, 2: 1.2, 3: 1.3}),               # no unit: inferred
        ("Opaque_signal", "", {1: 7.0, 3: 9.0}),                      # no param -> ds key
    ]),
    "Res-HX_1": ("AS_AX_HX_101", "Res-HX_1", [
        ("Hot_Inlet_Temperature_C", DEG, {1: 300.0, 3: 310.0}),
        ("Cold_Outlet_Temperature_C", DEG, {1: 40.0, 3: 45.0}),
        ("Hot_Heat_W", "W", {1: 1000.0, 3: 1100.0}),
        ("Cold_Pressure_bar", "bar", {1: 4.0, 3: 4.5}),
        ("Hot_Outlet_Pressure_bar", "bar", {1: 3.9, 3: 4.4}),
        ("Hot_Mixture_H2Og_molefrac", "fraction", {1: 0.2, 3: 0.25, -1: 0.1}),
        ("Cold_Mixture_CO2_molefrac", "fraction", {1: 0.01, 3: 0.02}),
        ("Inlet_Mixture_N2_molefrac", "fraction", {1: 0.7, 3: 0.65}),
    ]),
    "Res-ORD": ("AS_AX_ORD_1", "Res-ORD", [
        # a plain Inlet dataset followed by a Hot species one: the original refreshes
        # `positions` only after non-species datasets, so only ['Inlet'] is recorded.
        ("PressureInlet_bar", "bar", {1: 1.0, 3: 2.0}),
        ("Hot_Mixture_O2_molefrac", "fraction", {1: 0.2, 3: 0.3}),
    ]),
    "Res-MIS": ("AS_AX_MIS_1", "Res-MIS", [
        ("PressureInlet_bar", "Pa", {1: 100000.0, 2: 200000.0, 3: 300000.0}),   # mismatch
        ("TemperatureInlet_C", "K", {1: 300.0, 3: 301.0}),                      # mismatch
        ("MassFlow_kgh", "kg/h", {1: 5.0}),
    ]),
    # not under Res-<short>: found as <long>!Res (external subassembly)
    "Res-SUB": ("AS_AX_SUB_1", "AS_AX_SUB_1!Res", [
        ("PressureInlet_bar", "bar", {1: 6.0, 2: 6.5, 3: 7.0}),
        ("MassFlow_kgh", "kg/h", {1: 60.0, 2: 61.0, 3: 62.0}),
    ]),
}
PARTS = list(SCENARIO) + ["Res-NOPE"]                       # NOPE: in neither form
RES_TO_LONG = {p: v[0] for p, v in SCENARIO.items()}
RES_TO_LONG["Res-NOPE"] = "AS_AX_NOPE_1"
VALVE_LONG = ["AS_AX_PV_201", "AS_AX_SV_999", "AS_AX_CV_300"]   # found / not in the model / found
DIAMETERS = {   # connection name -> (template, {case: dia1}, {case: dia2})
    "AS_AX_PV_201": ("OrificeConn", {1: 10.0, 2: 11.0, 3: 12.0}, {1: 20.0, 2: 21.0, 3: 22.0}),
    "AS_AX_CV_300": ("ValveCheckSimpleConn", {1: 5.0, 2: 5.0, 3: 5.5}, {1: 6.0, 2: 6.0, 3: 6.5}),
}
DAT_TEXT = "\n".join([
    "|* GTSUITE [Version 2026.2.35674]",
    "69356 010067002002 OrificeConn def 69354.1 73878.1 AS_AX_PV_201 {18}",
    "69357 010067002002 ValveCheckSimpleConn def 69354.1 73878.1 AS_AX_CV_300 {18}",
    "69358 010067002002 OrificeConn def 69354.1 73878.1 7 {18}",
    "",
])


# ---------------------------------------------------------------------------
# The scenario as a fake GT-POST document
# ---------------------------------------------------------------------------
class _Group:
    def __init__(self, name, parts):
        self.entity_name = name
        self._parts = list(parts)

    def get_all_parts(self):
        return list(self._parts)

    def get_part(self, name):
        for p in self._parts:
            if p.entity_name == name:
                return p
        raise KeyError(name)


class _Creator(_Group):
    """RLTCreator holding the top-level parts and one group of subassembly parts."""

    def __init__(self, top, grouped):
        super().__init__("RLTCreator", top)
        self._group = _Group("subassemblies", grouped)

    def get_all_groups(self):
        return [self._group]

    def get_group(self, name):
        return self._group


def _gt_dataset(label, unit, series):
    xs = sorted(series)
    return dataset(label, xs, [series[x] for x in xs], unit=unit or "")


def _valve_part(name, d1, d2):
    def ds(parent, series):
        xs = sorted(series)
        return SimpleNamespace(name=parent, parent=SimpleNamespace(entity_name=parent),
                               data=SimpleNamespace(X=xs, Y=[series[x] for x in xs]),
                               y_unit=SimpleNamespace(unit_name="mm"))
    part = FakePart(name, [])
    part._folders = [FakeFolder([ds("Adjacent Upstream Diameter", d1),
                                 ds("Adjacent Downstream Diameter", d2)],
                                entity_name="Cd - Geometry")]
    return part


def gt_doc():
    top, grouped = [], []
    for part_name, (_long, under, datasets) in SCENARIO.items():
        node = FakePart(under, [_gt_dataset(*d) for d in datasets])
        (grouped if "!" in under else top).append(node)
    creator = _Creator(top, grouped)
    orifice = _Group("OrificeConn", [_valve_part("AS_AX_PV_201", *DIAMETERS["AS_AX_PV_201"][1:])])
    check = _Group("CheckValve", [_valve_part("AS_AX_CV_300", *DIAMETERS["AS_AX_CV_300"][1:])])
    doc = FakeGlxDoc(CASE_NAMES, [])
    doc.get_case_rlts = lambda: [creator, orifice, check]
    return doc


# ---------------------------------------------------------------------------
# The scenario as a hermetic SQLite
# ---------------------------------------------------------------------------
def build_db(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("insert into tblgpcase(case_number,label) values(?,?)",
                    [(0, "EoL_0"), (1, "EoL_0"), (2, "BoL_50"), (3, "BoL_100")])
    con.executemany("insert into tblsimulationcase values(1,?)", [(1,), (2,), (3,)])
    rlt, over = [], []
    for _part, (_long, under, datasets) in SCENARIO.items():
        for n, (label, unit, series) in enumerate(datasets, 1):
            short = f"userrlt{n:02d}"
            over.append((under, short, label, UNIT_IDS[unit]))
            rlt += [(short, under, case, 0, val) for case, val in series.items()]
    for name, (_t, d1, d2) in DIAMETERS.items():
        rlt += [("dia1", name, c, 3, v) for c, v in d1.items()]
        rlt += [("dia2", name, c, 3, v) for c, v in d2.items()]
    con.executemany("insert into tblcaserlt values(?,?,?,?,?)", rlt)
    con.executemany("insert into tblgprlt_name_overrides values(?,?,?,?)", over)
    con.commit()
    con.close()
    return path


@pytest.fixture
def extractor(monkeypatch, tmp_path, fake_gtisoft):
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    return importlib.import_module("write_results.Pipeline.Results_Extraction.glx_res_extractor")


@pytest.fixture
def db(tmp_path):
    with gs.open_glx(build_db(tmp_path / "M.db")) as handle:
        yield handle


@pytest.fixture
def dat(tmp_path):
    path = tmp_path / "M.dat"
    path.write_text(DAT_TEXT, encoding="cp1252")
    return path


def _strip(data):
    for blk in data.values():
        blk["meta"].pop("created", None)
        blk["meta"].pop("res_part", None)     # sqlite-only: the real part id
    return data


def _both(extractor, db, dat, parts=PARTS, valves=VALVE_LONG):
    kwargs = dict(parts=parts, valve_parts_long=valves, res_to_long=RES_TO_LONG,
                  source_file="C:/x/M.glx")
    gt = extractor.extract_res_results(doc=gt_doc(), **kwargs)
    sq = sx.extract_res_results_sqlite(db=db, dat_path=dat, **kwargs)
    return gt, sq


# ---------------------------------------------------------------------------
# Equality with the GT-POST path
# ---------------------------------------------------------------------------
class TestEqualToGtPost:

    def test_data_is_equal_on_the_whole_scenario(self, extractor, db, dat):
        gt, sq = _both(extractor, db, dat)
        assert _strip(sq["data"]) == _strip(gt["data"])
        assert sq["parts"] == gt["parts"] and sq["file"] == gt["file"]

    def test_the_scenario_really_exercises_the_features(self, extractor, db, dat):
        gt, _ = _both(extractor, db, dat)
        d = gt["data"]
        assert set(d) == set(SCENARIO)                          # Res-NOPE is missing
        assert d["Res-SUB"]["meta"]["resolved_via"] == "subassembly"
        assert d["Res-AS_V"]["meta"]["resolved_via"] == "top_level"
        assert "SoC-LP" in d["Res-AS_V"]["cases"] and "SoC-HP" in d["Res-AS_V"]["cases"]
        assert set(d["Res-HX_1"]["meta"]["positions"]) >= {"Hot-Inlet", "Cold-Outlet", "Hot", "Cold",
                                                           "Hot-Outlet"}
        assert d["Res-HX_1"]["cases"]["BoL_100"]["species"]["Hot_Mixture"]["H2Og"] == 0.25
        assert d["Res-MIS"]["meta"]["unit_issues"]
        assert d["Res-ORD"]["meta"]["positions"] == ["Inlet"]
        assert d["Res-AS_V"]["meta"]["valve"]["upstream_diameter"] == 12.0

    def test_run_extraction_equals_run_extraction_sqlite(self, extractor, db, dat, monkeypatch):
        from write_results.Pipeline.Results_Extraction import glx_runner
        comps = [SimpleNamespace(name=long, extra={"name_short": p[4:], "raw_type": long.split("_")[2]})
                 for p, long in RES_TO_LONG.items()]
        comps.append(SimpleNamespace(name="AS_AX_PV_201", extra={"name_short": "AS_V", "raw_type": "PV"}))
        gt = glx_runner.run_extraction(gt_doc(), comps, source_file="C:/x/M.glx")
        sq = sx.run_extraction_sqlite(db, comps, source_file="C:/x/M.glx", dat_path=dat)
        assert set(sq) == set(gt) and gt
        assert _strip(sq) == _strip(gt)

    def test_missing_part_is_warned_and_absent(self, extractor, db, dat, caplog):
        with caplog.at_level(logging.WARNING):
            _gt, sq = _both(extractor, db, dat)
        assert "Res-NOPE" not in sq["data"]
        assert any("Res-NOPE" in r.message and "not found" in r.message for r in caplog.records)

    def test_no_dat_means_no_valve_geometry(self, extractor, db):
        sq = sx.extract_res_results_sqlite(db=db, parts=["Res-AS_V"], valve_parts_long=VALVE_LONG,
                                           res_to_long=RES_TO_LONG)
        assert sq["data"]["Res-AS_V"]["meta"]["valve"] == {}

    def test_source_meta_is_plain_strings(self, db, dat):
        sq = sx.extract_res_results_sqlite(db=db, parts=["Res-SUB"], res_to_long=RES_TO_LONG,
                                           source_file="C:/x/M.glx")
        meta = sq["data"]["Res-SUB"]["meta"]
        assert meta["source_file"] == "M.glx" and meta["source_path"] == "C:/x/M.glx"
        assert "fail_position" not in meta and "position_feedback" not in meta


class TestSocLabels:

    def test_soc_numbers_follow_soc_py(self, extractor, db, dat, monkeypatch):
        from write_results.Pipeline import soc
        _gt, sq = _both(extractor, db, dat, parts=["Res-AS_V"])
        assert {"SoC-LP", "SoC-HP"} <= set(sq["data"]["Res-AS_V"]["cases"])
        # undecided assignment: the plain number is kept, on both sides
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        gt, sq = _both(extractor, db, dat, parts=["Res-AS_V"])
        assert "-1" in sq["data"]["Res-AS_V"]["cases"]
        assert _strip(sq["data"]) == _strip(gt["data"])

    @pytest.mark.parametrize("x", [-2, -1, 1, 2, 3, 1.0, 2.4, "3", 99, 0, "abc"])
    def test_map_case_label_equals_the_original(self, x):
        case_map = {1: "EoL_0", 2: "BoL_50", 3: "BoL_100"}
        # the original is a closure inside extract_res_results; its rules are restated
        from write_results.Pipeline import soc
        s = str(x).strip()
        try:
            i = int(round(float(s)))
        except Exception:
            expected = s
        else:
            expected = soc.extraction_label(i) or (case_map[int(s)] if s.isdigit() and int(s) in case_map
                                                   else case_map.get(i, s))
        assert sx.map_case_label(x, case_map) == expected


# ---------------------------------------------------------------------------
# Details
# ---------------------------------------------------------------------------
class TestBuildBlock:

    def _block(self, entries, **kw):
        return sx.build_block("Res-P", "P", entries, source_file=None, resolved_via="top_level", **kw)

    def test_first_signal_keeps_the_quantity_key_and_a_later_one_its_label(self):
        blk = self._block([("Pressure_bar", "bar", {"BoL_100": 2.0}),
                           ("PressureDrop_bar", "bar", {"BoL_100": 0.3})])
        assert list(blk["cases"]["BoL_100"][""]) == ["pressure", "PressureDrop_bar"]
        assert blk["cases"]["BoL_100"][""]["pressure"]["signal"] == "Pressure_bar"

    def test_unit_mismatch_withholds_values_and_records_the_issue(self):
        blk = self._block([("PressureInlet_bar", "Pa", {"BoL_100": 1e5})])
        assert blk["cases"]["BoL_100"]["Inlet"]["pressure"]["value"] is None
        assert blk["meta"]["unit_issues"]

    def test_whitelist_and_blacklist_use_the_label_short_name(self):
        entries = [("Pressure_bar", "bar", {"a": 1.0}), ("MassFlow_kgh", "kg/h", {"a": 2.0})]
        assert list(self._block(entries, whitelist=["massflow"])["cases"]["a"][""]) == ["mass"]
        assert list(self._block(entries, blacklist=["massflow"])["cases"]["a"][""]) == ["pressure"]

    def test_no_entries_gives_an_empty_block(self):
        blk = self._block([])
        assert blk["cases"] == {} and blk["meta"]["plot_labels"] == []

    def test_helper_tables_are_the_originals(self, extractor):
        assert sx._UNIT_SUFFIX_MAP == extractor._UNIT_SUFFIX_MAP
        assert sx.PARAM_BY_UNIT == extractor.PARAM_BY_UNIT
        assert sx._SPECIES_SET == {"H2Og", "CO2", "CO", "O2", "N2", "H2Ol", "MeOHl", "MeOHg", "CH4",
                                   "CoolantWaterGlycol5050", "H2"}


class TestValveConnection:
    ITEMS = {
        "1": ("OrificeConn", "NS_AX_PV_201", "", ""),
        "2": ("OrificeConn", "AS_AX_SV_300%inner", "", ""),
        "3": ("OrificeConn", "AS_AX_SV_301%a", "", ""),
        "4": ("OrificeConn", "AS_AX_SV_301%b", "", ""),
        "5": ("PressureLossConn", "AS_AX_BV_202", "", ""),
        "6": ("ValveCheckSimpleConn", "YS-AX_CV_300", "", ""),
        "7": ("OrificeConn", "AX_PV_2011", "", ""),             # not a whole token
        "8": ("PipeRound", "AX_PV_203", "", ""),                # not a valve template
        "9": ("OrificeConn", "AX_SV_400", "", ""),
        "10": ("OrificeConn", "NS_AX_SV_400", "", ""),          # two candidates
    }

    def test_key_is_tokens_two_to_four(self):
        assert sx.valve_key("RE_RX_PV_101") == "RX_PV_101"
        assert sx.valve_key("PV_101") is None

    def test_whole_token_in_the_last_segment(self):
        assert sx.find_valve_connection("AS_AX_PV_201", self.ITEMS) == ("NS_AX_PV_201", "")
        assert sx.find_valve_connection("AS_AX_CV_300", self.ITEMS) == ("YS-AX_CV_300", "")
        assert sx.find_valve_connection("AS_AX_BV_202", self.ITEMS) == ("AS_AX_BV_202", "")

    def test_external_subassembly_instance(self):
        assert sx.find_valve_connection("AS_AX_SV_300", self.ITEMS) == ("AS_AX_SV_300%inner", "")

    def test_ambiguous_is_withheld_with_a_reason(self):
        part, why = sx.find_valve_connection("AS_AX_SV_400", self.ITEMS)
        assert part is None and why.startswith("ambiguous")
        part, why = sx.find_valve_connection("AS_AX_SV_301", self.ITEMS)
        assert part is None and why.startswith("ambiguous")

    def test_no_connection_and_non_valve_template(self):
        for name in ("AS_AX_PV_999", "AS_AX_PV_203", "AS_AX_PV_20"):
            part, why = sx.find_valve_connection(name, self.ITEMS)
            assert part is None and why.startswith("no connection named")

    def test_valve_data_uses_the_last_case(self, db):
        items = {"1": ("OrificeConn", "NS_AX_PV_201", "", "")}
        db._con.close()
        # the fixture DB holds dia1/dia2 under the part id AS_AX_PV_201
        items = {"1": ("OrificeConn", "AS_AX_PV_201", "", "")}
        gs_db = gs.open_glx(Path(db.db_path))
        nf = []
        data = sx.valve_data_from_db(gs_db, ["AS_AX_PV_201"], items, nf)
        info = data["AS_AX_PV_201"]
        assert (info["upstream_diameter"], info["downstream_diameter"]) == (12.0, 22.0)
        assert info["upstream_diameter_unit"] == "mm" and info["type"] == "orificeconn" and not nf
        gs_db.close()

    def test_connection_without_dia_results_is_not_found(self, tmp_path):
        with gs.open_glx(build_db(tmp_path / "N.db")) as d:
            nf = []
            data = sx.valve_data_from_db(d, ["AS_AX_PV_777"],
                                         {"1": ("OrificeConn", "AS_AX_PV_777", "", "")}, nf)
        assert data == {} and nf[0]["reason"].startswith("no dia1/dia2")


class TestPreciseValveMatching:
    """WP-4 precise matching: a same-type valve without a connection gets nothing."""

    def test_second_valve_of_the_same_type_gets_no_geometry(self, db, dat):
        sq = sx.extract_res_results_sqlite(
            db=db, dat_path=dat, parts=["Res-AS_V", "Res-HX_1"],
            valve_parts_long=["AS_AX_PV_201", "AS_AX_PV_202"],
            res_to_long={"Res-AS_V": "AS_AX_PV_201", "Res-HX_1": "AS_AX_PV_202"})
        assert sq["data"]["Res-AS_V"]["meta"]["valve"]["upstream_diameter"] == 12.0
        assert sq["data"]["Res-HX_1"]["meta"]["valve"] == {}
        assert [v["valve"] for v in sq["valve_not_found"]] == ["AS_AX_PV_202"]
        assert "no connection named AX_PV_202" in sq["valve_not_found"][0]["reason"]


class TestOnlyRealValvesAreLooked(object):

    def test_feedback_and_non_valves_are_not_looked_up_or_reported(self, db, dat):
        def comp(long, raw, typ=None):
            ns = SimpleNamespace(name=long, extra={"name_short": long[3:], "raw_type": raw})
            if typ:
                ns.component_type = typ
            return ns
        comps = [comp("AS_AX_PV_201", "PV", "PV"),      # real valve, found
                 comp("AS_AX_PV_202", "PV", "PV"),      # real valve, no connection
                 comp("AS_AX_OPV_501", "OPV", "O"),     # feedback: contains "PV", is not a valve
                 comp("AS_AX_OPV_502", "OPV"),          # type derived from raw_type
                 comp("AS_AX_PU_301", "PU", "PU")]
        import write_results.Pipeline.Results_Extraction.sqlite_res_extractor as mod
        seen = {}
        real = mod.extract_res_results_sqlite

        def spy(**kw):
            seen.update(kw)
            return real(**kw)
        orig = mod.extract_res_results_sqlite
        mod.extract_res_results_sqlite = spy
        try:
            mod.run_extraction_sqlite(db, comps, dat_path=dat)
        finally:
            mod.extract_res_results_sqlite = orig
        assert seen["valve_parts_long"] == ["AS_AX_PV_201", "AS_AX_PV_202"]
        sq = real(db=db, parts=[], valve_parts_long=seen["valve_parts_long"], dat_path=dat)
        assert [v["valve"] for v in sq["valve_not_found"]] == ["AS_AX_PV_202"]


class TestGtPostUsesTheSharedInterpreter:
    """glx_res_extractor (GT-POST) and the SQLite backend both go through
    result_interpreter.build_block: the same datasets give the same `cases`."""

    def test_the_same_datasets_give_the_same_cases(self, extractor):
        from write_results.Pipeline.Results_Extraction.result_interpreter import build_block

        sets = [
            ("Pressure_bar", [1, 2], [2.0, 2.5], "bar"),
            ("PressureDrop_bar", [1, 2], [0.3, 0.4], "bar"),
            ("Inlet_Mixture_N2_molefrac", [1, 2], [0.7, 0.68], ""),
            ("Outlet_Mixture_N2_molefrac", [1, 2], [0.55, 0.53], ""),
            ("Inlet_Mixture_H2_molefrac", [1, 2], [0.3, 0.32], ""),
            ("Hot-Inlet_Temperature_C", [1, 2], [80.0, 81.0], "°C"),
            ("Mass_kgh", [1, 1], [10.0, 99.0], "kg/h"),   # same case twice: first wins
        ]
        doc = FakeGlxDoc(["BoL_100", "EoL_100"], [FakePart("Res-P1", [
            dataset(lbl, x, y, unit=u) for lbl, x, y, u in sets])])
        glx = extractor.extract_res_results(doc=doc, parts=["Res-P1"])["data"]["Res-P1"]

        cases = ["BoL_100", "EoL_100"]
        entries = []
        for lbl, x, y, u in sets:
            values = {}
            for xi, yi in zip(x, y):
                values.setdefault(cases[xi - 1], yi)
            entries.append((lbl, u, values, lbl.lower().split()[0]))
        shared = build_block("Res-P1", "P1", entries, source_file=None, resolved_via="top_level")

        assert glx["cases"] == shared["cases"]
        assert glx["meta"]["plot_labels"] == shared["meta"]["plot_labels"]
        assert glx["cases"]["BoL_100"]["species"]["Outlet_Mixture"]["N2"] == 0.55
        assert glx["cases"]["BoL_100"]["species"]["Inlet_Mixture"]["H2"] == 0.3
        assert glx["cases"]["BoL_100"][""]["mass"]["value"] == 10.0
