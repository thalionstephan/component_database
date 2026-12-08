# -*- coding: utf-8 -*-
"""
sensor_values.py
----------------
Sensor result blocks and sensor time series from the GLX database and the WP-8
sensor map, WITHOUT reading any `Res-` part (WP-9 step S3 / WP-8 phase 2). No GT
and no licence: it needs the database (`glx_sqlite.GlxDb`), the sensor map
(`sensor_topology.build_sensor_map`) and, for connection ports and the sensors'
user units, the `.dat` the map was built from (`SensorMap.source_file`).

    sensor_blocks(db, sensor_map, components, *, source_file)
        -> ({"Res-<short>": block}, report)       populators read the block unchanged
    sensor_timeseries(db, sensor_map, components, *, case_mode="all")
        -> ({case: {component long name: {label: {x, y, x_unit, y_unit}}}}, report)

Where a value comes from (owner rulings 2026-12-07 / 2026-12-08, verified on `PipeDiams`)
  * The measured quantity (P pressure, T temperature, H humidity, F mass flow) is the
    case result `actvar` of the sensor's node (`SN_<name>`), stored with unit id 0 but in
    the user unit of its SensorConn (`unitUsr1`: bar, degC, %, kg/h). A sensor with no
    node or no `actvar` falls back to the sensed part (report `measured_from_part`).
  * Every other quantity is read straight from the sensed part's own results (no
    interpolation, no `Res-` part). The database unit id of each result is checked; an
    unexpected id omits the value and is reported.
      - pipe-like (PipeRound, CatalystBrick): mass flow = mean(favl, favr) g/s -> kg/h;
        T (K -> degC), p (bar), rho at the INLET end: left end `l` when the case-averaged
        mean flow is >= 0, else right end `r` (report `inlet_is_right_end`).
      - FlowSplit*: pav/tav/rhav; no mass flow. ThermalNode: tempavg only.
        Accumulator: pav/tav1/rhav1; no mass flow.
      - OrificeConn/PressureLossConn: mass flow = `mflav` (x3.6); inlet T/rho/p from the
        upstream adjacent part (the end touching the connection, or its single volume),
        outlet p from the downstream adjacent part; PressureDrop = inlet - outlet.
  * A quantity the part does not have is left out and reported `quantity_not_available`;
    never an invented value.

The labels are the ones the `Res-` parts give per sensor type today (the populators match
on them); the block is made by `sqlite_res_extractor.build_block`.
Report entries: {"sensor": <component long name>, "kind": ..., "detail": ...}.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from write_results.Pipeline.Results_Extraction.glx_sensor_timeseries_extractor import (
    _case_matches_filter,
)
from write_results.Pipeline.Results_Extraction.glx_sqlite import unit_name
from write_results.Pipeline.Results_Extraction.sensor_topology import (
    Sensor, SensorMap, SensedSignal, _parse, _read_text, parse_sensor_name,
)
from write_results.Pipeline.Results_Extraction.sqlite_res_extractor import (
    build_block, map_case_label,
)

logger = logging.getLogger(__name__)

SENSOR_TYPES = ("P", "T", "H", "G", "F", "L", "S", "B")
UNSUPPORTED_TYPES = ("L", "S", "B")     # the sensor populator defines no signals for them

# GT unit ids of the database.
_BAR, _K, _DEGC, _RHO, _GS, _KGH, _PCT, _FRAC = 25, 32, 34, 66, 80, 81, 264, 265

# quantity -> (case result stem, expected DB unit id, conversion, unit text of the label)
_QTY = {
    "p": ("pav", _BAR, lambda x: x, "bar"),
    "t": ("tav", _K, lambda x: x - 273.15, unit_name(_DEGC)),
    "rho": ("rhav", _RHO, lambda x: x, "kg/m^3"),
    "f": ("fav", _GS, lambda x: x * 3.6, "kg/h"),
}
# The SensorConn user unit (`unitUsr1`) each type's measured value is expected in.
_USER_UNIT = {"P": _BAR, "T": _DEGC, "H": _PCT, "F": _KGH, "G": _FRAC}
_MEASURED_UNIT_TEXT = {"P": "bar", "T": unit_name(_DEGC), "H": "%", "F": "kg/h"}


# ---------------------------------------------------------------------------
# Where a value comes from
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Act:
    """The node's own case/time result `actvar`."""
    node: str


