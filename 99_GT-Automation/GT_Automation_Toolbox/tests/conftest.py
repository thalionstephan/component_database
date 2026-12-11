"""
Shared fixtures for the GT Automation Toolbox test suite.

These tests are deliberately **hermetic**: no GT-SUITE, no SolidWorks, no
license seat, no network. GT-SUITE documents/parts and the `gtisoft` gateway
are replaced by the fakes below, and the variable-mapping workbook is
generated on the fly. That keeps the suite runnable on any machine (incl. CI)
and means it exercises our logic rather than GT-SUITE's.

What that also means: passing these tests does NOT prove a generated .gtc/.gtm
opens correctly in GT-SUITE. Anything that depends on real GT-SUITE behaviour
still needs a manual run — see tests/README.md.
"""
import gc
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


_TK_MARKERS = ("tkinter", "mv_tk", "gui.", "gui import")
_tk_modules = {}


def _module_uses_tk(module) -> bool:
    path = getattr(module, "__file__", None)
    if path not in _tk_modules:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except (OSError, TypeError):
            text = ""
        _tk_modules[path] = any(m in text for m in _TK_MARKERS)
    return _tk_modules[path]


@pytest.fixture(autouse=True)
def _no_gt_session_between_tests():
    """The GUI-wide GT session cache is module state; no test may inherit another's."""
    from component_creation.core import component_creation_core as core
    core._gt_session._clear()
    yield
    core._gt_session._clear()


@pytest.fixture(autouse=True)
def _collect_tk_garbage_on_main_thread(request):
    """Free destroyed Tk widgets, variables and images here, on the main thread.

    They sit in reference cycles until the cyclic collector runs. If it first runs on a
    worker thread (the model viewer's results loader, a TaskRunner job), their `__del__`
    calls Tcl from that thread: "main thread is not in main loop", a stuck worker, and
    later `Tk()` roots that cannot start. Only test modules that use Tk pay for it.
    """
    yield
    if "tkinter" in sys.modules and _module_uses_tk(request.module):
        gc.collect()


# ----------------------------------------------------------------------
# Fake GT-SUITE attribute / part / document model
# ----------------------------------------------------------------------

class FakeAttribute:
    """Stands in for part.attribute_values['KEY']."""

    def __init__(self, store, key):
        self._store = store
        self._key = key

    def set_value(self, value, unit=None):
        self._store[self._key] = (value, unit)

    def get_value(self):
        entry = self._store.get(self._key)
        return entry[0] if entry else None


class FakeAttributeValues:
    """
    Stands in for part.attribute_values.

    Records every write so tests can assert on exactly what would have been
    pushed into GT-SUITE. `written` maps key -> (value, unit).
    """

    def __init__(self, initial=None):
        self.written = dict(initial or {})
        self.copy_calls = []

    def __getitem__(self, key):
        return FakeAttribute(self.written, key)

    def __contains__(self, key):
        return key in self.written

    def copy_values(self, attributes, units):
        # Mirrors the real API: bulk-apply a {gt_key: [value]} / {gt_key: unit} pair.
        self.copy_calls.append((dict(attributes), dict(units)))
        for key, value in attributes.items():
            self.written[key] = (value, units.get(key))


class FakeObject:
    """
    Stands in for an entry of `doc.objects` — an `XYTable`, a
    `FlowCoefficient`, a `FlowPDropTableRef`. Objects live in the document's
    object library rather than on the flow path, so they are addressed by
    (type, name) instead of by part name.
    """

    def __init__(self, object_type, name, attributes=None):
        self.object_type = object_type
        # GT exposes this as a settable `object_name` property, and renaming
        # through it is how a component's Cd table gets its PDM-unique name.
        self.object_name = name
        self.attribute_values = FakeAttributeValues(attributes)

    @property
    def name(self):
        """Back-compat alias for tests that predate the rename support."""
        return self.object_name


