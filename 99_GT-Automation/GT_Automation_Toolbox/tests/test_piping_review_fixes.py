"""
Piping creation review fixes: decimal dimensions, per-sensor names, file selection.

Fakes only: no GT-SUITE, no SolidWorks, no Tk window.
"""
import tkinter

import pytest

from piping_creation.core.PipingAutomation import PipingAutomation
from piping_creation.core.automation_core import HeadlessPipingAutomation


class FakePart:
    def __init__(self, name="prev", x=0, y=0):
        self.part_name = name
        self.location_x = x
        self.location_y = y


class Recorder(PipingAutomation):
    """PipingAutomation without GT: records instead of creating parts."""

    def __init__(self, select_file=None):
        if select_file is not None:
            self.select_file = select_file
        self.initialize_variable()
        self.part_list = [FakePart()]
        self.calls = []

    def AddSensor(self, sensor_name, Node_no, pipe_part, port_no, x, y):
        self.calls.append(("sensor", sensor_name, Node_no, port_no))
        return None, None

    def CreateExtSubAss(self, name, Path, X, Y):
        self.calls.append(("extsub", name, Path))
        return FakePart(name)

    def CreateGTC(self, comp_struc, Previous_part, X, Y):
        self.calls.append(("gtc", comp_struc.get("pdm"), comp_struc.get("file_path")))
        return FakePart(comp_struc.get("pdm"))

    def handle_link(self, start_part, end_part):
        self.calls.append(("link",))

    def ValveSignalConnection(self, *a):
        pass


# ---- decimals --------------------------------------------------------------

def test_decimal_dimensions_are_not_truncated():
    assert Recorder().DiameterLength("D=37.2 L=125.5", "P1") == (37.2, 125.5)


def test_integer_and_comma_dimensions_still_work():
    r = Recorder()
    assert r.DiameterLength("D=25 L=450", "P1") == (25.0, 450.0)
    assert r.DiameterLength("D=25,5 L=450,25", "P1") == (25.5, 450.25)


@pytest.mark.parametrize("text", ["D=abc L=10", "D=10 L=", "D=10", "L=10", "", None, "D=1.2.3 L=4"])
def test_malformed_dimension_raises_naming_the_pdm(text):
    with pytest.raises(ValueError, match="PDM '003.020.0001'"):
        Recorder().DiameterLength(text, "003.020.0001")


# ---- sensors ---------------------------------------------------------------

@pytest.mark.parametrize("names", [["PT1", "TT2"], ["PT1", "TT2", "FT3"]])
def test_each_sensor_gets_its_own_name(names):
    r = Recorder()
    pdm = {"pdm": "P", **{f"sensor_{i + 1}": n for i, n in enumerate(names)}}
    r.handle_sensor(pdm)
    assert r.calls == [("sensor", n, 1001 + i, 1 + i) for i, n in enumerate(names)]
    assert (r.Node_no, r.PORT) == (1001 + len(names), 1 + len(names))


def test_empty_sensor_slot_is_skipped():
    r = Recorder()
    r.handle_sensor({"sensor_1": "PT1", "sensor_2": "", "sensor_3": "TT3"})
    assert [c[1] for c in r.calls] == ["PT1", "TT3"]


# ---- file selection --------------------------------------------------------

def test_handle_local_uses_selected_path():
    asked = []
    r = Recorder(select_file=lambda title: asked.append(title) or "C:/x/valve.gtc")
    pdm = {"pdm": "V1", "type": "from_local"}
    r.handle_local(pdm)
    assert asked == ["V1"]
    assert ("extsub", "V1", "C:/x/valve.gtc") in r.calls
    assert pdm["file_path"] == "C:/x/valve.gtc"


def test_handle_local_keeps_existing_path_without_asking():
    r = Recorder(select_file=lambda t: pytest.fail("must not ask"))
    r.handle_local({"pdm": "V1", "file_path": "C:/a.gtsub"})
    assert ("extsub", "V1", "C:/a.gtsub") in r.calls


@pytest.mark.parametrize("handler", ["handle_local", "handle_component"])
def test_cancelled_selection_raises_before_any_part(handler):
    r = Recorder(select_file=lambda title: "")
    with pytest.raises(ValueError, match="PDM 'V9'"):
        getattr(r, handler)({"pdm": "V9", "pnid_name": "XV9"})
    assert r.calls == []
    assert len(r.part_list) == 1


def test_headless_selector_never_creates_tk(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("tk.Tk() was created")
    monkeypatch.setattr(tkinter, "Tk", boom)
    h = HeadlessPipingAutomation.__new__(HeadlessPipingAutomation)
    with pytest.raises(RuntimeError, match="V7.*file_path"):
        h.select_file("V7")
    # through the real code path, with the PipingAutomation methods borrowed via __getattr__
    h.initialize_variable()
    h.part_list = [FakePart()]
    with pytest.raises(RuntimeError, match="V7"):
        h.handle_local({"pdm": "V7"})


def test_headless_accepts_injected_selector():
    h = HeadlessPipingAutomation.__new__(HeadlessPipingAutomation)
    h.select_file = lambda title: "C:/m.gtc"
    assert h._require_file_path({"pdm": "V1"}) == "C:/m.gtc"


def test_orchestrator_hands_the_gui_file_chooser_to_the_automation(monkeypatch):
    """The GUI's main-thread file chooser reaches HeadlessPipingAutomation (review P2)."""
    from piping_creation.core import automation_core, orchestrator

    seen = {}

    class _Auto:
        def __init__(self, port, select_file=None):
            seen["select_file"] = select_file

        def run_headless(self, **kw):
            pass

        def close(self):
            seen["closed"] = True

    monkeypatch.setattr(automation_core, "HeadlessPipingAutomation", _Auto)
    chooser = lambda title: "C:/x.gtc"  # noqa: E731
    orch = orchestrator.PipingOrchestrator(lambda p: "", lambda m: None, select_file_cb=chooser)
    orch.run_automation(25125, "y.yaml", "BO", "s", "t.gtsub", "c.gto", "f.gto", "o.gtsub")
    assert seen == {"select_file": chooser, "closed": True}
