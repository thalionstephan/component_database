import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from component_creation.core.component_creation_core import run_model_generation
from component_creation.config import (
    DEFAULT_ROOT, DEFAULT_MAPPING,
    DEFAULT_PORT_ISE, DEFAULT_PORT_POST,
)
from toolbox.progress import OperationCancelled


class ComponentTab(ttk.Frame):

    _COMPONENT_MAP = {
        "1": "PV",  "2": "SV",  "3": "PCV", "4": "CV",
        "5": "RV",  "6": "3WV", "7": "H",   "8": "TV",
        "9": "BV",  "10": "FT", "11": "F",  "12": "WD",
    }
    _DEFAULT_SELECTED = {"1", "2", "3"}

    # The "General" radio group: one exclusive choice of what to build.
    #   yes : everything, overwriting whatever exists
    #   no  : everything, but skip components that already exist
    #   new : only NEW PDM numbers (no dotted structure), overwriting them
    _OVERWRITE_MODES = (
        ("Overwrite ALL", "yes"),
        ("Only missing", "no"),
        ("Only new PDM numbers", "new"),
    )
    _DEFAULT_OVERWRITE = "yes"

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        top = tk.Frame(self)
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=5)
        top.columnconfigure(1, weight=1)

        tk.Label(top, text="Root Folder").grid(row=0, column=0, sticky="w")
        self._root_entry = tk.Entry(top, width=80)
        self._root_entry.insert(0, DEFAULT_ROOT)
        self._root_entry.grid(row=0, column=1, sticky="ew", padx=5)
        tk.Button(top, text="Browse",
                  command=lambda: self._browse_folder(self._root_entry)).grid(row=0, column=2)

        tk.Label(top, text="Mapping File").grid(row=1, column=0, sticky="w")
        self._map_entry = tk.Entry(top, width=80)
        self._map_entry.insert(0, DEFAULT_MAPPING)
        self._map_entry.grid(row=1, column=1, sticky="ew", padx=5)
        tk.Button(top, text="Browse",
                  command=lambda: self._browse_file(self._map_entry)).grid(row=1, column=2)

        tk.Label(self, text="ISE Port").grid(row=2, column=0)
        self._port_ise = tk.Entry(self)
        self._port_ise.insert(0, DEFAULT_PORT_ISE)
        self._port_ise.grid(row=2, column=1, sticky="w")

        tk.Label(self, text="POST Port").grid(row=3, column=0)
        self._port_post = tk.Entry(self)
        self._port_post.insert(0, DEFAULT_PORT_POST)
        self._port_post.grid(row=3, column=1, sticky="w")

        # Options group
        gen_frame = tk.Frame(self)
        gen_frame.grid(row=4, column=0, columnspan=3, sticky="w", pady=5)
        tk.Label(gen_frame, text="General", font=("Segoe UI", 10)).grid(
            row=0, column=0, rowspan=2, sticky="nw", padx=5)

        right = tk.Frame(gen_frame)
        right.grid(row=0, column=1, sticky="w")

        ow_frame = tk.Frame(right)
        ow_frame.grid(row=0, column=0, sticky="w")
        self._var_overwrite = tk.StringVar(value=self._DEFAULT_OVERWRITE)
        for column, (label, mode) in enumerate(self._OVERWRITE_MODES):
            tk.Radiobutton(ow_frame, text=label, variable=self._var_overwrite,
                           value=mode).grid(row=0, column=column, padx=(5, 10))

        opt_frame = tk.Frame(right)
        opt_frame.grid(row=1, column=0, sticky="w", pady=3)
        self._var_generate   = tk.BooleanVar(value=True)
        self._var_simulate   = tk.BooleanVar(value=True)
        self._var_delete_sim = tk.BooleanVar(value=False)
        tk.Checkbutton(opt_frame, text="Generate Models (GTC/GTM)",
                       variable=self._var_generate).grid(row=0, column=0, padx=5)
        tk.Checkbutton(opt_frame, text="Run Simulation",
                       variable=self._var_simulate).grid(row=0, column=1, padx=5)
        tk.Checkbutton(opt_frame, text="Delete simulation files (.dat, .out, .glx)",
                       variable=self._var_delete_sim).grid(row=0, column=2, padx=10)

        # Component checkboxes
        tk.Label(self, text="Select Components:").grid(row=8, column=0, sticky="nw")
        comp_frame = tk.Frame(self)
        comp_frame.grid(row=8, column=1, columnspan=3, sticky="w")

        self._comp_vars = {}
        cb_frame = tk.Frame(comp_frame)
        cb_frame.grid(row=0, column=0, sticky="w")
        for idx, (key, label) in enumerate(self._COMPONENT_MAP.items()):
            var = tk.BooleanVar(value=(key in self._DEFAULT_SELECTED))
            self._comp_vars[key] = var
            tk.Checkbutton(cb_frame, text=label, variable=var).grid(
                row=idx % 3, column=idx // 3, sticky="w", padx=10, pady=2)

        sel_frame = tk.Frame(comp_frame)
        sel_frame.grid(row=0, column=1, padx=20, sticky="n")
        tk.Button(sel_frame, text="Select All",
                  command=lambda: self._toggle_all(True)).pack(fill="x", pady=2)
        tk.Button(sel_frame, text="Clear All",
                  command=lambda: self._toggle_all(False)).pack(fill="x", pady=2)

        self._progress = ttk.Progressbar(self, length=600)
        self._progress.grid(row=12, column=0, columnspan=3, sticky="ew", pady=5)

        self._status = tk.Label(self, text="Idle")
        self._status.grid(row=14, column=0, columnspan=3)

        btn_row = tk.Frame(self)
        btn_row.grid(row=15, column=0, columnspan=3, pady=10)
        inner = tk.Frame(btn_row)
        inner.pack()
        self._run_btn = tk.Button(inner, text="Run Generation",
                                  bg="green", fg="white", command=self._start)
        self._run_btn.pack(side="left", padx=10)
        tk.Button(inner, text="Cancel",
                  command=self._app.cancel).pack(side="left", padx=10)

    def _start(self):
        if self._app.is_running():
            messagebox.showwarning("Warning", "Process already running!")
            return
        self._progress["value"] = 0
        self._status.config(text="Starting...")
        self._app.start_run()
        self._run_btn.config(state="disabled")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        reporter = self._app.make_reporter(self._progress, self._status)
        try:
            overwrite_mode = self._var_overwrite.get()
            selected = [k for k, v in self._comp_vars.items() if v.get()]
            if not selected:
                messagebox.showwarning("Warning", "No components selected!")
                return

            results = run_model_generation(
                self._root_entry.get(),
                selected,
                overwrite_mode,
                int(self._port_ise.get()),
                int(self._port_post.get()),
                self._map_entry.get(),
                reporter.update,
                {
                    "do_generation": self._var_generate.get(),
                    "do_simulation": self._var_simulate.get(),
                    "do_comparison": True,
                },
                delete_sim_files=self._var_delete_sim.get(),
            )
            self._app.show_result_window("Generation Results", results)
        except OperationCancelled:
            # Cancelling is something the user asked for, not a failure —
            # don't report it as a red error dialog.
            self._status.config(text="Cancelled")
            messagebox.showinfo("Cancelled", "Generation cancelled by user.")
        except Exception as e:
            messagebox.showerror("Error", str(e))
        finally:
            self._app.finish_run()
            self._run_btn.config(state="normal")

    def _toggle_all(self, state: bool) -> None:
        for var in self._comp_vars.values():
            var.set(state)

    def _browse_folder(self, entry):
        path = filedialog.askdirectory()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    def _browse_file(self, entry):
        path = filedialog.askopenfilename()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)
