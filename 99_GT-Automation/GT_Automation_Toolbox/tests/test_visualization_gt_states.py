"""
Visualization tab: the GT state list from a GLX (names from the .dat, numbers from `activevent`).

Real Tk on the shared root (`tests/mv_tk.py`); the GT result is a stand-in with the
`GtResult` methods the tab calls, so no GLX is needed. The reader itself is tested in
`test_gt_states.py`.
"""
from types import SimpleNamespace

import pytest

from toolbox.gt_dat import StateTable


@pytest.fixture(scope="module")
def root():
    from mv_tk import get_root
    window = get_root()
    if window is None:
        pytest.skip("Tk cannot start here")
    yield window


class _FakeGt:
    def __init__(self):
        self.problems = []
        self.closed = False
        main = StateTable("Main", "FiniteStateManager", ("Idle", "Heat", "Wait"))
        hyst = StateTable("Hyst", "EventManager", ("Low", "High"))
        self.tables = {"Main-1": main, "Hyst-1": hyst}
        self.calls = []

    def states(self, case, part):
        self.calls.append((case, part))
        t = self.tables[part]
        n = 1 if case == "Case A" else 2
        return [{"Name": t.label(k), "Start Time": float(k), "End Time": float(k + 1),
                 "Duration": 1.0} for k in range(1, n + 1)]

    def close(self):
        self.closed = True


def _machines(confirmed_main=True):
    return [SimpleNamespace(part="Main-1", template="FiniteStateManager", n_states=3,
                            names=("Idle", "Heat", "Wait"), confirmed=confirmed_main),
            SimpleNamespace(part="Hyst-1", template="EventManager", n_states=2,
                            names=("Low", "High"), confirmed=None)]


@pytest.fixture
def tab(root):
    from gui.tabs.visualization_tab import VisualizationTab
    app = SimpleNamespace(ui=SimpleNamespace(post=lambda fn: fn(), call=lambda fn: fn()),
                          is_running=lambda: False, start_run=lambda: None,
                          finish_run=lambda: None, make_reporter=lambda *a: None)
    t = VisualizationTab(root, app)
    yield t
    t.destroy()


def _rows(tab):
    tree = tab._gt_states.tree
    return [tree.set(i, "state") for i in tree.get_children()]


def test_loading_a_glx_lists_the_machines_and_shows_the_main_machine(tab):
    gt = _FakeGt()
    tab._gt_loaded((gt, ["Case A", "Case B"], [], _machines(), []))
    assert list(tab._machine.cget("values")) == ["Main-1 (3 states)", "Hyst-1 (2 states)"]
    assert tab._machine.current() == 0
    assert _rows(tab) == ["1 Idle"]
    assert gt.calls == [("Case A", "Main-1")]


def test_changing_case_or_machine_refreshes_the_states(tab):
    gt = _FakeGt()
    tab._gt_loaded((gt, ["Case A", "Case B"], [], _machines(), []))
    tab._case.current(1)
    tab._refresh_gt_states()
    assert _rows(tab) == ["1 Idle", "2 Heat"]
    tab._machine.current(1)
    tab._refresh_gt_states()
    assert _rows(tab) == ["1 Low", "2 High"]


def test_a_list_that_differs_from_the_run_is_marked(tab):
    tab._gt_loaded((_FakeGt(), ["Case A"], [], _machines(confirmed_main=False), []))
    values = list(tab._machine.cget("values"))
    assert values[0].endswith("names differ from the model that was run")
    assert "differ" not in values[1]          # not checked (None) is not a warning


def test_a_glx_without_state_machines_leaves_the_list_empty(tab):
    tab._gt_loaded((_FakeGt(), ["Case A"], [], [], []))
    assert tab._machine.get() == "" and _rows(tab) == []


def test_selected_states_give_plot_ranges(tab):
    tab._gt_loaded((_FakeGt(), ["Case B"], [], _machines(), []))
    tab._gt_states.toggle("1")
    assert tab._gt_states.ranges() == [("2 Heat (2-3s)", 2.0, 3.0)]
