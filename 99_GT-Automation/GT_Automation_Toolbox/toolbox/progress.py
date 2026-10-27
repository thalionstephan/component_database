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

    def __init__(self, progress_bar, status_label, cancel_ref: list, root):
        self._bar    = progress_bar
        self._label  = status_label
        self._cancel = cancel_ref   # [False] — set [0]=True to cancel
        self._root   = root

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
        """Run `fn` now on the main (Tk) thread, otherwise queue it onto it."""
        if threading.current_thread() is threading.main_thread():
            fn()
        else:
            self._root.after(0, fn)
