"""
gui/runner.TaskRunner, UiQueue.call and the shared style helpers (WP-R1).

A real Tk root (withdrawn) with real threads: the point is that the worker never
calls Tk and that done / cancelled / failed run on the main thread. Message boxes
are replaced by recorders. Skips where Tk cannot start.

    pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import gc
import threading
import time
from types import SimpleNamespace

import pytest

from toolbox.progress import OperationCancelled, ProgressReporter, UiQueue


@pytest.fixture(scope="module")
def root():
    # The process-wide shared root (tests/mv_tk.py): creating and destroying a Tk() per
    # module makes a later Tk() in the same process fail at random.
    from mv_tk import get_root
    window = get_root()
    if window is None:
        pytest.skip("Tk cannot start here")
    yield window


def pump(root, until, timeout=5.0):
    deadline = time.time() + timeout
    while not until() and time.time() < deadline:
        root.update()
        time.sleep(0.005)
    return until()


@pytest.fixture
def env(root, monkeypatch):
    from tkinter import ttk
    from gui import runner

    ui = UiQueue(root, interval_ms=10)
    ui.start()
    state = {"running": False, "cancel": [False]}
    app = SimpleNamespace(
        ui=ui,
        is_running=lambda: state["running"],
        start_run=lambda: state.update(running=True, cancel=[False]),
        finish_run=lambda: state.update(running=False),
        cancel=lambda: state["cancel"].__setitem__(0, True),
    )
    app.make_reporter = lambda bar, label: ProgressReporter(bar, label, state["cancel"], root, ui_queue=ui)
    boxes = []
    for name in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(runner.messagebox, name,
                            lambda title, text, _n=name: boxes.append((_n, title, text, threading.current_thread())))
    bar, label, button = ttk.Progressbar(root), ttk.Label(root), ttk.Button(root)
    tr = runner.TaskRunner(app, bar, label, button, name="Generation")
    yield SimpleNamespace(tr=tr, app=app, state=state, boxes=boxes, label=label, button=button)
    for w in (bar, label, button):
        w.destroy()
    gc.collect()      # destroyed widgets are cyclic; free them here, on the main thread


class TestTaskRunner:
    def test_success_runs_done_on_the_main_thread_and_releases_the_run(self, root, env):
        seen = {}

        def work(reporter):
            seen["worker"] = threading.current_thread()
            reporter.update(1, 2, "half")
            return 42

        assert env.tr.launch(work, lambda r: seen.update(result=r, done_thread=threading.current_thread()))
        assert str(env.button.cget("state")) == "disabled"
        assert pump(root, lambda: "result" in seen)
        assert seen["result"] == 42
        assert seen["worker"] is not threading.main_thread()
        assert seen["done_thread"] is threading.main_thread()
        assert str(env.button.cget("state")) == "normal"
        assert env.state["running"] is False

    def test_failure_is_reported_on_the_main_thread_with_the_error_text(self, root, env):
        def work(reporter):
            raise ValueError("bad mapping file")

        env.tr.launch(work)
        assert pump(root, lambda: env.boxes)
        kind, title, text, thread = env.boxes[0]
        assert (kind, text) == ("showerror", "bad mapping file")
        assert thread is threading.main_thread()
        assert env.label.cget("text") == "Failed"
        assert env.state["running"] is False

    def test_cancel_shows_cancelled_not_an_error(self, root, env):
        go = threading.Event()

        def work(reporter):
            go.wait(2)
            reporter.update(1, 2, "next")      # raises: cancelled
            return "never"

        env.tr.launch(work)
        env.app.cancel()
        go.set()
        assert pump(root, lambda: env.boxes)
        assert env.boxes[0][:3] == ("showinfo", "Cancelled", "Generation cancelled by user.")
        assert env.label.cget("text") == "Cancelled"

    def test_custom_cancel_and_error_handlers_replace_the_default_boxes(self, root, env):
        got = []
        env.tr.launch(lambda r: (_ for _ in ()).throw(OperationCancelled("x")),
                      on_cancelled=lambda e: got.append(("c", str(e))))
        assert pump(root, lambda: got)
        env.tr.launch(lambda r: 1 / 0, on_error=lambda e: got.append(("e", type(e).__name__)))
        assert pump(root, lambda: len(got) == 2)
        assert got == [("c", "x"), ("e", "ZeroDivisionError")]
        assert env.boxes == []

    def test_a_second_launch_while_running_is_refused_with_a_warning(self, root, env):
        hold = threading.Event()
        assert env.tr.launch(lambda r: hold.wait(2))
        assert env.tr.launch(lambda r: None) is False
        assert env.boxes[0][:2] == ("showwarning", "Warning")
        hold.set()
        assert pump(root, lambda: env.state["running"] is False)


class TestNonExclusiveIndeterminateRunner:
    @pytest.fixture
    def vis(self, root, env):
        """A second runner on the same app: no app lock, indeterminate bar."""
        from tkinter import ttk
        from gui import runner
        bar, label, button = ttk.Progressbar(root), ttk.Label(root), ttk.Button(root)
        tr = runner.TaskRunner(env.app, bar, label, button, name="Visualization",
                               exclusive=False, indeterminate=True)
        yield SimpleNamespace(tr=tr, bar=bar, label=label, button=button)
        for w in (bar, label, button):
            w.destroy()
        gc.collect()

    def test_does_not_touch_the_app_lock_and_refuses_its_own_second_run(self, root, env, vis):
        hold = threading.Event()
        assert vis.tr.launch(lambda r: hold.wait(2))
        assert env.state["running"] is False            # app lock untouched
        assert str(vis.bar.cget("mode")) == "indeterminate"
        assert vis.tr.launch(lambda r: None) is False
        assert env.boxes[0][:3] == ("showwarning", "Warning", "Process already running!")
        hold.set()
        assert pump(root, lambda: str(vis.button.cget("state")) == "normal")
        assert env.state["running"] is False
        assert vis.tr.launch(lambda r: None)            # free again
        assert pump(root, lambda: str(vis.button.cget("state")) == "normal")

    def test_other_runners_are_unaffected_in_both_directions(self, root, env, vis):
        hold = threading.Event()
        assert vis.tr.launch(lambda r: hold.wait(2))
        done = []
        assert env.tr.launch(lambda r: 1, done.append)   # exclusive runner not blocked
        assert pump(root, lambda: done == [1])
        hold.set()
        assert pump(root, lambda: str(vis.button.cget("state")) == "normal")
        hold2 = threading.Event()
        assert env.tr.launch(lambda r: hold2.wait(2))    # app lock held by the other tab
        assert vis.tr.launch(lambda r: "plot", done.append)
        assert pump(root, lambda: "plot" in done)
        assert env.boxes == []
        hold2.set()
        assert pump(root, lambda: env.state["running"] is False)

    def test_bar_is_determinate_and_empty_after_success(self, root, env, vis):
        got = []
        vis.tr.launch(lambda r: 5, got.append, status="Reading traces…")
        assert vis.label.cget("text") == "Reading traces…"
        assert pump(root, lambda: got == [5] and str(vis.button.cget("state")) == "normal")
        assert str(vis.bar.cget("mode")) == "determinate"
        assert float(vis.bar["value"]) == 0
        assert vis.label.cget("text") == "Idle"

    def test_bar_is_determinate_and_empty_after_an_error(self, root, env, vis):
        vis.tr.launch(lambda r: 1 / 0)
        assert pump(root, lambda: env.boxes)
        assert pump(root, lambda: str(vis.button.cget("state")) == "normal")
        assert env.boxes[0][:3] == ("showerror", "Error", "division by zero")
        assert str(vis.bar.cget("mode")) == "determinate"
        assert float(vis.bar["value"]) == 0
        assert vis.label.cget("text") == "Failed"
        assert env.state["running"] is False


class TestUiQueueCall:
    def test_worker_gets_the_main_thread_result(self, root):
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        out = {}
        t = threading.Thread(target=lambda: out.update(v=ui.call(lambda: threading.current_thread())))
        t.start()
        assert pump(root, lambda: "v" in out)
        t.join()
        assert out["v"] is threading.main_thread()

    def test_an_exception_in_fn_reaches_the_worker(self, root):
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        out = {}

        def worker():
            try:
                ui.call(lambda: 1 / 0)
            except ZeroDivisionError:
                out["raised"] = True
        t = threading.Thread(target=worker)
        t.start()
        assert pump(root, lambda: "raised" in out)
        t.join()

    def test_on_the_main_thread_it_runs_directly(self, root):
        assert UiQueue(root).call(lambda: 7) == 7


class TestStyleHelpers:
    def test_form_row_default_width_and_browse_kind(self, root, monkeypatch):
        from tkinter import ttk, filedialog
        from gui import style
        frame = ttk.Frame(root)
        e = style.form_row(frame, 0, "Port", default=25333, width=8)
        assert e.get() == "25333" and str(e.cget("width")) == "8"
        assert e.grid_info()["sticky"] == "w"
        f = style.form_row(frame, 1, "Root folder", browse="dir")
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: "D:/models")
        button = [w for w in frame.grid_slaves(row=1, column=2)][0]
        button.invoke()
        assert f.get() == "D:/models"
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: "")
        button.invoke()
        assert f.get() == "D:/models"            # cancelled dialog keeps the value
        frame.destroy()
        gc.collect()

    def test_browse_into_save_sets_default_extension(self, root, monkeypatch):
        import tkinter as tk
        from tkinter import filedialog
        from gui import style
        seen = {}
        var = tk.StringVar(root, value="")
        monkeypatch.setattr(filedialog, "asksaveasfilename",
                            lambda **kw: seen.update(kw) or "C:/out/model.gtsub")
        style.browse_into(var, "save", filetypes=[("GT subassembly", "*.gtsub")])()
        assert var.get() == "C:/out/model.gtsub"
        assert seen["defaultextension"] == ".gtsub"
        del var
        gc.collect()

    def test_table_window_rows_and_scrollbars(self, root):
        from gui import style
        tree = style.table_window(root, "Results", [("A", 100), ("B", 50)], [(1, 2), (3, 4)])
        assert [tree.item(i, "values") for i in tree.get_children()] == [("1", "2"), ("3", "4")]
        assert tree.cget("yscrollcommand") and tree.cget("xscrollcommand")
        tree.winfo_toplevel().destroy()
        gc.collect()

    def test_set_enabled_uses_readonly_for_comboboxes(self, root):
        from tkinter import ttk
        from gui import style
        c, e = ttk.Combobox(root), ttk.Entry(root)
        style.set_enabled([c, e], False)
        assert str(c.cget("state")) == "disabled" and str(e.cget("state")) == "disabled"
        style.set_enabled([c, e], True)
        assert str(c.cget("state")) == "readonly" and str(e.cget("state")) == "normal"
        c.destroy(); e.destroy()
        gc.collect()
