"""
One background run per tab, with Tk touched only on the main thread.

Every tab used to repeat the same start/run/finish code, and four of them showed
message boxes and changed widgets from the worker thread. A Tk call from a
non-Tk thread is the kind of fault behind the earlier crashes. `TaskRunner` is
the pattern the Write Results tab already followed, shared:

    main thread   launch(work, done)   checks the run lock, resets the progress,
                                       disables the run button, starts the worker
    worker        work(reporter)       the job itself; calls no Tk function
    main thread   done(result)         or the cancelled / failed report; then the
                                       run button and the run lock are released

Read every form value on the main thread before `launch`, and pass the values
into `work` through a closure.
"""
from __future__ import annotations

import logging
import threading
from tkinter import messagebox
from typing import Any, Callable, Optional

from gui import style
from toolbox.progress import OperationCancelled, ProgressReporter

logger = logging.getLogger(__name__)

BUSY_TEXT = "Process already running!"


class TaskRunner:
    def __init__(self, app, progress, status, run_button, *, name: str = "Process",
                 exclusive: bool = True, indeterminate: bool = False):
        """`exclusive=False`: the runner does not take the app-wide run lock; it only
        refuses a second run of itself. `indeterminate=True`: the progress bar runs
        indeterminate during the run and is reset (determinate, empty) afterwards."""
        self._app = app
        self._exclusive = exclusive
        self._indeterminate = indeterminate
        self._running = False
        self._progress = progress
        self._status = status
        self._run_button = run_button
        self._name = name

    def busy(self) -> bool:
        """True (after telling the user) when another run is going."""
        running = self._app.is_running() if self._exclusive else self._running
        if running:
            messagebox.showwarning("Warning", BUSY_TEXT)
            return True
        return False

    def launch(self, work: Callable[[ProgressReporter], Any],
               done: Optional[Callable[[Any], None]] = None, *,
               on_cancelled: Optional[Callable[[BaseException], None]] = None,
               on_error: Optional[Callable[[BaseException], None]] = None,
               status: Optional[str] = None) -> bool:
        """Start `work(reporter)` in a worker thread. Main thread only.

        `done(result)` runs on the main thread after success. Without
        `on_cancelled` / `on_error`, a cancellation shows "<name> cancelled by
        user." and a failure shows the error text. Returns False when another
        run is going (the user has been told). `status` is the text shown while
        starting (default `style.STARTING_TEXT`).
        """
        if self.busy():
            return False
        self._progress["value"] = 0
        self._status.config(text=status if status is not None else style.STARTING_TEXT)
        if self._indeterminate:
            self._progress.configure(mode="indeterminate")
            self._progress.start(12)
        if self._exclusive:
            self._app.start_run()
        else:
            self._running = True
        self._run_button.config(state="disabled")
        reporter = self._app.make_reporter(self._progress, self._status)
        threading.Thread(target=self._worker, args=(work, reporter, done, on_cancelled, on_error),
                         daemon=True).start()
        return True

    def _worker(self, work, reporter, done, on_cancelled, on_error) -> None:
        outcome = ("error", RuntimeError("the run ended without a result"))
        try:
            outcome = ("ok", work(reporter))
        except OperationCancelled as exc:
            outcome = ("cancelled", exc)
        except Exception as exc:
            logger.exception("%s failed", self._name)
            outcome = ("error", exc)
        finally:
            kind, payload = outcome
            self._app.ui.post(lambda: self._finish(kind, payload, done, on_cancelled, on_error))

    def _finish(self, kind, payload, done, on_cancelled, on_error) -> None:
        try:
            if kind == "ok":
                if done is not None:
                    done(payload)
            elif kind == "cancelled":
                self._status.config(text="Cancelled")
                if on_cancelled is not None:
                    on_cancelled(payload)
                else:
                    messagebox.showinfo("Cancelled", f"{self._name} cancelled by user.")
            else:
                self._status.config(text="Failed")
                if on_error is not None:
                    on_error(payload)
                else:
                    messagebox.showerror("Error", str(payload))
        finally:
            if self._indeterminate:
                self._progress.stop()
                self._progress.configure(mode="determinate")
                self._progress["value"] = 0
                if kind == "ok":
                    self._status.config(text=style.IDLE_TEXT)
            if self._exclusive:
                self._app.finish_run()
            else:
                self._running = False
            self._run_button.config(state="normal")
