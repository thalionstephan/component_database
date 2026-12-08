"""
A self-contained Write Results world for end-to-end tests (WP-0).

`build_world()` generates, under a temp folder:
  * a P&ID component list with one valve, one pump and one sensor,
  * a template folder with PV.xlsx, PU.xlsx and P.xlsx laid out like the real
    ones (layouts read from the real templates on 2026-11-02),
  * two fake GLX documents (BoL and EoL) with distinguishable values,
and points the orchestrator's module-level paths at that folder. A fake
`gtisoft` serves the GLX documents by path, so `run_pipeline()` runs for real
from document opening to the summary files and GT cleanup.

The fakes are shaped by reading the extractor and the populators; no real GLX
was opened (see glx_fakes.py).
"""
import sys
import types
from pathlib import Path

import openpyxl

from glx_fakes import FakeGlxDoc, FakePart, dataset
from write_results_families import FAMILIES, family_parts, write_family_templates

DEGREE_C = "°C"
CUBIC = "³"

# (functional unit, P&ID component number): the long name is "<unit>_<pid>".
VALVE = ("AS", "AX_PV_201")
PUMP = ("AS", "AX_PU_301")
SENSOR = ("AS", "AX_P_101")
COMPONENTS = (VALVE, PUMP, SENSOR)

# Added by `with_feedback=True`. A feedback valve resolves to type O and is filled from
# O.xlsx (decision D-WR-2, ruled). OPU has no template: its fate is decision group B,
# still open, so it stays a reported failure.
FEEDBACK = ("AS", "AX_OPV_201")
OPU = ("AS", "AX_OPU_301")

BOL_PATH = "BoL.glx"
EOL_PATH = "EoL.glx"

OP_ROWS = ["SOC-LP", "SOC-HP", "0", "20", "30", "40", "50", "60", "70", "80", "90", "100"]


# ----------------------------------------------------------------------
# Generated templates (layouts as the real PV.xlsx / PU.xlsx / P.xlsx)
# ----------------------------------------------------------------------

def _template(path, general_labels, op_headers):
    wb = openpyxl.Workbook()
    info = wb.active
    info.title = "GeneralInformation"
    info["A1"] = "General Information"
    for row, label in general_labels.items():
        info.cell(row, 1, label)
    ops = wb.create_sheet("OperatingPoints")
    for col, header in enumerate(["System state", "Operating point"] + op_headers, 1):
        ops.cell(1, col, header)
    row = 2
    for state in ("BoL", "EoL"):
        for op in OP_ROWS:
            ops.cell(row, 1, state)
            ops.cell(row, 2, op)
            row += 1
    wb.save(path)


GENERAL_COMMON = {2: "Date of file creation", 3: "Simulation file name", 4: "Project",
                  5: "P&ID Revision", 6: "P&ID Number", 7: "Designation"}


def write_templates(folder, with_feedback=False, with_families=False, with_position_feedback=False):
    folder.mkdir(parents=True, exist_ok=True)
    if with_families:
        write_family_templates(folder)
    if with_feedback:
        _template(folder / "O.xlsx",
                  {**GENERAL_COMMON, 9: "Nominal diameter", 11: "Fluid"},
                  ["Pressure [barg]", f"Temperature [{DEGREE_C}]"])
    _template(folder / "PV.xlsx",
              {**GENERAL_COMMON, 9: "Nominal diameter 1", 14: "Fluid", 15: "Fluid composition",
               # The real PV template has these two rows (12, 13). The Position Feedback one is
               # optional here because a populated row makes every run report an unresolved
               # association (decision D-WR-6), which the outcome-mechanics tests are not about.
               **({12: "Fail position", 13: "Position Feedback"} if with_position_feedback else {})},
              [f"Fluid inlet temperature [{DEGREE_C}]", "Pressure at inlet [barg]",
               "Pressure at outlet [barg]", "Pressure drop [bar]",
               f"Fluid density at inlet [kg/m3]", f"Volume flow [m3/h]"])
    _template(folder / "PU.xlsx",
              {**GENERAL_COMMON, 9: "Fluid", 10: "Fluid inlet min temperature",
               12: "Fluid inlet min pressure"},
              [f"Temperature inlet [{DEGREE_C}]", "Pressure inlet [barg]",
               "Pressure outlet [barg]", "Density inlet [kg/m3]", "Mass flow [kg/h]"])
    _template(folder / "P.xlsx",
              {**GENERAL_COMMON, 9: "Nominal diameter", 11: "Fluid"},
              ["Pressure [barg]", f"Temperature [{DEGREE_C}]", "Density [kg/m3]",
               "Mass flow [kg/h]"])


