import tkinter as tk
from tkinter import ttk, messagebox

from component_creation.core.component_creation_core import run_model_generation
from component_creation.config import (
    DEFAULT_ROOT, DEFAULT_MAPPING,
    DEFAULT_PORT_ISE, DEFAULT_PORT_POST,
)
from gui.runner import TaskRunner
from gui.style import (
    PAD_X, PAD_Y, action_bar, form_row, primary_button, secondary_button,
    section, status_row,
)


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
        ("Overwrite all", "yes"),
        ("Only missing", "no"),
        ("Only new PDM numbers", "new"),
    )
    _DEFAULT_OVERWRITE = "yes"

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()
        self._runner = TaskRunner(self._app, self._progress, self._status,
                                  self._run_btn, name="Generation")

    def _build(self):
        self.columnconfigure(0, weight=1)

        # --- Paths and ports: one two-column form ---------------------------
        paths = section(self, "Paths and ports")
        paths.grid(row=0, column=0, sticky="ew", padx=PAD_X, pady=PAD_Y)

        self._root_entry = form_row(
            paths, 0, "Root folder", ttk.Entry(paths),
            browse="dir", default=DEFAULT_ROOT)

        self._map_entry = form_row(
            paths, 1, "Mapping file", ttk.Entry(paths),
            browse="open", default=DEFAULT_MAPPING)

        self._port_ise = form_row(
            paths, 2, "ISE port", ttk.Entry(paths),
            default=DEFAULT_PORT_ISE, width=10)

        self._port_post = form_row(
            paths, 3, "POST port", ttk.Entry(paths),
            default=DEFAULT_PORT_POST, width=10)

        # --- Options ---------------------------------------------------------
        opts = section(self, "Options")
        opts.grid(row=1, column=0, sticky="ew", padx=PAD_X, pady=PAD_Y)

        ow_frame = ttk.Frame(opts)
        ow_frame.grid(row=0, column=0, columnspan=3, sticky="w")
        self._var_overwrite = tk.StringVar(value=self._DEFAULT_OVERWRITE)
        for column, (label, mode) in enumerate(self._OVERWRITE_MODES):
            ttk.Radiobutton(ow_frame, text=label, variable=self._var_overwrite,
                            value=mode).grid(row=0, column=column, padx=(0, 16))

        opt_frame = ttk.Frame(opts)
        opt_frame.grid(row=1, column=0, columnspan=3, sticky="w", pady=(PAD_Y * 2, 0))
        self._var_generate   = tk.BooleanVar(value=True)
        self._var_simulate   = tk.BooleanVar(value=True)
        self._var_delete_sim = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt_frame, text="Generate models (GTC/GTM)",
                        variable=self._var_generate).grid(row=0, column=0, padx=(0, 16))
        ttk.Checkbutton(opt_frame, text="Run simulation",
                        variable=self._var_simulate).grid(row=0, column=1, padx=(0, 16))
        ttk.Checkbutton(opt_frame, text="Delete simulation files (.dat, .out, .glx)",
                        variable=self._var_delete_sim).grid(row=0, column=2)

        # --- Components ------------------------------------------------------
        comps = section(self, "Components")
        comps.grid(row=2, column=0, sticky="ew", padx=PAD_X, pady=PAD_Y)

        self._comp_vars = {}
        cb_frame = ttk.Frame(comps)
        cb_frame.grid(row=0, column=0, sticky="w")
        for idx, (key, label) in enumerate(self._COMPONENT_MAP.items()):
            var = tk.BooleanVar(value=(key in self._DEFAULT_SELECTED))
            self._comp_vars[key] = var
            ttk.Checkbutton(cb_frame, text=label, variable=var).grid(
                row=idx % 3, column=idx // 3, sticky="w", padx=(0, 16), pady=2)

        sel_frame = ttk.Frame(comps)
        sel_frame.grid(row=0, column=1, sticky="ne")
        secondary_button(sel_frame, "Select all",
                         lambda: self._toggle_all(True)).pack(fill="x", pady=2)
        secondary_button(sel_frame, "Clear all",
                         lambda: self._toggle_all(False)).pack(fill="x", pady=2)

        # --- Progress + status in one row, then the actions ------------------
        status_frame, self._progress, self._status = status_row(self)
        status_frame.grid(row=3, column=0, sticky="ew", padx=PAD_X, pady=PAD_Y * 2)

        self._run_btn = primary_button(self, "Run generation", self._start)
        cancel_btn = secondary_button(self, "Cancel", self._app.cancel)
        bar = action_bar(self, self._run_btn, cancel_btn)
        bar.grid(row=4, column=0, sticky="w", padx=PAD_X, pady=PAD_Y)

    def _start(self):
        """Read the form on the main thread, then run the job in a worker."""
        if self._runner.busy():
            return

        root = self._root_entry.get()
        mapping = self._map_entry.get()
        overwrite_mode = self._var_overwrite.get()
        selected = [k for k, v in self._comp_vars.items() if v.get()]
        do_generation = self._var_generate.get()
        do_simulation = self._var_simulate.get()
        delete_sim = self._var_delete_sim.get()

        if not selected:
            messagebox.showwarning("Warning", "No components selected!")
            return

        ports = []
        for text in (self._port_ise.get(), self._port_post.get()):
            try:
                ports.append(int(text))
            except ValueError:
                messagebox.showerror("Invalid input",
                                     f"Port must be a whole number: {text!r}")
                return
        port_ise, port_post = ports

        def work(reporter):
            return run_model_generation(
                root,
                selected,
                overwrite_mode,
                port_ise,
                port_post,
                mapping,
                reporter.update,
                {
                    "do_generation": do_generation,
                    "do_simulation": do_simulation,
                    "do_comparison": True,
                },
                delete_sim_files=delete_sim,
            )

        def done(results):
            self._app.show_result_window("Generation Results", results)

        self._runner.launch(work, done)

    def _toggle_all(self, state: bool) -> None:
        for var in self._comp_vars.values():
            var.set(state)