# part template -> kind of reading
PIPE_TEMPLATES = ("PipeRound", "CatalystBrick")
CONN_TEMPLATES = ("OrificeConn", "PressureLossConn")


def part_kind(template: str) -> Optional[str]:
    """pipe | split | thermal | accum | conn for a supported part template, else None."""
    t = template or ""
    if t in PIPE_TEMPLATES:
        return "pipe"
    if t.startswith("FlowSplit"):
        return "split"
    if t == "ThermalNode":
        return "thermal"
    if t == "Accumulator":
        return "accum"
    if t in CONN_TEMPLATES:
        return "conn"
    return None


# (kind, qty) -> case result name of a part that is read as ONE value (not pipe ends)
_SINGLE = {
    ("split", "p"): "pav", ("split", "t"): "tav", ("split", "rho"): "rhav",
    ("thermal", "t"): "tempavg",
    ("accum", "p"): "pav", ("accum", "t"): "tav1", ("accum", "rho"): "rhav1",
    ("conn", "f"): "mflav",
}


@dataclass(frozen=True)
class PV:
    """One quantity of one part, read directly from the part's own results.
    `end` only matters for kind "pipe": "in" = the inlet end chosen by the case's flow
    sign, "l"/"r" = that fixed end (the end touching a connection)."""
    part: str
    kind: str
    qty: str
    end: str = "in"

    def names(self) -> List[Tuple[str, str]]:
        if self.kind == "pipe":
            flow = [(self.part, "favl"), (self.part, "favr")]
            if self.qty == "f":
                return flow
            stem = _QTY[self.qty][0]
            if self.end == "in":
                return flow + [(self.part, stem + "l"), (self.part, stem + "r")]
            return [(self.part, stem + self.end)]
        return [(self.part, _SINGLE[(self.kind, self.qty)])]


def make_pv(part: str, template: str, qty: str, end: str = "in") -> Optional[PV]:
    """The PV of a quantity of a part of that template, None when the part has none."""
    kind = part_kind(template)
    if kind == "pipe" or (kind is not None and (kind, qty) in _SINGLE):
        return PV(part, kind, qty, end)
    return None


@dataclass(frozen=True)
class Diff:
    a: PV
    b: PV


Source = Any  # Act | PV | Diff


@dataclass
class _Item:
    label: str
    unit: str
    source: Source


def _needed(source: Source) -> List[Tuple[str, str]]:
    if isinstance(source, Act):
        return [(source.node, "actvar")]
    if isinstance(source, PV):
        return source.names()
    return _needed(source.a) + _needed(source.b)


# ---------------------------------------------------------------------------
# Component list -> sensor map
# ---------------------------------------------------------------------------
def _short(c) -> str:
    return (c.extra.get("name_short") or c.extra.get("pid") or "").strip()


def _tail(name: str) -> str:
    return name.partition("_")[2]


def _match(sensor_map: SensorMap, name: str, short: str):
    """The map sensor of a component: its exact name, else the one whose name has the
    same tail (the component list says `AS_AX_F_201`, the model `FT_AX_F_201`; the part
    after the first token is the short name). Returns (Sensor|None, error detail)."""
    if name in sensor_map.sensors:
        return sensor_map.sensors[name], ""
    tails = {t for t in (_tail(name), short) if t}
    hits = [s for n, s in sensor_map.sensors.items() if _tail(n) in tails]
    if len(hits) == 1:
        return hits[0], ""
    if len(hits) > 1:
        return None, "ambiguous: " + ", ".join(sorted(s.name for s in hits))
    return None, ""


