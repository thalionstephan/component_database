import os
import tkinter as tk
from tkinter import ttk, messagebox

from delete_files.core.delete_files_core import (
    delete_files, find_files, summarize_by_extension,
)
from component_creation.config import DEFAULT_ROOT
from gui import style
from gui.runner import TaskRunner
from gui.style import (
    PAD_X, PAD_Y, SECTION_PAD, action_bar, danger_button, form_row, hint_label,
    secondary_button, section, status_row,
)


class DeleteTab(ttk.Frame):

    _OUTPUT_EXTENSIONS = [".dat", ".glx", ".out", ".err", ".wrn", ".sim", ".glxlog"]
    _SOURCE_EXTENSIONS = [".gtsub"]
    _EXTENSIONS = _OUTPUT_EXTENSIONS + _SOURCE_EXTENSIONS

    def __init__(self, master, app):
        super().__init__(master, padding=PAD_X)
        self._app = app
        self._build()

    def _build(self):
        self.columnconfigure(0, weight=1)

        # Root folder
        root_sec = section(self, "Root folder")
        root_sec.grid(row=0, column=0, sticky="ew", pady=(0, SECTION_PAD))
        self._root_entry = form_row(root_sec, 0, "Root folder", browse="dir",
                                    default=DEFAULT_ROOT)

        self._ext_vars = {}

        # Simulation output: ticked by default
        out_sec = section(self, "Simulation output")
        out_sec.grid(row=1, column=0, sticky="ew", pady=(0, SECTION_PAD))
        self._add_checks(out_sec, self._OUTPUT_EXTENSIONS, True)

        # GT source models: unticked by default
        src_sec = section(self, "GT source models — careful")
        src_sec.grid(row=2, column=0, sticky="ew", pady=(0, SECTION_PAD))
        self._add_checks(src_sec, self._SOURCE_EXTENSIONS, False)
        hint_label(src_sec, ".gtsub files are model sources of this repository, "
                            "not run output. Tick only if you really want them gone."
                   ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(PAD_Y, 0))

        # Progress + status
        frame, self._progress, self._status = status_row(self)
        frame.grid(row=3, column=0, sticky="ew", pady=(0, SECTION_PAD))

        # Actions: the only danger button, Cancel beside it
        self._run_btn = danger_button(self, "Delete files", self._start)
        cancel_btn = secondary_button(self, "Cancel", self._app.cancel)
        action_bar(self, self._run_btn, cancel_btn).grid(row=4, column=0, sticky="w")

        self._runner = TaskRunner(self._app, self._progress, self._status,
                                  self._run_btn, name="Deletion")

    def _add_checks(self, parent, extensions, default):
        parent.columnconfigure(1, weight=0)  # keep the checkboxes together
        for idx, ext in enumerate(extensions):
            var = tk.BooleanVar(value=default)
            self._ext_vars[ext] = var
            ttk.Checkbutton(parent, text=ext, variable=var).grid(
                row=0, column=idx, sticky="w", padx=(0, PAD_X * 2), pady=PAD_Y)

    def _start(self):
        if self._runner.busy():
            return
        approved = self._confirm_deletion()
        if approved is None:
            return
        root, extensions, files = approved

        def work(reporter):
            # Exactly what the preview showed: no rescan, and the controls are
            # not read again.
            results = delete_files(
                root_folder=root,
                extensions=extensions,
                progress_callback=reporter.update,
                cancel_callback=reporter.is_cancelled,
                files=files,
            )
            deleted = sum(1 for r in results if r.get("status") == "Deleted")
            return deleted, results

        def done(result):
            deleted, results = result
            rows = [(r.get("file"), r.get("status")) for r in results]
            style.table_window(self, "Delete Results",
                               [("File", 850), ("Status", 120)], rows,
                               geometry="1000x600")
            messagebox.showinfo("Finished", f"{deleted} files deleted.")

        self._runner.launch(work, done)

    def _confirm_deletion(self):
        """
        Show what would be deleted and ask first: deletion is permanent.

        Returns the approved (root, extensions, files), to be deleted exactly,
        or None when there is nothing to do or the user declined.
        """
        root = self._root_entry.get()
        extensions = [ext for ext, var in self._ext_vars.items() if var.get()]
        if not extensions:
            messagebox.showwarning("Warning", "No file extensions selected.")
            return None
        if not os.path.isdir(root):
            messagebox.showerror("Error", f"Directory does not exist:\n{root}")
            return None

        files = find_files(root, extensions)
        counts = summarize_by_extension(files, extensions)
        if not counts:
            messagebox.showinfo("Nothing to delete", "No matching files found.")
            return None

        lines = "\n".join(f"  {ext}: {n} file(s)" for ext, n in counts.items())
        warning = ""
        if ".gtsub" in counts:
            warning = ("\n\nWARNING: .gtsub files are GT source models, "
                       "not simulation output.")
        confirmed = messagebox.askyesno(
            "Confirm deletion",
            f"Permanently delete {len(files)} file(s) in total\n"
            f"under the root folder:\n{root}\n\n"
            f"Per file type:\n{lines}{warning}\n\n"
            f"This cannot be undone. Continue?",
            icon="warning",
            default="no",
        )
        return (root, extensions, files) if confirmed else None
