"""
Piping Creation tab for the GT Automation Tool.

Workflow modes (controlled by checkboxes):
  Build only     — SolidWorks → YAML blueprint
  Automation only — existing YAML → GT-SUITE GTSUB
  Combined        — Build then Automation in one run

All SolidWorks selection prompts and port-description inputs are shown as
modal dialogs run on the main thread (UiQueue.call), so the GUI stays responsive
while the worker thread is blocked waiting for the user.
"""
from __future__ import annotations

import logging
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from gui import style
from gui.runner import TaskRunner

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
        wf = style.section(self, "Workflow")
        wf.grid(row=0, column=0, sticky="ew", padx=style.SECTION_PAD, pady=style.SECTION_PAD)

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
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(style.PAD_Y // 2, 0))

        # ---- Build section --------------------------------------------
        bf = style.section(self, "Build: SolidWorks → YAML")
        bf.grid(row=1, column=0, sticky="ew", padx=style.SECTION_PAD, pady=style.PAD_Y)

        self._sw_exe = ttk.Entry(bf)
        self._sw_exe.insert(0, s.piping_sw_exe)
        style.form_row(
            bf, 0, "SolidWorks executable", self._sw_exe,
            browse="open", filetypes=[("Executable", "*.exe"), ("All", "*.*")],
        )

        self._yaml_out_dir = ttk.Entry(bf)
        self._yaml_out_dir.insert(0, s.piping_output_dir)
        style.form_row(
            bf, 1, "YAML output dir", self._yaml_out_dir,
            browse="dir",
        )
        # Entries and Browse buttons that grey out with the section.
        self._build_widgets: list = self._switchable(bf)

        # ---- Automation section ---------------------------------------
        af = style.section(self, "Automation: YAML → GT-SUITE GTSUB")
        af.grid(row=2, column=0, sticky="ew", padx=style.SECTION_PAD, pady=style.PAD_Y)

        def _entry(value=""):
            e = ttk.Entry(af)
            if value:
                e.insert(0, value)
            return e

        def _file_row(row, label, entry, filetypes):
            style.form_row(af, row, label, entry, browse="open", filetypes=filetypes)

        # GT port (short field, does not stretch)
        self._port = _entry(str(s.piping_port))
        style.form_row(af, 0, "GT port", self._port, width=10)

        self._yaml_file = _entry()
        _file_row(1, "YAML file", self._yaml_file,
                  [("YAML", "*.yaml *.yml"), ("All", "*.*")])

        # System prefix (short field)
        self._prefix = _entry()
        style.form_row(af, 2, "System prefix", self._prefix, width=20)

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
            browse="save", filetypes=[("GTSUB", "*.gtsub")],
        )
        self._auto_widgets: list = self._switchable(af)

        # ---- Progress + status ----------------------------------------
        status_frame, self._progress, self._status = style.status_row(self)
        status_frame.grid(row=3, column=0, sticky="ew", padx=style.SECTION_PAD, pady=style.SECTION_PAD)

        # ---- Buttons --------------------------------------------------
        self._run_btn = style.primary_button(self, "Run", self._start)
        cancel_btn = style.secondary_button(self, "Cancel", self._app.cancel)
        bar = style.action_bar(self, self._run_btn, cancel_btn)
        bar.grid(row=4, column=0, sticky="w", padx=style.SECTION_PAD, pady=style.SECTION_PAD)

        self._runner = TaskRunner(
            self._app, self._progress, self._status, self._run_btn,
            name="Piping workflow",
        )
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

        style.set_enabled(self._build_widgets, do_build)
        style.set_enabled(self._auto_widgets + [self._fluid], do_auto)

        run_state = "normal" if (do_build or do_auto) else "disabled"
        self._run_btn.configure(state=run_state)

    # ------------------------------------------------------------------
    # Run orchestration
    # ------------------------------------------------------------------

    def _start(self) -> None:
        if self._runner.busy():
            return
        # Every value the run needs is read here, on the main thread.
        do_build = self._do_build.get()
        do_auto = self._do_auto.get()
        yaml_out_dir = self._yaml_out_dir.get()
        sw_exe = self._sw_exe.get().strip() or None
        yaml_file = self._yaml_file.get()
        port_text = self._port.get()
        prefix = self._prefix.get()
        fluid = self._fluid.get()
        template_gtsub = self._template_gtsub.get()
        component_lib = self._component_lib.get()
        fluid_lib = self._fluid_lib.get()
        output_gtsub = self._output_gtsub.get()
        try:
            port = int(port_text)
        except ValueError:
            messagebox.showerror(
                "Invalid input", f"Port must be a whole number: {port_text!r}"
            )
            return

        def fill_yaml_entry(path: str) -> None:
            self._yaml_file.delete(0, tk.END)
            self._yaml_file.insert(0, path)

        def work(reporter):
            from piping_creation.core.orchestrator import PipingOrchestrator  # noqa: PLC0415

            orchestrator = PipingOrchestrator(
                ask_string_cb         = self._make_ask_string_cb(),
                wait_for_selection_cb = self._make_wait_for_selection_cb(),
                select_file_cb        = self._make_select_file_cb(),
            )

            yaml_path: str | None = None
            total_steps = (1 if do_build else 0) + (1 if do_auto else 0)
            step = 0

            if do_build:
                reporter.update(step, total_steps, "Running SolidWorks blueprint extraction...")
                yaml_path = orchestrator.run_build(yaml_out_dir, sw_exe)
                step += 1
                # Auto-fill the YAML file entry for the automation section
                if yaml_path:
                    self._app.ui.post(lambda p=yaml_path: fill_yaml_entry(p))
                reporter.update(step, total_steps, "Blueprint created.")

            if do_auto:
                reporter.update(step, total_steps, "Running GT-SUITE automation...")
                if yaml_path is None:
                    yaml_path = yaml_file
                orchestrator.run_automation(
                    port           = port,
                    yaml_path      = yaml_path,
                    prefix         = prefix,
                    fluid_state    = fluid,
                    template_gtsub = template_gtsub,
                    component_lib  = component_lib,
                    fluid_lib      = fluid_lib,
                    output_path    = output_gtsub,
                )
                step += 1
                reporter.update(step, total_steps, "GT-SUITE model created.")

        def done(_) -> None:
            messagebox.showinfo("Done", "Piping workflow completed successfully!")
            self._update_state()

        def on_error(exc: BaseException) -> None:
            messagebox.showerror("Error", str(exc))
            self._update_state()

        def on_cancelled(_exc: BaseException) -> None:
            messagebox.showinfo("Cancelled", "Piping workflow cancelled by user.")
            self._update_state()

        self._runner.launch(work, done, on_cancelled=on_cancelled, on_error=on_error)

    # ------------------------------------------------------------------
    # Thread-safe dialog helpers
    # ------------------------------------------------------------------

    def _dialog_from_thread(self, dialog_fn):
        """Run dialog_fn on the main thread, block the worker, return its result."""
        return self._app.ui.call(dialog_fn)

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

    def _make_select_file_cb(self):
        """
        Returns a callable that asks for a component file on the main thread.
        Used by the Automation step for a blueprint entry without 'file_path'.
        """

        def select(title: str) -> str:
            path = self._dialog_from_thread(
                lambda: filedialog.askopenfilename(
                    title=title,
                    filetypes=[("GT component", "*.gtc *.gtsub"), ("All files", "*.*")],
                    parent=self._app.root,
                )
            )
            return path or ""

        return select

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
