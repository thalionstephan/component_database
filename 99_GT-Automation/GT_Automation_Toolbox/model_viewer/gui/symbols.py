"""Component symbols for the model viewer, drawn with plain tk Canvas primitives.

Why our own symbols
-------------------
GT-ISE shows an icon per component, but that artwork is not part of the
``.dat``/``.glx`` files and is GT's property, so it is neither available nor
ours to copy.  The viewer therefore draws its own vector symbols in a
P&ID / block-diagram style (valve = bow-tie, compressor = trapezoid, ...).
Only lines, polygons, ovals, arcs and text are used: no images, so the
symbols stay sharp at every zoom level and need no files on disk.

How matching works
------------------
``symbol_for(template)`` maps a GT template name (``PipeRound``,
``OrificeConn``, ...) to a :class:`Symbol` (drawing kind + legend category +
optional glyph text).  The order is fixed:

1. exact template name (``_EXACT``);
2. the first matching prefix/substring rule (``_RULES``, case-insensitive);
3. otherwise the ``generic`` symbol, whose glyph is the shortened template
   name, so an unknown component is still readable.

It never raises, whatever it is given.

How to add a template
---------------------
* Same look as an existing kind: add one line to ``_EXACT`` (or a rule to
  ``_RULES`` if a whole family should match).
* New look: add a ``_draw_<kind>(pen, symbol, label)`` function, register it
  in ``_DRAWERS`` (and in ``BOXY`` if it is a wide block rather than a
  square symbol), then map the template to it.
* New legend category: add it to ``CATEGORY_ORDER``, ``CATEGORY_COLOURS`` and
  ``LEGEND_SAMPLES``; the tests insist that all three agree.

Geometry rules
--------------
Equipment symbols use the centred square of side ``min(w, h)`` so they keep
their aspect.  Block-like control symbols (``BOXY``) use the full rectangle
because a "PID" or "f(x)" box reads better wide.  Pipes use the full long
side.  Every coordinate stays inside the given rectangle (stroke width
excluded), so neighbouring blocks never overdraw each other.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Sequence, Tuple

from model_viewer.gui import palette
from model_viewer.gui.palette import CONTROL_TEXT  # noqa: F401  (re-exported)


@dataclass(frozen=True)
class Symbol:
    kind: str          # which drawer to use
    category: str      # legend category (also selects the colours)
    glyph: str = ""    # short text drawn inside, if any


# ---------------------------------------------------------------------------
# Categories and colours
# ---------------------------------------------------------------------------

CATEGORY_ORDER: Tuple[str, ...] = (
    # the five parts the user asked to recognise at a glance come first
    "Pipe", "Orifice", "Valve", "Check valve", "Heat exchanger",
    "Flow split", "Boundary", "Thermal", "Compressor / fan", "Turbine",
    "Restriction", "Heat transfer", "Ejector", "Mechanical", "Sensor",
    "Actuator", "Control", "Result", "Other",
)

# category -> (outline, fill).  Calm technical-drawing palette: flow-path
# equipment is muted blue, control blocks light grey, everything else dark
# slate; all fills are white.
_FLOW = palette.SYMBOL_FLOW
_SLATE = palette.SYMBOL_SLATE
CATEGORY_COLOURS: Dict[str, Tuple[str, str]] = {
    "Pipe": _FLOW, "Flow split": _FLOW, "Compressor / fan": _FLOW,
    "Turbine": _FLOW, "Valve": _FLOW,
    "Orifice": palette.SYMBOL_ORIFICE,      # owner's choice: black ring, white inside
    "Check valve": _FLOW, "Heat exchanger": _FLOW,
    "Boundary": _SLATE, "Thermal": _SLATE, "Restriction": _SLATE,
    "Heat transfer": _SLATE, "Ejector": _SLATE, "Mechanical": _SLATE,
    "Sensor": _SLATE, "Actuator": _SLATE, "Result": _SLATE, "Other": _SLATE,
    "Control": palette.SYMBOL_CONTROL,
}
# Categories drawn with the slightly heavier flow-path stroke at scale >= 1.
FLOW_CATEGORIES = frozenset({"Pipe", "Flow split", "Compressor / fan", "Turbine",
                             "Valve", "Orifice", "Check valve", "Heat exchanger"})

_GENERIC_CATEGORY = "Other"

# ---------------------------------------------------------------------------
# Template -> symbol
# ---------------------------------------------------------------------------

_S = Symbol
_EXACT: Dict[str, Symbol] = {
    # flow path
    "PipeRound": _S("pipe", "Pipe"),
    "FlowSplitGeneral": _S("split", "Flow split"),
    "FlowSplitTRight": _S("split", "Flow split"),
    "BoundaryPressure": _S("boundary_p", "Boundary", "P"),
    "BoundaryFlow": _S("boundary_m", "Boundary", "ṁ"),
    "BoundaryFlowSpecies": _S("boundary_m", "Boundary", "ṁ"),
    "Temperature": _S("thermal", "Thermal", "T"),
    "ThermalNode": _S("thermal", "Thermal", "T"),
    "Compressor": _S("compressor", "Compressor / fan"),
    "Fan": _S("fan", "Compressor / fan"),
    "Turbine": _S("turbine", "Turbine"),
    # links
    "ValveActuLiftCdConn": _S("valve", "Valve"),
    "ThrottleConn": _S("throttle", "Valve"),
    "OrificeConn": _S("orifice", "Orifice"),
    "OrificeCavitateConn": _S("orifice", "Orifice"),
    "MatrixOrificeConn": _S("orifice", "Orifice"),
    "PressureLossConn": _S("ploss", "Restriction"),
    "EffAreaRestriction": _S("ploss", "Restriction"),
    "CheckValve": _S("check_valve", "Check valve"),
    "CheckValvePilotOperated": _S("check_valve", "Check valve"),
    "ValveCheckConn": _S("check_valve", "Check valve"),
    "ValveCheckSimpleConn": _S("check_valve", "Check valve"),
    "COOLHeatExchanger": _S("hx", "Heat exchanger"),
    "MatrixHx": _S("hx", "Heat exchanger"),
    "MatrixHxTubeFin": _S("hx", "Heat exchanger"),
    "ValveActuLiftAreaCon": _S("valve", "Valve"),
    "BallValveConn": _S("valve", "Valve"),
    "ReliefValve": _S("valve", "Valve"),
    "ReducingValve": _S("valve", "Valve"),
    "PoppetValve": _S("valve", "Valve"),
    "SequenceValve": _S("valve", "Valve"),
    "ExpansionValveRefrig": _S("valve", "Valve"),
    "FluidMechUserValve": _S("valve", "Valve"),
    "HeatAddition": _S("heat", "Heat transfer"),
    "ConvectionConn": _S("heat", "Heat transfer"),
    "HeatExchangerConn": _S("hx", "Heat exchanger"),
    "EjectorConn": _S("ejector", "Ejector"),
    "SensorConn": _S("sensor", "Sensor"),
    "ActuatorConn": _S("actuator", "Actuator"),
    # mechanical
    "ShaftTurbo": _S("shaft", "Mechanical"),
    "Shaft": _S("shaft", "Mechanical"),
    "SpeedBoundaryRot": _S("speed", "Mechanical"),
    "MotorGeneratorMap": _S("motor", "Mechanical", "M/G"),
    "RigidConn": _S("mech_conn", "Mechanical"),
    "GearConn": _S("mech_conn", "Mechanical", "G"),
    "SpeedBoundaryConn": _S("mech_conn", "Mechanical"),
    # control
    "Gain": _S("gain", "Control"),
    "Sum": _S("sum", "Control", "Σ"),
    "MathEquation": _S("math", "Control", "f(x)"),
    "IfThenElse": _S("logic", "Control", "if"),
    "Switch": _S("logic", "Control", "sw"),
    "RelOperation": _S("logic", "Control", "≷"),
    "LogicOperation": _S("logic", "Control", "&"),
    "PIDController": _S("pid", "Control", "PID"),
    "FirstOrderFilter": _S("dynamic", "Control", "1/Ts"),
    "MovingAverage": _S("dynamic", "Control", "avg"),
    "TimeDelay": _S("dynamic", "Control", "e-sT"),
    "Integrator": _S("dynamic", "Control", "1/s"),
    "Derivative": _S("dynamic", "Control", "s"),
    "Limiter": _S("limiter", "Control"),
    "LookupMD": _S("lookup", "Control"),
    "Lookup1D": _S("lookup", "Control"),
    "Interpolator": _S("lookup", "Control"),
    "SignalGenerator": _S("source", "Control"),
    "SignalNode": _S("node", "Control"),
    "SignalPass": _S("node", "Control"),
    "SignalHold": _S("node", "Control", "H"),
    "MonitorSignal": _S("monitor", "Control"),
    "EventManager": _S("event", "Control"),
    "RLTCreator": _S("rlt", "Result", "Res"),
}

# (mode, lower-case key, symbol) tried in order after the exact lookup.
# Mode "regex" uses re.match on the original name.  Check valves come before
# the generic "valve" rule, heat exchangers before the generic "heat" rule.
_RULES: Tuple[Tuple[str, str, Symbol], ...] = (
    ("substr", "check", _S("check_valve", "Check valve")),
    ("substr", "heatexchanger", _S("hx", "Heat exchanger")),
    ("regex", r"Hx.*(Main|Secondary)$", _S("hx", "Heat exchanger")),
    ("prefix", "matrixhx", _S("hx", "Heat exchanger")),
    ("prefix", "pipe", _S("pipe", "Pipe")),
    ("prefix", "flowsplit", _S("split", "Flow split")),
    ("prefix", "boundaryflow", _S("boundary_m", "Boundary", "ṁ")),
    ("prefix", "boundary", _S("boundary_p", "Boundary", "P")),
    ("prefix", "wallthermal", _S("thermal", "Thermal", "T")),
    ("prefix", "shaft", _S("shaft", "Mechanical")),
    ("substr", "valve", _S("valve", "Valve")),
    ("substr", "throttle", _S("throttle", "Valve")),
    ("substr", "orifice", _S("orifice", "Orifice")),
    ("substr", "heat", _S("heat", "Heat transfer")),
    ("substr", "compressor", _S("compressor", "Compressor / fan")),
    ("substr", "turbine", _S("turbine", "Turbine")),
)


def _shorten(name: str, limit: int = 10) -> str:
    text = name[:-4] if name.endswith("Conn") and len(name) > 4 else name
    text = text.strip() or "?"
    return text if len(text) <= limit else text[: limit - 1] + "…"


def symbol_for(template: str) -> Symbol:
    """Return the symbol for a GT template name; never raises."""
    try:
        name = template if isinstance(template, str) else str(template)
        hit = _EXACT.get(name)
        if hit is not None:
            return hit
        low = name.lower()
        for mode, key, sym in _RULES:
            if mode == "regex":
                ok = re.match(key, name) is not None
            elif mode == "prefix":
                ok = low.startswith(key)
            else:
                ok = key in low
            if ok:
                return sym
        return Symbol("generic", _GENERIC_CATEGORY, _shorten(name))
    except Exception:  # defensive: a drawing aid must not break the viewer
        return Symbol("generic", _GENERIC_CATEGORY, "?")


# One representative per category, used for legend swatches.
LEGEND_SAMPLES: Dict[str, Symbol] = {
    "Pipe": _EXACT["PipeRound"],
    "Flow split": _EXACT["FlowSplitGeneral"],
    "Boundary": _EXACT["BoundaryPressure"],
    "Thermal": _EXACT["Temperature"],
    "Compressor / fan": _EXACT["Compressor"],
    "Turbine": _EXACT["Turbine"],
    "Valve": _EXACT["ValveActuLiftCdConn"],
    "Orifice": _EXACT["OrificeConn"],
    "Check valve": _EXACT["CheckValve"],
    "Heat exchanger": _EXACT["HeatExchangerConn"],
    "Restriction": _EXACT["PressureLossConn"],
    "Heat transfer": _EXACT["HeatAddition"],
    "Ejector": _EXACT["EjectorConn"],
    "Mechanical": _EXACT["ShaftTurbo"],
    "Sensor": _EXACT["SensorConn"],
    "Actuator": _EXACT["ActuatorConn"],
    "Control": _EXACT["PIDController"],
    "Result": _EXACT["RLTCreator"],
    "Other": Symbol("generic", _GENERIC_CATEGORY, "?"),
}

# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------

Pt = Tuple[float, float]
_MIN_TEXT_PX = 6


class _Pen:
    """Draws in unit coordinates (0..1) over a target box and records ids.

    Unit coordinates keep every drawer independent of the pixel size, and
    clamping the target box guarantees nothing leaves the given rectangle.
    """

    def __init__(self, canvas, tags, box: Tuple[float, float, float, float],
                 scale: float, colours: Tuple[str, str], flow: bool = False,
                 control: bool = False):
        self.cv = canvas
        self.tags = tuple(tags)
        self.ox, self.oy, self.sw, self.sh = box
        self.outline, self.fill = colours
        # ONE stroke weight: 1 px, 1.5 px for flow-path equipment at scale >= 1.
        self.lw = 1.5 if (flow and scale >= 1.0) else 1
        self.control = control
        self.ids: List[int] = []

    # -- coordinate mapping ------------------------------------------------
    def X(self, u: float) -> float:
        return self.ox + u * self.sw

    def Y(self, v: float) -> float:
        return self.oy + v * self.sh

    @property
    def minside(self) -> float:
        return min(self.sw, self.sh)

    def _flat(self, pts: Sequence[Pt]) -> List[float]:
        out: List[float] = []
        for u, v in pts:
            out += [self.X(u), self.Y(v)]
        return out

    def _add(self, item: int) -> int:
        self.ids.append(item)
        return item

    # -- primitives (fill=None -> category fill, "" -> transparent) --------
    def line(self, pts, width=None, dash=None, colour=None, smooth=False):
        kw = dict(fill=colour or self.outline, width=width or self.lw,
                  tags=self.tags, joinstyle="miter", capstyle="projecting", smooth=smooth)
        if dash:
            kw["dash"] = dash
        return self._add(self.cv.create_line(*self._flat(pts), **kw))

    def poly(self, pts, fill=None, outline=None, width=None):
        return self._add(self.cv.create_polygon(
            *self._flat(pts), fill=self.fill if fill is None else fill,
            outline=outline or self.outline, width=width or self.lw,
            tags=self.tags))

    def rect(self, u0, v0, u1, v1, fill=None, outline=None, width=None):
        return self._add(self.cv.create_rectangle(
            self.X(u0), self.Y(v0), self.X(u1), self.Y(v1),
            fill=self.fill if fill is None else fill,
            outline=outline or self.outline, width=width or self.lw,
            tags=self.tags))

    def oval(self, u0, v0, u1, v1, fill=None, outline=None, width=None):
        return self._add(self.cv.create_oval(
            self.X(u0), self.Y(v0), self.X(u1), self.Y(v1),
            fill=self.fill if fill is None else fill,
            outline=outline or self.outline, width=width or self.lw,
            tags=self.tags))

    def arc(self, u0, v0, u1, v1, start, extent, width=None):
        return self._add(self.cv.create_arc(
            self.X(u0), self.Y(v0), self.X(u1), self.Y(v1), start=start,
            extent=extent, style="arc", outline=self.outline,
            width=width or self.lw, tags=self.tags))

    def dot(self, u, v, r_px, fill=None):
        """Circle with a pixel radius (stays round in non-square boxes)."""
        x, y = self.X(u), self.Y(v)
        return self._add(self.cv.create_oval(
            x - r_px, y - r_px, x + r_px, y + r_px,
            fill=self.outline if fill is None else fill,
            outline=self.outline, width=self.lw, tags=self.tags))

    def head(self, u, v, du, dv, size_px, fill=None):
        """Filled arrowhead with its tip at (u, v) pointing along (du, dv)."""
        tx, ty = self.X(u), self.Y(v)
        n = math.hypot(du, dv) or 1.0
        dx, dy = du / n, dv / n
        bx, by = tx - dx * size_px, ty - dy * size_px
        px, py = -dy * size_px * 0.5, dx * size_px * 0.5
        return self._add(self.cv.create_polygon(
            tx, ty, bx + px, by + py, bx - px, by - py,
            fill=self.outline if fill is None else fill,
            outline=self.outline, width=1, tags=self.tags))

    def text(self, u, v, txt, frac=0.42, fit=0.85, colour=None):
        """Centred text; size from the box, skipped below a readable size."""
        if not txt:
            return None
        px = min(frac * self.minside, fit * self.sw / (0.6 * len(txt)))
        px = int(px)
        if px < _MIN_TEXT_PX:
            return None
        return self._add(self.cv.create_text(
            self.X(u), self.Y(v), text=txt,
            fill=colour or (CONTROL_TEXT if self.control else self.outline),
            font=(palette.FONT_FAMILY, -px), tags=self.tags))


def _polar(r: float, deg: float, cx=0.5, cy=0.5) -> Pt:
    a = math.radians(deg)
    return (cx + r * math.cos(a), cy - r * math.sin(a))


def _zigzag(u0, v0, u1, v1, n, amp) -> List[Pt]:
    """Zigzag polyline from (u0,v0) to (u1,v1) with n teeth."""
    pts = [(u0, v0)]
    dx, dy = u1 - u0, v1 - v0
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * amp, dx / ln * amp
    for i in range(1, 2 * n):
        t = i / (2 * n)
        s = 1 if i % 2 else -1
        pts.append((u0 + dx * t + nx * s, v0 + dy * t + ny * s))
    pts.append((u1, v1))
    return pts


# ---------------------------------------------------------------------------
# Drawers: (pen, symbol, label) -> None.  Unit coordinates, y grows downward.
# ---------------------------------------------------------------------------

def _draw_split(p, s, label):
    for a, b in (((0.0, 0.5), (0.3, 0.5)), ((0.7, 0.5), (1.0, 0.5)),
                 ((0.5, 0.0), (0.5, 0.3))):
        p.line([a, b], width=p.lw)
    p.oval(0.26, 0.26, 0.74, 0.74)


def _draw_boundary_p(p, s, label):
    p.oval(0.04, 0.16, 0.72, 0.84)
    p.head(0.98, 0.5, 1, 0, 0.26 * p.sw)
    p.text(0.38, 0.5, s.glyph or "P", frac=0.5, fit=0.6)


def _draw_boundary_m(p, s, label):
    p.oval(0.04, 0.16, 0.72, 0.84)
    p.head(0.98, 0.5, 1, 0, 0.26 * p.sw)
    p.text(0.38, 0.5, s.glyph or "m", frac=0.5, fit=0.6)


def _draw_thermal(p, s, label):
    p.oval(0.08, 0.08, 0.92, 0.92)
    p.text(0.5, 0.5, s.glyph or "T", frac=0.55, fit=0.6)
    # no text at tiny size -> a node dot keeps the symbol identifiable
    if p.minside < _MIN_TEXT_PX / 0.55:
        p.dot(0.5, 0.5, max(1.0, 0.12 * p.minside))


def _draw_compressor(p, s, label):
    # wide inlet, narrow outlet = the standard compressor symbol
    p.poly([(0.05, 0.12), (0.95, 0.33), (0.95, 0.67), (0.05, 0.88)])
    p.line([(0.05, 0.5), (0.95, 0.5)], width=1, dash=(3, 2))


def _draw_turbine(p, s, label):
    p.poly([(0.05, 0.33), (0.95, 0.12), (0.95, 0.88), (0.05, 0.67)])
    p.line([(0.05, 0.5), (0.95, 0.5)], width=1, dash=(3, 2))


def _draw_fan(p, s, label):
    # standard P&ID fan / blower: circle with two straight lines from the left side of the
    # circle converging to a point on the right (outline only, no filled blades)
    p.oval(0.04, 0.04, 0.96, 0.96)
    p.line([_polar(0.46, 135), (0.96, 0.5), _polar(0.46, 225)], width=p.lw)


def _draw_valve(p, s, label):
    # bow-tie body low in the box, stem and actuator "T" above it
    p.poly([(0.04, 0.46), (0.5, 0.7), (0.04, 0.94)])
    p.poly([(0.96, 0.46), (0.5, 0.7), (0.96, 0.94)])
    p.line([(0.5, 0.7), (0.5, 0.16)])
    p.line([(0.28, 0.16), (0.72, 0.16)], width=p.lw)


def _draw_check_valve(p, s, label):
    # standard non-return symbol: triangle whose apex touches a stop bar on
    # the outlet side; the ring makes it readable as a "device" when small
    p.oval(0.03, 0.03, 0.97, 0.97)
    p.poly([(0.2, 0.26), (0.2, 0.74), (0.64, 0.5)], fill=p.outline, width=1)
    p.line([(0.66, 0.24), (0.66, 0.76)], width=p.lw)


def _draw_hx(p, s, label):
    # two-stream heat exchanger: circle crossed by a zig-zag line
    p.oval(0.06, 0.06, 0.94, 0.94)
    pts = [(0.0, 0.5), (0.18, 0.5)] + _zigzag(0.18, 0.5, 0.82, 0.5, 3, 0.2)[1:]
    pts += [(1.0, 0.5)]
    p.line(pts, width=p.lw)


def _draw_throttle(p, s, label):
    p.poly([(0.04, 0.25), (0.5, 0.55), (0.04, 0.85)])
    p.poly([(0.96, 0.25), (0.5, 0.55), (0.96, 0.85)])
    p.line([(0.12, 0.96), (0.76, 0.22)], width=p.lw)
    p.head(0.94, 0.06, 0.64, -0.74, 0.24 * p.minside)


def _draw_orifice(p, s, label):
    # owner's choice: a plain circle, black outline, white inside; the wire is
    # clipped to the symbol box, so the circle sits on the flow line
    p.oval(0.1, 0.1, 0.9, 0.9)


def _draw_ploss(p, s, label):
    p.rect(0.05, 0.22, 0.95, 0.78)
    p.line(_zigzag(0.14, 0.5, 0.86, 0.5, 3, 0.16), width=p.lw)


def _draw_heat(p, s, label):
    # plain rectangle (the wall) with two parallel arrows pointing at it
    p.rect(0.06, 0.62, 0.94, 0.95)
    for u in (0.35, 0.65):
        p.line([(u, 0.08), (u, 0.46)])
        p.head(u, 0.6, 0, 1, 0.16 * p.minside)


def _draw_ejector(p, s, label):
    p.poly([(0.04, 0.12), (0.45, 0.4), (0.96, 0.3), (0.96, 0.7), (0.45, 0.6),
            (0.04, 0.88)])
    p.line([(0.62, 0.02), (0.62, 0.33)], width=p.lw)  # suction stub


def _draw_shaft(p, s, label):
    p.rect(0.0, 0.4, 1.0, 0.6)
    p.rect(0.14, 0.2, 0.3, 0.8)
    p.rect(0.7, 0.2, 0.86, 0.8)


def _draw_speed(p, s, label):
    p.oval(0.04, 0.04, 0.96, 0.96)
    p.arc(0.24, 0.24, 0.76, 0.76, 30, 270)
    # arc ends at 300 deg, rotating counter-clockwise -> tangent (0.87, -0.5)
    ex, ey = _polar(0.26, 300)
    p.head(ex + 0.87 * 0.14, ey - 0.5 * 0.14, 0.87, -0.5, 0.2 * p.minside)


def _draw_motor(p, s, label):
    p.oval(0.04, 0.04, 0.96, 0.96)
    p.text(0.5, 0.5, s.glyph or "M/G", frac=0.4, fit=0.8)
    if p.minside < _MIN_TEXT_PX / 0.2:
        p.dot(0.5, 0.5, max(1.0, 0.14 * p.minside))


def _draw_mech_conn(p, s, label):
    p.line([(0.0, 0.5), (1.0, 0.5)], width=1)
    if s.glyph == "G":
        p.oval(0.2, 0.2, 0.8, 0.8)
        p.dot(0.5, 0.5, max(1.0, 0.08 * p.minside))
    else:
        p.rect(0.3, 0.3, 0.7, 0.7, fill=p.outline)


def _draw_sensor(p, s, label):
    p.oval(0.1, 0.1, 0.9, 0.9)
    p.dot(0.5, 0.5, max(1.0, 0.14 * p.minside))


def _draw_actuator(p, s, label):
    p.rect(0.08, 0.08, 0.92, 0.92)
    p.line([(0.22, 0.5), (0.6, 0.5)])
    p.head(0.8, 0.5, 1, 0, 0.3 * p.minside)


def _draw_gain(p, s, label):
    p.poly([(0.1, 0.1), (0.92, 0.5), (0.1, 0.9)])


def _draw_sum(p, s, label):
    p.oval(0.06, 0.06, 0.94, 0.94)
    if not p.text(0.5, 0.5, s.glyph or "Σ", frac=0.55, fit=0.7):
        p.line([(0.5, 0.25), (0.5, 0.75)], width=1)
        p.line([(0.25, 0.5), (0.75, 0.5)], width=1)


def _draw_logic(p, s, label):
    p.poly([(0.5, 0.04), (0.96, 0.5), (0.5, 0.96), (0.04, 0.5)])
    p.text(0.5, 0.5, s.glyph, frac=0.34, fit=0.5)


def _box(p, v0=0.06, v1=0.94):
    p.rect(0.03, v0, 0.97, v1)


def _draw_math(p, s, label):
    _box(p)
    p.text(0.5, 0.5, s.glyph or "f(x)", frac=0.5, fit=0.8)


def _draw_pid(p, s, label):
    _box(p)
    p.text(0.5, 0.5, s.glyph or "PID", frac=0.5, fit=0.8)


def _draw_dynamic(p, s, label):
    _box(p)
    p.text(0.5, 0.5, s.glyph, frac=0.5, fit=0.88)


def _draw_limiter(p, s, label):
    _box(p)
    p.line([(0.5, 0.18), (0.5, 0.82)], width=1, colour=palette.CROSSHAIR)
    p.line([(0.1, 0.5), (0.9, 0.5)], width=1, colour=palette.CROSSHAIR)
    p.line([(0.1, 0.74), (0.34, 0.74), (0.66, 0.26), (0.9, 0.26)])


def _draw_lookup(p, s, label):
    _box(p)
    for u in (1 / 3, 2 / 3):
        p.line([(0.03 + 0.94 * u, 0.06), (0.03 + 0.94 * u, 0.94)], width=1)
    for v in (1 / 3, 2 / 3):
        p.line([(0.03, 0.06 + 0.88 * v), (0.97, 0.06 + 0.88 * v)], width=1)
    p.line([(0.03, 0.06 + 0.88 / 3), (0.97, 0.06 + 0.88 / 3)])


def _draw_source(p, s, label):
    _box(p)
    pts = [(0.12 + 0.76 * i / 24, 0.5 - 0.28 * math.sin(2 * math.pi * i / 24))
           for i in range(25)]
    p.line(pts)


def _draw_node(p, s, label):
    r = 0.36 * p.minside if s.glyph else 0.2 * p.minside
    if s.glyph:
        p.dot(0.5, 0.5, r, fill=p.fill)
        p.text(0.5, 0.5, s.glyph, frac=0.5, fit=0.6)
    else:
        p.dot(0.5, 0.5, max(1.0, r))


def _draw_monitor(p, s, label):
    _box(p)
    p.rect(0.12, 0.2, 0.88, 0.8, fill=palette.WHITE, width=1)
    p.line([(0.16, 0.7), (0.32, 0.5), (0.46, 0.62), (0.62, 0.32), (0.84, 0.4)])


def _draw_event(p, s, label):
    _box(p)
    r = max(1.0, min(0.2 * p.sh, 0.16 * p.sw))
    p.dot(0.24, 0.5, r, fill=palette.WHITE)
    p.dot(0.76, 0.5, r, fill=palette.WHITE)
    p.line([(0.24 + r / p.sw, 0.5), (0.76 - r / p.sw, 0.5)], width=1)
    p.head(0.76 - r / p.sw, 0.5, 1, 0, max(1.0, min(0.15 * p.sh, 0.1 * p.sw)))


def _draw_rlt(p, s, label):
    _box(p)
    p.text(0.5, 0.5, s.glyph or "Res", frac=0.5, fit=0.8)


def _draw_generic(p, s, label):
    _box(p, 0.08, 0.92)
    p.text(0.5, 0.5, _shorten(label, 14) if label else s.glyph,
           frac=0.4, fit=0.88)


_DRAWERS: Dict[str, Callable] = {
    "split": _draw_split, "boundary_p": _draw_boundary_p,
    "boundary_m": _draw_boundary_m, "thermal": _draw_thermal,
    "compressor": _draw_compressor, "fan": _draw_fan, "turbine": _draw_turbine,
    "valve": _draw_valve, "check_valve": _draw_check_valve, "hx": _draw_hx, "throttle": _draw_throttle, "orifice": _draw_orifice,
    "ploss": _draw_ploss, "heat": _draw_heat, "ejector": _draw_ejector,
    "shaft": _draw_shaft, "speed": _draw_speed, "motor": _draw_motor,
    "mech_conn": _draw_mech_conn, "sensor": _draw_sensor,
    "actuator": _draw_actuator, "gain": _draw_gain, "sum": _draw_sum,
    "logic": _draw_logic, "math": _draw_math, "pid": _draw_pid,
    "dynamic": _draw_dynamic, "limiter": _draw_limiter, "lookup": _draw_lookup,
    "source": _draw_source, "node": _draw_node, "monitor": _draw_monitor,
    "event": _draw_event, "rlt": _draw_rlt, "generic": _draw_generic,
}

# Wide block symbols use the whole rectangle instead of the centred square.
BOXY = frozenset({"math", "pid", "dynamic", "limiter", "lookup", "source",
                   "monitor", "event", "rlt", "generic"})

ALL_KINDS: Tuple[str, ...] = tuple(sorted(set(_DRAWERS) | {"pipe"}))


def _draw_pipe(canvas, tags, x0, y0, x1, y1, scale, colours) -> List[int]:
    """Pipe: thin bar along the long side, end flanges, centre flow arrow."""
    outline, fill = colours
    w, h = x1 - x0, y1 - y0
    horizontal = w >= h
    long_, short = (w, h) if horizontal else (h, w)
    lw = 1.5 if scale >= 1.0 else 1
    ids: List[int] = []

    def P(a: float, b: float) -> Tuple[float, float]:
        return (x0 + a, y0 + b) if horizontal else (x0 + b, y0 + a)

    def line(pts, width):
        flat = [c for a, b in pts for c in P(a, b)]
        ids.append(canvas.create_line(*flat, fill=outline, width=width,
                                      capstyle="projecting",
                                      tags=tuple(tags)))

    xa, ya = P(0, 0)
    xb, yb = P(long_, short)
    ids.append(canvas.create_rectangle(xa, ya, xb, yb, fill=fill,
                                       outline=outline, width=lw,
                                       tags=tuple(tags)))
    # flow arrow: thin shaft + open head, only if the pipe is long enough
    head = min(short * 0.3, long_ * 0.05)
    if long_ > 24 and short >= 6 and head >= 2:
        a0, a1 = long_ * 0.35, long_ * 0.65
        mid = short / 2
        line([(a0, mid), (a1, mid)], 1)
        line([(a1 - head, mid - head / 2), (a1, mid), (a1 - head, mid + head / 2)], 1)
    return ids


# ---------------------------------------------------------------------------
# Public drawing API
# ---------------------------------------------------------------------------

def _colours(category: str) -> Tuple[str, str]:
    return CATEGORY_COLOURS.get(category, CATEGORY_COLOURS[_GENERIC_CATEGORY])


def draw_symbol(canvas, symbol: Symbol, x0: float, y0: float, x1: float,
                y1: float, *, tags=(), scale: float = 1.0,
                label_template: str = "") -> List[int]:
    """Draw `symbol` inside the screen rectangle and return the item ids.

    Every item carries `tags`.  Always returns at least one id.
    """
    if isinstance(tags, str):
        tags = (tags,)
    x0, x1 = (x0, x1) if x0 <= x1 else (x1, x0)
    y0, y1 = (y0, y1) if y0 <= y1 else (y1, y0)
    colours = _colours(symbol.category)
    if symbol.kind == "pipe":
        return _draw_pipe(canvas, tags, x0, y0, x1, y1, scale, colours)

    w, h = x1 - x0, y1 - y0
    if symbol.kind in BOXY:
        box = (x0, y0, w, h)
    else:
        side = min(w, h)
        box = (x0 + (w - side) / 2, y0 + (h - side) / 2, side, side)
    pen = _Pen(canvas, tags, box, scale, colours,
               flow=symbol.category in FLOW_CATEGORIES,
               control=symbol.category == "Control")
    drawer = _DRAWERS.get(symbol.kind, _draw_generic)
    drawer(pen, symbol, label_template)
    if not pen.ids:  # a drawer must never leave the caller without an item
        pen.rect(0, 0, 1, 1)
    return pen.ids


def draw_legend_swatch(canvas, symbol: Symbol, x: float, y: float,
                       size: float, tags=()) -> List[int]:
    """Draw `symbol` in a size x size square at (x, y) for the legend."""
    y0, y1 = y, y + size
    if symbol.kind == "pipe":                      # a thin bar, not a square
        y0, y1 = y + size * 0.32, y + size * 0.68
    return draw_symbol(canvas, symbol, x, y0, x + size, y1, tags=tags,
                       scale=max(0.5, size / 60.0))
