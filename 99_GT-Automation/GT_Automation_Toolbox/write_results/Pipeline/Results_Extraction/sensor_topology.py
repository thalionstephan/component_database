# -*- coding: utf-8 -*-
"""
sensor_topology.py
------------------
Finds every sensor of a GT model by NAME in the flattened data file (`.dat`)
GT writes next to the GLX, and traces which model part it actually measures.
This replaces reading the `Res-<short>` result parts for sensors (WP-8,
phase 1). It is pure stdlib and never imports GT: the `.dat` is plain text.

How a sensor shows up in the `.dat`:
  * a `SignalNode` (or another control part) named `SN_<name>`, and/or
  * `SensorConn` lines named `<name>` or `<name>-<channel>` (gas sensors have
    one per species). A SensorConn runs sensed part -> receiving control part.
Control parts are chained by `PhantomControlConn` / `UnitControlConn`; the
walk goes upstream from the sensor part until it meets SensorConn inputs.

Phase 2 (reading values from GT-POST for the traced part) is NOT here.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from toolbox.gt_units import unit_name
from toolbox.gt_dat import (
    DatModel, DatRecord, last_segment, read_dat_text, split_endpoint, split_instance,
)

DEFAULT_SENSOR_TYPES = ("P", "T", "F", "H", "G", "L", "S", "B")
MAX_DEPTH = 10  # deeper than any real control chain; guards against loops

# GT unit ids seen in SensorConn `unitDef1` are named by toolbox/gt_units.py (one table).

# Unit ids a sensor type may legitimately carry. L, S, B: not checked.
EXPECTED_UNITS = {"P": {"25"}, "T": {"32"}, "F": {"79"}, "H": {"264"}, "G": {"265"}}

# Why not `(SN_)?` in the regex: "SN_F2_L_401" would then match with "SN" as
# the 2-4 letter prefix. The prefix is stripped first (see parse_sensor_name).
_NAME_RE = re.compile(r"^[A-Z]{2,4}_[A-Z0-9]{2}_([A-Z])_\d{3}$")
_CONTROL_CONNS = {"PhantomControlConn", "UnitControlConn"}


@dataclass
class SensedSignal:
    part_id: str
    part_name: str
    part_template: str
    signal: str            # signal number on the sensed part ("" if absent)
    location: str          # SENSLOC ("" if absent)
    unit_id: str
    unit_name: str
    channel: str = ""      # from a SensorConn named <name>-<channel>
    conn_id: str = ""      # the SensorConn that carries it (dedupe key)
    # Set when the sensed object is a connection (e.g. PressureLossConn):
    # (from-part name, to-part name). Phase 2 decides which one supplies the value.
    adjacent: Optional[tuple[str, str]] = None


@dataclass
class Sensor:
    name: str
    sensor_type: str
    found_via: str         # direct | control | calculated | self | named_conn | no_source
    node: str = ""         # full part name incl. instance prefix
    node_template: str = ""
    instance: str = ""
    calc_part: str = ""    # name of the multi-input part for "calculated"
    # Part that feeds the node through a control link ("" for direct/self/named_conn
    # or when ambiguous). For calculated/control sensors the sources are not the
    # value (e.g. flows integrated into a level): phase 2 reads the value here.
    feed_part: str = ""
    aliases: list[str] = field(default_factory=list)  # suffixed twins, e.g. SN_X-1
    sources: list[SensedSignal] = field(default_factory=list)


@dataclass
class Problem:
    sensor: str
    kind: str              # no_source | conflict | duplicate | cycle_or_depth | unit_mismatch | ambiguous_feed
    detail: str


@dataclass
class SensorMap:
    sensors: dict[str, Sensor] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)
    source_file: str = ""
    # The model the map was built from, so later phases do not read the file again.
    dat: Optional[DatModel] = field(default=None, repr=False, compare=False)


# Old name of the record type; the one parser lives in toolbox.gt_dat (WP-R2).
_Item = DatRecord


def parse_sensor_name(name: str):
    """'SN_AT_F2_G_801-H2' -> ('AT_F2_G_801', 'G', 'H2'); None if not a sensor name.
    Only the last '%' segment is looked at (instance prefixes are ignored)."""
    seg = last_segment(name.strip())
    if seg.startswith("SN_"):
        seg = seg[3:]
    base, _, suffix = seg.partition("-")
    m = _NAME_RE.match(base)
    return (base, m.group(1), suffix) if m else None


def _split_instance(full: str) -> str:
    return split_instance(full)[0]


# Old private names, kept for importers; the implementations are in toolbox.gt_dat.
_endpoint = split_endpoint
_read_text = read_dat_text


def _parse(text: str):
    """(items by id with the first record winning, every record) of a `.dat` text."""
    model = DatModel.from_text(text)
    return model.items, model.records


def read_dat_items(dat) -> dict[str, tuple[str, str, str, str]]:
    """Every record of a GT `.dat` as `id -> (template, name, from_id, to_id)`; the last
    two are empty for non-connection records. First record wins for a repeated id
    (WP-9 S2: the SQLite extractor resolves valve connections from this).
    `dat` is a path or an already loaded `DatModel` (then nothing is read)."""
    return _model(dat).dat_items()


def _model(dat) -> DatModel:
    return dat if isinstance(dat, DatModel) else DatModel.load(Path(dat))


def _signal_from(items: dict[str, _Item], sc: _Item, sensor: str) -> SensedSignal:
    sensed = items.get(sc.from_id)
    loc = sc.attrs.get("SENSLOC")
    unit = re.match(r"\d+", sc.attrs.get("unitDef1", ""))
    uid = unit.group(0) if unit else ""
    adjacent = None
    if sensed is not None and sensed.template.endswith("Conn"):
        a, b = items.get(sensed.from_id), items.get(sensed.to_id)
        adjacent = (a.name if a else "", b.name if b else "")
    # A SensorConn named after this sensor carries the gas channel.
    p = parse_sensor_name(sc.name)
    channel = p[2] if p and p[0] == sensor else ""
    return SensedSignal(
        part_id=sc.from_id,
        part_name=sensed.name if sensed else "",
        part_template=sensed.template if sensed else "",
        signal=sc.from_port, location=loc or "",
        unit_id=uid, unit_name=unit_name(uid),
        channel=channel, conn_id=sc.id, adjacent=adjacent)


def build_sensor_map(dat, *, sensor_types=DEFAULT_SENSOR_TYPES) -> SensorMap:
    """`dat` is the path of a `.dat` or an already loaded `DatModel` (then nothing is read)."""
    model = _model(dat)
    items, records = model.items, model.records
    result = SensorMap(source_file=str(model.path) if model.path is not None else "",
                       dat=model)

    sens_in = _InboundView(model, ("SensorConn",), lambda r: r)
    ctrl_in = _InboundView(model, tuple(_CONTROL_CONNS), lambda r: r.from_id)
    named_conns: dict[str, list[_Item]] = defaultdict(list)
    # Iterate in file order (dict keeps insertion order) so output is stable.
    candidates: dict[str, list[_Item]] = defaultdict(list)
    for it in records:
        p = parse_sensor_name(it.name)
        if not p or p[1] not in sensor_types:
            continue
        if it.template == "SensorConn":
            named_conns[p[0]].append(it)
        elif not it.template.endswith("Conn"):
            # A suffix on a part (SN_..._101-1) is part of its identity: the real
            # model has both SN_X and SN_X-1 as distinct sensors. Only on a
            # SensorConn is the suffix a channel.
            candidates[p[0] + (f"-{p[2]}" if p[2] else "")].append(it)

    for name in list(candidates) + [n for n in named_conns if n not in candidates]:
        parts = candidates.get(name, [])
        conns = named_conns.get(name, [])
        stype = parse_sensor_name(name)[1]
        if len(parts) > 1:
            result.problems.append(Problem(name, "duplicate", "defined by " + ", ".join(
                f"{p.name} ({p.template}, id {p.id})" for p in parts)))
        sensor = Sensor(name=name, sensor_type=stype, found_via="")
        trace_hits: list[tuple[_Item, int]] = []
        if parts:
            part = parts[0]
            sensor.node, sensor.node_template = part.name, part.template
            sensor.instance = _split_instance(part.name)
            walk = _Walk(items, sens_in, ctrl_in)
            trace_hits = walk.run(part.id)
            sensor.calc_part = walk.calc_part
            if walk.truncated:
                result.problems.append(Problem(name, "cycle_or_depth",
                    f"upstream walk from {part.name} looped or exceeded depth {MAX_DEPTH}"))
        elif conns:
            sensor.instance = _split_instance(conns[0].name)

        signals: dict[str, SensedSignal] = {}
        for sc, _ in trace_hits:
            signals.setdefault(sc.id, _signal_from(items, sc, name))
        trace_parts = {s.part_id for s in signals.values()}
        named_parts = set()
        for sc in conns:
            named_parts.add(sc.from_id)
            signals.setdefault(sc.id, _signal_from(items, sc, name))
        sensor.sources = list(signals.values())

        # Channels of one gas sensor sense the same part: that is a subset, not a conflict.
        if trace_parts and named_parts - trace_parts:
            result.problems.append(Problem(name, "conflict",
                f"node trace senses {sorted(trace_parts)}, named SensorConns sense "
                f"{sorted(named_parts - trace_parts)} as well"))

        if not sensor.sources:
            if parts and parts[0].template != "SignalNode" and not ctrl_in.get(parts[0].id) \
                    and not sens_in.get(parts[0].id):
                sensor.found_via = "self"  # a physical part carrying the sensor name
                sensor.sources = [SensedSignal(parts[0].id, parts[0].name, parts[0].template,
                                               "", "", "", "")]
            else:
                sensor.found_via = "no_source"
                result.problems.append(Problem(name, "no_source",
                    "no SensorConn reached from the sensor part and none named after it"))
        elif not trace_hits:
            sensor.found_via = "named_conn"
        elif sensor.calc_part:
            sensor.found_via = "calculated"
        else:
            sensor.found_via = "direct" if all(d == 0 for _, d in trace_hits) else "control"
        if sensor.found_via in ("control", "calculated"):
            feeds = ctrl_in.get(parts[0].id, [])
            if len(feeds) == 1:
                sensor.feed_part = items[feeds[0]].name if feeds[0] in items else feeds[0]
            elif len(feeds) > 1:
                result.problems.append(Problem(name, "ambiguous_feed",
                    f"{parts[0].name} has {len(feeds)} control inputs; no single feed part"))
        expected = EXPECTED_UNITS.get(stype)
        bad = [s for s in sensor.sources if expected and s.unit_id and s.unit_id not in expected]
        if bad:
            result.problems.append(Problem(name, "unit_mismatch",
                f"type {stype} expects unit id {sorted(expected)}; got " + ", ".join(
                    f"{s.part_name} signal {s.signal} unit {s.unit_id} ({s.unit_name})" for s in bad)))
        result.sensors.setdefault(name, sensor)
    _fold_aliases(result)
    return result


def _fold_aliases(result: SensorMap) -> None:
    """A suffixed part `<base>-<sfx>` with an existing base sensor is an alias of
    it (the real model carries SN_X and SN_X-1 tracing to the same signal), not a
    second sensor. A suffixed part without a base stays its own sensor."""
    for name in list(result.sensors):
        base, _, sfx = name.partition("-")
        if not sfx or base not in result.sensors:
            continue
        alias, target = result.sensors.pop(name), result.sensors[base]
        target.aliases.append(alias.node or name)
        key = lambda sensor: {(x.part_id, x.signal) for x in sensor.sources}
        if not key(alias) <= key(target):
            result.problems.append(Problem(base, "conflict",
                f"alias {alias.node or name} traces to {sorted(key(alias))} but "
                f"{target.node or base} traces to {sorted(key(target))}"))


class _InboundView:
    """`.get(part_id, default)` over `DatModel.inbound` for some connection templates."""

    def __init__(self, model: DatModel, templates, pick):
        self._model, self._templates, self._pick = model, templates, pick

    def get(self, pid, default=None):
        return [self._pick(r) for r in self._model.inbound(pid, self._templates)] or default


class _Walk:
    """Upstream walk from one sensor part through control links.

    Why per-path loop detection (not a global seen-set): two control paths may
    legitimately reconverge; only a real cycle must be cut."""

    def __init__(self, items, sens_in, ctrl_in):
        self.items, self.sens_in, self.ctrl_in = items, sens_in, ctrl_in
        self.calc_part = ""
        self.truncated = False

    def run(self, pid: str) -> list[tuple[_Item, int]]:
        return self._go(pid, 0, frozenset())

    def _go(self, pid, depth, path):
        if pid in path or depth > MAX_DEPTH:
            self.truncated = True
            return []
        hits = [(sc, depth) for sc in self.sens_in.get(pid, [])]
        for up in self.ctrl_in.get(pid, []):
            hits += self._go(up, depth + 1, path | {pid})
        n_inputs = len(self.sens_in.get(pid, [])) + len(self.ctrl_in.get(pid, []))
        # "Calculated" = several inputs that lead to different sensed parts.
        # Assigned after the recursion, so the outermost (nearest the sensor) wins.
        if n_inputs > 1 and len({s.from_id for s, _ in hits}) > 1:
            self.calc_part = self.items[pid].name if pid in self.items else pid
        return hits


def dat_for_glx(glx_path) -> Path:
    dat = Path(glx_path).with_suffix(".dat")
    if not dat.is_file():
        raise FileNotFoundError(
            f"No .dat next to the GLX: expected {dat}. GT writes it beside the "
            f"results; run the model once or copy it next to the GLX.")
    return dat


def compare_with_components(sensor_map: SensorMap, component_names: Iterable[str],
                            sensor_types=DEFAULT_SENSOR_TYPES):
    """Returns (listed_but_not_in_model, in_model_but_not_listed), both sorted."""
    listed = set()
    for n in component_names:
        n = (n or "").strip()
        p = parse_sensor_name(n)
        if p and p[1] in sensor_types and "%" not in n and not n.startswith("SN_"):
            listed.add(n)
    in_model = {n for n, s in sensor_map.sensors.items() if s.sensor_type in sensor_types}
    return sorted(listed - in_model), sorted(in_model - listed)
