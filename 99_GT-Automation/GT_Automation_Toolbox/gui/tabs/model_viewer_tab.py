"""Tab "Model Viewer": scan a folder for GT models (.dat + .glx) and open the viewer."""

from __future__ import annotations

import logging
import os
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from model_viewer.core.discovery import ModelEntry, find_models, glx_for_dat
from write_results.Pipeline.Results_Extraction.sensor_topology import dat_for_glx

log = logging.getLogger(__name__)

_COLUMNS = (("Model", 220), ("Folder", 380), ("Results date", 130), ("GLX size (MB)", 100))


def resolve_pair(path) -> tuple[Path, Path | None]:
    """(dat, glx) for a picked .dat or .glx. glx is None for a .dat without results.

    A .glx without its .dat raises FileNotFoundError; any other suffix raises ValueError.
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".glx":
        return dat_for_glx(p), p
    if suffix == ".dat":
        return p, glx_for_dat(p)
    raise ValueError(f"Not a .dat or .glx file: {p}")


def _open_viewer(*args, **kwargs):
    # lazy: the tab works before the viewer window module exists
    from model_viewer.gui.viewer_window import open_viewer
    return open_viewer(*args, **kwargs)


class ModelViewerTab(ttk.Frame):

    def __init__(self, master, app) -> None:
        super().__init__(master)
        self._app = app
        self._entries: list[ModelEntry] = []
        self._shown: dict[str, ModelEntry] = {}      # tree item id -> entry
        self._root_dir = ""                          # root of the shown scan
        self._scan_cancel = threading.Event()
        self._scanning = False
        self._build()

    # ------------------------------------------------------------------ UI

    def _build(self) -> None:
        settings = getattr(self._app, "_settings", None) or getattr(self._app, "settings", None)
        self._settings = settings

        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Label(top, text="Root folder:").pack(side="left")
        self._root_var = tk.StringVar(value=getattr(settings, "root_dir", "") or "")
        self._root_entry = ttk.Entry(top, textvariable=self._root_var)
        self._root_entry.pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(top, text="Browse...", command=self._browse).pack(side="left")
        self._scan_btn = ttk.Button(top, text="Scan", command=self._scan)
        self._scan_btn.pack(side="left", padx=(6, 0))
        self._cancel_btn = ttk.Button(top, text="Cancel", command=self._cancel_scan,
                                      state="disabled")
        self._cancel_btn.pack(side="left", padx=(4, 0))

        mid = ttk.Frame(self)
        mid.pack(fill="x", padx=8, pady=2)
        ttk.Label(mid, text="Filter:").pack(side="left")
        self._filter_var = tk.StringVar()
        self._filter_var.trace_add("write", lambda *_: self._refill())
        ttk.Entry(mid, textvariable=self._filter_var).pack(side="left", fill="x",
                                                           expand=True, padx=4)
        self._count_var = tk.StringVar(value="0 models")
        ttk.Label(mid, textvariable=self._count_var, width=14, anchor="e").pack(side="left")

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, padx=8, pady=2)
        self._tree = ttk.Treeview(frame, columns=[c for c, _ in _COLUMNS],
                                  show="headings", selectmode="browse", height=14)
        for name, width in _COLUMNS:
            self._tree.heading(name, text=name)
            self._tree.column(name, width=width,
                              anchor="e" if name.endswith(")") else "w")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self._tree.bind("<Double-1>", lambda _e: self._open_selected())

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Button(bottom, text="Open", command=self._open_selected).pack(side="left")
        ttk.Button(bottom, text="Open file...",
                   command=self._open_file).pack(side="left", padx=6)
        self._status_var = tk.StringVar(value="Choose a root folder and press Scan.")
        ttk.Label(bottom, textvariable=self._status_var).pack(side="left", padx=8)

    # ------------------------------------------------------------------ scan

    def _browse(self) -> None:
        d = filedialog.askdirectory(initialdir=self._root_var.get() or None)
        if d:
            self._root_var.set(d)

    def _scan(self) -> None:
        if self._scanning:
            return
        root = self._root_var.get().strip()
        if not root or not os.path.isdir(root):
            messagebox.showerror("Model Viewer", f"Not a folder: {root!r}")
            return
        self._scanning = True
        self._scan_cancel = cancel = threading.Event()
        self._scan_btn.configure(state="disabled")
        self._cancel_btn.configure(state="normal")
        self._status_var.set("Scanning...")
        ui = self._app.ui

        def work() -> None:           # worker thread: no Tk calls here
            try:
                entries = find_models(root, cancel=cancel.is_set)
                err = None
            except Exception as exc:  # never let the thread die silently
                log.exception("model scan failed")
                entries, err = [], exc
            ui.post(lambda: self._scan_done(root, entries, err, cancel.is_set()))

        threading.Thread(target=work, daemon=True, name="model-scan").start()

    def _cancel_scan(self) -> None:
        self._scan_cancel.set()

    def _scan_done(self, root, entries, err, cancelled) -> None:
        self._scanning = False
        try:
            self._scan_btn.configure(state="normal")
            self._cancel_btn.configure(state="disabled")
        except tk.TclError:           # tab destroyed meanwhile
            return
        if err is not None:
            messagebox.showerror("Model Viewer", f"Scan failed: {err}")
            self._status_var.set("Scan failed.")
            return
        self._entries = entries
        self._root_dir = root
        self._status_var.set("Scan cancelled (partial list)." if cancelled else "Scan finished.")
        self._refill()

    # ------------------------------------------------------------------ list

    def _rel_folder(self, entry: ModelEntry) -> str:
        try:
            rel = os.path.relpath(entry.dat.parent, self._root_dir)
        except ValueError:            # different drive
            rel = str(entry.dat.parent)
        return "" if rel == "." else rel

    def _refill(self) -> None:
        needle = self._filter_var.get().strip().lower()
        self._tree.delete(*self._tree.get_children())
        self._shown = {}
        for e in self._entries:
            folder = self._rel_folder(e)
            rel_path = os.path.join(folder, e.dat.name)
            if needle and needle not in rel_path.lower():
                continue
            date = datetime.fromtimestamp(e.glx_mtime).strftime("%Y-%m-%d %H:%M")
            iid = self._tree.insert("", "end", values=(
                e.dat.name, folder, date, f"{e.glx_size / 1048576:.1f}"))
            self._shown[iid] = e
        n = len(self._shown)
        self._count_var.set(f"{n} model{'' if n == 1 else 's'}")

    # ------------------------------------------------------------------ open

    def _open_selected(self) -> None:
        sel = self._tree.selection()
        if not sel or sel[0] not in self._shown:
            messagebox.showinfo("Model Viewer", "Select a model first.")
            return
        e = self._shown[sel[0]]
        self._launch(e.dat, e.glx)

    def _open_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Open GT model or results",
            filetypes=[("GT model / results", "*.dat *.glx"),
                       ("GT model", "*.dat"), ("GT results", "*.glx")])
        if not path:
            return
        try:
            dat, glx = resolve_pair(path)
        except (FileNotFoundError, ValueError) as exc:
            log.warning("cannot open %s: %s", path, exc)
            messagebox.showerror("Model Viewer", str(exc))
            return
        self._launch(dat, glx)

    def _launch(self, dat, glx) -> None:
        s = self._settings
        try:
            _open_viewer(self, dat, glx,
                         cache_dir=(getattr(s, "glx_cache_dir", "") or None),
                         keep=getattr(s, "glx_cache_keep", True))
        except Exception as exc:
            log.exception("cannot open viewer for %s", dat)
            messagebox.showerror("Model Viewer", f"Cannot open the viewer: {exc}")
