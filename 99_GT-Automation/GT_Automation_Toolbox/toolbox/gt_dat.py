# -*- coding: utf-8 -*-
"""
gt_dat.py
---------
The ONE reader of the flattened data file (`.dat`) GT-SUITE writes next to a GLX
(WP-R2, D-RF-1). Pure stdlib, no GT, no Tk. Before this module the same file was
parsed by two readers (the sensor topology and the model viewer) and up to three
times per Write Results run; now a run builds one `DatModel` per file and passes
it down.

What a record is (PartsList and SystemMap lines):

    PART#  GEODATA       TEMPLATE        OBJECT NAME            {CIRCUITS} OVERRIDES
    65922  091034025004  BoundaryFlow    def    Air_Out-1       {2}        TEMP='[..]'
    PART#  GEODATA       TEMPLATE        OBJECT CMP1 CMP2 NAME  {CIRCUITS} OVERRIDES
    65981  096033004004  SensorConn      def    65986.20 65945.1 Sub%5 {9} SENSLOC=0.5 unitUsr1=25

A line is a record when it starts with an integer id and a 12-digit GEODATA. A record is
a connection when its template ends with "Conn" (this is what `DatModel` uses for the whole
file); the layout reader forces the kind from the section instead. An endpoint is
`partid.port`; the port may be missing.

Views of `DatModel` (all built once from the same records):
  * `items`        id -> record, FIRST record wins (answers "what is id N");
  * `records`      every record in file order (GT repeats a SensorConn id once per receiver);
  * `get / part_name / part_template`, `conn_ends`, `inbound`, `attr`, `user_unit`,
    `templates_by_name`, `dat_items`;
  * `sections`     the text sections (`PartsList`, `SystemMap`, `Parameters` ...), lazily;
  * `state_tables` / `state_machines`  the state names of the `FiniteStateManager` and
    `EventManager` objects (`StateTable`), per object and per part, lazily.
"""
from __future__ import annotations

import codecs
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

_ENCODING_RE = re.compile(r"^\|\s*ENCODING:\s*\S*?\((\d+)\)", re.M)
_RECORD_RE = re.compile(r"^\d+\s+\d{12}\s")
_ATTR_RE = re.compile(r"""(\w+)=('[^']*'|"[^"]*"|\S+)""")
_HEADER_RE = re.compile(r"^(\w+)\s+-{5,}\s*$")
# What follows `id geo template object`. A connection: CMP1 CMP2 NAME, a part: NAME.
# The optional `{circuits}` is followed by the overrides (attributes).
_CONN_TAIL = re.compile(r"^(\S+)\s+(\S+)\s+(\S+)(?:\s+\{([^}]*)\})?\s*(.*)$", re.S)
_PART_TAIL = re.compile(r"^(?:(?!\{)(\S+))?\s*(?:\{([^}]*)\})?\s*(.*)$", re.S)

STATE_TEMPLATES = ("FiniteStateManager", "EventManager")
_OBJECT_RE = re.compile(r"^\s\$\s+(\S.*)$")
_COUNT_RE = re.compile(r"^#\s*(\d+)\s*$")
_EVENTDESC_RE = re.compile(r"^EVENTDESC:(\d+)>(.*)$")
_TOKEN_RE = re.compile(r"""\"([^\"]*)\"|'([^']*)'|(\S+)""")

# `unitDef1` end of a connection port number -> end of a pipe-like part it touches.
_END = {"1": "l", "2": "r"}


# ------------------------------------------------------------------ text helpers
def read_dat_text(path) -> str:
    """The text of a `.dat`. The encoding is taken from the `| ENCODING:` header
    (cp1252 without one); undecodable bytes are replaced. OSError propagates."""
    raw = Path(path).read_bytes()
    enc = "cp1252"
    m = _ENCODING_RE.search(raw[:4000].decode("ascii", "replace"))
    if m:
        try:
            enc = codecs.lookup(f"cp{m.group(1)}").name
        except LookupError:
            pass
    return raw.decode(enc, "replace")


