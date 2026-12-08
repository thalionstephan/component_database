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

from gui import style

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
        self.columnconfigure(0, weight=1)

        # ---- Workflow selection ----------------------------------------
        wf = style.section(self, " Workflow ")
        wf.grid(row=0, column=0, sticky="ew", padx=10, pady=8)

        self._do_build = tk.BooleanVar(value=True)
        self._do_auto  = tk.BooleanVar(value=False)

        ttk.Checkbutton(
            wf, text="Create pipe blueprint  (SolidWorks → YAML)",
            variable=self._do_build, command=self._update_state,
        ).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(
            wf, text="Create GT model from blueprint  (YAML → GTSUB)",
            variable=self._do_auto, command=self._update_state,
        ).grid(row=1, column=0, columnspan=3, sticky="w")
        style.hint_label(
            wf, "Both checked → combined workflow: Build then Automation",
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 0))

        # ---- Build section --------------------------------------------
        bf = style.section(self, " Build: SolidWorks → YAML ")
        bf.grid(row=1, column=0, sticky="ew", padx=10, pady=4)

        self._sw_exe = ttk.Entry(bf)
        self._sw_exe.insert(0, s.piping_sw_exe)
        style.form_row(
            bf, 0, "SolidWorks executable", self._sw_exe,
            browse=lambda: self._browse_file(
                self._sw_exe, [("Executable", "*.exe"), ("All", "*.*")]
            ),
        )

        self._yaml_out_dir = ttk.Entry(bf)
        self._yaml_out_dir.insert(0, s.piping_output_dir)
        style.form_row(
            bf, 1, "YAML output dir", self._yaml_out_dir,
            browse=lambda: self._browse_folder(self._yaml_out_dir),
        )
        # Entries and Browse buttons that grey out with the section.
        self._build_widgets: list = self._switchable(bf)

        # ---- Automation section ---------------------------------------
        af = style.section(self, " Automation: YAML → GT-SUITE GTSUB ")
        af.grid(row=2, column=0, sticky="ew", padx=10, pady=4)

        def _entry(value=""):
            e = ttk.Entry(af)
            if value:
                e.insert(0, value)
            return e

        def _file_row(row, label, entry, filetypes):
            style.form_row(
                af, row, label, entry,
                browse=lambda: self._browse_file(entry, filetypes),
            )

        # GT port (short field, does not stretch)
        self._port = _entry(str(s.piping_port))
        self._port.config(width=10)
        style.form_row(af, 0, "GT port", self._port)
        self._port.grid_configure(sticky="w")

        self._yaml_file = _entry()
        _file_row(1, "YAML file", self._yaml_file,
                  [("YAML", "*.yaml *.yml"), ("All", "*.*")])

        # System prefix (short field)
        self._prefix = _entry()
        self._prefix.config(width=20)
        style.form_row(af, 2, "System prefix", self._prefix)
        self._prefix.grid_configure(sticky="w")

        # Fluid state (Combobox: state managed separately in _update_state)
        self._fluid = ttk.Combobox(
            af, values=_FLUID_STATES, state="readonly", width=27
        )
        self._fluid.set(_FLUID_STATES[0])
        style.form_row(af, 3, "Fluid state", self._fluid)
        self._fluid.grid_configure(sticky="w")

        self._template_gtsub = _entry(s.piping_template_gtsub)
        _file_row(4, "Template GTSUB", self._template_gtsub,
                  [("GTSUB", "*.gtsub"), ("All", "*.*")])

        self._component_lib = _entry(s.piping_component_lib)
        _file_row(5, "Component library", self._component_lib,
                  [("GT Object", "*.gto"), ("All", "*.*")])

        self._fluid_lib = _entry(s.piping_fluid_lib)
        _file_row(6, "Fluid library", self._fluid_lib,
                  [("GT Object", "*.gto"), ("All", "*.*")])

        self._output_gtsub = _entry()
        style.form_row(
            af, 7, "Output GTSUB", self._output_gtsub,
            browse=lambda: self._browse_save_file(
                self._output_gtsub, [("GTSUB", "*.gtsub")]
            ),
        )
        self._auto_widgets: list = self._switchable(af)

        # ---- Progress + status ----------------------------------------
        status_frame, self._progress, self._status = style.status_row(self)
        status_frame.grid(row=3, column=0, sticky="ew", padx=10, pady=8)

        # ---- Buttons --------------------------------------------------
        self._run_btn = style.primary_button(self, "Run", self._start)
        cancel_btn = style.secondary_button(self, "Cancel", self._app.cancel)
        bar = style.action_bar(self, self._run_btn, cancel_btn)
        bar.grid(row=4, column=0, sticky="w", padx=10, pady=8)

        self._update_state()

    @staticmethod
    def _switchable(frame) -> list:
        """Entries and buttons of a section (the combobox is handled apart)."""
        return [
            w for w in frame.winfo_children()
            if isinstance(w, (ttk.Entry, ttk.Button))
            and not isinstance(w, ttk.Combobox)
        ]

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