class _Dat:
    """What the `.dat` adds to the map: connection ports and the SensorConn user unit."""

    def __init__(self, path: str):
        self.items: Dict[str, Any] = {}
        self.error = ""
        try:
            self.items, _ = _parse(_read_text(Path(path)))
        except (OSError, TypeError, ValueError) as exc:
            self.error = f"{type(exc).__name__}: {exc}"

    def user_unit(self, conn_id: str) -> Optional[int]:
        it = self.items.get(conn_id)
        m = re.search(r"unitUsr1=(\d+)", it.attrs) if it is not None else None
        return int(m.group(1)) if m else None

    def template_of(self, name: str) -> str:
        """The template of the part called `name` in the .dat ('' if unknown)."""
        for it in self.items.values():
            if it.name == name and not it.from_id:
                return it.template
        return ""

    def conn_ends(self, conn_id: str):
        """((upstream part name, template, end), (downstream part name, template, end)) of
        a connection; an end is 'l'/'r' (the pipe-like end it touches) or None; None when
        the connection is not in the .dat."""
        it = self.items.get(conn_id)
        if it is None:
            return None
        end = {"1": "l", "2": "r"}

        def side(pid, port):
            p = self.items.get(pid)
            return (p.name, p.template, end.get(port)) if p is not None else ("", "", None)
        return side(it.from_id, it.from_port), side(it.to_id, it.to_port)


@dataclass
class _Plan:
    component: Any
    short: str
    long: str
    sensor: Sensor
    stype: str
    items: List[_Item]


# ---------------------------------------------------------------------------
# Planning (pure: no value is read here)
# ---------------------------------------------------------------------------
def _sensor_types_present(components) -> List[Tuple[Any, str, str, str]]:
    out = []
    for c in components:
        name = (getattr(c, "name", "") or "").strip()
        p = parse_sensor_name(name)
        if not name or "%" in name or name.startswith("SN_") or not p or p[1] not in SENSOR_TYPES:
            continue
        out.append((c, name, _short(c), p[1]))
    return out


def _touching(pv_part: Tuple[str, str, Optional[str]], qty: str) -> Tuple[Optional[PV], str]:
    """The PV of one adjacent part of a connection at the end touching it, plus a reason
    when there is none."""
    name, template, end = pv_part
    kind = part_kind(template)
    if not name or kind is None or kind == "conn":
        return None, (f"{name or 'the adjacent part'} is a {template or 'part of unknown type'}, "
                      f"which has no readable results")
    if kind == "pipe" and qty != "f" and end is None:
        return None, f"{name}: the connection port on it is not known"
    pv = make_pv(name, template, qty, end or "in")
    return pv, ("" if pv else f"{template} {name} has no {qty} result")


