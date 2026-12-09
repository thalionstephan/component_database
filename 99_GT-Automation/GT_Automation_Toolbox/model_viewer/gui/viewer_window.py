# -*- coding: utf-8 -*-
"""
viewer_window.py
----------------
The Tk window of the model viewer (GT-POST-like): the map of a GT model on the left,
a notebook with Info / Case results / Signals on the right.

    open_viewer(master, dat_path, glx_path=None, cache_dir=None, keep=True) -> tk.Toplevel

Structure (small classes, each with one job):
  * ResultsWorker  - ONE thread per window. sqlite3 connections belong to the thread that
                     created them and `ModelResults` opens its database in the constructor,
                     so the worker constructs it AND makes every later call from a request
                     queue. Answers go back through a reply queue that the Tk thread polls
                     with `after`. The worker never touches Tk; the Tk thread never calls
                     `ModelResults`.
  * MapCanvas      - drawing, world->screen transform, hit-testing of one map level.
  * PlotArea       - embedded matplotlib figure (one subplot per unit, shared time axis).
  * SidePanel      - the three notebook tabs.
  * ViewerWindow   - the Toplevel that wires them together.
"""
from __future__ import annotations

import gc
import logging
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from model_viewer.core.dat_layout import (BoundaryPort, Box, Container, Link, ModelLayout,
                                          Part, read_layout)
from model_viewer.core.discovery import glx_for_dat
from model_viewer.core.results import ModelResults, unit_text
from gui import style
from model_viewer.gui import declutter, symbols
from model_viewer.gui.palette import (  # noqa: F401  (re-exported: tests and callers use them)
    BLACK, COMPOUND_FILL, COMPOUND_FRAME, COMPOUND_TEXT, FONT_FAMILY, GRID_COLOUR, LABEL_COLOUR,
    LABEL_NO_RESULTS, LEGEND_BORDER, LINK_COLOUR, NEUTRAL_TINT, PORT_LABEL_COLOUR, PORT_WIRE,
    SELECT_COLOUR, SELECT_LIGHT, STATUS_COLOURS, TIP_BG, TIP_TEXT, WHITE, WIRE_OTHER, WIRE_STYLES)

log = logging.getLogger(__name__)

EN_DASH = "–"

WIRE_NAMES = {"flow": "Flow", "mechanical": "Mechanical", "signal": "Signal"}
WIRE_ORDER = ("Flow", "Mechanical", "Signal", "Other")
LABEL_FONT_PX = 9
LEGEND_FONT_PX = 9
# Symbol size caps in px at scale 1 (multiplied by the zoom scale).
CAP_EQUIPMENT, CAP_SMALL, CAP_CONN, CAP_PIPE = 36.0, 28.0, 24.0, 10.0
# Screen-size clamp: size = max(floor, min(cap * scale, max)) px; pipes 5..10 px thick.
FLOOR_EQUIPMENT, FLOOR_SMALL, FLOOR_CONN, FLOOR_PIPE = 22.0, 18.0, 16.0, 5.0
MAX_EQUIPMENT, MAX_SMALL, MAX_CONN = 40.0, 30.0, 26.0
_SMALL_CATEGORIES =frozenset({"Control", "Sensor", "Actuator"})
SUBASSEMBLY = "Subassembly"
# Below this label size only these categories keep their label (plus compounds).
KEY_CATEGORIES = frozenset({"Pipe", "Orifice", "Valve", "Check valve", "Heat exchanger",
                            "Compressor / fan", "Boundary"})

_MIN_SCALE, _MAX_SCALE = 0.02, 12.0
LABEL_BOUNDS_MARGIN = 200          # labels may be placed this far outside the visible canvas, px


def part_role(part: Part, circuits: Dict[int, str]) -> str:
    """Colour role of a part. Boundaries are recognised by template; otherwise by the
    category of its circuits: only Control -> control, any Flow -> flow (a fan has flow
    and shaft circuits and is a flow part), else Mechanical -> mechanical."""
    if "Boundary" in part.template:
        return "boundary"
    cats = [circuits.get(c, "").lower() for c in part.circuits]
    if cats and all(c == "control" for c in cats):
        return "control"
    if "flow" in cats:
        return "flow"
    if "mechanical" in cats:
        return "mechanical"
    return "flow"


# ===========================================================================
# Worker thread
# ===========================================================================
class ResultsWorker:
    """Owns the `ModelResults` for one window; see the module docstring for why."""

    def __init__(self, glx_path, part_names: Sequence[str], cache_dir, keep: bool):
        self._glx = glx_path
        self._names = list(part_names)
        self._cache_dir = cache_dir
        self._keep = keep
        self.requests: "queue.Queue" = queue.Queue()
        self.replies: "queue.Queue" = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="ModelViewerResults", daemon=True)
        self.thread.start()

    def request(self, kind: str, *args) -> None:
        self.requests.put((kind, args))

    def close(self) -> None:
        """Ask the worker to close `ModelResults` and end (it does so after any open
        that is still running)."""
        self.requests.put(None)

    def alive(self) -> bool:
        return self.thread.is_alive()

    # -- worker side: everything below runs on the worker thread ------------
    def _run(self) -> None:
        try:
            mr = ModelResults(self._glx, self._names, cache_dir=self._cache_dir, keep=self._keep)
            cases = mr.cases()
        except Exception as exc:                      # noqa: BLE001 - shown in the status line
            log.exception("cannot open results %s", self._glx)
            self.replies.put(("failed", f"{type(exc).__name__}: {exc}"))
            return
        try:
            self.replies.put(("opened", cases))
            while True:
                item = self.requests.get()
                if item is None:
                    break
                kind, args = item
                try:
                    self.replies.put(self._handle(mr, kind, args))
                except Exception as exc:              # noqa: BLE001 - one bad request must not kill the thread
                    log.exception("results request %s failed", kind)
                    self.replies.put(("error", kind, f"{type(exc).__name__}: {exc}"))
        finally:
            mr.close()

    @staticmethod
    def _handle(mr: ModelResults, kind: str, args: tuple):
        if kind == "has":
            (names,) = args
            return ("has", list(names), {n for n in names if mr.has_results(n)})
        if kind == "part":
            (name,) = args
            return ("part", name, mr.case_results(name), mr.signal_names(name))
        if kind == "series":
            token, name, pairs = args
            return ("series", token, [(sig, case, mr.series(name, sig, case)) for sig, case in pairs])
        raise ValueError(f"unknown request {kind}")