def write_pid_list(path, with_feedback=False, with_families=False):
    """Header row plus one row per component; the loader reads columns 1, 3, 5, 6."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Index", "Functional Unit", "Description", "P&ID Component Number",
               "Type", "Media", "Component Position"])
    components = (COMPONENTS + ((FEEDBACK, OPU) if with_feedback else ())
                  + (FAMILIES if with_families else ()))
    for index, (unit, pid) in enumerate(components, 1):
        ws.append([index, unit, "generated", pid, "x", "Air Ambient", "NC"])
    wb.save(path)


# ----------------------------------------------------------------------
# Fake GLX documents. Values are absolute bar / degC; X = GT case number.
# ----------------------------------------------------------------------

# Independently specified inputs: (BoL_100, BoL_50, EoL_100)
PV_T, PV_PIN, PV_POUT = (40.0, 35.0, 45.0), (3.0, 2.8, 3.2), (2.5, 2.4, 2.6)
PU_T, PU_PIN, PU_POUT = (20.0, 21.0, 22.0), (2.0, 2.2, 2.4), (6.0, 5.5, 6.5)
P_P, P_T = (4.0, 3.5, 4.5), (60.0, 55.0, 65.0)


def _series(label, values, xs, unit):
    return dataset(label, xs, [values[i] for i in range(len(xs))], unit=unit)


FB_P, FB_T = (2.5, 2.0, 3.0), (30.0, 31.0, 32.0)


def _feedback_parts(xs, pick):
    """Parts for the feedback valve and the OPU, one value per case in `xs`."""
    def series(label, values, unit):
        return dataset(label, xs, [values[i] for i in pick], unit=unit)

    return [FakePart(f"Res-{pid}", [series("Pressure_bar", FB_P, "bar"),
                                    series("Temperature_C", FB_T, "C")])
            for _, pid in (FEEDBACK, OPU)]


def _bol_parts(with_feedback=False, with_families=False):
    xs = [1, 2]
    return (_bol_core(xs) + (_feedback_parts(xs, (0, 1)) if with_feedback else [])
            + (family_parts(xs, (0, 1)) if with_families else []))


def _bol_core(xs):
    return [
        FakePart("Res-AX_PV_201", [
            _series("TemperatureInlet_C", PV_T, xs, "C"),
            _series("PressureInlet_bar", PV_PIN, xs, "bar"),
            _series("PressureOutlet_bar", PV_POUT, xs, "bar"),
        ]),
        FakePart("Res-AX_PU_301", [
            _series("TemperatureInlet_C", PU_T, xs, "C"),
            _series("PressureInlet_bar", PU_PIN, xs, "bar"),
            _series("PressureOutlet_bar", PU_POUT, xs, "bar"),
        ]),
        FakePart("Res-AX_P_101", [
            _series("Pressure_bar", P_P, xs, "bar"),
            _series("Temperature_C", P_T, xs, "C"),
        ]),
    ]


def _eol_parts(with_feedback=False, with_families=False):
    return (_eol_core() + (_feedback_parts([1], (2,)) if with_feedback else [])
            + (family_parts([1], (2,)) if with_families else []))


def _eol_core():
    """EoL values sit at index 2 of each tuple; one case, GT case number 1."""
    def one(label, values, unit):
        return dataset(label, [1], [values[2]], unit=unit)

    return [
        FakePart("Res-AX_PV_201", [one("TemperatureInlet_C", PV_T, "C"),
                                   one("PressureInlet_bar", PV_PIN, "bar"),
                                   one("PressureOutlet_bar", PV_POUT, "bar")]),
        FakePart("Res-AX_PU_301", [one("TemperatureInlet_C", PU_T, "C"),
                                   one("PressureInlet_bar", PU_PIN, "bar"),
                                   one("PressureOutlet_bar", PU_POUT, "bar")]),
        FakePart("Res-AX_P_101", [one("Pressure_bar", P_P, "bar"),
                                  one("Temperature_C", P_T, "C")]),
    ]


class LabelledGlxDoc(FakeGlxDoc):
    def __init__(self, label, case_names, parts):
        super().__init__(case_names, parts)
        self.label = label
        self.closed = False

    def close(self):
        self.closed = True


# ----------------------------------------------------------------------
# Fake GT session
# ----------------------------------------------------------------------

class FakeSession:
    """What the fake `gtisoft` hands to run_pipeline(), and what it recorded."""

    def __init__(self, docs_by_path):
        self.docs_by_path = docs_by_path
        self.opened = []
        self.app_closed = False
        self.documents = _Documents(self)


class _Documents:
    def __init__(self, session):
        self._session = session
        self._open = {}

    def open_document(self, path):
        doc = self._session.docs_by_path[str(path)]
        self._session.opened.append(str(path))
        self._open[str(path)] = doc
        return doc

    def keys(self):
        return list(self._open)

    def __getitem__(self, name):
        return self._open[name]


class _App:
    def __init__(self, session):
        self.documents = session.documents
        self._session = session

    def set_visible(self, flag):
        pass

    def close(self, force=False):
        self._session.app_closed = True


def install_fake_gt(monkeypatch, tmp_path, session):
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    monkeypatch.setattr(sys, "path", list(sys.path))      # the run appends the jar path
    application = types.SimpleNamespace(get_instance=lambda **kw: _App(session))
    for name, attrs in (("gtisoft", {}), ("gtisoft.core", {}),
                        ("gtisoft.core.application", {"Application": application})):
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)


# ----------------------------------------------------------------------
# The world
# ----------------------------------------------------------------------

class World:
    pass


def build_world(tmp_path, monkeypatch, with_feedback=False, with_families=False,
                with_position_feedback=False):
    import write_results.Pipeline.orchestrator as orch

    world = World()
    world.orch = orch
    world.templates = tmp_path / "templates"
    world.output = tmp_path / "filled"
    world.summary_json = tmp_path / "summary" / "pipeline_summary.json"
    world.failed_xlsx = tmp_path / "summary" / "failed_components_summary.xlsx"
    world.diag_txt = tmp_path / "summary" / "diagnostics.txt"
    world.time_series = tmp_path / "time_series"
    world.pid = tmp_path / "pid.xlsx"

    write_templates(world.templates, with_feedback, with_families, with_position_feedback)
    write_pid_list(world.pid, with_feedback, with_families)

    for name, value in (("PID_EXCEL", world.pid), ("TEMPLATE_DIR", world.templates),
                        ("OUTPUT_DIR", world.output), ("SUMMARY_JSON", world.summary_json),
                        ("FAILED_XLSX", world.failed_xlsx), ("DIAG_TXT", world.diag_txt),
                        ("OUTPUT_TIME_SERIES", world.time_series)):
        monkeypatch.setattr(orch, name, value)

    world.bol_doc = LabelledGlxDoc("BoL", ["BoL_100", "BoL_50"],
                                   _bol_parts(with_feedback, with_families))
    world.eol_doc = LabelledGlxDoc("EoL", ["EoL_100"], _eol_parts(with_feedback, with_families))
    world.session = FakeSession({BOL_PATH: world.bol_doc, EOL_PATH: world.eol_doc})
    install_fake_gt(monkeypatch, tmp_path, world.session)

    # The orchestrator caches the workbook reads; never let one test see another's.
    from toolbox import excel_cache
    excel_cache.clear()
    return world


def run(world, **kwargs):
    kwargs.setdefault("glx_bol", BOL_PATH)
    kwargs.setdefault("glx_eol", EOL_PATH)
    kwargs.setdefault("do_pipes", False)
    kwargs.setdefault("backend", "gtpost")      # these worlds fake GT-POST, not the database
    kwargs.setdefault("project", "TestProject")
    kwargs.setdefault("pid_revision", "R1")
    kwargs.setdefault("pid_number", "P1")
    return world.orch.run_pipeline(**kwargs)


# ----------------------------------------------------------------------
# Reading the saved workbooks back
# ----------------------------------------------------------------------

def long_name(component):
    unit, pid = component
    return f"{unit}_{pid}"


def saved_files(world):
    return sorted(p.name for p in world.output.glob("*.xlsx")) if world.output.exists() else []


def op_cell(path, state, op, header_contains):
    """The OperatingPoints cell for (state, op) under the header containing the text."""
    ws = openpyxl.load_workbook(path)["OperatingPoints"]
    col = next(c for c in range(3, ws.max_column + 1)
               if header_contains.lower() in str(ws.cell(1, c).value).lower())
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value == state and str(ws.cell(r, 2).value) == op:
            return ws.cell(r, col).value
    raise LookupError((state, op))


def sheet_values(path, sheet):
    """{(state, op): {header text: value}} for the cells that hold a value; the header
    text is the template's own, exactly as written."""
    ws = openpyxl.load_workbook(path)[sheet]
    headers = {c: ws.cell(1, c).value for c in range(3, ws.max_column + 1)}
    found = {}
    for r in range(2, ws.max_row + 1):
        values = {headers[c]: ws.cell(r, c).value for c in headers
                  if ws.cell(r, c).value is not None}
        if values:
            found[(ws.cell(r, 1).value, str(ws.cell(r, 2).value))] = values
    return found