def _plan_items(sensor: Sensor, stype: str, db, dat: _Dat, report) -> List[_Item]:
    """The labelled sources of one sensor; anything not sourceable is reported."""
    rep = report
    src: Optional[SensedSignal] = sensor.sources[0] if sensor.sources else None
    if src is not None:
        distinct = {(s.part_id, s.signal) for s in sensor.sources if not s.channel}
        if len(distinct) > 1:
            rep("multiple_sources", f"first of {len(distinct)} sensed signals used: {src.part_name}")

    node_ok = bool(sensor.node) and db.has_part(sensor.node)
    act = Act(sensor.node) if node_ok else None

    # What the sensed part provides: vals[q] is a PV or None (reported when used).
    vals: Dict[str, Optional[PV]] = {}
    unavailable = ""                       # why the sensed part provides nothing
    inlet: Dict[str, Optional[PV]] = {}    # connection: upstream values
    outlet_p: Optional[PV] = None          # connection: downstream pressure
    part_label = src.part_name if src is not None else "?"
    if src is None:
        pass
    elif src.adjacent is not None or src.part_template in CONN_TEMPLATES:
        ends = dat.conn_ends(src.part_id) if not dat.error else None
        if ends is None:
            rep("secondary_unavailable",
                f"connection {src.part_name}: ports not readable from the .dat"
                + (f" ({dat.error})" if dat.error else ""))
        else:
            (up, down) = ends
            if src.part_template in CONN_TEMPLATES and db.has_part(src.part_name):
                vals["f"] = PV(src.part_name, "conn", "f")
            elif src.part_template in CONN_TEMPLATES:
                rep("part_not_in_results", f"{src.part_name} has no case results in the database")
            for q in ("t", "rho", "p"):
                inlet[q], why = _touching(up, q)
                if inlet[q] is None and q == "p":
                    rep("secondary_unavailable", f"upstream part of {src.part_name}: {why}: "
                        f"inlet values omitted")
            outlet_p, why = _touching(down, "p")
            if outlet_p is None:
                rep("secondary_unavailable", f"downstream part of {src.part_name}: {why}: "
                    f"outlet pressure omitted")
            vals.update({q: pv for q, pv in inlet.items()})
    elif part_kind(src.part_template) in ("pipe", "split", "thermal", "accum"):
        for q in _QTY:
            vals[q] = make_pv(src.part_name, src.part_template, q)
        if not db.has_part(src.part_name):
            rep("part_not_in_results", f"{src.part_name} has no case results in the database")
            vals = {}
    else:
        unavailable = (f"sensed part {src.part_name} is a "
                       f"{src.part_template or 'part of unknown type'}, which has no readable results")
        rep("secondary_unavailable", unavailable)

    # An upstream/downstream part missing from the database is not read.
    said: set = set()

    def present(pv: Optional[PV]) -> Optional[PV]:
        if pv is not None and not db.has_part(pv.part):
            if pv.part not in said:
                said.add(pv.part)
                rep("part_not_in_results", f"{pv.part} has no case results in the database")
            return None
        return pv
    vals = {q: present(pv) for q, pv in vals.items()}
    outlet_p = present(outlet_p)
    template = src.part_template if src is not None else ""
    items: List[_Item] = []

    def measured(label: str, qty: str, from_part: Optional[PV]):
        unit = _MEASURED_UNIT_TEXT[stype]
        if act is not None:
            items.append(_Item(label, unit, act))
        elif from_part is not None:
            rep("measured_from_part", f"{label} computed from {part_label} "
                f"(no usable node/actvar)")
            items.append(_Item(label, _QTY[qty][3], from_part))
        else:
            rep("no_value", f"{label}: no node actvar and not computable from the sensed part")

    def secondary(label: str, qty: str):
        pv = vals.get(qty)
        if pv is not None:
            items.append(_Item(label, _QTY[qty][3], pv))
        elif src is not None and not unavailable and (vals or inlet):
            rep("quantity_not_available", f"{label}: a {template} part has no "
                f"{_QTY[qty][3]} result ({part_label})")

    if stype in ("P", "T", "H"):
        if stype == "P":
            measured("Pressure_bar", "p", vals.get("p"))
        elif stype == "T":
            measured("Temperature_C", "t", vals.get("t"))
        else:
            measured("Humidity_%", "p", None)
        order = {"P": ["t", "rho", "f"], "T": ["rho", "f", "p"],
                 "H": ["t", "rho", "f", "p"]}[stype]
        names = {"t": "Temperature_C", "rho": "Density_kgm3", "f": "MassFlow_kg/h",
                 "p": "Pressure_bar"}
        for q in order:
            secondary(names[q], q)
    elif stype == "G":
        rep("species_unavailable", "Hydrogen/Water mass fractions: no SN_<name>-<channel> "
            "node in the database (owner decision pending, WP-9)")
        for label, q in (("TemperatureIn_C", "t"), ("PressureIn_bar", "p"), ("DensityIn_kgm3", "rho")):
            secondary(label, q)
    elif stype == "F":
        # A flow sensor on a connection: mass flow from the connection itself (when the node
        # has no actvar), inlet values from the upstream part, outlet pressure downstream.
        # On a pipe-like part it is the measured mass flow only, as before.
        measured("MassFlow_kgh", "f", vals.get("f"))
        if src is not None and src.adjacent is not None:
            for label, q in (("TemperatureInlet_C", "t"), ("DensityInlet_kgm3", "rho"),
                             ("PressureInlet_bar", "p")):
                secondary(label, q)
            if outlet_p is not None:
                items.append(_Item("PressureOutlet_bar", "bar", outlet_p))
            if vals.get("p") is not None and outlet_p is not None:
                items.append(_Item("PressureDrop_bar", "bar", Diff(vals["p"], outlet_p)))
    return items


