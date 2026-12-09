"""
Unified progress reporting for all GT Automation Toolbox tools.

Usage (in gui_runner.py):
    reporter = ProgressReporter(progress_bar, status_label, cancel_ref, root)
    some_core_function(..., progress_callback=reporter.update)

All three original callbacks (gen_progress_cb, pipeline_progress_cb,
delete_progress_cb) are replaced by reporter.update(), which has the same
signature: (current: int, total: int, message: str).
"""
from __future__ import annotations

import logging
import queue
import threading

logger = logging.getLogger(__name__)


class OperationCancelled(RuntimeError):
    """
    Raised by ProgressReporter.update() when the user has clicked Cancel.

    Subclasses RuntimeError so every existing ``except RuntimeError`` /
    ``except Exception`` handler keeps behaving exactly as before, while code
    that wants to tell a deliberate cancellation apart from a genuine failure
    can catch this specifically — e.g. to show "Cancelled" instead of an error
    dialog, or to re-raise it out of a broad ``except Exception`` that would
    otherwise swallow the cancellation and let the run continue.
    """


class UiQueue:
    """
    Hands work from worker threads to the Tk main thread without a worker ever
    calling Tk.

    `post(fn)` only puts `fn` on a thread-safe queue, so any thread may call it.
    The main thread drains the queue from a short `after()` poll that `start()`
    installs (call `start()` once, on the main thread, after the root exists).
    Every function therefore runs on the main thread, in the order it was posted.

    This replaces calling `root.after(0, fn)` from the worker. That works with a
    threaded Tcl, but it is still a Tk call made from a non-Tk thread, which is
    marshalled to the main thread and waits for it; a queue has no such
    dependency.
    """

    def __init__(self, root, interval_ms: int = 50, batch: int = 200):
        self._root = root
        self._interval = interval_ms
        self._batch = batch          # most functions run per tick, so a burst of log lines cannot freeze the window
        self._queue: "queue.SimpleQueue" = queue.SimpleQueue()
        self._started = False

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._root.after(self._interval, self._poll)

    def post(self, fn) -> None:
        self._queue.put(fn)

    def call(self, fn):
        """Run `fn` on the main thread and return its result to the calling worker,
        which waits until it has run (e.g. a dialog that asks the user something
        in the middle of a run). On the main thread `fn` runs directly. An
        exception raised by `fn` is re-raised in the caller."""
        if threading.current_thread() is threading.main_thread():
            return fn()
        box: dict = {}
        done = threading.Event()

        def run() -> None:
            try:
                box["value"] = fn()
            except BaseException as exc:      # handed back to the worker below
                box["error"] = exc
            finally:
                done.set()

        self.post(run)
        done.wait()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _poll(self) -> None:
        for _ in range(self._batch):
            try:
                fn = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                logger.exception("A function posted to the UI thread failed.")
        # More waiting than one tick handles: come back almost at once.
        delay = 1 if not self._queue.empty() else self._interval
        try:
            self._root.after(delay, self._poll)
        except Exception:
            logger.debug("UI queue stopped: the root window is gone.")


class ProgressReporter:
    """
    Thread-safe progress bridge between a background worker and Tkinter widgets.

    Parameters
    ----------
    progress_bar : ttk.Progressbar
        The progress bar widget to update.
    status_label : tk.Label
        The status text label to update.
    cancel_ref : list[bool]
        A one-element list used as a mutable cancellation flag.
        Worker calls ``reporter.is_cancelled()``; GUI sets ``cancel_ref[0] = True``.
    root : tk.Tk | tk.Toplevel
        The root window. Widget updates requested from a worker thread are
        handed to it with ``after(0, ...)`` so they run on the Tk thread.
    """

    def __init__(self, progress_bar, status_label, cancel_ref: list, root, ui_queue=None):
        self._bar    = progress_bar
        self._label  = status_label
        self._cancel = cancel_ref   # [False] — set [0]=True to cancel
        self._root   = root
        self._ui_queue = ui_queue   # a UiQueue; without one a worker falls back to root.after

    # ------------------------------------------------------------------
    # Public API (matches existing callback signature)
    # ------------------------------------------------------------------

    def update(self, current: int, total: int, message: str) -> None:
        """
        Update progress bar and status label.  Raises on cancellation.

        The cancellation check runs on the calling (worker) thread, so the
        exception unwinds the worker; the widgets are only touched on the Tk
        thread.
        """
        if self.is_cancelled():
            raise OperationCancelled("User cancelled")

        pct = int(current / total * 100) if total else 0
        text = f"{current}/{total}  ({pct}%)  —  {message}"

        def apply() -> None:
            if total:
                self._bar["maximum"] = total
                self._bar["value"]   = current
            self._label.config(text=text)
            self._root.update_idletasks()

        self._on_ui_thread(apply)

        logger.debug("Progress %d/%d: %s", current, total, message)

    def is_cancelled(self) -> bool:
        return bool(self._cancel[0])

    def reset(self) -> None:
        """Reset bar and label to initial state."""
        def apply() -> None:
            self._bar["value"] = 0
            self._label.config(text="Idle")
            self._root.update_idletasks()

        self._on_ui_thread(apply)

    def _on_ui_thread(self, fn) -> None:
        """Run `fn` now on the main (Tk) thread, otherwise queue it onto it.

        With a `UiQueue` the worker only puts `fn` on a queue the main thread
        polls. Without one it calls `root.after(0, fn)`, which is a Tk call from
        the worker thread; that fallback exists for callers that have no queue.
        """
        if threading.current_thread() is threading.main_thread():
            fn()
        elif self._ui_queue is not None:
            self._ui_queue.post(fn)
        else:
            self._root.after(0, fn)
