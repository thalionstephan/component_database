# -*- coding: utf-8 -*-
"""
dat_layout.py
-------------
Reads the map of a GT-SUITE model from its flattened data file (`.dat`) so a
viewer can redraw it without GT-ISE (no licence). Pure stdlib, no Tk.

    read_layout(dat_path) -> ModelLayout

What it reads (all plain text, encoding taken from the `| ENCODING:` header by
`toolbox.gt_dat.read_dat_text`):
  * `CircuitsList`   circuit number -> category word (Flow / Mechanical / Control ...),
                     which gives a wire its kind.
  * `PartsList`      `id GEODATA template object name {circuits} overrides`.
  * `SystemMap`      the same plus `CMP1 CMP2` (`partid.port`, the port may be missing).
                     An optional following line `|![(x,y)..][(x,y)..]` holds the wire
                     bend points: 1st bracket = part 1 -> connection icon, 2nd = icon ->
                     part 2. A connection id can repeat (one sensor feeding several
                     receivers); every line becomes its own Link (keys `id#0`, `id#1`).
  * GEODATA          4 x 3 digits `XXXYYYWWWHHH`: centre = (X*20, Y*20) px, size =
                     (W*10, H*10) px (fitted against the bend points). `001001001001`
                     means "no icon" (Phantom/UnitControl connections).
  * `Parameter_Constants` and one `Parameters` block per case (block N = case N):
                     `Name=value unitDef=.. unitUser=.. label=".."`; a first line
                     without `=` (`???` = none) is the case label.
  * `|===SUBASSEMBLY SPECIFICATIONS` + XML: which part/connection lives in which
                     compound, the compound's box on its parent map, its own map size and
                     its boundary ports. `<main>` may be EMPTY although top-level parts
                     exist, so membership is: subassembly `<part>` lists first, else the
                     name prefix before the last `!` if that is a subassembly name, else main.

What it does not do: no port positions (wires attach at the box edge in the viewer),
no results, no validation of the model. Malformed lines go to `ModelLayout.problems`;
only a missing file (FileNotFoundError) or a file without PartsList (ValueError) raise.

The line parser, the text reader and the section splitter are the shared ones of
`toolbox.gt_dat` (WP-R2); `read_layout` accepts a path or an already loaded `DatModel`.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from toolbox.gt_dat import (
    DatModel, parse_attrs, parse_record, split_endpoint, split_sections,
)

GRID_PX = 20
SIZE_PX = 10
_MARGIN = 100          # empty border around the content of the main map
_NO_ICON = "001001001001"


@dataclass(frozen=True)
class Box:
    cx: float
    cy: float
    w: float
    h: float


@dataclass(frozen=True)
class Param:
    name: str
    value: str
    unit_id: Optional[int]
    label: str


@dataclass
class Part:
    id: str
    name: str
    label: str            # last '!' segment of name
    template: str
    obj: str
    box: Box
    container: str        # '' = main map
    circuits: tuple[int, ...]
    overrides: str


@dataclass
class Link:
    key: str              # f"{id}#{n}", unique per line
    id: str
    name: str
    label: str
    template: str
    from_id: str
    from_port: str
    to_id: str
    to_port: str
    icon: Optional[Box]
    bends_from: list[tuple[float, float]]
    bends_to: list[tuple[float, float]]
    kind: str
    container: str
    circuits: tuple[int, ...]
    attrs: dict[str, str]


@dataclass
class BoundaryPort:
    id: str
    name: str
    container: str
    box: Box
    inner_part_id: str
    main_link_id: str


@dataclass
class Container:
    name: str
    sa_id: str
    parent: str
    width: float
    height: float
    box_on_parent: Optional[Box]
    component_id: str


@dataclass
class CaseSetup:
    number: int
    label: str
    params: list[Param]


@dataclass
class ModelLayout:
    path: Path
    parts: dict[str, Part]
    links: list[Link]
    containers: dict[str, Container]
    ports: list[BoundaryPort]
    constants: list[Param]
    cases: list[CaseSetup]
    circuits: dict[int, str]          # circuit number -> category word as written (e.g. "Flow")
    problems: list[str] = field(default_factory=list)

    def parts_in(self, container: str) -> list[Part]:
        return [p for p in self.parts.values() if p.container == container]

    def links_in(self, container: str) -> list[Link]:
        return [lk for lk in self.links if lk.container == container]

    def children(self, container: str) -> list[Container]:
        return [c for c in self.containers.values() if c.name != "" and c.parent == container]

    def links_of(self, part_id: str) -> list[Link]:
        return [lk for lk in self.links if part_id in (lk.from_id, lk.to_id)]


# ---------------------------------------------------------------- text helpers
_CIRCUIT_RE = re.compile(r'^(\d+)\s+(\S+)')
_PARAM_RE = re.compile(r'^(\S+?)=("[^"]*"|\S*)(.*)$')
_BEND_BRACKET_RE = re.compile(r"\[([^\]]*)\]")
_POINT_RE = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)")
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>")


def _geo_box(geo: str) -> Box:
    x, y, w, h = (int(geo[i:i + 3]) for i in (0, 3, 6, 9))
    return Box(x * GRID_PX, y * GRID_PX, w * SIZE_PX, h * SIZE_PX)


# Old private names; the implementations are the shared ones in toolbox.gt_dat.
_port_split = split_endpoint
_sections = split_sections


def _parse_param(line: str) -> Optional[Param]:
    m = _PARAM_RE.match(line.strip())
    if not m:
        return None
    name, value, rest = m.group(1), m.group(2).strip('"'), m.group(3)
    attrs = parse_attrs(rest)
    # unitUser is what the user typed the value in; unitDef is GT's internal unit.
    uid = attrs.get("unitUser", attrs.get("unitDef"))
    return Param(name, value, int(uid) if uid and uid.isdigit() else None,
                 attrs.get("label", ""))


def _parse_cases(sections: dict[str, list[list[str]]], problems: list[str]
                 ) -> tuple[list[Param], list[CaseSetup]]:
    def block(body: list[str], what: str) -> tuple[str, list[Param]]:
        label, params = "", []
        for i, line in enumerate(body):
            s = line.strip()
            if not s or s.startswith("|"):
                continue
            p = _parse_param(s)
            if p is not None:
                params.append(p)
            elif not params and not label and "=" not in s:
                label = "" if s == "???" else s
            else:
                problems.append(f"{what}: unreadable line {s[:60]!r}")
        return label, params

    constants: list[Param] = []
    for body in sections.get("Parameter_Constants", [])[:1]:
        constants = block(body, "Parameter_Constants")[1]
    cases = []
    for n, body in enumerate(sections.get("Parameters", []), start=1):
        label, params = block(body, f"Parameters block {n}")
        cases.append(CaseSetup(n, label, params))
    return constants, cases


# ------------------------------------------------------------------ subassembly
@dataclass
class _Sub:
    id: str
    name: str
    parent_id: str
    width: float
    height: float
    members: list[str]


def _xml_after_banner(lines: list[str]) -> Optional[str]:
    for i, line in enumerate(lines):
        if line.startswith("|===SUBASSEMBLY SPECIFICATIONS"):
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("|==="):
                    break
                body.append(nxt)
            return _XML_DECL_RE.sub("", "\n".join(body), count=1).strip() or None
    return None


def _num(el: ET.Element, key: str) -> float:
    return float(el.get(key, "0") or 0)


def _read_xml(text: Optional[str], problems: list[str]):
    """Return (subs, comps, ports) or None when there is no usable XML."""
    if text is None:
        problems.append("no SUBASSEMBLY SPECIFICATIONS XML: everything is on the main map")
        return None
    try:
        root = ET.fromstring(text)
        subs: list[_Sub] = []
        for el in root.iter("subassembly"):
            subs.append(_Sub(el.get("id", ""), el.get("name", ""), el.get("pa_id", "0"),
                             _num(el, "size_x"), _num(el, "size_y"),
                             [p.get("id", "") for p in el.findall("part")]))
        comps = {el.get("sa_id", ""): (el.get("id", ""),
                                       Box(_num(el, "center_x"), _num(el, "center_y"),
                                           _num(el, "size_x"), _num(el, "size_y")))
                 for el in root.findall("sa-component")}
        ports = []
        for sub in root.iter("subassembly"):
            for el in sub.findall("part-sa-connection"):
                ports.append((sub.get("name", ""), el))
        main_ids = [p.get("id", "") for p in root.findall("./main/part")]
        return subs, comps, ports, main_ids
    except (ET.ParseError, ValueError) as exc:
        problems.append(f"invalid SUBASSEMBLY XML ({exc}): everything is on the main map")
        return None


# ------------------------------------------------------------------------ kinds
def _kind_from_template(template: str) -> str:
    if any(k in template for k in ("Sensor", "Actuator", "Control")):
        return "signal"
    if any(k in template for k in ("Rigid", "Shaft", "SpeedBoundary", "Torque")):
        return "mechanical"
    return "flow"


def _kind(circuits: tuple[int, ...], table: dict[int, str], template: str) -> str:
    if circuits and circuits[0] in table:
        cat = table[circuits[0]]
        low = cat.lower()
        if low == "flow":
            return "flow"
        if low == "mechanical":
            return "mechanical"
        if low == "control":
            return "signal"
        return low
    return _kind_from_template(template)


# ------------------------------------------------------------------------- main
def read_layout(dat_path) -> ModelLayout:
    """Parse `dat_path` (a path, or a `DatModel` already loaded: then the file is not read
    again). Raises FileNotFoundError, or ValueError without a PartsList."""
    model = dat_path if isinstance(dat_path, DatModel) else DatModel.load(Path(dat_path))
    path = model.path if model.path is not None else Path(str(dat_path))
    lines = model.lines                   # FileNotFoundError propagated from the load
    sections = model.sections
    problems: list[str] = []

    if not sections.get("PartsList"):
        raise ValueError(f"no PartsList in {path}")

    circuits: dict[int, str] = {}
    for body in sections.get("CircuitsList", [])[:1]:
        for line in body:
            if not line.strip() or line.startswith("|"):
                continue
            m = _CIRCUIT_RE.match(line)
            if m:
                circuits[int(m.group(1))] = m.group(2)
            else:
                problems.append(f"CircuitsList: unreadable line {line.strip()[:60]!r}")

    constants, cases = _parse_cases(sections, problems)

    xml = _read_xml(_xml_after_banner(lines), problems)
    subs: list[_Sub] = xml[0] if xml else []
    sub_by_id = {s.id: s for s in subs}
    sub_names = {s.name for s in subs}
    member_of: dict[str, str] = {}
    for s in subs:
        for pid in s.members:
            member_of.setdefault(pid, s.name)

    def container_of(pid: str, name: str) -> str:
        if xml is None:
            return ""
        if pid in member_of:
            return member_of[pid]
        prefix, sep, _ = name.rpartition("!")
        return prefix if sep and prefix in sub_names else ""

    parts: dict[str, Part] = {}
    for body in sections["PartsList"][:1]:
        for line in body:
            if not line.strip() or line.startswith("|"):
                continue
            rec = parse_record(line, conn=False)
            if rec is None or not rec.name:
                problems.append(f"PartsList: malformed line {line.strip()[:80]!r}")
                continue
            pid, name = rec.id, rec.name
            if pid in parts:
                problems.append(f"PartsList: duplicate part id {pid} (first kept)")
                continue
            parts[pid] = Part(pid, name, name.rpartition("!")[2], rec.template, rec.obj,
                              _geo_box(rec.geo), container_of(pid, name), rec.circuits,
                              rec.overrides)

    def link_container(cid: str, name: str, f_id: str, t_id: str) -> str:
        """(1) XML <part> list; (2) both end parts share a container; (3) `Sub!` name
        prefix; else main. Rule 2 catches phantom/control links the file stores without
        a prefix although both ends (and the bends) live inside one compound."""
        if xml is None:
            return ""
        if cid in member_of:
            return member_of[cid]
        a, b = parts.get(f_id), parts.get(t_id)
        if a is not None and b is not None and a.container == b.container:
            return a.container
        return container_of(cid, name)

    links: list[Link] = []
    seen: dict[str, int] = {}
    for body in sections.get("SystemMap", [])[:1]:
        last: Optional[Link] = None
        for line in body:
            if not line.strip():
                continue
            if line.startswith("|!"):
                # Bend points belong to the connection line directly above.
                if last is None:
                    problems.append("SystemMap: bend line without a connection")
                    continue
                brackets = _BEND_BRACKET_RE.findall(line)
                pts = [[(float(x), float(y)) for x, y in _POINT_RE.findall(b)] for b in brackets]
                if len(pts) != 2:
                    problems.append(f"SystemMap: bad bend line for {last.id}: {line.strip()[:60]!r}")
                    continue
                last.bends_from, last.bends_to = pts
                continue
            if line.startswith("|"):
                continue
            rec = parse_record(line, conn=True)
            if rec is None:
                problems.append(f"SystemMap: malformed line {line.strip()[:80]!r}")
                last = None
                continue
            cid, name, tmpl = rec.id, rec.name, rec.template
            n = seen.get(cid, 0)
            seen[cid] = n + 1
            circ_t = rec.circuits
            last = Link(
                key=f"{cid}#{n}", id=cid, name=name, label=name.rpartition("!")[2],
                template=tmpl, from_id=rec.from_id, from_port=rec.from_port,
                to_id=rec.to_id, to_port=rec.to_port,
                icon=None if rec.geo == _NO_ICON else _geo_box(rec.geo),
                bends_from=[], bends_to=[], kind=_kind(circ_t, circuits, tmpl),
                container=link_container(cid, name, rec.from_id, rec.to_id), circuits=circ_t,
                attrs=dict(rec.attrs))
            links.append(last)

    containers: dict[str, Container] = {}
    ports: list[BoundaryPort] = []
    if xml is not None:
        comps = xml[1]
        for s in subs:
            comp_id, box = comps.get(s.id, ("", None))
            parent = sub_by_id[s.parent_id].name if s.parent_id in sub_by_id else ""
            containers[s.name] = Container(s.name, s.id, parent, s.width, s.height, box, comp_id)
        for sub_name, el in xml[2]:
            ports.append(BoundaryPort(
                el.get("id", ""), el.get("name", ""), sub_name,
                Box(_num(el, "center_x"), _num(el, "center_y"),
                    _num(el, "size_x"), _num(el, "size_y")),
                el.get("comp_id", ""), el.get("main-connection-id", "")))

    # Main map size: content extents + margin. Compound boxes and ports count as content.
    right = bottom = 0.0
    boxes = [p.box for p in parts.values() if p.container == ""]
    boxes += [lk.icon for lk in links if lk.container == "" and lk.icon is not None]
    boxes += [c.box_on_parent for c in containers.values()
              if c.parent == "" and c.box_on_parent is not None]
    boxes += [pt.box for pt in ports if pt.container == ""]
    for b in boxes:
        right = max(right, b.cx + b.w / 2)
        bottom = max(bottom, b.cy + b.h / 2)
    containers = {"": Container("", "", "", right + _MARGIN, bottom + _MARGIN, None, ""),
                  **containers}

    return ModelLayout(path, parts, links, containers, ports, constants, cases,
                       circuits, problems)