def sheet_headers(path, sheet):
    ws = openpyxl.load_workbook(path)[sheet]
    return [ws.cell(1, c).value for c in range(1, ws.max_column + 1)]


def general_information(path):
    """{label: (value in column B, text in column C)} for every labelled row."""
    ws = openpyxl.load_workbook(path)["GeneralInformation"]
    return {ws.cell(r, 1).value: (ws.cell(r, 2).value, ws.cell(r, 3).value)
            for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value is not None}


# ----------------------------------------------------------------------
# Shared by the four-family test modules
# ----------------------------------------------------------------------

# (state, operating point) -> index into the (BoL_100, BoL_50, EoL_100) input tuples
PLACEMENT = {("BoL", "100"): 0, ("BoL", "50"): 1, ("EoL", "100"): 2}

DISPATCH_NAMES = ("populate_heater", "populate_compressor", "populate_he", "populate_reactor",
                  "populate_pump", "populate_valve", "populate_sensor",
                  "populate_simple_component")


def install_dispatch_spies(monkeypatch):
    """Record, per populator, the long names of the components the dispatch hands it;
    the real populator still runs."""
    import write_results.Pipeline.Population.template_populator as tp

    seen = {}
    for name in DISPATCH_NAMES:
        def wrap(*args, _real=getattr(tp, name), _name=name, **kwargs):
            seen.setdefault(_name, []).append(kwargs["component_obj"]["meta"]["component_long"])
            return _real(*args, **kwargs)
        monkeypatch.setattr(tp, name, wrap)
    return seen


def run_families_world(tmp_path_factory):
    """Generator for a module-scoped fixture: one run over the four-family world."""
    import pytest

    monkeypatch = pytest.MonkeyPatch()
    world = build_world(tmp_path_factory.mktemp("families"), monkeypatch, with_families=True)
    seen = install_dispatch_spies(monkeypatch)
    world.result = run(world)
    world.dispatched = seen
    try:
        yield world
    finally:
        monkeypatch.undo()


def path_of(world, component):
    return world.output / f"{long_name(component)}.xlsx"


def assert_column(world, component, sheet, header, expected):
    """The header's column holds `expected[i]` at each of the three placed cases."""
    import pytest

    found = sheet_values(path_of(world, component), sheet)
    for key, index in PLACEMENT.items():
        actual = found.get(key, {}).get(header)
        assert actual == pytest.approx(expected[index]), (
            f"{long_name(component)} {sheet} {key} '{header}': {actual!r}, expected {expected[index]}")


def assert_only_the_three_cases(world, component, sheet):
    """Nothing is written at an operating point the run has no case for."""
    found = sheet_values(path_of(world, component), sheet)
    assert set(found) <= set(PLACEMENT), sorted(set(found) - set(PLACEMENT))
