import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from write_results.Pipeline.orchestrator import run_pipeline
from write_results.Pipeline.config import (
    PROJECT, PID_REVISION, PID_NUMBER,
    GLX_FILE_BoL, GLX_FILE_EoL, DEFAULT_PORT_POST,
)
from toolbox.progress import OperationCancelled


class ResultsTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        tk.Label(self, text="Project").grid(row=0, column=0)
        self._project = tk.Entry(self, width=65)
        self._project.insert(0, PROJECT)
        self._project.grid(row=0, column=1)

        tk.Label(self, text="PID Revision").grid(row=1, column=0)
        self._pid_rev = tk.Entry(self)
        self._pid_rev.insert(0, PID_REVISION)
        self._pid_rev.grid(row=1, column=1)

        tk.Label(self, text="PID Number").grid(row=2, column=0)
        self._pid_num = tk.Entry(self)
        self._pid_num.insert(0, PID_NUMBER)
        self._pid_num.grid(row=2, column=1)

        tk.Label(self, text="GLX BoL").grid(row=3, column=0)
        self._glx_bol = tk.Entry(self, width=65)
        self._glx_bol.insert(0, str(GLX_FILE_BoL))
        self._glx_bol.grid(row=3, column=1)
        tk.Button(self, text="Browse",
                  command=lambda: self._browse_file(self._glx_bol)).grid(row=3, column=2)

        tk.Label(self, text="GLX EoL").grid(row=4, column=0)
        self._glx_eol = tk.Entry(self, width=65)
        self._glx_eol.insert(0, str(GLX_FILE_EoL))
        self._glx_eol.grid(row=4, column=1)
        tk.Button(self, text="Browse",
                  command=lambda: self._browse_file(self._glx_eol)).grid(row=4, column=2)

        tk.Label(self, text="POST Port").grid(row=5, column=0)
        self._port_post = tk.Entry(self)
        self._port_post.insert(0, DEFAULT_PORT_POST)
        self._port_post.grid(row=5, column=1, sticky="w")

        self._do_components = tk.BooleanVar(value=True)
        self._do_pipes      = tk.BooleanVar(value=True)
        self._do_ts         = tk.BooleanVar(value=False)
        self._ts_all        = tk.BooleanVar(value=True)
        self._ts_eol        = tk.BooleanVar(value=False)
        self._ts_bol        = tk.BooleanVar(value=False)
        self._ts_bol100     = tk.BooleanVar(value=False)
        self._ts_eol100     = tk.BooleanVar(value=False)

        tk.Checkbutton(self, text="Write Components",
                       variable=self._do_components).grid(row=6, column=1, sticky="w")
        tk.Checkbutton(self, text="Write Pipe Tables",
                       variable=self._do_pipes).grid(row=7, column=1, sticky="w")

        ts_frame = tk.Frame(self)
        ts_frame.grid(row=8, column=1, sticky="w")
        tk.Checkbutton(ts_frame, text="Extract Sensor Time Series",
                       variable=self._do_ts).pack(side="left")
        for text, var, mode in [
            ("All",    self._ts_all,    "all"),
            ("EoL",    self._ts_eol,    "eol"),
            ("BoL",    self._ts_bol,    "bol"),
            ("BoL100", self._ts_bol100, "bol100"),
            ("EoL100", self._ts_eol100, "eol100"),
        ]:
            tk.Checkbutton(ts_frame, text=text, variable=var,
                           command=lambda m=mode: self._set_ts_mode(m)
                           ).pack(side="left", padx=(15 if text == "All" else 0, 0))

        self._progress = ttk.Progressbar(self, length=600)
        self._progress.grid(row=9, column=0, columnspan=3, pady=10)

        self._status = tk.Label(self, text="Idle")
        self._status.grid(row=10, column=0, columnspan=3)

        btn_frame = tk.Frame(self)
        btn_frame.grid(row=11, column=0, columnspan=3, pady=10)
        self._run_btn = tk.Button(btn_frame, text="Run Pipeline",
                                  bg="blue", fg="white", command=self._start)
        self._run_btn.pack(side="left", padx=10)
        tk.Button(btn_frame, text="Cancel",
                  command=self._app.cancel).pack(side="left", padx=10)

    def _collect_params(self):
        """Read the form. These are Tk calls, so this runs on the main thread only;
        the worker is handed the values and reads no widget."""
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
            port_post=int(self._port_post.get()),
        )

    def _start(self):
        if self._app.is_running():
            messagebox.showwarning("Warning", "Process already running!")
            return
        try:
            params = self._collect_params()
        except ValueError as e:
            messagebox.showerror("Error", f"Invalid value in the form: {e}")
            return
        self._progress["value"] = 0
        self._status.config(text="Starting...")
        self._app.start_run()
        self._run_btn.config(state="disabled")
        reporter = self._app.make_reporter(self._progress, self._status)
        threading.Thread(target=self._run, args=(params, reporter), daemon=True).start()

    def _run(self, params, reporter):
        """Worker thread. Runs the pipeline and nothing else. It calls no Tk
        function at all: the form was read on the main thread, and the outcome is
        posted to the app's UI queue, which the main thread polls; `_finish` runs
        there."""
        outcome = ("error", None)
        try:
            result = run_pipeline(**params, progress_callback=reporter.update)
            outcome = ("result", result)
        except OperationCancelled as e:
            outcome = ("cancelled", e)
        except Exception as e:
            outcome = ("error", e)
        finally:
            self._app.ui.post(lambda: self._finish(*outcome))

    def _finish(self, kind, payload):
        """Main thread: show what happened, then release the run."""
        try:
            if kind == "result":
                self._show_result(payload)
            elif kind == "cancelled":
                self._status.config(text="Cancelled")
                messagebox.showinfo("Cancelled", self._describe_stopped(
                    "Pipeline cancelled by user.", payload))
            else:
                self._status.config(text="Failed")
                messagebox.showerror("Error", self._describe_stopped(str(payload), payload))
        finally:
            self._app.finish_run()
            self._run_btn.config(state="normal")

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

    def _set_ts_mode(self, mode: str) -> None:
        for var in (self._ts_all, self._ts_eol, self._ts_bol, self._ts_bol100, self._ts_eol100):
            var.set(False)
        {
            "all":    self._ts_all,
            "eol":    self._ts_eol,
            "bol":    self._ts_bol,
            "bol100": self._ts_bol100,
            "eol100": self._ts_eol100,
        }.get(mode, self._ts_all).set(True)

    def _get_ts_mode(self) -> str:
        if self._ts_eol.get():    return "eol"
        if self._ts_bol.get():    return "bol"
        if self._ts_bol100.get(): return "bol100"
        if self._ts_eol100.get(): return "eol100"
        return "all"

    def _browse_file(self, entry):
        path = filedialog.askopenfilename()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)
