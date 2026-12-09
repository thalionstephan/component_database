# -*- coding: utf-8 -*-
"""Visualization tab (WP-11): measurement data from MDF/MF4 files next to GT results.

Why: the measurement tool (`Events_Media_GT_v3/v4b`) was a separate script that needed
GT-ISE to produce the GT side. This tab ports its workflow into the toolbox and reads
the GT side straight from the result `.glx` without a licence (via
`visualization.core.gt_source`). The tab holds only GUI code; every numeric or file
operation is a call into `visualization.core`.

Threading is `gui.runner.TaskRunner` (non-exclusive: a plot does not take the app-wide
run lock): the form is read on the main thread, the worker thread (files, database,
filters) calls no Tk function, and drawing happens on the main thread.
"""
from __future__ import annotations

import logging
import tkinter as tk
from dataclasses import replace
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional, Sequence, Tuple

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from gui import style
from gui.runner import TaskRunner
from visualization.core import catalog, compare, export, signals
from visualization.core.gt_source import GtResult, load_gt_pickle
from visualization.core.mdf_source import MeasurementSet
from write_results.Pipeline.config import GLX_CACHE_DIR, GLX_CACHE_KEEP, GLX_FILE_BoL

try:                                    # optional hover read-out
    import mplcursors
except Exception:                       # not installed or broken: the plot still works
    mplcursors = None

logger = logging.getLogger(__name__)

MAX_POINTS = 10000
FILTERS = ("None", "Moving average", "PT1")
EMPTY_HINT = "Load a measurement or GT result, choose signals, then press Plot selected."
_BOX_OFF, _BOX_ON = "☐", "☑"
_SELECTED_BG = style.SELECT_TINT
_TIED_BG = style.NEUTRAL_TINT

Range = Tuple[str, float, float]        # (label, start, end)


# ----------------------------------------------------------------------
# Data helpers without Tk (called from the worker thread, testable alone)
# ----------------------------------------------------------------------

def process_trace(trace: signals.Trace, opts: dict, ranges: Sequence[Range],
                  is_gt: bool, ranges_native: bool = False) -> List[signals.Trace]:
    """Filter, then shift (GT only) and cut to the state ranges; no range = the whole trace.

    `ranges_native` (GT traces only): the ranges are in native GT time, so each is cut before
    the offset is applied; otherwise they are in measurement time and cut after the shift."""
    mode = opts.get("mode", "None")
    if mode == "Moving average":
        trace = signals.moving_average(trace, opts["param"])
    elif mode == "PT1":
        trace = signals.pt1(trace, opts["param"])
    offset = opts.get("offset", 0.0)
    native = is_gt and ranges_native
    if is_gt and not native:
        trace = signals.shift(trace, offset)
    if not ranges:
        return [signals.shift(trace, offset)] if native else [trace]
    pieces = []
    for label, start, end in ranges:
        piece = signals.slice_time(trace, start, end)
        if native:
            piece = signals.shift(piece, offset)
        if len(piece):
            pieces.append(replace(piece, name=f"{piece.name} @ {label}"))
    return pieces


def _read_gt(spec: dict, name: str) -> Optional[signals.Trace]:
    pkl, gt = spec.get("pkl"), spec.get("gt")
    gt_names = spec.get("gt_names", ())
    if pkl is not None and name in pkl.traces and not (gt is not None and name in gt_names):
        return pkl.traces[name]
    if gt is not None:
        return gt.trace(name, spec.get("case", ""))
    return None


def _new_problems(spec: dict, before: Dict[str, int]) -> List[str]:
    out: List[str] = []
    for key in ("mset", "gt"):
        src = spec.get(key)
        if src is not None:
            out.extend(src.problems[before.get(key, 0):])
    return out


def _problem_counts(spec: dict) -> Dict[str, int]:
    return {k: len(spec[k].problems) for k in ("mset", "gt") if spec.get(k) is not None}