class FakeObjects:
    """
    Stands in for `doc.objects`.

    Every lookup is recorded — misses included — because for some components
    *which* object the code reaches for is the behaviour under test (a hand
    valve must go to the XYTable and never to a FlowPDropTableRef).
    """

    def __init__(self, objects):
        # A list, not a dict keyed by name: GT resolves an object by its
        # CURRENT name, so a rename has to move it for lookups too.
        self._objects = list(objects)
        self.lookups = []

    def get_object(self, object_type, name):
        self.lookups.append((object_type, name))
        for obj in self._objects:
            if obj.object_type == object_type and obj.object_name == name:
                return obj
        return None

    def keys(self):
        # Mirrors the real API, which yields
        # {'template_name': ..., 'object_name': ...} dicts.
        return [{"template_name": o.object_type, "object_name": o.object_name}
                for o in self._objects]


class FakePart:
    def __init__(self, part_name, object_name, attributes=None):
        self.part_name = part_name
        self.object_name = object_name
        self.attribute_values = FakeAttributeValues(attributes)
        self.plots = {}


class FakeParts:
    def __init__(self, parts):
        self._parts = {p.part_name: p for p in parts}

    def get_part(self, name):
        return self._parts.get(name)

    def __iter__(self):
        # The real API iterates part names.
        return iter(list(self._parts.keys()))


class FakeCaseSetup:
    def __init__(self):
        self.parameters = {"Lift": [None], "TimeConstant": [None]}


class FakeDoc:
    def __init__(self, parts=(), objects=()):
        self.parts = FakeParts(parts)
        self.objects = FakeObjects(objects)
        self.case_setup = FakeCaseSetup()
        self.closed = False

    def close(self):
        self.closed = True


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

@pytest.fixture(scope="session")
def units():
    """Minimal stand-in for app.gtt.units (a name -> unit-object mapping)."""
    return {"No Unit": "<nounit>", "s": "<s>", "mm": "<mm>", "L": "<L>"}


MAPPING_COLUMNS = [
    "Variable in Python Script",
    "Variable Name in Excel Data",
    "Short Name in GT",
]

# Mirrors the real MappingValve sheet — including `NormallyOpenClose` having an
# EMPTY 'Short Name in GT', which is why resolve_normally_open_close() reads the
# Excel cell directly instead of going through call_variable_mapping().
MAPPING_VALVE_ROWS = [
    ("ValveOpeningTime", "Opening Time", "INPUT1"),
    ("ValveClosingTime", "Closing Time", "INPUT2"),
    ("ValveLiftGain", "Max. valve lift", "GAIN"),
    ("ValveAngle", "Max. valve angle", "THRANG"),
    ("BallValveReferenceDia", "Reference Diameter", "DIA"),
    # Two Excel labels for ONE GT key: a lift valve's Cd table is indexed by
    # lift, a ball valve's by angle, and the sheets are labelled accordingly.
    # Mirrors the real MappingValve row (2026-09).
    ("ValveAngleCoefficient",
     "Valve Lift,Valve angle,Forward CD,Reverse CD",
     "THETA,THETA,CD11,CD22"),
    ("NormallyOpenClose", "Normally Open/Close", None),
]

# Mirrors the real MappingH sheet verbatim. Note `ValveFlowRate`: one python
# variable, two comma-separated Excel columns, two comma-separated GT keys —
# that pairing is what turns the supplier's lift/Kv block into USER1/USER2.
MAPPING_H_ROWS = [
    ("ValveFlowRate", "Valve lift in fraction, Kv", "USER1,USER2"),
    ("PipeDia", "Nennweite", "D1"),
    ("ValveReferenceDia", "Reference Diameter", "VREFDIA"),
]


