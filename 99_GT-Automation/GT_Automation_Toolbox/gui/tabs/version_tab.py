from tkinter import ttk, messagebox

from version_updated.core.model_update_core import run_model_update
from component_creation.config import DEFAULT_ROOT, DEFAULT_PORT_ISE
from gui.runner import TaskRunner
from gui.style import (PAD_X, PAD_Y, SECTION_PAD, action_bar, form_row,
                       primary_button, secondary_button, section, status_row)


class VersionTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()
        self._runner = TaskRunner(self._app, self._progress, self._status,
                                  self._run_btn, name="Update")

    def _build(self):
        self.columnconfigure(0, weight=1)
        form = section(self, "Version update")
        form.grid(row=0, column=0, sticky="ew", padx=SECTION_PAD, pady=SECTION_PAD)

        self._root_entry = form_row(form, 0, "Root folder",
                                    browse="dir", default=DEFAULT_ROOT)
        self._port = form_row(form, 1, "Port", ttk.Entry(form),
                              default=DEFAULT_PORT_ISE, width=8)

        status_frame, self._progress, self._status = status_row(self)
        status_frame.grid(row=1, column=0, sticky="ew", padx=PAD_X,
                          pady=PAD_Y * 2)

        self._run_btn = primary_button(self, "Run update", self._start)
        cancel_btn = secondary_button(self, "Cancel", self._app.cancel)
        bar = action_bar(self, self._run_btn, cancel_btn)
        bar.grid(row=2, column=0, sticky="w", padx=PAD_X, pady=PAD_Y)

    def _start(self):
        if self._runner.busy():
            return
        root = self._root_entry.get()
        port_text = self._port.get()
        try:
            port = int(port_text)
        except ValueError:
            messagebox.showerror("Invalid input",
                                 f"Port must be a whole number: {port_text!r}")
            return

        def work(reporter):
            return run_model_update(root, port, True, True, False,
                                    reporter.update)

        def done(results):
            self._app.show_result_window("Update Results", results)

        def cancelled(_exc):
            messagebox.showinfo("Cancelled", "Version update cancelled by user.")

        self._runner.launch(work, done, on_cancelled=cancelled)