def build_traces(spec: dict) -> Tuple[List[signals.Trace], List[str]]:
    """Read and process the chosen measurement channels and GT sensors."""
    before = _problem_counts(spec)
    traces: List[signals.Trace] = []
    mset = spec.get("mset")
    for name in spec.get("meas", ()):
        tr = mset.trace(name) if mset is not None else None
        if tr is not None:
            traces.extend(process_trace(tr, spec["opts"], spec.get("ranges", ()), False))
    for name in spec.get("gts", ()):
        tr = _read_gt(spec, name)
        if tr is not None:
            traces.extend(process_trace(tr, spec["opts"], spec.get("gt_ranges", ()), True,
                                         spec.get("gt_ranges_native", False)))
    return traces, _new_problems(spec, before)


def build_pair(spec: dict, meas: str, gt_name: str):
    """(measurement, gt, difference, problems); the state ranges are not applied to a pair."""
    before = _problem_counts(spec)
    m = spec["mset"].trace(meas) if spec.get("mset") is not None else None
    g = _read_gt(spec, gt_name)
    if m is None or g is None:
        return None, None, None, _new_problems(spec, before)
    m = process_trace(m, spec["opts"], (), False)[0]
    g = process_trace(g, spec["opts"], (), True)[0]
    try:
        diff = compare.difference(m, g)
    except compare.UnitMismatch as exc:     # incompatible units: show both, no difference
        problems = _new_problems(spec, before)
        problems.append(str(exc))
        return m, g, None, problems
    return m, g, diff, _new_problems(spec, before)


# ----------------------------------------------------------------------
# Small widgets
# ----------------------------------------------------------------------

class _FilterTree(ttk.Frame):
    """Multi-select Treeview with a substring search; the selection survives filtering.

    Items are ``(path, name, values)``: `path` is the tuple of group names above the leaf.
    """

    def __init__(self, master, columns: Sequence[str] = (), height: int = 10):
        super().__init__(master)
        self._items: list = []
        self._selected: set = set()
        self._visible: set = set()
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Search").pack(side="left")
        self._needle = tk.StringVar()
        self._needle.trace_add("write", lambda *_: self._rebuild())
        ttk.Entry(top, textvariable=self._needle).pack(
            side="left", fill="x", expand=True, padx=style.PAD_X)
        self.tree = ttk.Treeview(self, columns=tuple(columns), height=height,
                                 show="tree headings" if columns else "tree",
                                 selectmode="extended")
        self.tree.heading("#0", text="Name")
        for c in columns:
            self.tree.heading(c, text=c.title())
            self.tree.column(c, width=60, stretch=False)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

    def set_items(self, items) -> None:
        self._items = list(items)
        self._selected = set()
        self._rebuild()

    def selected(self) -> List[str]:
        return sorted(self._selected)

    def names(self) -> List[str]:
        return [name for _, name, _ in self._items]

    def _on_select(self, _event=None) -> None:
        now = {i[5:] for i in self.tree.selection() if i.startswith("leaf:")}
        self._selected = (self._selected - self._visible) | now

    def _rebuild(self) -> None:
        needle = self._needle.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        visible = set()
        for path, name, values in self._items:
            if needle and needle not in name.lower():
                continue
            parent = ""
            for i in range(len(path)):
                gid = "grp:" + "/".join(path[:i + 1])
                if not self.tree.exists(gid):
                    self.tree.insert(parent, "end", iid=gid, text=path[i], open=bool(needle))
                parent = gid
            self.tree.insert(parent, "end", iid="leaf:" + name, text=name, values=tuple(values))
            visible.add(name)
        self._visible = visible
        keep = ["leaf:" + n for n in self._selected & visible]
        if keep:
            self.tree.selection_set(keep)


