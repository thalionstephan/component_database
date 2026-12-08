import sys
import os
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

# Ensure project root is importable regardless of cwd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toolbox.config_loader import load_settings
from toolbox.logging_setup import setup_logging
from toolbox.progress import ProgressReporter, UiQueue

from gui import style
from gui.tabs.component_tab import ComponentTab
from gui.tabs.version_tab import VersionTab
from gui.tabs.results_tab import ResultsTab
from gui.tabs.delete_tab import DeleteTab
from gui.tabs.piping_tab import PipingTab
from gui.tabs.visualization_tab import VisualizationTab
from gui.tabs.model_viewer_tab import ModelViewerTab


class App:

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("GT Automation Tool")
        root.geometry("1050x820")
        style.apply_theme(root)   # one look for every tab (GUI review, finding 7)

        self._settings = load_settings()
        self._cancel_ref: list = [False]
        self._running = False

        # Worker threads hand work to the main thread through this queue and never
        # call Tk themselves. Started here, on the main thread.
        self.ui = UiQueue(root)
        self.ui.start()

        notebook = ttk.Notebook(root)

        comp_tab    = ComponentTab(notebook, self)
        version_tab = VersionTab(notebook, self)
        results_tab = ResultsTab(notebook, self)
        delete_tab  = DeleteTab(notebook, self)
        piping_tab  = PipingTab(notebook, self)
        vis_tab     = VisualizationTab(notebook, self)
        mv_tab      = ModelViewerTab(notebook, self)

        notebook.add(comp_tab,    text="Component Creation")
        notebook.add(version_tab, text="Version Update")
        notebook.add(results_tab, text="Write Results")
        notebook.add(delete_tab,  text="Delete Files")
        notebook.add(piping_tab,  text="Piping Creation")
        notebook.add(vis_tab,     text="Visualization")
        notebook.add(mv_tab,      text="Model Viewer")

        # Shared log panel — visible across all tabs. Packed at the bottom BEFORE the
        # notebook so it keeps its height: packed after it, a tab that asks for more
        # height than the window has squeezed the log to nothing (GUI review, finding 1).
        log_frame = tk.LabelFrame(root, text=" Log ", padx=4, pady=2)
        log_frame.pack(side="bottom", fill="x", padx=8, pady=(0, 6))

        self._log_panel = ScrolledText(
            log_frame,
            height=7,
            state="disabled",
            bg=style.PANEL_BG,        # the colour scheme: neutral, no dark console
            fg=style.TEXT_FG,
            font=("Consolas", 9),
            relief="flat",
            wrap="word",
        )
        self._log_panel.pack(fill="both", expand=True)

        style.secondary_button(log_frame, "Clear log", self._clear_log).pack(
            anchor="e", padx=2, pady=2)

        notebook.pack(expand=1, fill="both")

        setup_logging(log_widget=self._log_panel, ui_queue=self.ui)

    # ------------------------------------------------------------------
    # Interface used by tab modules
    # ------------------------------------------------------------------

    def is_running(self) -> bool:
        return self._running

    def start_run(self) -> None:
        """Reset cancel flag and mark running. Call from main thread before spawning worker."""
        self._cancel_ref = [False]
        self._running = True

    def finish_run(self) -> None:
        """Mark run complete. Call from worker thread's finally block."""
        self._running = False

    def cancel(self) -> None:
        self._cancel_ref[0] = True

    def make_reporter(self, progress_bar, status_label) -> ProgressReporter:
        return ProgressReporter(progress_bar, status_label, self._cancel_ref, self.root,
                                ui_queue=self.ui)

    def show_result_window(self, title: str, results: list) -> None:
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("950x500")

        cols = ("Supplier", "PDM", "Component", "Result")
        tree = ttk.Treeview(win, columns=cols, show="headings")
        for c in cols:
            tree.heading(c, text=c)
            tree.column(c, width=200)
        for r in results:
            # `is not None`, not `or`: a genuine 0.0 % result is falsy and
            # would otherwise fall through to `status` and render as blank -
            # the best possible outcome shown as if nothing had been measured.
            result = r.get("error")
            if result is None:
                result = r.get("status")
            tree.insert("", "end", values=(
                r.get("supplier"), r.get("pdm"), r.get("component"), result,
            ))
        tree.pack(fill="both", expand=True)

    # ------------------------------------------------------------------

    def _clear_log(self) -> None:
        self._log_panel.configure(state="normal")
        self._log_panel.delete("1.0", "end")
        self._log_panel.configure(state="disabled")