def _unit_checks(sensor: Sensor, stype: str, dat: _Dat, report, problems) -> None:
    """One `unit_mismatch_passthrough` per sensor when the model's own plausibility check
    (type vs sensed unit) or the SensorConn user unit disagrees with the type."""
    parts = [p.detail for p in problems if p.kind == "unit_mismatch"]
    for p in problems:
        if p.kind == "conflict":
            report("source_conflict", p.detail)
    expected = _USER_UNIT.get(stype)
    if expected is not None and not dat.error and sensor.sources:
        seen = {u for u in (dat.user_unit(s.conn_id) for s in sensor.sources) if u is not None}
        bad = sorted(u for u in seen if u != expected)
        if bad:
            parts.append(f"SensorConn user unit {', '.join(f'{unit_name(u)} ({u})' for u in bad)}, "
                         f"type {stype} expects {unit_name(expected)} ({expected})")
    if parts:
        report("unit_mismatch_passthrough", "; ".join(parts) + "; the value is passed through as measured")


def _plans(db, sensor_map: SensorMap, components, report_all):
    """One _Plan per supported sensor component, reporting everything else."""
    dat = _Dat(sensor_map.source_file) if sensor_map.source_file else _Dat("")
    prob: Dict[str, list] = {}
    for p in sensor_map.problems:
        prob.setdefault(p.sensor, []).append(p)
    plans: List[_Plan] = []
    for c, name, short, stype in _sensor_types_present(components):
        def report(kind, detail, _n=name):
            report_all.append({"sensor": _n, "kind": kind, "detail": detail})
        if stype in UNSUPPORTED_TYPES:
            report("not_supported_type", f"type {stype}: the sensor populator defines no signals")
            continue
        sensor, err = _match(sensor_map, name, short)
        if sensor is None:
            report("ambiguous_match" if err else "not_in_model",
                   err or f"no sensor named {name} (or ending in {_tail(name) or short}) in the model map")
            continue
        if sensor.found_via == "no_source" or not sensor.sources:
            report("no_source", f"{sensor.name}: the model has no source for this sensor")
            continue
        _unit_checks(sensor, stype, dat, report, prob.get(sensor.name, []))
        items = _plan_items(sensor, stype, db, dat, report)
        plans.append(_Plan(c, short, name, sensor, stype, items))
    return plans


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _case_labels(db) -> Dict[int, str]:
    case_map = db.cases()
    return {n: map_case_label(n, case_map) for n in case_map}


def _fetch(db, plans: Iterable[_Plan]):
    parts, names = set(), set()
    for pl in plans:
        for it in pl.items:
            for part, name in _needed(it.source):
                parts.add(part)
                names.add(name)
    return db.case_results(sorted(parts), sorted(names)) if parts else {}


def _unit_ok(unitid, expected: int) -> bool:
    try:
        return int(unitid) == expected
    except (TypeError, ValueError):
        return False


class _Ctx:
    """What a read run collects: unexpected units, and flags (kind, detail) to report."""

    def __init__(self, labels: Optional[Dict[int, str]] = None):
        self.bad: set = set()
        self.flags: set = set()
        self.labels = labels or {}

    def label(self, case: int) -> str:
        return self.labels.get(case, str(case))


def _get(data, part: str, name: str, case: int, expect: int, ctx: _Ctx):
    hit = data.get(part, {}).get(name, {}).get(case)
    if hit is None:
        return None
    if not _unit_ok(hit[1], expect):
        ctx.bad.add((part, name, hit[1]))
        return None
    return hit[0]


def mean_flow(data, part: str, case: int, ctx: _Ctx) -> Optional[float]:
    """Case-averaged mean of favl/favr in g/s; None when either end is missing."""
    a = _get(data, part, "favl", case, _GS, ctx)
    b = _get(data, part, "favr", case, _GS, ctx)
    return None if a is None or b is None else (a + b) / 2.0


def inlet_end(flow: float) -> str:
    return "l" if flow >= 0.0 else "r"


def _reversed_flag(ctx: _Ctx, part: str, case: int, flow: float) -> None:
    ctx.flags.add(("inlet_is_right_end", f"{part} case {ctx.label(case)}: mean flow "
                   f"{flow:.6g} g/s is negative, inlet values are read at the right end"))