class _StateList(ttk.Frame):
    """State events with a check-box column; a click on it toggles the row."""

    def __init__(self, master, height: int = 5):
        super().__init__(master)
        self._events: list = []
        cols = ("sel", "state", "start", "end", "description")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=height,
                                 selectmode="none")
        # GT state names ("15 IncreaseMethanolToNetZero") are far longer than the measurement
        # codes ("20/10/20"), so the state column shares the spare width with the description.
        for c, w in zip(cols, (28, 150, 50, 50, 80)):
            self.tree.heading(c, text="" if c == "sel" else c.title())
            self.tree.column(c, width=w, stretch=(c in ("state", "description")))
        self.tree.tag_configure("on", background=_SELECTED_BG)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self._on_click)
        self._on: set = set()

    def set_events(self, events) -> None:
        self._events = list(events)
        self._on = set()
        self.tree.delete(*self.tree.get_children())
        for i, ev in enumerate(self._events):
            name = str(ev["Name"])
            self.tree.insert("", "end", iid=str(i), values=(
                _BOX_OFF, name, f"{ev['Start Time']:.1f}", f"{ev['End Time']:.1f}",
                catalog.STATE_TOOLTIPS.get(name, "")))

    def _on_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":
            return
        self.toggle(self.tree.identify_row(event.y))

    def toggle(self, iid: str) -> None:
        if not iid:
            return
        if iid in self._on:
            self._on.discard(iid)
        else:
            self._on.add(iid)
        on = iid in self._on
        self.tree.set(iid, "sel", _BOX_ON if on else _BOX_OFF)
        self.tree.item(iid, tags=("on",) if on else ())

    def clear_selection(self) -> None:
        for iid in list(self._on):
            self.toggle(iid)

    def ranges(self) -> List[Range]:
        out = []
        for i in sorted(self._on, key=int):
            ev = self._events[int(i)]
            s, e = float(ev["Start Time"]), float(ev["End Time"])
            out.append((f"{ev['Name']} ({s:.0f}-{e:.0f}s)", s, e))
        return out


# ----------------------------------------------------------------------
# The tab
# ----------------------------------------------------------------------

