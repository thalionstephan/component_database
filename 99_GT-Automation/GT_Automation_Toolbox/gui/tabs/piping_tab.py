"""
Piping Creation tab for the GT Automation Tool.

Workflow modes (controlled by checkboxes):
  Build only     — SolidWorks → YAML blueprint
  Automation only — existing YAML → GT-SUITE GTSUB
  Combined        — Build then Automation in one run

All SolidWorks selection prompts and port-description inputs are shown as
modal dialogs scheduled on the main thread, so the GUI stays responsive
while the worker thread is blocked waiting for the user.
"""
from __future__ import annotations

import logging
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

logger = logging.getLogger(__name__)

_FLUID_STATES = [
    "Init_AnodeOffgas",
    "Init_BurnerOffgas",
    "Init_CathodeOffgas",
    "Init_Condesate",
    "Init_CW-EL",
    "Init_CW-HT",
    "Init_CW-LT",
    "Init_LNG",
    "Init_N2",
    "Init_PW",
    "Init_REF",
    "Init_SeloxAir",
]


class PipingTab(ttk.Frame):
    """Fifth notebook tab — piping creation (Build / Automation / Combined)."""

    def __init__(self, master, app) -> None:
        super().__init__(master)
        self._app = app
        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        s = self._app._settings  # pre-fill from settings.toml

        # ---- Workflow selection ----------------------------------------
        wf = tk.LabelFrame(self, text=" Workflow ", padx=8, pady=6)
        wf.grid(row=0, column=0, columnspan=3, sticky="ew", padx=10, pady=8)

        self._do_build = tk.BooleanVar(value=True)
        self._do_auto  = tk.BooleanVar(value=False)

        tk.Checkbutton(
            wf, text="Create pipe blueprint  (SolidWorks → YAML)",
            variable=self._do_build, command=self._update_state,
        ).grid(row=0, column=0, sticky="w")
        tk.Checkbutton(
            wf, text="Create GT model from blueprint  (YAML → GTSUB)",
            variable=self._do_auto, command=self._update_state,
        ).grid(row=1, column=0, sticky="w")
        tk.Label(
            wf,
            text="Both checked → combined workflow: Build then Automation",
            fg="#888888",
        ).grid(row=2, column=0, sticky="w", pady=(2, 0))

        # ---- Build section --------------------------------------------
        bf = tk.LabelFrame(self, text=" Build: SolidWorks → YAML ", padx=8, pady=6)
        bf.grid(row=1, column=0, columnspan=3, sticky="ew", padx=10, pady=4)
        self._build_widgets: list = []

        tk.Label(bf, text="SolidWorks EXE", width=18, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        self._sw_exe = tk.Entry(bf, width=68)
        self._sw_exe.insert(0, s.piping_sw_exe)
        self._sw_exe.grid(row=0, column=1, padx=4, pady=2)
        b_sw = tk.Button(
            bf, text="Browse",
            command=lambda: self._browse_file(
                self._sw_exe, [("Executable", "*.exe"), ("All", "*.*")]
            ),
        )
        b_sw.grid(row=0, column=2, padx=4)
        self._build_widgets.extend([self._sw_exe, b_sw])

        tk.Label(bf, text="YAML output dir", width=18, anchor="w").grid(
            row=1, column=0, sticky="w"
        )
        self._yaml_out_dir = tk.Entry(bf, width=68)
        self._yaml_out_dir.insert(0, s.piping_output_dir)
        self._yaml_out_dir.grid(row=1, column=1, padx=4, pady=2)
        b_od = tk.Button(
            bf, text="Browse",
            command=lambda: self._browse_folder(self._yaml_out_dir),
        )
        b_od.grid(row=1, column=2, padx=4)
        self._build_widgets.extend([self._yaml_out_dir, b_od])

        # ---- Automation section ---------------------------------------
        af = tk.LabelFrame(
            self, text=" Automation: YAML → GT-SUITE GTSUB ", padx=8, pady=6
        )
        af.grid(row=2, column=0, columnspan=3, sticky="ew", padx=10, pady=4)
        self._auto_widgets: list = []

        def _auto_row(row, label, widget, btn=None):
            tk.Label(af, text=label, width=18, anchor="w").grid(
                row=row, column=0, sticky="w"
            )
            widget.grid(row=row, column=1, padx=4, pady=2, sticky="w")
            if btn:
                btn.grid(row=row, column=2, padx=4)
                self._auto_widgets.append(btn)
            self._auto_widgets.append(widget)

        # GT port
        self._port = tk.Entry(af, width=10)
        self._port.insert(0, str(s.piping_port))
        _auto_row(0, "GT port", self._port)

        # YAML file
        self._yaml_file = tk.Entry(af, width=68)
        self._yaml_file.insert(0, "")
        b_yf = tk.Button(
            af, text="Browse",
            command=lambda: self._browse_file(
                self._yaml_file, [("YAML", "*.yaml *.yml"), ("All", "*.*")]
            ),
        )
        _auto_row(1, "YAML file", self._yaml_file, b_yf)

        # System prefix
        self._prefix = tk.Entry(af, width=20)
        _auto_row(2, "System prefix", self._prefix)

        # Fluid state (Combobox — excluded from _auto_widgets, managed separately)
        tk.Label(af, text="Fluid state", width=18, anchor="w").grid(
            row=3, column=0, sticky="w"
        )
        self._fluid = ttk.Combobox(
            af, values=_FLUID_STATES, state="readonly", width=27
        )
        self._fluid.set(_FLUID_STATES[0])
        self._fluid.grid(row=3, column=1, padx=4, pady=2, sticky="w")

        # Template GTSUB
        self._template_gtsub = tk.Entry(af, width=68)
        self._template_gtsub.insert(0, s.piping_template_gtsub)
        b_tg = tk.Button(
            af, text="Browse",
            command=lambda: self._browse_file(
                self._template_gtsub, [("GTSUB", "*.gtsub"), ("All", "*.*")]
            ),
        )
        _auto_row(4, "Template GTSUB", self._template_gtsub, b_tg)

        # Component library
        self._component_lib = tk.Entry(af, width=68)
        self._component_lib.insert(0, s.piping_component_lib)
        b_cl = tk.Button(
            af, text="Browse",
            command=lambda: self._browse_file(
                self._component_lib, [("GT Object", "*.gto"), ("All", "*.*")]
            ),
        )
        _auto_row(5, "Component lib", self._component_lib, b_cl)

        # Fluid library
        self._fluid_lib = tk.Entry(af, width=68)
        self._fluid_lib.insert(0, s.piping_fluid_lib)
        b_fl = tk.Button(
            af, text="Browse",
            command=lambda: self._browse_file(
                self._fluid_lib, [("GT Object", "*.gto"), ("All", "*.*")]
            ),
        )
        _auto_row(6, "Fluid lib", self._fluid_lib, b_fl)

        # Output GTSUB
        self._output_gtsub = tk.Entry(af, width=68)
        b_out = tk.Button(
            af, text="Browse",
            command=lambda: self._browse_save_file(
                self._output_gtsub, [("GTSUB", "*.gtsub")]
            ),
        )
        _auto_row(7, "Output GTSUB", self._output_gtsub, b_out)

        # ---- Progress + status ----------------------------------------
        self._progress = ttk.Progressbar(self, length=720)
        self._progress.grid(row=3, column=0, columnspan=3, pady=8, padx=10)

        self._status = tk.Label(self, text="Idle")
        self._status.grid(row=4, column=0, columnspan=3)

        # ---- Buttons --------------------------------------------------
        btn_frame = tk.Frame(self)
        btn_frame.grid(row=5, column=0, columnspan=3, pady=8)

        self._run_btn = tk.Button(
            btn_frame, text="Run", width=12,
            bg="#2E7D32", fg="white",
            command=self._start,
        )
        self._run_btn.pack(side="left", padx=10)

        tk.Button(
            btn_frame, text="Cancel", width=10,
            command=self._app.cancel,
        ).pack(side="left", padx=10)

        self._update_state()

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------

    def _update_state(self) -> None:
        """Enable/disable UI sections based on workflow checkboxes."""
        do_build = self._do_build.get()
        do_auto  = self._do_auto.get()

        build_state = "normal" if do_build else "disabled"
        for w in self._build_widgets:
            w.configure(state=build_state)

        auto_state = "normal" if do_auto else "disabled"
        for w in self._auto_widgets:
            w.configure(state=auto_state)
        self._fluid.configure(state="readonly" if do_auto else "disabled")

        run_state = "normal" if (do_build or do_auto) else "disabled"
        self._run_btn.configure(state=run_state)

    # ------------------------------------------------------------------
    # Run orchestration
    # ------------------------------------------------------------------

    def _start(self) -> None:
        if self._app.is_running():
            messagebox.showwarning("Warning", "Another process is already running!")
            return
        self._app.start_run()
        self._progress["value"] = 0
        self._status.config(text="Starting...")
        self._run_btn.config(state="disabled")
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        reporter = self._app.make_reporter(self._progress, self._status)
        try:
            do_build = self._do_build.get()
            do_auto  = self._do_auto.get()

            from piping_creation.core.orchestrator import PipingOrchestrator  # noqa: PLC0415

            orchestrator = PipingOrchestrator(
                ask_string_cb         = self._make_ask_string_cb(),
                wait_for_selection_cb = self._make_wait_for_selection_cb(),
            )

            yaml_path: str | None = None
            total_steps = (1 if do_build else 0) + (1 if do_auto else 0)
            step = 0

            if do_build:
                reporter.update(step, total_steps, "Running SolidWorks blueprint extraction...")
                yaml_path = orchestrator.run_build(
                    self._yaml_out_dir.get(), self._sw_exe.get().strip() or None
                )
                step += 1
                # Auto-fill the YAML file entry for the automation section
                if yaml_path:
                    path_copy = yaml_path

                    def _fill_yaml_entry(p=path_copy):
                        self._yaml_file.delete(0, tk.END)
                        self._yaml_file.insert(0, p)

                    self._app.root.after(0, _fill_yaml_entry)
                reporter.update(step, total_steps, "Blueprint created.")

            if do_auto:
                reporter.update(step, total_steps, "Running GT-SUITE automation...")
                if yaml_path is None:
                    yaml_path = self._yaml_file.get()

                try:
                    port = int(self._port.get())
                except ValueError:
                    port = 25125

                orchestrator.run_automation(
                    port           = port,
                    yaml_path      = yaml_path,
                    prefix         = self._prefix.get(),
                    fluid_state    = self._fluid.get(),
                    template_gtsub = self._template_gtsub.get(),
                    component_lib  = self._component_lib.get(),
                    fluid_lib      = self._fluid_lib.get(),
                    output_path    = self._output_gtsub.get(),
                )
                step += 1
                reporter.update(step, total_steps, "GT-SUITE model created.")

            messagebox.showinfo("Done", "Piping workflow completed successfully!")

        except Exception as exc:
            logger.exception("Piping workflow failed")
            messagebox.showerror("Error", str(exc))
        finally:
            self._app.finish_run()
            self._app.root.after(0, self._update_state)

    # ------------------------------------------------------------------
    # Thread-safe dialog helpers
    # ------------------------------------------------------------------

    def _dialog_from_thread(self, dialog_fn):
        """
        Schedule dialog_fn on the main thread, block the worker until it returns,
        and pass back the result.
        """
        result: list = [None]
        event = threading.Event()

        def on_main():
            try:
                result[0] = dialog_fn()
            finally:
                event.set()

        self._app.root.after(0, on_main)
        event.wait()
        return result[0]

    def _make_ask_string_cb(self):
        """
        Returns a callable that, when called with a prompt, shows a text-input
        dialog on the main thread and returns the user's answer.
        Used to intercept input() calls for port descriptions in the Build step.
        """

        def ask(prompt: str) -> str:
            answer = self._dialog_from_thread(
                lambda: simpledialog.askstring(
                    "Port Description",
                    prompt,
                    parent=self._app.root,
                )
            )
            return answer or ""

        return ask

    def _make_wait_for_selection_cb(self):
        """
        Returns a callable that shows an information dialog on the main thread
        and blocks until the user clicks OK.
        Used to pause the Build step while the user selects components in SolidWorks.
        """

        def wait(message: str) -> None:
            self._dialog_from_thread(
                lambda: messagebox.showinfo(
                    "Select in SolidWorks",
                    message,
                    parent=self._app.root,
                )
            )

        return wait

    # ------------------------------------------------------------------
    # Browse helpers
    # ------------------------------------------------------------------

    def _browse_file(self, entry: tk.Entry, filetypes: list) -> None:
        path = filedialog.askopenfilename(filetypes=filetypes)
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    def _browse_save_file(self, entry: tk.Entry, filetypes: list) -> None:
        path = filedialog.asksaveasfilename(
            filetypes=filetypes,
            defaultextension=filetypes[0][1].lstrip("*"),
        )
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)

    def _browse_folder(self, entry: tk.Entry) -> None:
        path = filedialog.askdirectory()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)
