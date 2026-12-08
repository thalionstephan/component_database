import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from version_updated.core.model_update_core import run_model_update
from component_creation.config import DEFAULT_ROOT, DEFAULT_PORT_ISE
from toolbox.progress import OperationCancelled
from gui.style import (PAD_X, PAD_Y, SECTION_PAD, action_bar, form_row,
                       primary_button, secondary_button, section, status_row)


class VersionTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)
        form = section(self, "Version update")
        form.grid(row=0, column=0, sticky="ew", padx=SECTION_PAD, pady=SECTION_PAD)

        self._root_entry = form_row(
            form, 0, "Root folder",
            browse=lambda: self._browse_folder(self._root_entry))
        self._root_entry.insert(0, DEFAULT_ROOT)

        self._port = form_row(form, 1, "Port", ttk.Entry(form, width=8))
        self._port.grid_configure(sticky="w")
        self._port.insert(0, DEFAULT_PORT_ISE)

        status_frame, self._progress, self._status = status_row(self)
        status_frame.grid(row=1, column=0, sticky="ew", padx=PAD_X,
                          pady=PAD_Y * 2)

        self._run_btn = primary_button(self, "Run update", self._start)
        cancel_btn = secondary_button(self, "Cancel", self._app.cancel)
        bar = action_bar(self, self._run_btn, cancel_btn)
        bar.grid(row=2, column=0, sticky="w", padx=PAD_X, pady=PAD_Y)

    def _start(self):
        if self._app.is_running():
            messagebox.showwarning("Warning", "Process already running!")
            return
        self._app.start_run()
        self._progress["value"] = 0
        self._status.config(text="Starting...")
        self._run_btn.config(state="disabled")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        reporter = self._app.make_reporter(self._progress, self._status)
        try:
            results = run_model_update(
                self._root_entry.get(),
                int(self._port.get()),
                True, True, False,
                reporter.update,
            )
            self._app.show_result_window("Update Results", results)
        except OperationCancelled:
            self._status.config(text="Cancelled")
            messagebox.showinfo("Cancelled", "Version update cancelled by user.")
        except Exception as e:
            messagebox.showerror("Error", str(e))
        finally:
            self._app.finish_run()
            self._run_btn.config(state="normal")

    def _browse_folder(self, entry):
        path = filedialog.askdirectory()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)