class VisualizationTab(ttk.Frame):

    def __init__(self, master, app):
        super().__init__(master)
        self._app = app
        self._mset: Optional[MeasurementSet] = None
        self._gt: Optional[GtResult] = None
        self._pkl = None
        self._gt_sensors: list = []
        self._machines: list = []          # GtStateMachine of the loaded GLX, main machine first
        self._paths: List[str] = []
        self._drawn: List[signals.Trace] = []
        self._pair_traces: Optional[Tuple[signals.Trace, signals.Trace]] = None
        self._cursor = None
        self._build()

    # -- layout ---------------------------------------------------------
    def _build(self) -> None:
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.grid(row=0, column=0, sticky="nsew", padx=style.PAD_X, pady=(style.PAD_X, 0))
        left, right = ttk.Frame(paned), ttk.Frame(paned)
        paned.add(left, weight=1)
        paned.add(right, weight=3)

        notebook = ttk.Notebook(left)
        notebook.pack(fill="both", expand=True)
        meas, gt = ttk.Frame(notebook), ttk.Frame(notebook)
        notebook.add(meas, text="Measurement")
        notebook.add(gt, text="GT")
        self._build_measurement(meas)
        self._build_gt(gt)
        self._build_compare(left)
        self._build_plot(right)

        frame, self._progress, self._status = style.status_row(self)
        frame.grid(row=1, column=0, sticky="ew", padx=style.PAD_X, pady=style.PAD_X)
        self._runner = TaskRunner(self._app, self._progress, self._status, self._plot_btn,
                                  name="Visualization", exclusive=False, indeterminate=True)

    def _build_measurement(self, parent) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=style.PAD_Y // 2)
        style.secondary_button(row, "Add files…", self._add_files).pack(side="left")
        style.secondary_button(row, "Clear list", self._clear_files).pack(
            side="left", padx=style.PAD_X)
        self._load_meas_btn = style.secondary_button(row, "Load", self._load_measurement)
        self._load_meas_btn.pack(side="left")
        self._files = tk.Listbox(parent, height=2)
        self._files.pack(fill="x")

        sbar = ttk.Frame(parent)
        sbar.pack(fill="x", pady=(style.PAD_Y, 0))
        ttk.Label(sbar, text="State events (click the box to select)").pack(side="left")
        style.secondary_button(sbar, "Clear selection",
                               lambda: self._states.clear_selection()).pack(side="right")
        self._states = _StateList(parent, height=3)
        self._states.pack(fill="x")
        self._chan = _FilterTree(parent, height=6)
        self._chan.pack(fill="both", expand=True, pady=(style.PAD_Y, 0))

    def _build_gt(self, parent) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=style.PAD_Y // 2)
        self._glx = ttk.Entry(row)
        self._glx.insert(0, str(GLX_FILE_BoL))
        self._glx.pack(side="left", fill="x", expand=True)
        style.secondary_button(row, "Browse", self._browse_glx).pack(
            side="left", padx=style.PAD_X)
        self._load_gt_btn = style.secondary_button(row, "Load", self._load_gt)
        self._load_gt_btn.pack(side="left")
        row2 = ttk.Frame(parent)
        row2.pack(fill="x", pady=style.PAD_Y // 2)
        ttk.Label(row2, text="Case").pack(side="left")
        self._case = ttk.Combobox(row2, state="readonly", width=20)
        self._case.pack(side="left", padx=style.PAD_X)
        self._case.bind("<<ComboboxSelected>>", lambda _e: self._refresh_gt_states())
        style.secondary_button(row2, "Load legacy .pkl", self._load_pickle).pack(side="right")
        row3 = ttk.Frame(parent)
        row3.pack(fill="x", pady=style.PAD_Y // 2)
        ttk.Label(row3, text="State machine").pack(side="left")
        self._machine = ttk.Combobox(row3, state="readonly")
        self._machine.pack(side="left", fill="x", expand=True, padx=style.PAD_X)
        self._machine.bind("<<ComboboxSelected>>", lambda _e: self._refresh_gt_states())
        ttk.Label(parent, text="GT states").pack(anchor="w")
        self._gt_states = _StateList(parent, height=4)
        self._gt_states.pack(fill="x")
        self._gt_tree = _FilterTree(parent, columns=("type", "unit"), height=6)
        self._gt_tree.pack(fill="both", expand=True, pady=(style.PAD_Y, 0))

    def _build_compare(self, parent) -> None:
        box = style.section(parent, "Compare")
        box.pack(fill="both", pady=(style.PAD_Y, 0))
        row = ttk.Frame(box)
        row.pack(fill="x")
        style.secondary_button(row, "Suggest pairs", self._suggest_pairs).pack(side="left")
        style.secondary_button(row, "Plot pair", self._plot_pair).pack(
            side="left", padx=style.PAD_X)
        cols = ("measurement", "gt", "score", "tied")
        self._pairs = ttk.Treeview(box, columns=cols, show="headings", height=3,
                                   selectmode="browse")
        for c, w in zip(cols, (150, 90, 40, 40)):
            self._pairs.heading(c, text="GT" if c == "gt" else c.title())
            self._pairs.column(c, width=w, stretch=(c == "measurement"))
        self._pairs.tag_configure("tied", background=_TIED_BG)
        self._pairs.pack(fill="both", expand=True)

    def _build_plot(self, parent) -> None:
        opts = ttk.Frame(parent)
        opts.pack(fill="x")
        ttk.Label(opts, text="Filter").pack(side="left")
        self._filter = ttk.Combobox(opts, state="readonly", values=FILTERS, width=14)
        self._filter.current(0)
        self._filter.pack(side="left", padx=style.PAD_Y // 2)
        self._filter.bind("<<ComboboxSelected>>", lambda _e: self._sync_filter_param())
        self._param_label = ttk.Label(opts, text="Window [s]")
        self._param_label.pack(side="left", padx=(style.PAD_X, 0))
        self._param = ttk.Entry(opts, width=6)
        self._param.insert(0, "1")
        self._param.pack(side="left", padx=style.PAD_Y // 2)
        ttk.Label(opts, text="GT offset [s]").pack(side="left", padx=(style.PAD_X, 0))
        self._offset = ttk.Entry(opts, width=7)
        self._offset.insert(0, "0")
        self._offset.pack(side="left", padx=style.PAD_Y // 2)
        self._legend_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Legend", variable=self._legend_var,
                        command=self._apply_legend).pack(side="left", padx=style.PAD_X)
        self._sync_filter_param()

        actions = ttk.Frame(parent)
        actions.pack(fill="x", pady=(style.PAD_Y // 2, 0))
        self._plot_btn = style.primary_button(actions, "Plot selected", self._plot_selected)
        self._plot_btn.pack(side="left")
        style.secondary_button(actions, "Export plotted…", self._export).pack(
            side="left", padx=style.PAD_X)

        self._figure = Figure(figsize=(5, 3), dpi=100)
        plot_area = ttk.Frame(parent)
        self._canvas = FigureCanvasTkAgg(self._figure, master=plot_area)
        toolbar = NavigationToolbar2Tk(self._canvas, parent, pack_toolbar=False)
        toolbar.update()
        self._stats = ttk.Label(parent, text="")
        toolbar.pack(side="bottom", fill="x")
        self._stats.pack(side="bottom", fill="x")
        plot_area.pack(side="top", fill="both", expand=True)
        self._canvas.get_tk_widget().pack(fill="both", expand=True)
        self._empty_hint = style.hint_label(plot_area, EMPTY_HINT)
        self._empty_hint.configure(wraplength=360, justify="center", anchor="center",
                                   background=to_hex(self._figure.get_facecolor()))
        self._empty_hint.place(relx=0.5, rely=0.5, anchor="center")
        self._empty_hint.lift()

    def _sync_filter_param(self) -> None:
        """Label follows the filter; the field is unused for "None"."""
        mode = self._filter.get()
        self._param_label.configure(text="Tau [s]" if mode == "PT1" else "Window [s]")
        self._param.configure(state="disabled" if mode == "None" else "normal")

    def _show_empty_hint(self, show: bool) -> None:
        if show:
            self._empty_hint.place(relx=0.5, rely=0.5, anchor="center")
            self._empty_hint.lift()
        else:
            self._empty_hint.place_forget()

    # -- log / status ---------------------------------------------------
    def _log(self, text: str) -> None:
        """Message for the app's shared log panel (via the module logger)."""
        logger.info(text)

    def _log_problems(self, problems: Sequence[str]) -> None:
        for p in problems:
            logger.warning("Problem: %s", p)

    # -- measurement ----------------------------------------------------
    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            filetypes=[("Measurement files", "*.mf4 *.mdf"), ("All files", "*.*")])
        for p in paths:
            if p not in self._paths:
                self._paths.append(p)
                self._files.insert("end", p)

    def _clear_files(self) -> None:
        self._paths.clear()
        self._files.delete(0, "end")

    def _load_measurement(self) -> None:
        paths = list(self._paths)
        if not paths:
            messagebox.showinfo("Measurement", "Add at least one .mf4/.mdf file first.")
            return

        def work():
            mset = MeasurementSet(paths)
            try:
                events = mset.state_events()
                grouped = catalog.categorize_signals(mset.channels())
            except Exception:
                mset.close()
                raise
            return mset, events, _flatten_categories(grouped), list(mset.problems)

        self._runner.launch(lambda reporter: work(), self._measurement_loaded,
                            status="Loading measurement…")

    def _measurement_loaded(self, result) -> None:
        mset, events, items, problems = result
        if self._mset is not None:
            self._mset.close()
        self._mset = mset
        self._states.set_events(events)
        self._chan.set_items(items)
        self._log(f"Measurement: {len(self._paths)} file(s), {len(items)} categorised "
                  f"channels, {len(events)} state events")
        self._log_problems(problems)

    # -- GT -------------------------------------------------------------
    def _browse_glx(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("GT result", "*.glx"), ("All files", "*.*")])
        if path:
            self._glx.delete(0, "end")
            self._glx.insert(0, path)

    def _load_gt(self) -> None:
        glx = self._glx.get().strip()
        if not glx:
            messagebox.showinfo("GT", "Enter the path of a result .glx file.")
            return

        def work():
            gt = GtResult(glx, cache_dir=GLX_CACHE_DIR, keep=GLX_CACHE_KEEP)
            try:
                return gt, gt.cases(), gt.sensors(), gt.state_machines(), list(gt.problems)
            except Exception:
                gt.close()
                raise

        self._runner.launch(lambda reporter: work(), self._gt_loaded,
                            status="Loading GT result (the first load unpacks the "
                                   "database; this can take minutes)…")

    def _gt_loaded(self, result) -> None:
        gt, cases, sensors, machines, problems = result
        if self._gt is not None:
            self._gt.close()
        self._gt = gt
        self._gt_sensors = list(sensors)
        self._machines = list(machines)
        self._case.configure(values=cases)
        if cases:
            self._case.current(0)
        self._machine.configure(values=[_machine_label(m) for m in self._machines])
        if self._machines:
            self._machine.current(0)
        else:
            self._machine.set("")
        self._refresh_gt_rows()
        self._log(f"GT: {len(cases)} case(s), {len(sensors)} sensors, "
                  f"{len(self._machines)} state machine(s)")
        self._log_problems(problems)
        self._refresh_gt_states()

    def _refresh_gt_states(self) -> None:
        """State events of the chosen state machine in the chosen case (names from the .dat,
        numbers from the GLX's `activevent`). Quick: one time series per call."""
        if self._gt is None:
            return
        i, case = self._machine.current(), self._case.get()
        if i < 0 or i >= len(self._machines) or not case:
            self._gt_states.set_events([])
            return
        before = len(self._gt.problems)
        self._gt_states.set_events(self._gt.states(case, self._machines[i].part))
        self._log_problems(self._gt.problems[before:])

    def _load_pickle(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Pickle", "*.pkl *.pickle"),
                                                     ("All files", "*.*")])
        if not path:
            return
        self._runner.launch(lambda reporter: load_gt_pickle(path), self._pickle_loaded,
                            status="Loading legacy GT pickle…")

    def _pickle_loaded(self, pkl) -> None:
        self._pkl = pkl
        self._gt_states.set_events(pkl.states)
        self._refresh_gt_rows()
        self._log(f"GT pickle: {len(pkl.traces)} traces, {len(pkl.states)} state events")
        self._log_problems(pkl.problems)

    def _refresh_gt_rows(self) -> None:
        items = [((), s.name, (s.sensor_type, s.unit)) for s in self._gt_sensors]
        known = {s.name for s in self._gt_sensors}
        if self._pkl is not None:
            items += [((), n, ("pkl", t.unit)) for n, t in sorted(self._pkl.traces.items())
                      if n not in known]
        self._gt_tree.set_items(items)

    # -- plotting -------------------------------------------------------
    def _read_options(self) -> dict:
        """Main thread. ValueError for a malformed number."""
        mode = self._filter.get()
        param = 0.0
        if mode != "None":
            param = float(self._param.get().replace(",", "."))
        return {"mode": mode, "param": param,
                "offset": float((self._offset.get() or "0").replace(",", "."))}

    def _spec(self, opts: dict) -> dict:
        meas_ranges = self._states.ranges()
        gt_native = not meas_ranges     # GT-state ranges are in native GT time
        return {"mset": self._mset, "gt": self._gt, "pkl": self._pkl,
                "gt_names": {s.name for s in self._gt_sensors},
                "case": self._case.get(), "opts": opts,
                "meas": self._chan.selected(), "gts": self._gt_tree.selected(),
                "ranges": meas_ranges,
                "gt_ranges": meas_ranges or self._gt_states.ranges(),
                "gt_ranges_native": gt_native}

    def _plot_selected(self) -> None:
        try:
            spec = self._spec(self._read_options())
        except ValueError as exc:
            messagebox.showerror("Error", f"Invalid value in the options: {exc}")
            return
        if not spec["meas"] and not spec["gts"]:
            messagebox.showinfo("Plot", "Select measurement channels and/or GT sensors first.")
            return
        if spec["gts"] and not spec["case"] and spec["gt"] is not None:
            messagebox.showinfo("Plot", "Choose a GT case first.")
            return
        self._runner.launch(lambda reporter: build_traces(spec), self._plotted,
                            status="Reading traces…")

    def _plotted(self, result) -> None:
        traces, problems = result
        self._log_problems(problems)
        if not traces:
            self._log("Nothing to plot (no readable trace in the chosen time ranges).")
            return
        self.draw_traces(traces)
        self._log(f"Plotted {len(traces)} trace(s).")

    def draw_traces(self, traces: Sequence[signals.Trace],
                    difference: Optional[signals.Trace] = None,
                    pair: Optional[Tuple[signals.Trace, signals.Trace]] = None) -> None:
        """Draw on the main thread: one subplot per unit (shared x), measurement solid,
        GT dashed. With `difference`, the top subplot holds all `traces` and a lower one
        the difference. `pair` = (measurement, gt) enables the window statistics line."""
        full = list(traces)             # full resolution: kept for export and statistics
        if not full and difference is None:
            self.clear_plot()
            return
        self._show_empty_hint(False)
        traces =[signals.downsample(t, MAX_POINTS) for t in full]
        diff = signals.downsample(difference, MAX_POINTS) if difference is not None else None
        fig = self._figure
        fig.clear()
        if diff is not None:
            axes = list(fig.subplots(2, 1, sharex=True, squeeze=False,
                                     gridspec_kw={"height_ratios": [3, 1]})[:, 0])
            groups = [list(traces), [diff]]
        else:
            units: List[str] = []
            for t in traces:
                if t.unit not in units:
                    units.append(t.unit)
            units = units or [""]
            axes = list(fig.subplots(len(units), 1, sharex=True, squeeze=False)[:, 0])
            groups = [[t for t in traces if t.unit == u] for u in units]
        lines = []
        colors = style.PLOT_COLORS
        n = 0
        for k, (ax, group) in enumerate(zip(axes, groups)):
            for t in group:
                if diff is not None and k == 1:
                    color = colors[1 % len(colors)]
                elif pair is not None:      # a measurement and its GT trace share a colour
                    color = colors[0]
                else:
                    color = colors[n % len(colors)]
                    n += 1
                (line,) = ax.plot(t.time, t.values, label=t.label, color=color,
                                  linestyle="--" if t.source == "gt" else "-", linewidth=1.0)
                lines.append(line)
            unit = group[0].unit if group else ""
            ax.set_ylabel(unit or "value")
            ax.grid(True, alpha=0.3)
        axes[-1].set_xlabel("Time [s]")
        if diff is not None:
            axes[1].set_ylabel(f"difference {diff.unit}".strip())
        try:
            fig.set_layout_engine("tight")
        except Exception:
            logger.debug("tight layout unavailable", exc_info=True)
        self._drawn = full + ([difference] if difference is not None else [])
        self._pair_traces = pair
        self._apply_legend()
        self._attach_cursor(lines)
        axes[0].callbacks.connect("xlim_changed", lambda _ax: self._update_stats())
        self._update_stats()
        self._canvas.draw_idle()

    def clear_plot(self) -> None:
        """Empty the plot and show the hint again."""
        self._figure.clear()
        self._drawn = []
        self._pair_traces = None
        self._attach_cursor([])
        self._update_stats()
        self._show_empty_hint(True)
        self._canvas.draw_idle()

    def _apply_legend(self) -> None:
        show = self._legend_var.get()
        for ax in self._figure.axes:
            old = ax.get_legend()
            if old is not None:
                old.remove()
            if show and ax.get_legend_handles_labels()[0]:
                ax.legend(loc="upper right", fontsize=7)
        self._canvas.draw_idle()

    def _attach_cursor(self, lines) -> None:
        if self._cursor is not None:
            try:
                self._cursor.remove()
            except Exception:
                logger.debug("cursor remove failed", exc_info=True)
            self._cursor = None
        if mplcursors is not None and lines:
            try:
                self._cursor = mplcursors.cursor(lines, hover=True)
            except Exception:
                logger.debug("mplcursors unavailable", exc_info=True)

    def _update_stats(self) -> None:
        if self._pair_traces is None or not self._figure.axes:
            self._stats.config(text="")
            return
        lo, hi = self._figure.axes[0].get_xlim()
        parts = []
        for tag, tr in zip(("MDF", "GT"), self._pair_traces):
            s = compare.window_stats(tr, lo, hi)
            parts.append(f"{tag}: mean {s['mean']:.4g}  min {s['min']:.4g}  max {s['max']:.4g}")
        self._stats.config(text=f"[{lo:.1f}, {hi:.1f}] s   " + "   |   ".join(parts))

    # -- compare --------------------------------------------------------
    def _gt_names(self) -> List[str]:
        return self._gt_tree.names()

    def _suggest_pairs(self) -> None:
        names = self._chan.selected() or (self._mset.channels() if self._mset else [])
        if not names or not self._gt_names():
            messagebox.showinfo("Compare", "Load a measurement and a GT result first.")
            return
        self._pairs.delete(*self._pairs.get_children())
        cands = compare.suggest_pairs(names, self._gt_names())
        for i, c in enumerate(cands):
            self._pairs.insert("", "end", iid=str(i), tags=("tied",) if c.tied else (),
                               values=(c.measurement, c.gt, f"{c.score:.1f}",
                                       "tied" if c.tied else ""))
        self._log(f"{len(cands)} pair suggestion(s); tied rows need your decision.")

    def _plot_pair(self) -> None:
        sel = self._pairs.selection()
        if not sel:
            messagebox.showinfo("Compare", "Select one suggested pair first.")
            return
        meas, gt_name = self._pairs.item(sel[0], "values")[:2]
        try:
            spec = self._spec(self._read_options())
        except ValueError as exc:
            messagebox.showerror("Error", f"Invalid value in the options: {exc}")
            return
        self._runner.launch(lambda reporter: build_pair(spec, meas, gt_name), self._pair_ready,
                            status="Reading pair…")

    def _pair_ready(self, result) -> None:
        m, g, diff, problems = result
        self._log_problems(problems)
        if m is None or g is None:
            self._log("Pair not plotted: one of the traces could not be read.")
            return
        self.draw_traces([m, g], difference=diff, pair=(m, g))

    # -- export ---------------------------------------------------------
    def _export(self) -> None:
        if not self._drawn:
            messagebox.showinfo("Export", "Plot something first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")])
        if not path:
            return
        traces = list(self._drawn)
        self._runner.launch(lambda reporter: export.export_traces(traces, path),
                            lambda p: self._log(f"Exported {len(traces)} trace(s) to {p}"),
                            status="Exporting…")

    # -- cleanup --------------------------------------------------------
    def destroy(self) -> None:
        for src in (self._mset, self._gt):
            if src is not None:
                try:
                    src.close()
                except Exception:
                    logger.debug("close failed", exc_info=True)
        self._mset = self._gt = None
        super().destroy()


def _machine_label(m) -> str:
    """"FCCU-MainStateMachine-1 (34 states)"; a list that differs from the model the run used
    is marked, because its names may be shifted."""
    text = f"{m.part} ({m.n_states} states)"
    if m.confirmed is False:
        text += " - names differ from the model that was run"
    return text


def _flatten_categories(grouped: dict) -> list:
    """`catalog.categorize_signals` result -> `_FilterTree` items (path, name, values)."""
    items = [(("FCMO",), n, ()) for n in grouped.get("FCMO", [])]
    for media, entry in grouped.get("H2MO", {}).items():
        for cat, names in entry["Sensors"].items():
            items += [(("H2MO", media, "Sensors", cat), n, ()) for n in names]
        items += [(("H2MO", media, "Actuators"), n, ()) for n in entry["Actuators"]]
    items += [(("ELMO",), n, ()) for n in grouped.get("ELMO", [])]
    return items