def pv_case_value(data, pv: PV, case: int, ctx: _Ctx) -> Optional[float]:
    """The case value of a PV in its label unit, None when a result is missing."""
    _stem, expect, conv, _unit = _QTY[pv.qty]
    if pv.kind != "pipe":
        v = _get(data, pv.part, _SINGLE[(pv.kind, pv.qty)], case, expect, ctx)
        return None if v is None else conv(v)
    if pv.qty == "f":
        flow = mean_flow(data, pv.part, case, ctx)
        return None if flow is None else conv(flow)
    end = pv.end
    if end == "in":
        flow = mean_flow(data, pv.part, case, ctx)
        if flow is None:
            ctx.flags.add(("inlet_unknown", f"{pv.part} case {ctx.label(case)}: no mean flow, "
                           f"the inlet end is unknown: values omitted"))
            return None
        end = inlet_end(flow)
        if end == "r":
            _reversed_flag(ctx, pv.part, case, flow)
    v = _get(data, pv.part, _QTY[pv.qty][0] + end, case, expect, ctx)
    return None if v is None else conv(v)


def _case_value(data, source: Source, case: int, ctx: _Ctx):
    if isinstance(source, Act):
        hit = data.get(source.node, {}).get("actvar", {}).get(case)
        return None if hit is None else hit[0]
    if isinstance(source, PV):
        return pv_case_value(data, source, case, ctx)
    a, b = pv_case_value(data, source.a, case, ctx), pv_case_value(data, source.b, case, ctx)
    return None if a is None or b is None else a - b


def sensor_blocks(db, sensor_map: SensorMap, components, *, source_file) -> Tuple[Dict[str, Any], List[dict]]:
    """One block per sensor component, keyed `Res-<short>`, built from the traced part."""
    report: List[dict] = []
    plans = _plans(db, sensor_map, components, report)
    labels = _case_labels(db)
    data = _fetch(db, plans)
    blocks: Dict[str, Any] = {}
    for pl in plans:
        def rep(kind, detail, _n=pl.long):
            report.append({"sensor": _n, "kind": kind, "detail": detail})
        if not pl.short:
            rep("no_short_name", "component has no short name: no block key")
            continue
        entries, ctx = [], _Ctx(labels)
        bad = ctx.bad
        for it in pl.items:
            per_case: Dict[str, Any] = {}
            for n in sorted(labels):
                v = _case_value(data, it.source, n, ctx)
                if v is not None:
                    per_case[labels[n]] = v
            if per_case:
                entries.append((it.label, it.unit, per_case))
            else:
                rep("no_value", f"{it.label}: no case value in the database")
        for part, name, uid in sorted(bad):
            rep("unit_unexpected", f"{part}.{name} has database unit id {uid}; values omitted")
        for kind, detail in sorted(ctx.flags):
            rep(kind, detail)
        if not entries:
            rep("no_value", "no value at all: no block built")
            continue
        block = build_block(f"Res-{pl.short}", pl.long, entries, source_file=source_file,
                            resolved_via="sensor_trace")
        sensed = pl.sensor.sources[0].part_name if pl.sensor.sources else ""
        block["meta"].update({"sensor_node": pl.sensor.node, "sensed_part": sensed,
                              "found_via": pl.sensor.found_via})
        blocks[f"Res-{pl.short}"] = block
    return blocks, report


# ---------------------------------------------------------------------------
# Time series
# ---------------------------------------------------------------------------
class _Series:
    """Cache of `db.time_series` so a part shared by several sensors is decoded once, and of
    the case-averaged mean flow that decides a pipe's inlet end."""

    def __init__(self, db, labels: Optional[Dict[int, str]] = None):
        self.db, self.cache, self.labels = db, {}, labels or {}
        self._flow: Dict[str, dict] = {}

    def get(self, part, name, case):
        key = (part, name, case)
        if key not in self.cache:
            self.cache[key] = self.db.time_series(part, name, case)
        return self.cache[key]

    def case_flow(self, part: str, case: int, ctx: _Ctx) -> Optional[float]:
        if part not in self._flow:
            self._flow[part] = self.db.case_results([part], ["favl", "favr"])
        return mean_flow(self._flow[part], part, case, ctx)