# ===========================================================================
# Map canvas
# ===========================================================================
class MapCanvas(tk.Canvas):
    """One map level of the model, drawn from the layout.

    World coordinates are the layout's pixels; the screen position is
    `world * scale + offset`. Everything is redrawn on zoom (sizes and fonts are derived
    from `scale`), while a pan only moves the existing items.
    """

    def __init__(self, master, layout: ModelLayout, on_select: Callable[[Optional[Tuple[str, str]]], None],
                 on_enter: Callable[[str], None]):
        super().__init__(master, background=WHITE, highlightthickness=0, width=900, height=700)
        self.layout = layout
        self._on_select = on_select
        self._on_enter = on_enter
        self.container = ""
        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.selection: Optional[Tuple[str, str]] = None      # ("part"|"link"|"cont", key)
        self.no_results: Set[str] = set()                       # part names known to have no results
        self._boxes: Dict[Tuple[str, str], Box] = {}            # selectable item -> GT world box
        self._drawn: Dict[Tuple[str, str], Box] = {}            # selectable item -> drawn symbol box (world)
        self._lines: Dict[str, List[Tuple[float, float]]] = {}  # link key -> world polyline
        self._labels: Dict[str, int] = {}                       # part id -> canvas text item
        self._pan: Optional[Tuple[int, int]] = None
        self._fit_pending = True
        self.legend_visible = True
        self.legend_collapsed = False
        self._legend_rect: Optional[Tuple[float, float, float, float]] = None
        self._legend_header: Optional[Tuple[float, float, float, float]] = None
        self._port_links: Set[str] = set()                      # wires that end at a boundary port
        self._marker = 0
        self._fonts: Dict[int, tkfont.Font] = {}
        self._spots: Dict[Tuple[str, str], Optional[Tuple[float, float, str]]] = {}   # label spots (None = hidden)
        self._label_boxes: Dict[Tuple[str, str], Tuple[float, float, float, float]] = {}  # placed label boxes (screen)
        self._drawn_size: Tuple[int, int] = (0, 0)              # canvas size of the last redraw

        self.bind("<Configure>", self._on_configure)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Button-4>", lambda e: self._zoom_at(e.x, e.y, 1.15))      # X11 wheel
        self.bind("<Button-5>", lambda e: self._zoom_at(e.x, e.y, 1 / 1.15))
        for btn in (2, 3):
            self.bind(f"<ButtonPress-{btn}>", self._pan_start)
            self.bind(f"<B{btn}-Motion>", self._pan_move)
            self.bind(f"<ButtonRelease-{btn}>", self._pan_end)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

    # -- transform -----------------------------------------------------------
    def _pt(self, x: float, y: float) -> Tuple[float, float]:
        return x * self.scale + self.ox, y * self.scale + self.oy

    def _view_size(self) -> Tuple[int, int]:
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:                    # not mapped yet: use the requested size
            w, h = int(self["width"]), int(self["height"])
        return w, h

    def set_container(self, name: str) -> None:
        self.container = name
        self.selection = None
        self._fit_pending = True
        self.fit()

    def world_bbox(self) -> Tuple[float, float, float, float]:
        xs: List[float] = []
        ys: List[float] = []
        for box in self._boxes.values():
            xs += [box.cx - box.w / 2, box.cx + box.w / 2]
            ys += [box.cy - box.h / 2, box.cy + box.h / 2]
        for pts in self._lines.values():
            for x, y in pts:
                xs.append(x)
                ys.append(y)
        if not xs:
            return 0.0, 0.0, 400.0, 300.0
        return min(xs), min(ys), max(xs), max(ys)

    def fit(self) -> None:
        self._collect()
        x0, y0, x1, y1 = self.world_bbox()
        w, h = self._view_size()
        margin = 50                                   # px around the map, plus room for labels
        bw, bh = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
        # Keep the map clear of the legend. Candidate rectangles: the whole canvas (only if the
        # centred map does not touch the legend), the area right of the legend, the area below
        # it. Scale to fit the rectangle, then centre the bbox in it in both axes.
        lr, lb = self.legend_extent()
        cands = [(0, 0)]
        if lr:
            cands += [(lr + 16, 0), (0, lb + 16)]
        best = None
        for left, top in cands:
            aw, ah = w - 2 * margin - left, h - 2 * margin - top
            sc = max(_MIN_SCALE, min(aw / bw, ah / bh, 1.5))
            ox = left + (w - left - bw * sc) / 2 - x0 * sc
            oy = top + (h - top - bh * sc) / 2 - y0 * sc
            if lr and (left, top) == (0, 0):
                # screen box of the map incl. label margin vs the legend box
                if ox + x0 * sc - margin < lr + 8 and oy + y0 * sc - margin < lb + 8:
                    continue
            if best is None or sc > best[0] + 1e-9:
                best = (sc, ox, oy)
        self.scale, self.ox, self.oy = best
        self._fit_pending = self.winfo_width() <= 50     # not mapped yet: fit again on first <Configure>
        self.redraw()

    def centre_on(self, box: Box, min_scale: float = 0.5) -> None:
        self.scale = max(self.scale, min_scale)
        w, h = self._view_size()
        self.ox = w / 2 - box.cx * self.scale
        self.oy = h / 2 - box.cy * self.scale
        self.redraw()

    def _zoom_at(self, sx: float, sy: float, factor: float) -> None:
        new = max(_MIN_SCALE, min(_MAX_SCALE, self.scale * factor))
        factor = new / self.scale
        # keep the world point under the cursor fixed
        self.ox = sx - (sx - self.ox) * factor
        self.oy = sy - (sy - self.oy) * factor
        self.scale = new
        self.redraw()

    def _on_wheel(self, event) -> None:
        self._zoom_at(event.x, event.y, 1.15 ** (event.delta / 120.0))

    def _on_configure(self, _event) -> None:
        if self._fit_pending and self.winfo_width() > 50:
            self._fit_pending = False
            self.fit()
        elif (self.winfo_width(), self.winfo_height()) != self._drawn_size and self.winfo_width() > 50:
            self.redraw()                              # labels and the legend clearance depend on the size

    def _pan_start(self, event) -> None:
        self._pan = (event.x, event.y)

    def _pan_move(self, event) -> None:
        if self._pan is None:
            return
        dx, dy = event.x - self._pan[0], event.y - self._pan[1]
        self._pan = (event.x, event.y)
        self.move("all", dx, dy)               # cheap while dragging; the grid is redrawn on release
        self.move("legend", -dx, -dy)          # the legend stays put in screen coordinates
        self.delete("tip")
        self.ox += dx
        self.oy += dy

    def _pan_end(self, _event) -> None:
        if self._pan is not None:
            self._pan = None
            self.redraw()

    # -- resolving what to draw ---------------------------------------------
    def _child_containing(self, container: str) -> Optional[str]:
        """The compound on THIS map that contains `container` (directly or nested)."""
        name = container
        while name:
            c = self.layout.containers.get(name)
            if c is None:
                return None
            if c.parent == self.container:
                return name
            name = c.parent
        return None

    def _port_for(self, link: Link, inner_id: str, used: Set[str]) -> Optional[BoundaryPort]:
        """Boundary port on this map that stands for an endpoint outside it: prefer the one
        for this inner part AND this main link, then either alone."""
        ports = [p for p in self.layout.ports if p.container == self.container]
        for test in (lambda p: p.inner_part_id == inner_id and p.main_link_id == link.id,
                     lambda p: p.inner_part_id == inner_id,
                     lambda p: p.main_link_id == link.id):
            for p in ports:
                if test(p):
                    used.add(p.id)
                    return p
        return None

    def _endpoint_box(self, link: Link, end: int, used: Set[str]) -> Optional[Box]:
        pid = link.from_id if end == 0 else link.to_id
        other = link.to_id if end == 0 else link.from_id
        part = self.layout.parts.get(pid)
        if part is None:
            return None
        if part.container == self.container:
            return self._drawn.get(("part", part.id), part.box)
        child = self._child_containing(part.container)
        if child is not None:
            return self.layout.containers[child].box_on_parent
        port = self._port_for(link, other, used)
        if port is not None:
            self._port_links.add(link.key)
        return port.box if port else None

    @staticmethod
    def _clip(box: Box, toward: Tuple[float, float]) -> Tuple[float, float]:
        """Where the line from the box centre to `toward` leaves the box."""
        dx, dy = toward[0] - box.cx, toward[1] - box.cy
        if dx == 0 and dy == 0:
            return box.cx, box.cy
        hw, hh = box.w / 2, box.h / 2
        t = min(hw / abs(dx) if dx else float("inf"), hh / abs(dy) if dy else float("inf"))
        if t >= 1:                              # the neighbour point is inside the box
            return toward
        return box.cx + dx * t, box.cy + dy * t

    def _route(self, link: Link, a: Box, b: Box) -> List[Tuple[float, float]]:
        """Endpoint edge -> bends_from -> icon centre -> bends_to -> endpoint edge."""
        mid = list(link.bends_from)
        if link.icon is not None:
            icon = self._drawn.get(("link", link.key), link.icon)    # the resolved (possibly slid) icon
            mid.append((icon.cx, icon.cy))
        mid += link.bends_to
        first = mid[0] if mid else (b.cx, b.cy)
        last = mid[-1] if mid else (a.cx, a.cy)
        return [self._clip(a, first)] + mid + [self._clip(b, last)]

    def _symbol_box(self, box: Box, template: str, conn: bool = False) -> Box:
        """World box of the symbol actually drawn inside a GT box at the current scale.

        Screen size = max(floor, min(cap * scale, max)): equipment 36 (floor 22, max 40),
        control/sensor/actuator 28 (18, 30), connection icons 24 (16, 26); never larger
        than the GT box unless the floor wins.  Pipes keep the long side and are
        clamp(10 * scale, 5, 10) px thick.  The result is what is hit-tested,
        selected and clipped against.
        """
        sc = max(self.scale, 1e-6)
        sym = symbols.symbol_for(template)
        w, h = box.w * sc, box.h * sc
        if sym.kind == "pipe":
            horizontal = w >= h
            long_, short = (w, h) if horizontal else (h, w)
            long_ = max(long_, 6.0)
            short = max(min(short, CAP_PIPE * sc, CAP_PIPE), FLOOR_PIPE)
            dw, dh = (long_, short) if horizontal else (short, long_)
        else:
            if conn:
                cap, floor, top = CAP_CONN, FLOOR_CONN, MAX_CONN
            elif sym.category in _SMALL_CATEGORIES:
                cap, floor, top = CAP_SMALL, FLOOR_SMALL, MAX_SMALL
            else:
                cap, floor, top = CAP_EQUIPMENT, FLOOR_EQUIPMENT, MAX_EQUIPMENT
            size = max(floor, min(cap * sc, top))     # the floor wins over a tiny GT box
            if sym.kind in symbols.BOXY:               # wide blocks get 1.5 x the width
                dw = max(min(w, size * 1.5), floor)
                dh = max(min(h, size), floor)
            else:
                dw = dh = max(min(w, h, size), floor)
        return Box(box.cx, box.cy, dw / sc, dh / sc)

    # -- collecting geometry (no drawing) -------------------------------------
    def _collect(self) -> None:
        """Fill the registries of boxes and wire polylines for the current map (GT geometry,
        symbols at their natural drawn size; `_declutter` resolves overlaps afterwards)."""
        lay, cur = self.layout, self.container
        self._boxes.clear()
        self._drawn.clear()
        for part in lay.parts_in(cur):
            self._boxes[("part", part.id)] = part.box
            self._drawn[("part", part.id)] = self._symbol_box(part.box, part.template)
        for c in lay.children(cur):
            if c.box_on_parent is not None:
                self._boxes[("cont", c.name)] = c.box_on_parent
                self._drawn[("cont", c.name)] = c.box_on_parent
        self._ports = [p for p in lay.ports if p.container == cur]
        self._route_links()
        for p in self._ports:
            self._boxes[("port", p.id)] = p.box
            self._drawn[("port", p.id)] = p.box
        self._make_stubs()

    def _route_links(self) -> None:
        """Wire polylines of this map from the current `_drawn` boxes (also after the icons slid)."""
        lay, cur = self.layout, self.container
        self._lines.clear()
        self._used_ports: Set[str] = set()
        self._wire_links: Dict[str, Link] = {}
        self._port_links = set()
        for link in (lk for lk in lay.links if lk.container == cur):
            a = self._endpoint_box(link, 0, self._used_ports)
            b = self._endpoint_box(link, 1, self._used_ports)
            if a is None or b is None:
                log.debug("link %s (%s): endpoint not on map %r, not drawn", link.key, link.name, cur)
                continue
            self._lines[link.key] = self._route(link, a, b)
            self._wire_links[link.key] = link
            if link.icon is not None:
                self._boxes[("link", link.key)] = link.icon
                if ("link", link.key) not in self._drawn:
                    self._drawn[("link", link.key)] = self._symbol_box(link.icon, link.template, True)

    def _make_stubs(self) -> None:
        """A port the main-map link enters through but no link of this map uses: stub wire
        from the port to its inner part, so the entry is visible."""
        lay, cur = self.layout, self.container
        self._stubs: List[Tuple[BoundaryPort, List[Tuple[float, float]], str]] = []
        for p in self._ports:
            if p.id in self._used_ports:
                continue
            inner = lay.parts.get(p.inner_part_id)
            if inner is None:
                continue
            if inner.container == cur:
                target = self._drawn.get(("part", inner.id), inner.box)
            else:
                child = self._child_containing(inner.container)
                target = lay.containers[child].box_on_parent if child else None
            if target is None:
                continue
            kind = next((lk.kind for lk in lay.links if lk.id == p.main_link_id), "flow")
            pts = [self._clip(p.box, (target.cx, target.cy)), self._clip(target, (p.box.cx, p.box.cy))]
            self._stubs.append((p, pts, kind))

    # -- overlap avoidance (screen space, see declutter.py) ----------------------------
    def _port_rect(self, p: BoundaryPort) -> declutter.Rect:
        cx, cy = self._pt(p.box.cx, p.box.cy)
        half = max(3.0, min(5.0, max(p.box.w, p.box.h) * self.scale / 2))
        return cx - half, cy - half, cx + half, cy + half

    def symbol_rects(self) -> Dict[Tuple[str, str], declutter.Rect]:
        """Screen rectangle of every drawn symbol of this level (parts, icons, subassembly
        frames, port squares), from the resolved `_drawn` boxes."""
        ports = {p.id: p for p in self._ports}
        out: Dict[Tuple[str, str], declutter.Rect] = {}
        for key, box in self._drawn.items():
            if key[0] == "port":
                out[key] = self._port_rect(ports[key[1]])
            else:
                out[key] = self._rect(box, 14.0 if key[0] == "cont" else 0.0)
        return out

    def _floor_px(self, template: str, conn: bool, rect: declutter.Rect) -> Tuple[float, float]:
        """Smallest on-screen (w, h) a symbol may shrink to; the floors of `_symbol_box`."""
        sym = symbols.symbol_for(template)
        if sym.kind == "pipe":
            horizontal = rect[2] - rect[0] >= rect[3] - rect[1]
            return (6.0, FLOOR_PIPE) if horizontal else (FLOOR_PIPE, 6.0)
        if conn:
            f = FLOOR_CONN
        elif sym.category in _SMALL_CATEGORIES:
            f = FLOOR_SMALL
        else:
            f = FLOOR_EQUIPMENT
        return f, f

    def _icon_anchor(self, key: str) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
        """Screen segment the icon of wire `key` may slide along: through its neighbours on a
        straight wire, else the longer of its two wire segments (ending at the icon)."""
        link = self._wire_links[key]
        pts = self._lines[key]
        idx = 1 + len(link.bends_from)
        if idx + 1 >= len(pts):
            return None
        prev, cur, nxt = (self._pt(*pts[idx - 1]), self._pt(*pts[idx]), self._pt(*pts[idx + 1]))
        v1 = (cur[0] - prev[0], cur[1] - prev[1])
        v2 = (nxt[0] - cur[0], nxt[1] - cur[1])
        l1, l2 = (v1[0] ** 2 + v1[1] ** 2) ** 0.5, (v2[0] ** 2 + v2[1] ** 2) ** 0.5
        if l1 < 1e-6 or l2 < 1e-6:
            return None
        if abs(v1[0] * v2[1] - v1[1] * v2[0]) <= 0.05 * l1 * l2 and v1[0] * v2[0] + v1[1] * v2[1] > 0:
            return prev, nxt
        return (prev, cur) if l1 >= l2 else (nxt, cur)

    def _declutter(self) -> None:
        """Resolve symbol overlaps (shrink, then slide connection icons along their wires), move
        the registries to the result and re-route the wires through the moved icons."""
        sc = max(self.scale, 1e-6)
        rects = self.symbol_rects()
        items = []
        for key, rect in rects.items():
            kind, name = key
            if kind == "part":
                floor = self._floor_px(self.layout.parts[name].template, False, rect)
                items.append(declutter.SymbolItem(key, rect, False, floor))
            elif kind == "link":
                floor = self._floor_px(self._wire_links[name].template, True, rect)
                items.append(declutter.SymbolItem(key, rect, True, floor, self._icon_anchor(name)))
            else:
                items.append(declutter.SymbolItem(key, rect))
        resolved = declutter.resolve_symbols(items)
        for key, new in resolved.items():
            if key[0] in ("part", "link") and new != rects[key]:
                cx, cy = (new[0] + new[2]) / 2, (new[1] + new[3]) / 2
                self._drawn[key] = Box((cx - self.ox) / sc, (cy - self.oy) / sc,
                                       (new[2] - new[0]) / sc, (new[3] - new[1]) / sc)
        self._route_links()
        self._make_stubs()

    def _label_font(self, px: int):
        font = self._fonts.get(px)
        if font is None:
            font = self._fonts[px] = tkfont.Font(root=self, family=FONT_FAMILY, size=-px)
        return font

    def _place_labels(self, natural: float, label_px: int) -> None:
        """Choose a free spot for every permanent label; hidden ones keep only the tooltip."""
        self._spots: Dict[Tuple[str, str], Optional[Tuple[float, float, str]]] = {}
        self._label_boxes: Dict[Tuple[str, str], declutter.Rect] = {}
        rects = self.symbol_rects()
        font = self._label_font(label_px)
        height = font.metrics("linespace")
        pad = 2.0
        items: List[declutter.LabelItem] = []
        for part in self.layout.parts_in(self.container):
            sym = symbols.symbol_for(part.template)
            if self.scale < 0.05 or (natural < 8 and sym.category not in KEY_CATEGORIES):
                continue
            key = ("part", part.id)
            items.append(declutter.LabelItem(key, font.measure(part.label) + 2 * pad + 2, height, rects[key],
                                             0 if sym.category in KEY_CATEGORIES else 1, pad))
        if self.scale >= 0.12:
            for p in self._ports:
                key = ("port", p.id)
                items.append(declutter.LabelItem(key, font.measure(p.name) + 2 * pad + 2, height, rects[key], 2, pad))
        obstacles = list(rects.values())
        lg = self._legend_box()
        if lg is not None:
            obstacles.append(lg)
        w, h = self._view_size()
        m = LABEL_BOUNDS_MARGIN
        spots = declutter.place_labels(items, obstacles, (-m, -m, w + m, h + m))
        by_key = {it.key: it for it in items}
        for key, spot in spots.items():
            self._spots[key] = spot
            if spot is not None:
                self._label_boxes[key] = declutter.label_box(by_key[key], spot)

    def _legend_box(self) -> Optional[declutter.Rect]:
        """The legend panel (a little inflated) as an obstacle for labels; None when hidden."""
        if not self.legend_visible:
            return None
        right, bottom = self.legend_extent()
        return 4.0, 4.0, right + 4.0, bottom + 4.0

    # -- drawing --------------------------------------------------------------
    def _font(self, px: int, bold: bool = False, italic: bool = False):
        style = " ".join(x for x, on in (("bold", bold), ("italic", italic)) if on)
        return (FONT_FAMILY, -px, style) if style else (FONT_FAMILY, -px)

    @staticmethod
    def _wire_style(kind: str) -> tuple:
        return WIRE_STYLES.get(kind, WIRE_OTHER)

    def _width(self, base: float) -> int:
        """Line width in px: `base` at scale 1, mild growth/shrink with zoom."""
        return max(1.0, min(2.0, base * max(0.5, min(self.scale, 2.5)) ** 0.5))

    def _label_size(self) -> Tuple[float, int]:
        """(natural size, drawn size) of part labels: 8 or 9 px regular."""
        natural = 12 * self.scale ** 0.5
        return natural, (LABEL_FONT_PX if natural >= 9 else LABEL_FONT_PX - 1)

    def redraw(self) -> None:
        self.delete("all")
        self._labels.clear()
        self._collect()
        natural, label_px = self._label_size()
        self._declutter()
        self._place_labels(natural, label_px)
        self._drawn_size = (self.winfo_width(), self.winfo_height())
        self._draw_grid()
        for key, pts in self._lines.items():
            link = self._wire_links[key]
            self._draw_wire(link.kind, pts, ("link:" + key,), port=key in self._port_links)
        for _p, pts, _kind in self._stubs:
            self._draw_wire("flow", pts, (), port=True)
        # invisible marker: the selection's wires are lowered to just above the wires, below the parts
        self._marker = self.create_rectangle(0, 0, 0, 0, state="hidden", tags=("marker",))
        lay = self.layout
        for part in lay.parts_in(self.container):
            self._draw_part(part, natural, label_px)
        for c in lay.children(self.container):
            if c.box_on_parent is not None:
                self._draw_compound(c, label_px)
        for p in self._ports:
            self._draw_port(p, label_px)
        for key in self._lines:
            link = self._wire_links[key]
            if link.icon is not None:
                self._draw_icon(link)
        self._draw_selection()
        self._draw_legend()

    def _draw_grid(self) -> None:
        step = 20.0                            # GT grid in world px
        while step * self.scale < 14:
            step *= 5
        w, h = self._view_size()
        x_first = int((-self.ox / self.scale) // step) * step
        y_first = int((-self.oy / self.scale) // step) * step
        wx = x_first
        while wx * self.scale + self.ox < w:
            sx = wx * self.scale + self.ox
            wy = y_first
            while wy * self.scale + self.oy < h:
                sy = wy * self.scale + self.oy
                self.create_rectangle(sx, sy, sx + 1, sy + 1, fill=GRID_COLOUR, outline="")
                wy += step
            wx += step

    def _rect(self, box: Box, min_side: float = 6.0) -> Tuple[float, float, float, float]:
        cx, cy = self._pt(box.cx, box.cy)
        hw = max(box.w * self.scale, min_side) / 2
        hh = max(box.h * self.scale, min_side) / 2
        return cx - hw, cy - hh, cx + hw, cy + hh

    def _draw_wire(self, kind: str, pts: List[Tuple[float, float]], tags: tuple, port: bool = False) -> None:
        colour, width, dash = PORT_WIRE if port else self._wire_style(kind)
        flat = [c for p in pts for c in self._pt(*p)]
        if len(flat) >= 4:
            self.create_line(*flat, fill=colour, width=1 if port else self._width(width), dash=dash, tags=tags)

    def _draw_symbol_box(self, sym: symbols.Symbol, rect: Tuple[float, float, float, float],
                         tags: tuple, template: str) -> None:
        """White backing (also the click target), then the symbol, inside the drawn rectangle."""
        x0, y0, x1, y1 = rect
        self.create_rectangle(x0, y0, x1, y1, fill=WHITE, outline="", tags=tags)
        symbols.draw_symbol(self, sym, x0, y0, x1, y1, tags=tags, scale=self.scale, label_template=template)

    def _draw_part(self, part: Part, natural: float, label_px: int) -> None:
        sym = symbols.symbol_for(part.template)
        x0, y0, x1, y1 = self._rect(self._drawn[("part", part.id)], 0.0)
        tags = ("part:" + part.id,)
        self._draw_symbol_box(sym, (x0, y0, x1, y1), tags, part.template)
        spot = self._spots.get(("part", part.id))
        if spot is None:                               # hidden: the name stays in the hover tooltip
            return
        grey = part.name in self.no_results
        self._labels[part.id] = self._draw_label(("part", part.id), part.label, spot, label_px,
                                                 LABEL_NO_RESULTS if grey else LABEL_COLOUR, tags)

    def _draw_label(self, key: Tuple[str, str], text: str, spot: Tuple[float, float, str], label_px: int,
                    colour: str, tags: tuple) -> int:
        """White backing (the placed label box) and the text at its spot; returns the text item."""
        x, y, anchor = spot
        x0, y0, x1, y1 = self._label_boxes[key]
        bg = self.create_rectangle(x0, y0, x1, y1, fill=WHITE, outline="", tags=tags)
        item = self.create_text(x, y, text=text, anchor=anchor, fill=colour, font=self._font(label_px), tags=tags)
        self.tag_lower(bg, item)
        return item

    def _draw_compound(self, c: Container, label_px: int) -> None:
        x0, y0, x1, y1 = self._rect(c.box_on_parent, 14.0)
        tags = ("cont:" + c.name,)
        self.create_rectangle(x0, y0, x1, y1, fill=COMPOUND_FILL, outline=COMPOUND_FRAME, width=1, tags=tags)
        self.create_text(x0 + 6, y0 + 5, text=c.name, fill=COMPOUND_TEXT, anchor="nw",
                         font=(f"{FONT_FAMILY} Semibold", -9), width=max(x1 - x0 - 12, 30), tags=tags)

    def _draw_port(self, p: BoundaryPort, label_px: int) -> None:
        x0, y0, x1, y1 = self._port_rect(p)
        kind = next((lk.kind for lk in self.layout.links if lk.id == p.main_link_id), "flow")
        colour = self._wire_style(kind)[0]
        tags = ("port:" + p.id,)
        self.create_rectangle(x0, y0, x1, y1, fill=WHITE, outline=colour, width=1, tags=tags)
        spot = self._spots.get(("port", p.id))
        if spot is not None:
            self._draw_label(("port", p.id), p.name, spot, label_px, PORT_LABEL_COLOUR, tags)

    def _draw_icon(self, link: Link) -> None:
        """Link icon as a symbol (no permanent label; the name shows in the hover tooltip)."""
        sym = symbols.symbol_for(link.template)
        self._draw_symbol_box(sym, self._rect(self._drawn[("link", link.key)], 0.0),
                              ("link:" + link.key,), link.template)

    # -- selection ----------------------------------------------------------------
    def _connected_links(self, sel: Tuple[str, str]) -> List[str]:
        """Keys of the drawn wires that touch the selected item."""
        kind, key = sel
        if kind == "link":
            return [key] if key in self._lines else []
        out = []
        for lk_key, link in self._wire_links.items():
            if kind == "part" and key in (link.from_id, link.to_id):
                out.append(lk_key)
            elif kind == "cont":
                for pid in (link.from_id, link.to_id):
                    part = self.layout.parts.get(pid)
                    if part is not None and part.container != self.container \
                            and self._child_containing(part.container) == key:
                        out.append(lk_key)
                        break
        return out

    def _draw_selection(self) -> None:
        self.delete("sel")
        self.delete("selwire")
        sel = self.selection
        if sel is None:
            return
        keys = self._connected_links(sel)
        for k in keys:                                      # connected wires in the selection colour
            flat = [c for p in self._lines[k] for c in self._pt(*p)]
            self.create_line(*flat, fill=SELECT_COLOUR, width=1.5, tags=("selwire",))
        if keys and self.find_withtag("marker"):
            self.tag_lower("selwire", "marker")
        box = self._drawn.get(sel)
        for k in keys:                                      # parts at the other end, outlined lightly
            link = self._wire_links[k]
            for end in (0, 1):
                other = self._endpoint_box(link, end, set())
                if other is None or other is box or any(other is b for b in self._boxes_of(sel)):
                    continue
                x0, y0, x1, y1 = self._rect(other, 8.0)
                self.create_rectangle(x0 - 2, y0 - 2, x1 + 2, y1 + 2, outline=SELECT_LIGHT, width=1.5, tags=("sel",))
        if box is not None:
            x0, y0, x1, y1 = self._rect(box, 8.0)
            self.create_rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3, outline=SELECT_COLOUR, width=1.5, tags=("sel",))
        elif sel[0] == "link" and sel[1] in self._lines:           # a wire without icon
            flat = [c for p in self._lines[sel[1]] for c in self._pt(*p)]
            self.create_line(*flat, fill=SELECT_COLOUR, width=2, tags=("sel",))
        self.tag_raise("legend")
        self.tag_raise("tip")

    def _boxes_of(self, sel: Tuple[str, str]) -> List[Box]:
        b = self._drawn.get(sel)
        return [b] if b is not None else []

    def update_label_colours(self) -> None:
        for pid, item in self._labels.items():
            part = self.layout.parts.get(pid)
            if part is not None:
                grey = part.name in self.no_results
                self.itemconfigure(item, fill=LABEL_NO_RESULTS if grey else LABEL_COLOUR,
                                   font=self._font(self._label_size()[1], italic=grey))

    # -- legend -------------------------------------------------------------------------
    def legend_entries(self) -> Tuple[List[str], List[str]]:
        """(categories, wire styles) present on the current map level, in legend order."""
        lay, cur = self.layout, self.container
        cats = {symbols.symbol_for(p.template).category for p in lay.parts_in(cur)}
        for link in self._wire_links.values():
            if link.icon is not None:
                cats.add(symbols.symbol_for(link.template).category)
        ordered = [c for c in symbols.CATEGORY_ORDER if c in cats]
        ordered += sorted(c for c in cats if c not in symbols.CATEGORY_ORDER)
        if any(c.box_on_parent is not None for c in lay.children(cur)):
            ordered.append(SUBASSEMBLY)
        names = {WIRE_NAMES.get(link.kind, "Other") for link in self._wire_links.values()}
        return ordered, [w for w in WIRE_ORDER if w in names]

    def set_legend_visible(self, on: bool) -> None:
        self.legend_visible = on
        self.redraw()                                   # labels avoid the legend panel

    def _legend_size(self, cats, wires, font, bold) -> Tuple[int, int]:
        pad, row, sw, gap = 8, 18, 16, 8
        width = pad * 2 + sw + gap + max([font.measure(t) for t in cats + wires] + [bold.measure("Legend") + 14])
        rows = 0 if self.legend_collapsed else len(cats) + len(wires) + (1 if wires and cats else 0)
        return width, pad + 18 + (rows * row + 4 if rows else -2) + pad // 2

    def legend_extent(self) -> Tuple[int, int]:
        """(right, bottom) of the legend panel, 0, 0 when it is hidden."""
        if not self.legend_visible:
            return 0, 0
        cats, wires = self.legend_entries()
        w, h = self._legend_size(cats, wires, tkfont.Font(root=self, family=FONT_FAMILY, size=-LEGEND_FONT_PX),
                                 tkfont.Font(root=self, family=f"{FONT_FAMILY} Semibold", size=-LEGEND_FONT_PX))
        return 8 + w, 8 + h

    def _draw_legend(self) -> None:
        self.delete("legend")
        self._legend_rect = None
        if not self.legend_visible:
            return
        cats, wires = self.legend_entries()
        font = tkfont.Font(root=self, family=FONT_FAMILY, size=-LEGEND_FONT_PX)
        bold = tkfont.Font(root=self, family=f"{FONT_FAMILY} Semibold", size=-LEGEND_FONT_PX)
        pad, row, sw, gap = 8, 18, 16, 8
        x, y = 8, 8
        width, height = self._legend_size(cats, wires, font, bold)
        tags = ("legend",)
        self.create_rectangle(x, y, x + width, y + height, fill=WHITE, outline=LEGEND_BORDER, width=1, tags=tags)
        self._legend_rect = (x, y, x + width, y + height)
        self._legend_header = (x, y, x + width, y + pad + 18)
        self.create_text(x + pad, y + pad + 8, text="Legend", anchor="w", font=bold, fill=LABEL_COLOUR, tags=tags)
        self.create_text(x + width - pad, y + pad + 8, text="▸" if self.legend_collapsed else "▾", anchor="e",
                         font=font, fill=PORT_LABEL_COLOUR, tags=tags)
        if self.legend_collapsed:
            return
        cy = y + pad + 22
        for cat in cats:
            if cat == SUBASSEMBLY:
                self.create_rectangle(x + pad + 1, cy + 3, x + pad + sw - 1, cy + row - 3, fill=COMPOUND_FILL,
                                      outline=COMPOUND_FRAME, width=1, tags=tags)
            else:
                symbols.draw_legend_swatch(self, symbols.LEGEND_SAMPLES.get(cat, symbols.symbol_for("")),
                                           x + pad, cy + 1, sw, tags=tags)
            self.create_text(x + pad + sw + gap, cy + row // 2 - 1, text=cat, anchor="w", font=font,
                             fill=LABEL_COLOUR, tags=tags)
            cy += row
        if wires and cats:
            self.create_line(x + pad, cy + 2, x + width - pad, cy + 2, fill=LEGEND_BORDER, tags=tags)
            cy += row // 2
        kinds = {"Flow": "flow", "Mechanical": "mechanical", "Signal": "signal", "Other": "other"}
        for w in wires:
            colour, base, dash = self._wire_style(kinds[w])
            self.create_line(x + pad, cy + row // 2 - 1, x + pad + sw, cy + row // 2 - 1, fill=colour,
                             width=base, dash=dash, tags=tags)
            self.create_text(x + pad + sw + gap, cy + row // 2 - 1, text=w, anchor="w", font=font,
                             fill=LABEL_COLOUR, tags=tags)
            cy += row
        self.tag_raise("legend")

    def _in_legend(self, x: float, y: float) -> bool:
        r = self._legend_rect
        return r is not None and r[0] <= x <= r[2] and r[1] <= y <= r[3]

    # -- tooltip ------------------------------------------------------------------------
    def tooltip_text(self, sel: Tuple[str, str]) -> str:
        kind, key = sel
        if kind == "part":
            part = self.layout.parts[key]
            text = f"{part.name} · {part.template}"
            return text + (" · no results" if part.name in self.no_results else "")
        if kind == "link":
            link = self._wire_links.get(key)
            return f"{link.name} · {link.template}" if link else key
        if kind == "port":
            return f"{key} · Boundary port"
        return f"{key} · Subassembly"

    def _on_motion(self, event) -> None:
        sel = None if self._in_legend(event.x, event.y) else self.hit(event.x, event.y)
        if sel is None and not self._in_legend(event.x, event.y):
            sel = self._port_at(event.x, event.y)
        self.delete("tip")
        if sel is None:
            return
        text = self.tooltip_text(sel)
        item = self.create_text(0, 0, text=text, anchor="nw", font=self._font(11), fill=TIP_TEXT, tags=("tip",))
        bb = self.bbox(item)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        cw, ch = self._view_size()
        x = event.x + 14
        if x + w + 8 > cw:
            x = max(2, event.x - 14 - w - 8)
        y = event.y + 16 if event.y + 16 + h + 4 < ch else max(2, event.y - 16 - h - 4)
        self.coords(item, x + 4, y + 2)
        bg = self.create_rectangle(x, y, x + w + 8, y + h + 4, fill=TIP_BG, outline=TIP_BG, tags=("tip",))
        self.tag_lower(bg, item)

    def _port_at(self, x: float, y: float) -> Optional[Tuple[str, str]]:
        """A boundary port (square or label) under the point; ports are not selectable, they only
        show their name as a tooltip."""
        for item in reversed(self.find_overlapping(x - 2, y - 2, x + 2, y + 2)):
            for tag in self.gettags(item):
                if tag.startswith("port:"):
                    name = next((q.name for q in self._ports if q.id == tag[5:]), tag[5:])
                    return "port", name
        return None

    def _on_leave(self, _event) -> None:
        self.delete("tip")

    # -- interaction --------------------------------------------------------------
    def hit(self, x: float, y: float) -> Optional[Tuple[str, str]]:
        """Topmost selectable item at the screen point (3 px tolerance for thin wires)."""
        for item in reversed(self.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            for tag in self.gettags(item):
                for prefix, kind in (("part:", "part"), ("link:", "link"), ("cont:", "cont")):
                    if tag.startswith(prefix):
                        return kind, tag[len(prefix):]
        return None

    def select(self, sel: Optional[Tuple[str, str]], notify: bool = True) -> None:
        self.selection = sel
        self._draw_selection()
        if notify:
            self._on_select(sel)

    def _on_click(self, event) -> None:
        self.focus_set()
        if self._in_legend(event.x, event.y):               # the panel never selects map items
            h = self._legend_header
            if h and h[1] <= event.y <= h[3]:
                self.legend_collapsed = not self.legend_collapsed
                self.redraw()
            return
        self.select(self.hit(event.x, event.y))

    def _on_double(self, event) -> None:
        if self._in_legend(event.x, event.y):
            return
        hit = self.hit(event.x, event.y)
        if hit and hit[0] == "cont":
            self._on_enter(hit[1])

    def box_of(self, sel: Tuple[str, str]) -> Optional[Box]:
        return self._boxes.get(sel)


# ===========================================================================
# Plot area
# ===========================================================================
class PlotArea(ttk.Frame):
    """Matplotlib figure inside Tk: one subplot per distinct unit, shared time axis."""

    def __init__(self, master):
        super().__init__(master)
        self.figure = Figure(figsize=(5, 4), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        self.toolbar = NavigationToolbar2Tk(self.canvas, self, pack_toolbar=False)
        self.toolbar.pack(side="bottom", fill="x")
        self.canvas.get_tk_widget().pack(side="top", fill="both", expand=True)
        self._axes: Dict[str, object] = {}

    def prepare(self, units: Sequence[str]) -> None:
        """Fresh figure with one axes per unit (in the order given)."""
        self.figure.clear()
        self._axes = {}
        if units:
            axes = self.figure.subplots(len(units), 1, sharex=True, squeeze=False)[:, 0]
            for unit, ax in zip(units, axes):
                ax.set_ylabel(f"[{unit}]" if unit else "[-]")
                ax.grid(True, alpha=0.3)
                self._axes[unit] = ax
            axes[-1].set_xlabel("Time [s]")
        try:
            self.figure.set_layout_engine("constrained")
        except Exception:                                  # noqa: BLE001 - cosmetic only
            log.debug("constrained layout not available", exc_info=True)
        self.canvas.draw_idle()

    def add_line(self, unit: str, x: Sequence[float], y: Sequence[float], label: str) -> None:
        ax = self._axes.get(unit)
        if ax is None:
            return
        colour = style.PLOT_COLORS[len(ax.get_lines()) % len(style.PLOT_COLORS)]
        ax.plot(list(x), list(y), label=label, linewidth=1.2, color=colour)
        ax.legend(fontsize=8, loc="best")
        ax.relim()
        ax.autoscale_view()
        self.canvas.draw_idle()

    def lines(self) -> list:
        return [ln for ax in self._axes.values() for ln in ax.get_lines()]

    def axes(self) -> list:
        return list(self._axes.values())


# ===========================================================================
# Side panel
# ===========================================================================
def _fmt(v: float) -> str:
    return f"{v:.6g}"


class SidePanel(ttk.Notebook):
    """Info / Case results / Signals."""

    def __init__(self, master, on_plot: Callable[[List[Tuple[str, int]]], None]):
        super().__init__(master)
        self._on_plot = on_plot
        self.cases: List = []                                  # CaseInfo list
        self._signals: List[Tuple[str, str]] = []
        self._case_vars: Dict[int, tk.BooleanVar] = {}

        # Info
        info = ttk.Frame(self)
        self.add(info, text="Info")
        self.info = tk.Text(info, wrap="word", font=(FONT_FAMILY, 10), state="disabled", height=10,
                            background=WHITE, foreground=LABEL_COLOUR, relief="flat", padx=8, pady=6)
        sb = ttk.Scrollbar(info, command=self.info.yview)
        self.info.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.info.pack(side="left", fill="both", expand=True)
        self.info.tag_configure("h", font=(style.FONT[0], 11, "bold"), spacing3=4)
        self.info.tag_configure("hint", font=(FONT_FAMILY, 10, "italic"), foreground=PORT_LABEL_COLOUR, spacing1=8)

        # Case results
        res = ttk.Frame(self)
        self.add(res, text="Case results")
        self.results_title = tk.StringVar(value="Nothing selected")
        ttk.Label(res, textvariable=self.results_title, font=style.BOLD_FONT).pack(anchor="w", padx=4, pady=2)
        body = ttk.Frame(res)
        body.pack(fill="both", expand=True)
        self.case_tree = ttk.Treeview(body, columns=("name", "unit", "desc"), show="headings", height=14)
        ysb = ttk.Scrollbar(body, command=self.case_tree.yview)
        xsb = ttk.Scrollbar(res, orient="horizontal", command=self.case_tree.xview)
        self.case_tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        ysb.pack(side="right", fill="y")
        self.case_tree.pack(side="left", fill="both", expand=True)
        xsb.pack(fill="x")
        self._set_tree_columns()

        # Signals
        sig = ttk.Frame(self)
        self.add(sig, text="Signals")
        top = ttk.Frame(sig)
        top.pack(fill="x")
        self.signal_title = tk.StringVar(value="Nothing selected")
        ttk.Label(top, textvariable=self.signal_title, font=style.BOLD_FONT).pack(anchor="w", padx=4, pady=2)
        lf = ttk.Frame(top)
        lf.pack(fill="x", padx=4)
        self.signal_list = tk.Listbox(lf, selectmode="extended", exportselection=False, height=7, font=style.FONT)
        lsb = ttk.Scrollbar(lf, command=self.signal_list.yview)
        self.signal_list.configure(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self.signal_list.pack(side="left", fill="x", expand=True)
        self.case_frame = ttk.Frame(top)
        self.case_frame.pack(fill="x", padx=4, pady=2)
        style.primary_button(top, "Plot", self._plot_clicked).pack(anchor="w", padx=4, pady=2)
        self.plot_area = PlotArea(sig)
        self.plot_area.pack(fill="both", expand=True)

    def show_tab(self, name: str) -> None:
        for i, label in enumerate(("Info", "Case results", "Signals")):
            if label == name:
                self.select(i)

    # -- info ------------------------------------------------------------------
    def set_info(self, heading: str, rows: Iterable[Tuple[str, str]], hint: str = "") -> None:
        self.info.configure(state="normal")
        self.info.delete("1.0", "end")
        self.info.insert("end", heading + "\n", "h")
        for key, value in rows:
            self.info.insert("end", f"{key}: {value}\n")
        if hint:
            self.info.insert("end", hint + "\n", "hint")
        self.info.configure(state="disabled")

    # -- case results ---------------------------------------------------------------
    def _set_tree_columns(self) -> None:
        cols = ["name", "unit", "desc"] + [f"c{c.number}" for c in self.cases]
        self.case_tree.configure(columns=cols)
        heads = {"name": ("Name", 130), "unit": ("Unit", 80), "desc": ("Description", 120)}
        for c in self.cases:
            heads[f"c{c.number}"] = (c.label, 90)
        for col in cols:
            text, width = heads[col]
            self.case_tree.heading(col, text=text)
            self.case_tree.column(col, width=width, minwidth=40, anchor="w" if col in ("name", "desc") else "e")

    def set_cases(self, cases: List) -> None:
        self.cases = list(cases)
        self._set_tree_columns()
        for w in self.case_frame.winfo_children():
            w.destroy()
        self._case_vars = {}
        for c in self.cases:
            var = tk.BooleanVar(value=True)
            self._case_vars[c.number] = var
            ttk.Checkbutton(self.case_frame, text=c.label, variable=var).pack(side="left", padx=2)

    def set_results(self, title: str, results: Sequence) -> None:
        self.case_tree.delete(*self.case_tree.get_children())
        self.results_title.set(title if results else f"{title} - no results")
        for r in results:
            vals = [r.name, r.unit, r.description] + [
                _fmt(r.values[c.number]) if c.number in r.values else "" for c in self.cases]
            self.case_tree.insert("", "end", values=vals)
        # Fit the Unit column to the longest unit text (e.g. "(kg/s)-K^0.5/kPa").
        font = tkfont.nametofont("TkDefaultFont")
        widest = max([font.measure(r.unit) for r in results] + [font.measure("Unit")])
        self.case_tree.column("unit", width=max(60, widest + 20))

    # -- signals -------------------------------------------------------------------
    def signal_units(self) -> Dict[str, str]:
        """Signal name -> unit for the signals currently listed."""
        return dict(self._signals)

    def set_signals(self, title: str, signals: Sequence[Tuple[str, str]]) -> None:
        self._signals = list(signals)
        self.signal_title.set(title if signals else f"{title} - no time signals")
        self.signal_list.delete(0, "end")
        for name, unit in self._signals:
            self.signal_list.insert("end", f"{name} [{unit}]" if unit else name)

    def _plot_clicked(self) -> None:
        names = [self._signals[i][0] for i in self.signal_list.curselection()]
        cases = [n for n, var in self._case_vars.items() if var.get()]
        self._on_plot([(s, c) for s in names for c in cases])

    def clear(self, title: str = "Nothing selected") -> None:
        self.set_results(title, [])
        self.results_title.set(title)
        self.set_signals(title, [])
        self.signal_title.set(title)


# ===========================================================================
# The window
# ===========================================================================
class ViewerWindow(tk.Toplevel):
    def __init__(self, master, dat_path, glx_path=None, cache_dir=None, keep: bool = True):
        super().__init__(master)
        self.dat_path = Path(dat_path)
        self.title(self.dat_path.name)
        self.geometry("1400x860")
        self._destroyed = False
        self._poll_id: Optional[str] = None
        self._plot_token = 0
        self._plot_units: Dict[Tuple[str, int], str] = {}
        self._sel_result_name: Optional[str] = None
        self._no_results: Set[str] = set()
        self.results_ready = False        # worker has opened the results
        self.has_results_loaded = False   # all parts have been classified (grey labels applied)
        self._pending_has = 0
        self.worker: Optional[ResultsWorker] = None
        self.case_labels: Dict[int, str] = {}
        self._results_state = "loading"
        self._results_text = "loading ..."
        self._deferred_part = None

        try:
            self.layout = read_layout(self.dat_path)
            load_error = ""
        except (OSError, ValueError) as exc:
            log.exception("cannot read %s", self.dat_path)
            self.layout = ModelLayout(self.dat_path, {}, [], {"": Container("", "", "", 800, 600, None, "")},
                                      [], [], [], {}, [str(exc)])
            load_error = f"Cannot read model: {exc}"

        self._build_toolbar()
        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True)
        self.map = MapCanvas(pw, self.layout, self._on_map_select, self.enter)
        self.side = SidePanel(pw, self.plot)
        pw.add(self.map, weight=4)
        pw.add(self.side, weight=2)
        self.case_tree = self.side.case_tree
        self.signal_list = self.side.signal_list

        self.container = ""
        self._update_breadcrumb()

        glx = Path(glx_path) if glx_path else glx_for_dat(self.dat_path)
        if load_error:
            self._set_state("error", load_error, "error: model not readable")
        elif glx is None:
            self._set_state("none", "no results file", "no results file")
        else:
            self._set_state("loading", f"Loading results from {glx.name} ...", "loading ...")
            names = [p.name for p in self.layout.parts.values()] + [lk.name for lk in self.layout.links]
            self.worker = ResultsWorker(glx, names, cache_dir, keep)
        self._show_summary()
        self._poll_id = self.after(50, self._poll)

    # -- toolbar --------------------------------------------------------------------
    def _build_toolbar(self) -> None:
        st = ttk.Style(self)
        st.configure("MV.TButton", font=style.FONT, padding=(8, 2))
        st.configure("MV.Toolbutton", font=style.FONT, padding=(8, 2))
        st.configure("MV.TFrame", background=WHITE)
        st.configure("MV.Link.TLabel", font=(FONT_FAMILY, 10, "underline"), foreground=LINK_COLOUR)
        st.configure("MV.Current.TLabel", font=(FONT_FAMILY, 10, "bold"), foreground=BLACK)
        st.configure("MV.Sep.TLabel", font=(FONT_FAMILY, 10), foreground=PORT_LABEL_COLOUR)
        st.configure("MV.Status.TLabel", font=style.FONT, foreground=LABEL_COLOUR)
        bar = ttk.Frame(self)
        bar.pack(side="top", fill="x", padx=8, pady=4)
        self.up_button = ttk.Button(bar, text="Up", width=5, style="MV.TButton", command=self.up)
        self.up_button.pack(side="left")
        ttk.Button(bar, text="Fit", width=5, style="MV.TButton", command=self.fit).pack(side="left", padx=(4, 0))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8, pady=2)
        self.crumbs = ttk.Frame(bar)
        self.crumbs.pack(side="left")
        ttk.Button(bar, text="Case setup", style="MV.TButton", command=self.show_case_setup).pack(side="right")
        self.legend_var = tk.BooleanVar(value=True)
        self.legend_button = ttk.Checkbutton(bar, text="Legend", style="MV.Toolbutton", variable=self.legend_var,
                                             command=self._toggle_legend)
        self.legend_button.pack(side="right", padx=8)
        self.find_var = tk.StringVar()
        self.find_entry = ttk.Entry(bar, textvariable=self.find_var, width=26, font=style.FONT)
        self.find_entry.pack(side="right", padx=(0, 8))
        self.find_entry.bind("<Return>", lambda _e: self.find(self._find_text()))
        self.find_entry.bind("<FocusIn>", self._find_focus_in)
        self.find_entry.bind("<FocusOut>", self._find_focus_out)
        self._placeholder_on = False
        self._find_focus_out()
        # status bar: flat frame, coloured dot + text
        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x")
        ttk.Separator(bottom, orient="horizontal").pack(side="top", fill="x")
        self.status = tk.StringVar(value="")
        self.status_dot = tk.Label(bottom, text="●", font=(FONT_FAMILY, 10), foreground=STATUS_COLOURS["loading"],
                                   background=self.cget("background"))
        self.status_dot.pack(side="left", padx=(8, 4))
        ttk.Label(bottom, textvariable=self.status, anchor="w", style="MV.Status.TLabel",
                  padding=(0, 2)).pack(side="left", fill="x", expand=True)
        self._find_state: Tuple[str, int] = ("", -1)

    PLACEHOLDER = "Find component…"

    def _find_text(self) -> str:
        return "" if self._placeholder_on else self.find_var.get()

    def _find_focus_in(self, _e=None) -> None:
        if self._placeholder_on:
            self._placeholder_on = False
            self.find_var.set("")
            self.find_entry.configure(foreground=LABEL_COLOUR)

    def _find_focus_out(self, _e=None) -> None:
        if not self.find_var.get() and not self._placeholder_on:
            self._placeholder_on = True
            self.find_var.set(self.PLACEHOLDER)
            self.find_entry.configure(foreground=PORT_LABEL_COLOUR)

    def _toggle_legend(self) -> None:
        self.map.set_legend_visible(bool(self.legend_var.get()))

    def _set_state(self, state: str, status_text: str, results_text: str) -> None:
        """Results state: status text + dot colour + the results line of the model summary."""
        self._results_state = state
        self._results_text = results_text
        self.status.set(status_text)
        self.status_dot.configure(foreground=STATUS_COLOURS[state])

    def _update_breadcrumb(self) -> None:
        for w in self.crumbs.winfo_children():
            w.destroy()
        chain, name = [], self.container
        while name:
            chain.append(name)
            c = self.layout.containers.get(name)
            name = c.parent if c else ""
        chain = [""] + chain[::-1]
        for i, name in enumerate(chain):
            if i:
                ttk.Label(self.crumbs, text="›", style="MV.Sep.TLabel").pack(side="left", padx=5)
            last = i == len(chain) - 1
            lbl = ttk.Label(self.crumbs, text=name or "Main", style="MV.Current.TLabel" if last else "MV.Link.TLabel",
                            cursor="" if last else "hand2")
            lbl.pack(side="left")
            if not last:
                lbl.bind("<Button-1>", lambda _e, n=name: self.enter(n))
        self.up_button.state(["!disabled"] if self.container else ["disabled"])

    # -- navigation (public) ---------------------------------------------------------
    def enter(self, name: str) -> None:
        if name not in self.layout.containers:
            return
        self.container = name
        self._clear_selection()
        self.map.set_container(name)
        self._update_breadcrumb()

    def up(self) -> None:
        c = self.layout.containers.get(self.container)
        if c is not None and self.container:
            self.enter(c.parent)

    def fit(self) -> None:
        self.map.fit()

    def find(self, text: str) -> Optional[str]:
        """Jump to and select the next part whose name contains `text` (repeat = next match)."""
        text = text.strip().lower()
        if not text:
            return None
        hits = [p for p in self.layout.parts.values() if text in p.name.lower()]
        if not hits:
            self.status.set(f"Find: no part matches '{text}'")
            return None
        last_text, last_i = self._find_state
        i = (last_i + 1) % len(hits) if last_text == text else 0
        self._find_state = (text, i)
        part = hits[i]
        if part.container != self.container:
            self.enter(part.container)
        self.map.centre_on(part.box)
        self.select_part(part.id)
        self.status.set(f"Find: {part.name} ({i + 1}/{len(hits)})")
        return part.id

    # -- selection ----------------------------------------------------------------------
    def select_part(self, part_id: str) -> None:
        """Select a part (switching to its map level if needed)."""
        part = self.layout.parts.get(part_id)
        if part is None:
            return
        if part.container != self.container:
            self.enter(part.container)
        self.map.select(("part", part_id))

    def select_link(self, key: str) -> None:
        link = next((lk for lk in self.layout.links if lk.key == key), None)
        if link is None:
            return
        if link.container != self.container:
            self.enter(link.container)
        self.map.select(("link", key))

    def select_container(self, name: str) -> None:
        c = self.layout.containers.get(name)
        if c is None or not name:
            return
        if c.parent != self.container:
            self.enter(c.parent)
        self.map.select(("cont", name))

    def _clear_selection(self) -> None:
        self._sel_result_name = None
        self.side.clear()
        self._show_summary()

    def _summary_rows(self) -> List[Tuple[str, str]]:
        lay = self.layout
        return [("Folder", str(self.dat_path.parent)), ("Parts", str(len(lay.parts))),
                ("Connections", str(len(lay.links))),
                ("Subassemblies", str(sum(1 for n in lay.containers if n))),
                ("Cases", str(len(lay.cases))), ("Results", self._results_text)]

    def _show_summary(self) -> None:
        """Info tab when nothing is selected: model summary and the usage hint."""
        self.side.set_info(self.dat_path.name, self._summary_rows(),
                           hint="Click a component on the map to see its results.")

    def _on_map_select(self, sel: Optional[Tuple[str, str]]) -> None:
        self._plot_token += 1                       # a pending plot belongs to the old selection
        self._sel_result_name = None
        if sel is None:
            self._clear_selection()
            return
        kind, key = sel
        lay = self.layout
        if kind == "part":
            part = lay.parts[key]
            self.side.set_info(part.name, self._part_rows(part))
            self._request_results(part.name)
        elif kind == "link":
            link = next(lk for lk in lay.links if lk.key == key)
            self.side.set_info(link.name, self._link_rows(link))
            self._request_results(link.name)
        elif kind == "cont":
            self.side.clear(key)
            self.side.set_info(key, self._container_rows(key))

    def _request_results(self, name: str) -> None:
        self._sel_result_name = name
        self.side.clear(name)
        if self.worker is not None and self.results_ready:
            self.side.results_title.set(f"{name} - loading ...")
            self.worker.request("part", name)
        elif self.worker is not None:
            self.side.results_title.set(f"{name} - results still loading")
            self._deferred_part = name

    # -- info texts ------------------------------------------------------------------------
    def _part_rows(self, part: Part) -> List[Tuple[str, str]]:
        lay = self.layout
        cats = ", ".join(f"{c} ({lay.circuits.get(c, '?')})" for c in part.circuits) or "-"
        rows = [("Name", part.name), ("Template", part.template), ("Object", part.obj),
                ("Id", part.id), ("Circuits", cats), ("Overrides", part.overrides or "-")]
        for lk in lay.links_of(part.id):
            other_id = lk.to_id if lk.from_id == part.id else lk.from_id
            other = lay.parts.get(other_id)
            port = lk.from_port if lk.from_id == part.id else lk.to_port
            rows.append(("Connected", f"{other.name if other else other_id} via {lk.name} ({lk.kind})"
                         + (f", port {port}" if port else "")))
        return rows

    def _link_rows(self, link: Link) -> List[Tuple[str, str]]:
        lay = self.layout

        def end(pid: str, port: str) -> str:
            part = lay.parts.get(pid)
            return (part.name if part else pid) + (f".{port}" if port else "")

        rows = [("Name", link.name), ("Template", link.template), ("Kind", link.kind), ("Id", link.id),
                ("From", end(link.from_id, link.from_port)), ("To", end(link.to_id, link.to_port)),
                ("Circuits", " ".join(map(str, link.circuits)) or "-")]
        rows += [(k, v) for k, v in link.attrs.items()]
        return rows

    def _container_rows(self, name: str) -> List[Tuple[str, str]]:
        lay = self.layout
        direct = len(lay.parts_in(name))
        nested, todo = direct, [c.name for c in lay.children(name)]
        subs = len(todo)
        while todo:
            n = todo.pop()
            nested += len(lay.parts_in(n))
            todo += [c.name for c in lay.children(n)]
        return [("Compound", name), ("Parts inside", str(direct)),
                ("Parts incl. nested compounds", str(nested)), ("Sub-compounds", str(subs))]

    # -- worker replies -----------------------------------------------------------------------
    def _poll(self) -> None:
        self._poll_id = None
        if self._destroyed:
            return
        try:
            if self.worker is not None:
                while True:
                    try:
                        reply = self.worker.replies.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        self._on_reply(reply)
                    except Exception:                  # noqa: BLE001 - a bad reply must not stop the polling
                        log.exception("cannot apply reply %s", reply[0])
        finally:
            if not self._destroyed:
                self._poll_id = self.after(50, self._poll)

    def _on_reply(self, reply: tuple) -> None:
        kind = reply[0]
        if kind == "opened":
            cases = reply[1]
            self.results_ready = True
            self.case_labels = {c.number: c.label for c in cases}
            self.side.set_cases(cases)
            self._set_state("loaded", f"Results loaded: {len(cases)} case(s)", f"loaded {len(cases)} cases")
            if self.map.selection is None:
                self._show_summary()
            names = [p.name for p in self.layout.parts.values()]
            chunk = 25                                  # small batches so a click is never stuck behind them
            self._pending_has = 0
            for i in range(0, len(names), chunk):
                self.worker.request("has", names[i:i + chunk])
                self._pending_has += 1
            if not names:
                self.has_results_loaded = True
            sel = getattr(self, "_deferred_part", None)
            if sel and sel == self._sel_result_name:
                self.worker.request("part", sel)
            self._deferred_part = None
        elif kind == "failed":
            self._set_state("error", f"Results not available: {reply[1]}", f"error: {reply[1]}")
            if self.map.selection is None:
                self._show_summary()
        elif kind == "has":
            _checked, with_results = reply[1], reply[2]
            self._no_results |= set(_checked) - set(with_results)
            self.map.no_results = self._no_results
            self.map.update_label_colours()
            self._pending_has -= 1
            if self._pending_has <= 0:
                self.has_results_loaded = True
        elif kind == "part":
            _, name, results, signals = reply
            if name == self._sel_result_name:           # ignore answers for an older selection
                self.side.set_results(name, results)
                self.side.set_signals(name, signals)
        elif kind == "series":
            _, token, lines = reply
            if token == self._plot_token:
                self._draw_series(lines)
        elif kind == "error":
            self._set_state("error", f"Results error ({reply[1]}): {reply[2]}", f"error: {reply[2]}")

    # -- plotting (public) -----------------------------------------------------------------------
    def plot(self, pairs: Sequence[Tuple[str, int]]) -> None:
        """Plot (signal name, case number) pairs of the selected part or connection."""
        name = self._sel_result_name
        if not pairs or name is None or self.worker is None or not self.results_ready:
            return
        units = self.side.signal_units()
        self._plot_token += 1
        order: List[str] = []
        self._plot_units = {}
        for sig, case in pairs:
            unit = units.get(sig, "")
            self._plot_units[(sig, case)] = unit
            if unit not in order:
                order.append(unit)
        self.side.plot_area.prepare(order)
        self.worker.request("series", self._plot_token, name, list(pairs))
        self.status.set(f"Plotting {len(pairs)} curve(s) of {name} ...")

    def _draw_series(self, lines) -> None:
        drawn = 0
        for sig, case, ts in lines:
            if ts is None:
                continue
            unit = self._plot_units.get((sig, case), "")
            n = min(len(ts.time), len(ts.values))
            label = f"{sig} [{unit}] {EN_DASH} {self.case_labels.get(case, f'Case {case}')}"
            self.side.plot_area.add_line(unit, ts.time[:n], ts.values[:n], label)
            drawn += 1
        self.status.set(f"Plotted {drawn} of {len(lines)} curve(s)")

    def plot_lines(self) -> list:
        return self.side.plot_area.lines()

    # -- case setup ------------------------------------------------------------------------------------
    def show_case_setup(self) -> None:
        lay = self.layout
        win = tk.Toplevel(self)
        win.title("Case setup")
        win.geometry("900x500")
        cols = ["name", "unit", "label"] + [f"c{c.number}" for c in lay.cases]
        tree = ttk.Treeview(win, columns=cols, show="headings")
        tree.heading("name", text="Parameter")
        tree.heading("unit", text="Unit")
        tree.heading("label", text="Label")
        tree.column("name", width=160)
        tree.column("unit", width=70)
        tree.column("label", width=160)
        for c in lay.cases:
            tree.heading(f"c{c.number}", text=c.label or f"Case {c.number}")
            tree.column(f"c{c.number}", width=100, anchor="e")
        tree.tag_configure("const", background=NEUTRAL_TINT)
        ysb = ttk.Scrollbar(win, command=tree.yview)
        xsb = ttk.Scrollbar(win, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        xsb.pack(side="bottom", fill="x")
        ysb.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)

        def unit_of(p) -> str:
            return unit_text(p.unit_id) if p.unit_id is not None else ""

        for p in lay.constants:                       # constants hold for every case
            tree.insert("", "end", tags=("const",),
                        values=[p.name, unit_of(p), p.label] + [p.value] * len(lay.cases))
        rows: Dict[str, dict] = {}
        for c in lay.cases:
            for p in c.params:
                row = rows.setdefault(p.name, {"unit": unit_of(p), "label": p.label, "vals": {}})
                row["unit"] = row["unit"] or unit_of(p)
                row["label"] = row["label"] or p.label
                row["vals"][c.number] = p.value
        for name, row in rows.items():
            tree.insert("", "end", values=[name, row["unit"], row["label"]] + [
                row["vals"].get(c.number, "") for c in lay.cases])
        if not lay.constants and not rows:
            tree.insert("", "end", values=["(no case parameters in the model)"] + [""] * (len(cols) - 1))

    # -- teardown -----------------------------------------------------------------------------------------
    def worker_alive(self) -> bool:
        return self.worker is not None and self.worker.alive()

    def destroy(self) -> None:
        if not self._destroyed:
            self._destroyed = True
            if self._poll_id is not None:
                try:
                    self.after_cancel(self._poll_id)
                except tk.TclError:
                    pass
            if self.worker is not None:
                self.worker.close()
                # A short wait is enough when results are open; an open that is still running
                # (minutes on a huge file) finishes on its own and then closes - daemon thread.
                self.worker.thread.join(timeout=2.0)
            # The window's widgets, variables and images are freed by the cyclic collector;
            # run it on the main thread once the window is gone, so it never runs first in a
            # worker thread, where their __del__ would call Tcl from the wrong thread.
            try:
                self.master.after_idle(gc.collect)
            except tk.TclError:
                pass
        super().destroy()


def open_viewer(master: tk.Misc, dat_path, glx_path=None, cache_dir=None, keep: bool = True) -> tk.Toplevel:
    """Open a viewer window for a model. `glx_path=None` -> the sibling .glx of the .dat;
    none found -> map only (status "no results file")."""
    return ViewerWindow(master, dat_path, glx_path, cache_dir, keep)