def split_endpoint(tok: str) -> Tuple[str, str]:
    """'65986.20' -> ('65986', '20'); a missing port is legal: '65986' -> ('65986', '')."""
    ident, _, port = tok.partition(".")
    return ident, port


def parse_attrs(text: str) -> Dict[str, str]:
    """`key=value` pairs; a value may be single or double quoted (spaces allowed inside).
    The quotes are stripped. A repeated key keeps its last value."""
    return {k: v.strip("'\"") for k, v in _ATTR_RE.findall(text or "")}


def split_instance(name: str) -> Tuple[str, str]:
    """'inst%Res-x' -> ('inst', 'Res-x'); nested 'a%b%x' -> ('a%b', 'x'); no '%' -> ('', name)."""
    prefix, _, last = (name or "").rpartition("%")
    return prefix, last


def last_segment(name: str) -> str:
    """The part of a name after the last '%' (the whole name without one)."""
    return split_instance(name)[1]


def split_sections(lines: Iterable[str]) -> Dict[str, List[List[str]]]:
    """Section name -> list of bodies (a name such as `Parameters` repeats).

    A body ends at the next section header or `|===` banner. Lines keep their
    order so a `|![..]` bend line stays attached to the connection above it."""
    out: Dict[str, List[List[str]]] = {}
    cur: Optional[List[str]] = None
    for line in lines:
        if line.startswith("|==="):
            cur = None
            continue
        m = _HEADER_RE.match(line)
        if m:
            cur = []
            out.setdefault(m.group(1), []).append(cur)
            continue
        if cur is not None:
            cur.append(line)
    return out


def split_tokens(text: str) -> List[str]:
    """Whitespace tokens of a `.dat` line; a token may be "double" or 'single' quoted (spaces
    allowed inside, the quotes are stripped). No escape rules: a quote ends at the next one."""
    return [a or b or c for a, b, c in _TOKEN_RE.findall(text)]


@dataclass(frozen=True)
class StateTable:
    """The state names of one FiniteStateManager / EventManager object. State k (1-based)
    is `names[k - 1]`; the GLX series `activevent` carries that number."""
    obj: str
    template: str
    names: Tuple[str, ...]

    def label(self, number) -> str:
        """`"12 Wait"` for state 12. Outside 1..N: `"40 (not in the state list)"`. A
        non-integer is rounded only when within 1e-9 of an integer, else shown as is."""
        try:
            f = float(number)
        except (TypeError, ValueError):
            return str(number)
        if f != f or f in (float("inf"), float("-inf")):
            return str(number)
        n = int(round(f))
        if abs(f - n) > 1e-9:
            return str(number)
        if 1 <= n <= len(self.names):
            return f"{n} {self.names[n - 1]}"
        return f"{n} (not in the state list)"


def _split_objects(body: List[str]) -> Iterable[Tuple[str, List[str]]]:
    """(object name, its lines) for every ` $ <object>` header of a section body."""
    name: Optional[str] = None
    lines: List[str] = []
    for line in body:
        m = _OBJECT_RE.match(line)
        if m:
            if name is not None:
                yield name, lines
            toks = split_tokens(m.group(1))
            name, lines = (toks[0] if toks else ""), []
        elif name is not None:
            lines.append(line)
    if name is not None:
        yield name, lines


def _fsm_names(lines: List[str]) -> Optional[Tuple[str, ...]]:
    """First table (`# N` + N `% <state> ..` rows) of a FiniteStateManager object."""
    for i, line in enumerate(lines):
        m = _COUNT_RE.match(line)
        if not m:
            continue
        n = int(m.group(1))
        rows = lines[i + 1:i + 1 + n]
        if len(rows) != n or not all(r.startswith("%") for r in rows):
            return None
        names = []
        for r in rows:
            toks = split_tokens(r[1:])
            if not toks:
                return None
            names.append(toks[0])
        return tuple(names)
    return None


