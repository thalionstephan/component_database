"""
Worker threads reach the Tk main thread through a polled queue (WP-1).

`UiQueue.post()` only puts work on a thread-safe queue; the main thread drains it.
No worker calls a Tk function. The earlier mechanism, `root.after(0, fn)` from the
worker, is a Tk call made from a non-Tk thread; it is kept only as the fallback
for a `ProgressReporter` built without a queue, and the last test here records
that it really is such a call.

These tests use a real Tk root (withdrawn, never shown) with real threads, so
they show actual Tk behaviour and not a stand-in. They skip where Tk cannot
start. No window is ever looked at: layout and appearance are not tested.

Run with an explicit base temp directory on this machine:
    pytest tests -p no:cacheprovider --basetemp=<writable dir>
"""
import threading
import time
from types import SimpleNamespace

import pytest

from toolbox.progress import ProgressReporter, UiQueue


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
    """Run the Tk event loop on this (main) thread until `until()` or the timeout."""
    deadline = time.time() + timeout
    while not until() and time.time() < deadline:
        root.update()
        time.sleep(0.005)
    return until()


@pytest.fixture
def after_calls(root):
    """Record the thread of every `root.after` call, passing each through."""
    calls = []
    original = root.after

    def recording(*args, **kwargs):
        calls.append(threading.current_thread())
        return original(*args, **kwargs)

    root.after = recording
    yield calls
    del root.after            # back to the class method


def worker(fn):
    thread = threading.Thread(target=fn)
    thread.start()
    return thread


class TestUiQueue:

    def test_posted_work_runs_on_the_main_thread_in_order(self, root, after_calls):
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        ran = []

        def post_from_worker():
            for number in range(3):
                ui.post(lambda n=number: ran.append((n, threading.current_thread())))

        worker(post_from_worker).join()

        assert pump(root, lambda: len(ran) == 3)
        assert [n for n, _ in ran] == [0, 1, 2]
        assert all(thread is threading.main_thread() for _, thread in ran)

    def test_posting_makes_no_tk_call_from_the_worker(self, root, after_calls):
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        after_calls.clear()                        # start() itself ran on the main thread
        ran = []

        worker(lambda: ui.post(lambda: ran.append(1))).join()

        assert pump(root, lambda: ran == [1])
        assert all(thread is threading.main_thread() for thread in after_calls)

    def test_a_failing_posted_function_does_not_stop_the_queue(self, root):
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        ran = []

        ui.post(lambda: (_ for _ in ()).throw(RuntimeError("bad callback")))
        ui.post(lambda: ran.append("still running"))

        assert pump(root, lambda: ran == ["still running"])


class TestReporterThroughTheQueue:

    def test_progress_from_a_worker_reaches_the_widgets_without_a_tk_call_from_it(
            self, root, after_calls):
        import tkinter as tk
        from tkinter import ttk

        bar = ttk.Progressbar(root)
        label = tk.Label(root)
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        after_calls.clear()
        reporter = ProgressReporter(bar, label, [False], root, ui_queue=ui)

        worker(lambda: reporter.update(2, 10, "working")).join()

        assert pump(root, lambda: "2/10" in str(label.cget("text")))
        assert all(thread is threading.main_thread() for thread in after_calls)

    def test_without_a_queue_the_worker_does_call_after_which_is_the_dependency_removed(
            self, root, after_calls):
        """Records the legacy fallback: this IS a Tk call from the worker thread, and
        it is thread-sensitive: with the main thread pumping `update()` instead of
        running `mainloop()`, Tk refuses it. The queue path has no such condition."""
        import tkinter as tk
        from tkinter import ttk

        reporter = ProgressReporter(ttk.Progressbar(root), tk.Label(root), [False], root)
        after_calls.clear()
        outcome = []

        def update():
            try:
                reporter.update(1, 2, "legacy")
                outcome.append("scheduled")
            except Exception as exc:                  # captured, not leaked as a thread warning
                outcome.append(f"{type(exc).__name__}: {exc}")

        thread = worker(update)
        pump(root, lambda: bool(outcome))
        thread.join()

        assert any(t is not threading.main_thread() for t in after_calls)
        # Either Tk accepted the call from the worker or it refused it; both are a Tk call.
        assert outcome and (outcome[0] == "scheduled" or "main loop" in outcome[0])


