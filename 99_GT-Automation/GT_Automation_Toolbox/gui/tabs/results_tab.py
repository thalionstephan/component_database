import tkinter as tk
from tkinter import ttk, messagebox

from write_results.Pipeline.orchestrator import run_pipeline
from write_results.Pipeline.config import (
    PROJECT, PID_REVISION, PID_NUMBER,
    GLX_FILE_BoL, GLX_FILE_EoL, DEFAULT_PORT_POST, EXTRACTION_BACKEND,
)
from gui import style
from gui.runner import TaskRunner


class ResultsTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)

        # Project
        sec = style.section(self, "Project")
        sec.grid(row=0, column=0, sticky="ew", padx=style.PAD_X, pady=(style.SECTION_PAD, 0))
        self._project = style.form_row(sec, 0, "Project", default=PROJECT)
        self._pid_rev = style.form_row(sec, 1, "PID revision", default=PID_REVISION)
        self._pid_num = style.form_row(sec, 2, "PID number", default=PID_NUMBER)

        # Result files
        sec = style.section(self, "Result files")
        sec.grid(row=1, column=0, sticky="ew", padx=style.PAD_X, pady=(style.SECTION_PAD, 0))
        self._glx_bol = style.form_row(
            sec, 0, "GLX BoL", browse="open", default=str(GLX_FILE_BoL))
        self._glx_eol = style.form_row(
            sec, 1, "GLX EoL", browse="open", default=str(GLX_FILE_EoL))

        # Extraction
        sec = style.section(self, "Extraction")
        sec.grid(row=2, column=0, sticky="ew", padx=style.PAD_X, pady=(style.SECTION_PAD, 0))
        default = str(EXTRACTION_BACKEND or "sqlite").strip().lower()
        self._backend = tk.StringVar(value="gtpost" if default == "gtpost" else "sqlite")
        ttk.Radiobutton(sec, text="Database (no GT licence)", value="sqlite",
                        variable=self._backend, command=self._update_states
                        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=style.PAD_Y)
        ttk.Radiobutton(sec, text="GT-POST", value="gtpost",
                        variable=self._backend, command=self._update_states
                        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=style.PAD_Y)
        self._port_post = style.form_row(sec, 2, "POST port", default=DEFAULT_PORT_POST)

        # Outputs
        sec = style.section(self, "Outputs")
        sec.grid(row=3, column=0, sticky="ew", padx=style.PAD_X, pady=(style.SECTION_PAD, 0))
        self._do_components = tk.BooleanVar(value=True)
        self._do_pipes      = tk.BooleanVar(value=True)
        self._do_ts         = tk.BooleanVar(value=False)
        self._ts_mode       = tk.StringVar(value="all")
        ttk.Checkbutton(sec, text="Write components",
                        variable=self._do_components).grid(row=0, column=0, columnspan=3, sticky="w", pady=style.PAD_Y)
        ttk.Checkbutton(sec, text="Write pipe tables",
                        variable=self._do_pipes).grid(row=1, column=0, columnspan=3, sticky="w", pady=style.PAD_Y)
        ttk.Checkbutton(sec, text="Extract sensor time series", variable=self._do_ts,
                        command=self._update_states).grid(row=2, column=0, columnspan=3, sticky="w", pady=style.PAD_Y)
        ts_frame = ttk.Frame(sec)
        ts_frame.grid(row=3, column=0, columnspan=3, sticky="w", padx=(24, 0))
        self._ts_buttons = []
        for text, mode in [("All", "all"), ("EoL", "eol"), ("BoL", "bol"),
                           ("BoL100", "bol100"), ("EoL100", "eol100")]:
            rb = ttk.Radiobutton(ts_frame, text=text, value=mode, variable=self._ts_mode)
            rb.pack(side="left", padx=(0, style.PAD_X))
            self._ts_buttons.append(rb)

        # Progress and actions
        frame, self._progress, self._status = style.status_row(self)
        frame.grid(row=4, column=0, sticky="ew", padx=style.PAD_X, pady=(style.SECTION_PAD, 0))
        self._run_btn = style.primary_button(self, "Write results", self._start)
        cancel = style.secondary_button(self, "Cancel", self._app.cancel)
        bar = style.action_bar(self, self._run_btn, cancel)
        bar.grid(row=5, column=0, sticky="w", padx=style.PAD_X, pady=style.SECTION_PAD)
        self._runner = TaskRunner(self._app, self._progress, self._status,
                                  self._run_btn, name="Pipeline")
        self._update_states()

    def _update_states(self):
        """Grey out what does not apply: the port outside GT-POST, the time-series
        modes without the time-series tick."""
        self._port_post.config(
            state="normal" if self._backend.get() == "gtpost" else "disabled")
        mode_state = "normal" if self._do_ts.get() else "disabled"
        for rb in self._ts_buttons:
            rb.config(state=mode_state)

    def _collect_params(self):
        """Read the form. These are Tk calls, so this runs on the main thread only;
        the worker is handed the values and reads no widget."""
        var = getattr(self, "_backend", None)
        backend = var.get() if var is not None else None
        return dict(
            project=self._project.get(),
            pid_revision=self._pid_rev.get(),
            pid_number=self._pid_num.get(),
            glx_bol=self._glx_bol.get(),
            glx_eol=self._glx_eol.get(),
            do_components=self._do_components.get(),
            do_pipes=self._do_pipes.get(),
            extract_time_series=self._do_ts.get(),
            ts_case_mode=self._get_ts_mode(),
            port_post=self._read_port(backend),
            backend=backend,
        )

    def _read_port(self, backend):
        text = str(self._port_post.get()).strip()
        try:
            return int(text)
        except ValueError:
            if backend == "gtpost":
                raise
        return int(DEFAULT_PORT_POST)

    def _start(self):
        if self._runner.busy():
            return
        try:
            params = self._collect_params()
        except ValueError as e:
            messagebox.showerror("Error", f"Invalid value in the form: {e}")
            return
        self._runner.launch(
            lambda reporter: run_pipeline(**params, progress_callback=reporter.update),
            self._show_result,
            on_cancelled=lambda exc: messagebox.showinfo(
                "Cancelled", self._describe_stopped("Pipeline cancelled by user.", exc)),
            on_error=lambda exc: messagebox.showerror(
                "Error", self._describe_stopped(str(exc), exc)),
        )

    @staticmethod
    def _describe(result):
        """Counts per category, the errors, and where the produced files are."""
        lines = [f"Result: {result.status}"]
        for name, label in (("components", "Component workbooks"), ("pipes", "Pipes"),
                            ("time_series", "Time-series files")):
            c = getattr(result, name)
            if c.requested:
                line = f"{label}: {c.written} of {c.requested} written"
                for word, number in (("failed", c.failed), ("skipped", c.skipped),
                                     ("not processed", c.unprocessed)):
                    if number:
                        line += f", {number} {word}"
                lines.append(line)
        lines.extend(result.errors)
        if result.failed_xlsx:
            lines.append(f"Failure report: {result.failed_xlsx}")
        if result.summary_json:
            lines.append(f"Summary: {result.summary_json}")
        return "\n".join(lines)

    @classmethod
    def _describe_stopped(cls, headline, exc):
        """The exception's own message first, then the run result it carries, if any."""
        result = getattr(exc, "run_result", None)
        return headline if result is None else f"{headline}\n\n{cls._describe(result)}"

    @classmethod
    def _show_result(cls, result) -> None:
        text = cls._describe(result)
        if result.status == "successful":
            messagebox.showinfo("Done", text)
        else:
            messagebox.showwarning("Finished with problems", text)

    def _get_ts_mode(self) -> str:
        mode = self._ts_mode.get()
        return mode if mode in ("eol", "bol", "bol100", "eol100") else "all"
