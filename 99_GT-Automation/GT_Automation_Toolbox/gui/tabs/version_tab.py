import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from version_updated.core.model_update_core import run_model_update
from component_creation.config import DEFAULT_ROOT, DEFAULT_PORT_ISE
from toolbox.progress import OperationCancelled


class VersionTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        tk.Label(self, text="Root Folder").grid(row=0, column=0)
        self._root_entry = tk.Entry(self, width=70)
        self._root_entry.insert(0, DEFAULT_ROOT)
        self._root_entry.grid(row=0, column=1)
        tk.Button(self, text="Browse",
                  command=lambda: self._browse_folder(self._root_entry)).grid(row=0, column=2)

        tk.Label(self, text="Port").grid(row=1, column=0)
        self._port = tk.Entry(self)
        self._port.insert(0, DEFAULT_PORT_ISE)
        self._port.grid(row=1, column=1)

        self._progress = ttk.Progressbar(self, length=600)
        self._progress.grid(row=5, column=0, columnspan=3, pady=5)

        self._status = tk.Label(self, text="Idle")
        self._status.grid(row=6, column=0, columnspan=3)

        self._run_btn = tk.Button(self, text="Run Update", command=self._start)
        self._run_btn.grid(row=7, column=1)
        tk.Button(self, text="Cancel",
                  command=self._app.cancel).grid(row=7, column=2)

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
