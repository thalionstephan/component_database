import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from delete_files.core.delete_files_core import (
    delete_files, find_files, summarize_by_extension,
)
from component_creation.config import DEFAULT_ROOT


class DeleteTab(ttk.Frame):

    _EXTENSIONS = [".dat", ".glx", ".out", ".err", ".gtsub", ".wrn", ".sim", ".glxlog"]

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._build()

    def _build(self):
        tk.Label(self, text="Root Folder").grid(row=0, column=0, sticky="w", padx=5, pady=5)
        self._root_entry = tk.Entry(self, width=75)
        self._root_entry.insert(0, DEFAULT_ROOT)
        self._root_entry.grid(row=0, column=1, padx=5)
        tk.Button(self, text="Browse",
                  command=lambda: self._browse_folder(self._root_entry)).grid(row=0, column=2, padx=5)

        tk.Label(self, text="Select file types to delete:").grid(
            row=1, column=0, sticky="nw", padx=5, pady=10)

        ext_frame = tk.Frame(self)
        ext_frame.grid(row=1, column=1, sticky="w")

        self._ext_vars = {}
        for idx, ext in enumerate(self._EXTENSIONS):
            var = tk.BooleanVar(value=True)
            self._ext_vars[ext] = var
            tk.Checkbutton(ext_frame, text=ext, variable=var).grid(
                row=idx % 4, column=idx // 4, sticky="w", padx=10)

        self._progress = ttk.Progressbar(self, length=650)
        self._progress.grid(row=2, column=0, columnspan=3, pady=10)

        self._status = tk.Label(self, text="Idle")
        self._status.grid(row=3, column=0, columnspan=3)

        btn_frame = tk.Frame(self)
        btn_frame.grid(row=4, column=0, columnspan=3, pady=10)
        self._run_btn = tk.Button(
            btn_frame, text="Delete Files", bg="red", fg="white",
            command=self._start)
        self._run_btn.pack(side="left", padx=10)
        tk.Button(btn_frame, text="Cancel",
                  command=self._app.cancel).pack(side="left", padx=10)

    def _start(self):
        if self._app.is_running():
            messagebox.showwarning("Warning", "Another process is already running!")
            return
        approved = self._confirm_deletion()
        if approved is None:
            return
        self._app.start_run()
        self._progress["value"] = 0
        self._status.config(text="Starting...")
        self._run_btn.config(state="disabled")
        threading.Thread(target=self._run, args=(approved,), daemon=True).start()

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

        lines = "\n".join(f"  {ext}: {n}" for ext, n in counts.items())
        confirmed = messagebox.askyesno(
            "Confirm deletion",
            f"Permanently delete {len(files)} files under\n{root}\n\n"
            f"{lines}\n\nThis cannot be undone. Continue?",
            icon="warning",
        )
        return (root, extensions, files) if confirmed else None

    def _run(self, approved):
        reporter = self._app.make_reporter(self._progress, self._status)
        try:
            root, extensions, files = approved

            # Exactly what the preview showed: no rescan, and the controls are
            # not read again.
            results = delete_files(
                root_folder=root,
                extensions=extensions,
                progress_callback=reporter.update,
                cancel_callback=reporter.is_cancelled,
                files=files,
            )
            self._show_results(results)
        except Exception as e:
            messagebox.showerror("Error", str(e))
        finally:
            self._app.finish_run()
            self._run_btn.config(state="normal")

    def _show_results(self, results: list) -> None:
        win = tk.Toplevel(self._app.root)
        win.title("Delete Results")
        win.geometry("1000x600")

        cols = ("File", "Status")
        tree = ttk.Treeview(win, columns=cols, show="headings")
        tree.heading("File", text="File")
        tree.heading("Status", text="Status")
        tree.column("File", width=850)
        tree.column("Status", width=120)
        for r in results:
            tree.insert("", "end", values=(r.get("file"), r.get("status")))
        tree.pack(fill="both", expand=True)

        deleted = sum(1 for r in results if r.get("status") == "Deleted")
        messagebox.showinfo("Finished", f"{deleted} files deleted.")

    def _browse_folder(self, entry):
        path = filedialog.askdirectory()
        if path:
            entry.delete(0, tk.END)
            entry.insert(0, path)