def _em_names(lines: List[str]) -> Optional[Tuple[str, ...]]:
    """`EVENTDESC:N> a "b c" <` (may continue over lines until one ends with `<`)."""
    for i, line in enumerate(lines):
        m = _EVENTDESC_RE.match(line)
        if not m:
            continue
        n, text, j = int(m.group(1)), m.group(2), i
        while not text.rstrip().endswith("<") and j + 1 < len(lines):
            j += 1
            text += " " + lines[j]
        text = text.rstrip()
        if not text.endswith("<"):
            return None
        names = tuple(split_tokens(text[:-1]))
        return names if len(names) == n else None
    return None


# ----------------------------------------------------------------------- records
@dataclass
class DatRecord:
    id: str
    template: str
    name: str                 # "" when the line has none
    conn: bool = False
    from_id: str = ""         # connection ends; "" for a part
    from_port: str = ""
    to_id: str = ""
    to_port: str = ""
    geo: str = ""
    obj: str = ""
    circuits_text: str = ""   # the text inside `{..}` ("" if absent)
    overrides: str = ""       # everything after the circuits

    @cached_property
    def attrs(self) -> Dict[str, str]:
        return parse_attrs(self.overrides)

    @cached_property
    def circuits(self) -> Tuple[int, ...]:
        return tuple(int(t) for t in self.circuits_text.split() if t.isdigit())


def parse_record(line: str, *, conn: Optional[bool] = None) -> Optional[DatRecord]:
    """One PartsList / SystemMap line as a record, or None when it is not a well-formed
    record (not `id geo ...`, fewer than 4 fields, or a connection without CMP1 CMP2 NAME).

    `conn` forces the kind; None takes it from the template (ends with "Conn"). A part
    without a name is returned with `name == ""` (the caller decides if that is a problem)."""
    if not _RECORD_RE.match(line):
        return None
    head = line.split(None, 4)
    if len(head) < 4:
        return None
    rid, geo, tmpl, obj = head[:4]
    rest = head[4] if len(head) > 4 else ""
    if conn is None:
        conn = tmpl.endswith("Conn")
    if conn:
        m = _CONN_TAIL.match(rest)
        if not m:
            return None
        cmp1, cmp2, name, circ, ov = m.groups()
        fid, fport = split_endpoint(cmp1)
        tid, tport = split_endpoint(cmp2)
        return DatRecord(rid, tmpl, name, True, fid, fport, tid, tport, geo, obj,
                         circ or "", (ov or "").strip())
    m = _PART_TAIL.match(rest)
    name, circ, ov = m.groups() if m else (None, None, "")
    return DatRecord(rid, tmpl, name or "", False, "", "", "", "", geo, obj,
                     circ or "", (ov or "").strip())