class TestResultsTabWithRealTk:
    """The real ResultsTab, real widgets and threads; `run_pipeline` is replaced."""

    @pytest.fixture
    def setup(self, root, monkeypatch, after_calls):
        from gui.tabs import results_tab
        from write_results.Pipeline.run_result import Counts, RunResult

        ui = UiQueue(root, interval_ms=10)
        ui.start()
        state = {"finished": 0, "run_thread": None}
        dialogs = []

        app = SimpleNamespace(
            ui=ui,
            is_running=lambda: False,
            start_run=lambda: None,
            cancel=lambda: None,
            finish_run=lambda: state.update(finished=state["finished"] + 1),
        )
        tab = results_tab.ResultsTab(root, app)
        app.make_reporter = lambda bar, label: ProgressReporter(
            bar, label, [False], root, ui_queue=ui)

        for name, kind in (("showinfo", "info"), ("showwarning", "warning"), ("showerror", "error")):
            monkeypatch.setattr(results_tab.messagebox, name,
                                lambda title, text, _k=kind: dialogs.append(
                                    (_k, text, threading.current_thread())))

        def fake_run_pipeline(**kwargs):
            state["run_thread"] = threading.current_thread()
            kwargs["progress_callback"](1, 2, "working")
            return RunResult(status="successful", components=Counts(2, 2))

        monkeypatch.setattr(results_tab, "run_pipeline", fake_run_pipeline)
        after_calls.clear()
        yield tab, state, dialogs, after_calls
        tab.destroy()
        # tkinter widgets are cyclic (master <-> children), so the destroyed tab and its
        # Tk variables are freed only by the cyclic collector. Run it here, on the main
        # thread: left to chance it runs inside a later test's worker thread, where a
        # Tk variable's __del__ is a Tk call from a non-Tk thread.
        import gc
        gc.collect()

    def test_the_whole_run_touches_tk_on_the_main_thread_only(self, root, setup):
        tab, state, dialogs, after_calls = setup

        tab._start()                                      # the button, on the main thread

        assert pump(root, lambda: state["finished"] == 1)
        assert state["run_thread"] is not threading.main_thread()      # a real worker ran it
        assert [kind for kind, _, _ in dialogs] == ["info"]
        assert dialogs[0][2] is threading.main_thread()
        assert "2 of 2 written" in dialogs[0][1]
        assert str(tab._run_btn.cget("state")) == "normal"
        assert all(thread is threading.main_thread() for thread in after_calls)


class TestLoggingFromAWorker:

    @pytest.fixture
    def log_panel(self, root, after_calls):
        from tkinter.scrolledtext import ScrolledText

        panel = ScrolledText(root, state="disabled")
        ui = UiQueue(root, interval_ms=10)
        ui.start()
        yield panel, ui, after_calls
        panel.destroy()

    def _logger(self, panel, ui, name):
        import logging
        from toolbox.logging_setup import TkLogHandler, _configure_widget_tags

        _configure_widget_tags(panel)
        log = logging.getLogger(name)
        log.setLevel(logging.INFO)
        log.propagate = False
        handler = TkLogHandler(panel, ui_queue=ui)
        log.addHandler(handler)
        return log, handler

    def test_a_worker_that_logs_reaches_the_panel_without_a_tk_call(self, root, log_panel):
        panel, ui, after_calls = log_panel
        log, handler = self._logger(panel, ui, "test.ui.queue.log")
        after_calls.clear()

        worker(lambda: [log.info("line %d", n) for n in range(50)]).join()

        assert pump(root, lambda: panel.get("1.0", "end").count("line ") == 50)
        assert all(thread is threading.main_thread() for thread in after_calls)
        log.removeHandler(handler)

    def test_a_burst_is_drained_over_several_ticks_in_order(self, root, log_panel):
        panel, _, after_calls = log_panel
        ui = UiQueue(root, interval_ms=10, batch=5)
        ui.start()
        log, handler = self._logger(panel, ui, "test.ui.queue.burst")

        worker(lambda: [log.info("n=%03d", n) for n in range(40)]).join()

        assert pump(root, lambda: panel.get("1.0", "end").count("n=") == 40)
        text = panel.get("1.0", "end")
        assert [text.index(f"n={n:03d}") for n in range(40)] == sorted(
            text.index(f"n={n:03d}") for n in range(40))
        log.removeHandler(handler)

    def test_without_a_queue_the_handler_still_schedules_with_after(self, root, log_panel):
        """The fallback: this IS a Tk call from the logging thread."""
        import logging
        from toolbox.logging_setup import TkLogHandler

        panel, _, _ = log_panel
        handler = TkLogHandler(panel)
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "fallback", None, None)
        after_calls = []
        real_after = panel.after
        # The handler calls the log widget's own `after`, so record that one.
        panel.after = lambda *a, **k: (after_calls.append(threading.current_thread()),
                                       real_after(*a, **k))[1]
        done = []

        def emit():
            try:
                handler.emit(record)
            finally:
                done.append(1)

        thread = worker(emit)
        pump(root, lambda: bool(done))
        thread.join()

        assert any(t is not threading.main_thread() for t in after_calls)