def _series_of(ser: _Series, names: List[Tuple[str, str]], expect: int, conv, case: int,
               problems: set):
    """The pointwise mean of the named time results (one or two) in label units."""
    got = []
    for part, name in names:
        ts = ser.get(part, name, case)
        if ts is None:
            reason = ser.db.skipped.get((part, name, case))
            if reason:
                problems.add(("time_axis_mismatch", f"{part}.{name} case {case}: {reason}"))
            return None
        if not _unit_ok(ts.unitid, expect):
            problems.add(("unit_unexpected", f"{part}.{name} time result has unit id {ts.unitid}"))
            return None
        got.append(ts)
    if any(len(t.time) != len(got[0].time) or t.time != got[0].time for t in got[1:]):
        problems.add(("time_axis_mismatch", f"{names[0][0]}: the two ends do not share a time axis "
                      f"in case {case}"))
        return None
    mean = [sum(v) / len(v) for v in zip(*(t.values for t in got))]
    return got[0].time, [conv(x) for x in mean]


def pv_series(ser: _Series, pv: PV, case: int, problems: set):
    """(time, values) of a PV in its label unit for one case; None when unavailable."""
    _stem, expect, conv, _unit = _QTY[pv.qty]
    if pv.kind != "pipe" or pv.qty == "f":
        return _series_of(ser, pv.names(), expect, conv, case, problems)
    end = pv.end
    if end == "in":
        ctx = _Ctx(ser.labels)
        flow = ser.case_flow(pv.part, case, ctx)
        for part, name, uid in sorted(ctx.bad):
            problems.add(("unit_unexpected", f"{part}.{name} has database unit id {uid}"))
        if flow is None:
            problems.add(("inlet_unknown", f"{pv.part} case {ctx.label(case)}: no mean flow, "
                          f"the inlet end is unknown: series omitted"))
            return None
        end = inlet_end(flow)
        if end == "r":
            _reversed_flag(ctx, pv.part, case, flow)
            problems.update(ctx.flags)
    return _series_of(ser, [(pv.part, _QTY[pv.qty][0] + end)], expect, conv, case, problems)


def _series_value(ser: _Series, source: Source, case: int, problems: set):
    if isinstance(source, Act):
        ts = ser.get(source.node, "actvar", case)
        if ts is None:
            reason = ser.db.skipped.get((source.node, "actvar", case))
            if reason:
                problems.add(("time_axis_mismatch", f"{source.node}.actvar case {case}: {reason}"))
            return None
        return ts.time, list(ts.values)
    if isinstance(source, PV):
        return pv_series(ser, source, case, problems)
    a, b = pv_series(ser, source.a, case, problems), pv_series(ser, source.b, case, problems)
    if a is None or b is None:
        return None
    if a[0] != b[0]:
        problems.add(("time_axis_mismatch", f"{source.a.part} / {source.b.part}: inlet and "
                      f"outlet time axes differ in case {case}"))
        return None
    return a[0], [x - y for x, y in zip(a[1], b[1])]


def sensor_timeseries(db, sensor_map: SensorMap, components, *, case_mode: str = "all"
                      ) -> Tuple[Dict[str, Any], List[dict]]:
    """`{case: {component long name: {label: {x, y, x_unit, y_unit}}}}` like
    `extract_sensor_timeseries`, read from the database; the label set is the block's."""
    report: List[dict] = []
    plans = _plans(db, sensor_map, components, report)
    labels = _case_labels(db)
    ser = _Series(db, labels)
    out: Dict[str, Any] = {}
    seen_problem: set = set()
    produced: Dict[str, set] = {}
    for n in sorted(labels):
        case_name = labels[n]
        if not _case_matches_filter(case_name, case_mode):
            continue
        case_result: Dict[str, Any] = {}
        for pl in plans:
            signals: Dict[str, Any] = {}
            problems: set = set()
            for it in pl.items:
                got = _series_value(ser, it.source, n, problems)
                if got is None:
                    continue
                signals[it.label] = {"x": got[0], "y": got[1], "x_unit": "s", "y_unit": it.unit}
            for kind, detail in sorted(problems):
                if (pl.long, kind, detail) not in seen_problem:
                    seen_problem.add((pl.long, kind, detail))
                    report.append({"sensor": pl.long, "kind": kind, "detail": detail})
            if signals:
                case_result[pl.long] = signals
                produced.setdefault(pl.long, set()).update(signals)
        out[case_name] = case_result
    # A planned sensor with no series in any processed case is reported once.
    if out:
        for pl in plans:
            if pl.long not in produced:
                report.append({"sensor": pl.long, "kind": "no_value",
                               "detail": "no time series in the processed cases"})
    return out, report