# ------------------------------------------------------------------------- model
class DatModel:
    """A `.dat` parsed once. Build it with `DatModel.load(path)` (or `from_text`) and pass it
    to everything that needs the file; nothing re-reads the path."""

    def __init__(self, text: str, path=None):
        self.path: Optional[Path] = Path(path) if path is not None else None
        self.lines: List[str] = text.splitlines()
        self.records: List[DatRecord] = []
        self.items: Dict[str, DatRecord] = {}
        for line in self.lines:
            rec = parse_record(line)
            if rec is None:
                continue          # header, NameValuePairs, XML, template counts
            self.items.setdefault(rec.id, rec)
            self.records.append(rec)

    @classmethod
    def load(cls, path) -> "DatModel":
        """Read and parse `path` (the only place a run reads a `.dat`). OSError propagates."""
        return cls(read_dat_text(path), path)

    @classmethod
    def from_text(cls, text: str, path=None) -> "DatModel":
        return cls(text, path)

    @classmethod
    def coerce(cls, src) -> "DatModel":
        """`src` itself when it is a model, else the model loaded from the path `src`."""
        return src if isinstance(src, DatModel) else cls.load(src)

    # -- text sections (layout reader) ---------------------------------
    @cached_property
    def sections(self) -> Dict[str, List[List[str]]]:
        return split_sections(self.lines)

    # -- records -------------------------------------------------------
    def get(self, rid: str) -> Optional[DatRecord]:
        return self.items.get(rid)

    def part_name(self, rid: str) -> str:
        it = self.items.get(rid)
        return it.name if it is not None else ""

    def part_template(self, rid: str) -> str:
        it = self.items.get(rid)
        return it.template if it is not None else ""

    @cached_property
    def _inbound(self) -> Dict[str, List[DatRecord]]:
        out: Dict[str, List[DatRecord]] = {}
        for r in self.records:
            if r.conn:
                out.setdefault(r.to_id, []).append(r)
        return out

    def inbound(self, part_id: str, templates: Optional[Iterable[str]] = None) -> List[DatRecord]:
        """Every connection record (repeats kept, file order) whose receiving end is
        `part_id`, optionally only of the given templates."""
        recs = self._inbound.get(part_id, [])
        if templates is None:
            return list(recs)
        wanted = set(templates)
        return [r for r in recs if r.template in wanted]

    def conn_ends(self, conn_id: str):
        """((upstream part name, template, end), (downstream part name, template, end)) of
        a connection; an end is 'l'/'r' (the pipe-like end it touches) or None; None when
        the connection is not in the file."""
        it = self.items.get(conn_id)
        if it is None:
            return None

        def side(pid, port):
            p = self.items.get(pid)
            return (p.name, p.template, _END.get(port)) if p is not None else ("", "", None)
        return side(it.from_id, it.from_port), side(it.to_id, it.to_port)

    def attr(self, rid: str, key: str) -> Optional[str]:
        """The value of attribute `key` of record `rid` (None if no such record/attribute)."""
        it = self.items.get(rid)
        return it.attrs.get(key) if it is not None else None

    def user_unit(self, conn_id: str) -> Optional[int]:
        """The SensorConn user unit id (`unitUsr1`), None if absent or not a number."""
        v = self.attr(conn_id, "unitUsr1")
        m = re.match(r"\d+", v) if v else None
        return int(m.group(0)) if m else None

    def templates_by_name(self) -> Dict[str, str]:
        """Part name -> template of every named non-connection record."""
        return {it.name: it.template for it in self.items.values() if not it.from_id and it.name}

    def dat_items(self) -> Dict[str, Tuple[str, str, str, str]]:
        """id -> (template, name, from_id, to_id); the last two are empty for parts."""
        return {i: (it.template, it.name, it.from_id, it.to_id) for i, it in self.items.items()}

    # -- state machines ------------------------------------------------
    @cached_property
    def state_tables(self) -> Dict[str, StateTable]:
        """Object name -> `StateTable` of every FiniteStateManager and EventManager object
        whose state list is well formed (declared count = listed names)."""
        out: Dict[str, StateTable] = {}
        for tmpl, reader in (("FiniteStateManager", _fsm_names), ("EventManager", _em_names)):
            for body in self.sections.get(tmpl, []):
                for obj, lines in _split_objects(body):
                    names = reader(lines)
                    if names is not None and obj not in out:
                        out[obj] = StateTable(obj, tmpl, names)
        return out

    @cached_property
    def state_machines(self) -> Dict[str, StateTable]:
        """Part name -> `StateTable` of every state-machine part (compound EventManager
        names such as `Hysteresis-1-1!Hysteresis_Logic-1` included). A part whose object
        has no table is left out."""
        out: Dict[str, StateTable] = {}
        for rec in self.records:
            if rec.template in STATE_TEMPLATES and rec.name:
                table = self.state_tables.get(rec.obj)
                if table is not None and table.template == rec.template:
                    out.setdefault(rec.name, table)
        return out
