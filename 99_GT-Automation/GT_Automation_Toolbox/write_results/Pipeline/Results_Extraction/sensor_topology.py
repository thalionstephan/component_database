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

import codecs
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

DEFAULT_SENSOR_TYPES = ("P", "T", "F", "H", "G", "L", "S", "B")
MAX_DEPTH = 10  # deeper than any real control chain; guards against loops

# GT unit ids seen in SensorConn `unitDef1`. Unknown ids keep their number.
UNIT_NAMES = {
    "25": "bar", "32": "K", "79": "kg/s", "264": "%", "265": "fraction",
    "104": "kW", "102": "W", "130": "J/kg-K",
    "74": "L/s",  # confirmed in GT units.json (VOLUME FLOW)
}

# Unit ids a sensor type may legitimately carry. L, S, B: not checked.
EXPECTED_UNITS = {"P": {"25"}, "T": {"32"}, "F": {"79"}, "H": {"264"}, "G": {"265"}}

# Why not `(SN_)?` in the regex: "SN_F2_L_401" would then match with "SN" as
# the 2-4 letter prefix. The prefix is stripped first (see parse_sensor_name).
_NAME_RE = re.compile(r"^[A-Z]{2,4}_[A-Z0-9]{2}_([A-Z])_\d{3}$")
_RECORD_RE = re.compile(r"^\d+ \d{12} ")
_CONTROL_CONNS = {"PhantomControlConn", "UnitControlConn"}
_ENCODING_RE = re.compile(r"^\|\s*ENCODING:\s*\S*?\((\d+)\)", re.M)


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


@dataclass
class _Item:
    id: str
    template: str
    name: str
    from_id: str = ""
    from_port: str = ""
    to_id: str = ""
    to_port: str = ""
    attrs: str = ""


def parse_sensor_name(name: str):
    """'SN_AT_F2_G_801-H2' -> ('AT_F2_G_801', 'G', 'H2'); None if not a sensor name.
    Only the last '%' segment is looked at (instance prefixes are ignored)."""
    seg = name.strip().split("%")[-1]
    if seg.startswith("SN_"):
        seg = seg[3:]
    base, _, suffix = seg.partition("-")
    m = _NAME_RE.match(base)
    return (base, m.group(1), suffix) if m else None


def _split_instance(full: str) -> str:
    return full.rpartition("%")[0]


def _endpoint(tok: str) -> tuple[str, str]:
    ident, _, port = tok.partition(".")  # a missing port is legal
    return ident, port


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    enc = "cp1252"
    m = _ENCODING_RE.search(raw[:4000].decode("ascii", "replace"))
    if m:
        try:
            enc = codecs.lookup(f"cp{m.group(1)}").name
        except LookupError:
            pass
    return raw.decode(enc, "replace")


def _parse(text: str) -> tuple[dict[str, _Item], list[_Item]]:
    # `items` answers "what is id N" (first wins); `records` keeps every line:
    # GT repeats a SensorConn id once per receiver when one sensor feeds several.
    items: dict[str, _Item] = {}
    records: list[_Item] = []
    for line in text.splitlines():
        if not _RECORD_RE.match(line):
            continue  # header, NameValuePairs, XML, template counts
        head = line.split(None, 4)
        if len(head) < 4:
            continue
        rid, tmpl, rest = head[0], head[2], (head[4] if len(head) > 4 else "")
        if tmpl.endswith("Conn"):
            f = rest.split()
            if len(f) < 3:
                continue
            fid, fport = _endpoint(f[0])
            tid, tport = _endpoint(f[1])
            attrs = rest.split("}", 1)[1] if "}" in rest else ""
            it = _Item(rid, tmpl, f[2], fid, fport, tid, tport, attrs)
        else:
            f = rest.split()
            it = _Item(rid, tmpl, f[0] if f and not f[0].startswith("{") else "")
        items.setdefault(rid, it)
        records.append(it)
    return items, records


def read_dat_items(path) -> dict[str, tuple[str, str, str, str]]:
    """Every record of a GT `.dat` as `id -> (template, name, from_id, to_id)`; the
    last two are empty for non-connection records. First record wins for a repeated id
    (WP-9 S2: the SQLite extractor resolves valve connections from this)."""
    items, _ = _parse(_read_text(Path(path)))
    return {i: (it.template, it.name, it.from_id, it.to_id) for i, it in items.items()}


def _signal_from(items: dict[str, _Item], sc: _Item, sensor: str) -> SensedSignal:
    sensed = items.get(sc.from_id)
    loc = re.search(r"SENSLOC=(\S+)", sc.attrs)
    unit = re.search(r"unitDef1=(\d+)", sc.attrs)
    uid = unit.group(1) if unit else ""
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
        signal=sc.from_port, location=loc.group(1) if loc else "",
        unit_id=uid, unit_name=UNIT_NAMES.get(uid, uid),
        channel=channel, conn_id=sc.id, adjacent=adjacent)


def build_sensor_map(dat_path, *, sensor_types=DEFAULT_SENSOR_TYPES) -> SensorMap:
    path = Path(dat_path)
    items, records = _parse(_read_text(path))
    result = SensorMap(source_file=str(path))

    sens_in: dict[str, list[_Item]] = defaultdict(list)
    ctrl_in: dict[str, list[str]] = defaultdict(list)
    named_conns: dict[str, list[_Item]] = defaultdict(list)
    for it in records:
        if it.template == "SensorConn":
            sens_in[it.to_id].append(it)
        elif it.template in _CONTROL_CONNS:
            ctrl_in[it.to_id].append(it.from_id)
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
