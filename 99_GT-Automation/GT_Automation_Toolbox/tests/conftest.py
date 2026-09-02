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
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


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
        self.parameters = {"Lift": [None]}


class FakeDoc:
    def __init__(self, parts=()):
        self.parts = FakeParts(parts)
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


@pytest.fixture(scope="session")
def mapping_xlsx(tmp_path_factory):
    """
    Generate a minimal VariableMapping.xlsx.

    Rows mirror the real MappingValve sheet — including `NormallyOpenClose`
    having an EMPTY 'Short Name in GT', which is the whole reason
    call_variable_mapping() can never resolve it and why
    resolve_normally_open_close() reads the Excel cell directly instead.
    """
    path = tmp_path_factory.mktemp("mapping") / "VariableMapping.xlsx"
    pd.DataFrame(
        [
            ("ValveOpeningTime", "Opening Time", "INPUT1"),
            ("ValveClosingTime", "Closing Time", "INPUT2"),
            ("ValveLiftGain", "Max. valve lift", "GAIN"),
            ("ValveAngle", "Max. valve angle", "THRANG"),
            ("NormallyOpenClose", "Normally Open/Close", None),
        ],
        columns=[
            "Variable in Python Script",
            "Variable Name in Excel Data",
            "Short Name in GT",
        ],
    ).to_excel(path, sheet_name="MappingValve", index=False)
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

    def _make(short_name, rows):
        return ProcessingContext(
            df=build_supplier_df(rows),
            mapping_path=mapping_xlsx,
            short_name=short_name,
            units=units,
        )

    return _make


@pytest.fixture
def ccc(units):
    """
    The component_creation_core module with its GT globals neutralised.

    Restores whatever it touched afterwards so tests can't leak state into
    each other via the module-level globals this codebase relies on.
    """
    import component_creation.core.component_creation_core as module

    saved = {
        name: getattr(module, name, None)
        for name in ("doc_gtc", "doc_gtm", "UNITS", "supplier_name",
                     "component_type_folder", "root")
    }
    module.UNITS = units
    try:
        yield module
    finally:
        for name, value in saved.items():
            setattr(module, name, value)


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