# Mirrors the real MappingFilter sheet. `ValveFlowRate` lists three Excel
# labels against two GT keys: a filter sheet spells the Kv column "KV", a
# hand-valve sheet "Kv", and whichever is present fills USER2 (2026-09).
MAPPING_FILTER_ROWS = [
    ("FlowRateFilter", "Volume Flow,Pressure Drop", "FLOWF_VFR, DPRP"),
    ("PipeDia", "Nennweite", "D1"),
    ("PipeInletDia", "Reference Diameter", "D1"),
    ("PipeOutletDia", "Reference Diameter", "D1"),
    ("ValveFlowRate", "Valve lift in fraction,KV,Kv", "USER1,USER2,USER2"),
    ("ValveReferenceDia", "Reference Diameter", "VREFDIA"),
]


@pytest.fixture(scope="session")
def mapping_xlsx(tmp_path_factory):
    """
    Generate a minimal VariableMapping.xlsx with the sheets the tests need.

    Both sheets are present in one workbook, as in the real file, so a test can
    prove that `short_name` picks the right one rather than there being only a
    single sheet to find.
    """
    path = tmp_path_factory.mktemp("mapping") / "VariableMapping.xlsx"
    with pd.ExcelWriter(path) as writer:
        for sheet, rows in (("MappingValve", MAPPING_VALVE_ROWS),
                            ("MappingH", MAPPING_H_ROWS),
                            ("MappingFilter", MAPPING_FILTER_ROWS)):
            pd.DataFrame(rows, columns=MAPPING_COLUMNS).to_excel(
                writer, sheet_name=sheet, index=False)
    return str(path)


def build_supplier_df(rows):
    """
    Build a DataFrame shaped like a supplier PDM sheet: label in col 0,
    value in col 1, unit in col 2. `rows` is a list of (label, value, unit).
    """
    return pd.DataFrame([[label, value, unit] for label, value, unit in rows])


@pytest.fixture
def make_ctx(mapping_xlsx, units):
    """Factory for a ProcessingContext over a synthetic supplier sheet."""
    from component_creation.core.component_creation_core import ProcessingContext
    from component_creation.core.run_context import RunContext

    def _make(short_name, rows):
        return ProcessingContext(
            df=build_supplier_df(rows),
            mapping_path=mapping_xlsx,
            short_name=short_name,
            units=units,
            run=RunContext(units=units),
        )

    return _make


@pytest.fixture
def ccc(units):
    """
    The component_creation_core module. Run state is no longer module-level:
    tests build a RunContext (the ctx factories do it for them) and pass it.
    """
    import component_creation.core.component_creation_core as module

    yield module


@pytest.fixture
def fake_gtisoft():
    """
    Install a fake `gtisoft.core.application` so backends that do
    `from gtisoft.core.application import Application` work without GT-SUITE.

    Yields a list that records session/document lifecycle events, so tests can
    assert the session was actually torn down.
    """
    events = []

    class FakeDocument:
        def __init__(self, name):
            self.name = name

        def save_as(self, path):
            if FakeApplication.fail_save:
                raise RuntimeError("simulated save_as failure")
            events.append(f"saved:{self.name}")

        def close(self):
            events.append(f"doc_closed:{self.name}")

    class FakeDocuments(dict):
        def open_document(self, path, *args, **kwargs):
            doc = FakeDocument(Path(path).name)
            self[doc.name] = doc
            return doc

    class FakeApplication:
        fail_save = False

        def __init__(self):
            self.documents = FakeDocuments()

        def close(self, force=False):
            events.append(f"app_closed:force={force}")

        @staticmethod
        def get_instance(*args, **kwargs):
            return FakeApplication()

    saved_modules = {
        name: sys.modules.get(name)
        for name in ("gtisoft", "gtisoft.core", "gtisoft.core.application")
    }

    app_module = types.ModuleType("gtisoft.core.application")
    app_module.Application = FakeApplication
    sys.modules["gtisoft"] = types.ModuleType("gtisoft")
    sys.modules["gtisoft.core"] = types.ModuleType("gtisoft.core")
    sys.modules["gtisoft.core.application"] = app_module

    FakeApplication.fail_save = False
    try:
        yield events, FakeApplication
    finally:
        for name, module in saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
