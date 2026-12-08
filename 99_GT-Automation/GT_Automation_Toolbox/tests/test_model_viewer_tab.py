"""Model Viewer tab and the `python -m model_viewer` launcher.

Real Tk root (withdrawn); skipped where Tk cannot start. Windows are never looked at.
"""
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from mv_tk import get_root

from toolbox.progress import UiQueue

TB = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def root():
    window = get_root()
    if window is None:
        pytest.skip("Tk cannot start here")
    return window


def pump(root, until, timeout=5.0):
    deadline = time.time() + timeout
    while not until() and time.time() < deadline:
        root.update()
        time.sleep(0.005)
    return until()


@pytest.fixture
def models(tmp_path):
    a = tmp_path / "blower" / "2032"
    b = tmp_path / "valves"
    a.mkdir(parents=True)
    b.mkdir()
    for folder, stem in ((a, "2032"), (b, "PV_2221")):
        (folder / f"{stem}.dat").write_text("x")
        (folder / f"{stem}.glx").write_bytes(b"\0" * 1048576)
    return tmp_path


@pytest.fixture
def tab(root, models):
    from gui.tabs.model_viewer_tab import ModelViewerTab
    ui = UiQueue(root, interval_ms=10)
    ui.start()
    app = SimpleNamespace(
        ui=ui,
        _settings=SimpleNamespace(root_dir=str(models), glx_cache_dir="C:/cache",
                                  glx_cache_keep=False))
    t = ModelViewerTab(root, app)
    yield t
    t.destroy()


def _scan(root, tab):
    tab._scan()
    assert pump(root, lambda: not tab._scanning)


def rows(tab):
    return [tab._tree.item(i, "values") for i in tab._tree.get_children()]


def test_root_entry_prefilled_and_no_automatic_scan(tab, models):
    assert tab._root_var.get() == str(models)
    assert rows(tab) == []


def test_scan_fills_tree(root, tab):
    _scan(root, tab)
    got = rows(tab)
    assert [(r[0], r[1]) for r in got] == [
        ("2032.dat", str(Path("blower") / "2032")),
        ("PV_2221.dat", "valves"),
    ]
    assert all(r[3] == "1.0" for r in got)
    assert all(len(r[2]) == 16 and r[2][4] == "-" and r[2][13] == ":" for r in got)
    assert tab._count_var.get() == "2 models"


def test_filter_is_live_and_case_insensitive(root, tab):
    _scan(root, tab)
    tab._filter_var.set("VALVES")
    assert [r[0] for r in rows(tab)] == ["PV_2221.dat"]
    assert tab._count_var.get() == "1 model"
    tab._filter_var.set("")
    assert len(rows(tab)) == 2


def test_open_selected_passes_dat_glx_and_cache_settings(root, tab, models, monkeypatch):
    from gui.tabs import model_viewer_tab
    calls = []
    monkeypatch.setattr(model_viewer_tab, "_open_viewer",
                        lambda *a, **k: calls.append((a, k)))
    _scan(root, tab)
    first = tab._tree.get_children()[0]
    tab._tree.selection_set(first)
    tab._open_selected()
    (args, kwargs), = calls
    assert args[0] is tab
    assert args[1] == models / "blower" / "2032" / "2032.dat"
    assert args[2] == models / "blower" / "2032" / "2032.glx"
    assert kwargs == {"cache_dir": "C:/cache", "keep": False}


def test_viewer_failure_is_a_message_not_a_crash(root, tab, monkeypatch):
    from gui.tabs import model_viewer_tab
    shown = []
    monkeypatch.setattr(model_viewer_tab, "_open_viewer",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(model_viewer_tab.messagebox, "showerror",
                        lambda title, text: shown.append(text))
    tab._launch(Path("a.dat"), None)
    assert shown and "boom" in shown[0]


def test_scan_of_missing_folder_shows_error(tab, monkeypatch, tmp_path):
    from gui.tabs import model_viewer_tab
    shown = []
    monkeypatch.setattr(model_viewer_tab.messagebox, "showerror",
                        lambda title, text: shown.append(text))
    tab._root_var.set(str(tmp_path / "nope"))
    tab._scan()
    assert shown and not tab._scanning


class TestResolvePair:

    def test_glx_finds_dat(self, models):
        from gui.tabs.model_viewer_tab import resolve_pair
        d = models / "valves"
        assert resolve_pair(d / "PV_2221.glx") == (d / "PV_2221.dat", d / "PV_2221.glx")

    def test_dat_finds_glx(self, models):
        from gui.tabs.model_viewer_tab import resolve_pair
        d = models / "valves"
        assert resolve_pair(d / "PV_2221.dat") == (d / "PV_2221.dat", d / "PV_2221.glx")

    def test_dat_without_glx_gives_none(self, tmp_path):
        from gui.tabs.model_viewer_tab import resolve_pair
        (tmp_path / "m.dat").write_text("x")
        assert resolve_pair(tmp_path / "m.dat") == (tmp_path / "m.dat", None)

    def test_glx_without_dat_is_an_error(self, tmp_path):
        from gui.tabs.model_viewer_tab import resolve_pair
        (tmp_path / "m.glx").write_bytes(b"")
        with pytest.raises(FileNotFoundError):
            resolve_pair(tmp_path / "m.glx")

    def test_other_suffix_is_an_error(self, tmp_path):
        from gui.tabs.model_viewer_tab import resolve_pair
        with pytest.raises(ValueError):
            resolve_pair(tmp_path / "m.txt")


def test_open_file_reports_missing_dat(tab, monkeypatch, tmp_path):
    from gui.tabs import model_viewer_tab
    shown = []
    (tmp_path / "m.glx").write_bytes(b"")
    monkeypatch.setattr(model_viewer_tab.filedialog, "askopenfilename",
                        lambda **k: str(tmp_path / "m.glx"))
    monkeypatch.setattr(model_viewer_tab.messagebox, "showerror",
                        lambda title, text: shown.append(text))
    tab._open_file()
    assert shown and "No .dat" in shown[0]


def test_launcher_help_exits_zero():
    r = subprocess.run([sys.executable, "-m", "model_viewer", "--help"], cwd=TB,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "--cache-dir" in r.stdout and "--no-keep" in r.stdout
