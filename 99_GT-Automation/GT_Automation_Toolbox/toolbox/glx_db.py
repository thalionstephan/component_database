# -*- coding: utf-8 -*-
"""
glx_db.py
---------
The one reader of a GT result file. Reads a GT result file (`.glx`) as a database, without GT-SUITE / GT-POST and so
without a licence (WP-9, step S1). Pure stdlib (`zipfile`, `sqlite3`, `struct`).

A GLX is a ZIP holding `<stem>.db` (SQLite, can be >10 GB unpacked), `<stem>.gtm`
and `metadata.txt`. `open_glx` unpacks the database once into a cache folder and
opens it read-only; the GLX itself is never written to.

    open_glx(glx, cache_dir, keep)   -> GlxDb (context manager)
    GlxDb.cases()                    case number -> label (cases that hold data; when
                                     `tblsimulationcase` is empty, the cases of the result
                                     tables, "Case N" for a case without a label)
    GlxDb.query(sql, args)           any other read-only query, under the connection's lock
    GlxDb.case_results(parts, names) partid -> name -> case -> (value, unitid)
    GlxDb.parts_like / has_part      which parts have case results
    GlxDb.rlt_labels(parts)          the `Res-` labels (userrltNN -> MassFlow_kgh)
    GlxDb.time_series(part, n, case) TimeSeries incl. its time axis, or None
    GlxDb.time_series_names          the time results a part has
    unit_name(unit_id)               GT unit id -> the text GT-POST would give
    map_case_label / case_labels     case number -> the label the Excel rows are keyed by
    last_token_after_underscore      the unit-like suffix of a signal / plot label
    last_case_value                  the value of the last case that has one

The old import path `write_results.Pipeline.Results_Extraction.glx_sqlite` re-exports all
of this (WP-R3).

Not here: the block structure the populators expect (S2) and any sensor logic (S3).
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import struct
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# SQLite's default host-parameter limit is 999 on old builds; stay well below it.
_BATCH = 400
_NAME_BATCH = 100      # parts chunk + names chunk stay under the limit together
# Labels in tblgpcase that mean "no label was given".
_NO_LABEL = ("", "ign")

# The GT unit table lives in toolbox/gt_units.py (WP-R4); the names stay importable here.
from toolbox.gt_units import UNIT_NAMES, _DEGREE_C, unit_name  # noqa: E402,F401


class GlxError(RuntimeError):
    """The GLX / database is not what the reader expects."""


@dataclass
class TimeSeries:
    time: List[float]
    values: List[float]
    unitid: int
    time_unit: str = "s"
    circuit: str = ""      # the circuit whose `time` row is the axis


# ---------------------------------------------------------------------------
# Java-serialised primitive arrays
# ---------------------------------------------------------------------------
_JAVA_MAGIC = b"\xac\xed\x00\x05ur"  # stream magic+version, TC_ARRAY (u), TC_CLASSDESC (r)
_ARRAY_FORMATS = {b"[F": ("f", 4), b"[D": ("d", 8)}


def decode_java_array(blob: bytes) -> List[float]:
    """Decode a Java-serialised `float[]` / `double[]` (big-endian) to Python floats.

    Layout: `ac ed 00 05 75 72`, uint16 class-name length, class name, the rest of
    the class descriptor up to the end marker `78 70` ("xp"), int32 count, elements.
    The count is checked against the bytes present; a mismatch is an error, never a
    silent truncation.
    """
    blob = bytes(blob)
    if not blob.startswith(_JAVA_MAGIC):
        raise GlxError("vector is not a Java-serialised array (bad header)")
    if len(blob) < 8:
        raise GlxError("vector is truncated in the class header")
    (name_len,) = struct.unpack(">H", blob[6:8])
    cls = blob[8:8 + name_len]
    fmt = _ARRAY_FORMATS.get(cls)
    if fmt is None:
        raise GlxError(f"unsupported array class {cls!r} (only [F and [D)")
    code, size = fmt
    # The descriptor holds a serialVersionUID and flags after the name; "xp" ends it.
    marker = blob.find(b"xp", 8 + name_len)
    if marker < 0:
        raise GlxError("vector has no class-descriptor end marker")
    start = marker + 2
    if len(blob) < start + 4:
        raise GlxError("vector is truncated before its element count")
    (count,) = struct.unpack(">i", blob[start:start + 4])
    if count < 0 or start + 4 + count * size > len(blob):
        raise GlxError(f"vector claims {count} elements of {size} bytes but holds "
                       f"{len(blob) - start - 4} bytes")
    return list(struct.unpack(f">{count}{code}", blob[start + 4:start + 4 + count * size]))


# ---------------------------------------------------------------------------
# GLX -> cached database
# ---------------------------------------------------------------------------
def default_cache_dir() -> Path:
    """%LOCALAPPDATA%/GT_Automation_Toolbox/glx_cache (home folder if unset)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "GT_Automation_Toolbox" / "glx_cache"


def _db_member(zf: zipfile.ZipFile, stem: str) -> zipfile.ZipInfo:
    names = {i.filename: i for i in zf.infolist() if not i.is_dir()}
    if f"{stem}.db" in names:
        return names[f"{stem}.db"]
    dbs = [i for n, i in names.items() if n.lower().endswith(".db")]
    if len(dbs) == 1:
        return dbs[0]
    raise GlxError(f"{len(dbs)} .db members in the GLX, expected {stem}.db or exactly one")


def _cache_folder(glx: Path, cache_dir: Path, member: zipfile.ZipInfo, st) -> Path:
    """`{stem}_{16 hex}`; the hash covers the resolved source path, size, mtime and the
    archive member (name, CRC, uncompressed size), so two different GLX files that happen
    to share stem, size and mtime never share one extracted database."""
    try:
        resolved = glx.resolve()
    except OSError:
        resolved = glx.absolute()
    identity = "|".join((
        os.path.normcase(str(resolved)), str(st.st_size), str(st.st_mtime_ns),
        member.filename, str(member.CRC), str(member.file_size)))
    digest = hashlib.sha1(identity.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return cache_dir / f"{glx.stem}_{digest}"


def _extract(glx: Path, cache_dir: Path) -> Path:
    st = glx.stat()
    stem = glx.stem
    with zipfile.ZipFile(glx) as zf:
        member = _db_member(zf, stem)
        folder = _cache_folder(glx, cache_dir, member, st)
        target = folder / f"{stem}.db"
        # A finished extraction has exactly the uncompressed size; a crashed one only
        # ever exists as `.part` (renamed after the last byte), so it is never reused.
        if target.is_file() and target.stat().st_size == member.file_size:
            return target
        folder.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        try:
            with zf.open(member) as src, open(part, "wb") as dst:
                while True:
                    chunk = src.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
            if part.stat().st_size != member.file_size:
                raise GlxError("extracted size differs from the ZIP's recorded size")
            os.replace(part, target)
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise
    return target


def open_glx(glx_path, cache_dir=None, keep: bool = True) -> "GlxDb":
    """Open a GLX (or an already unpacked `.db`) as a read-only database.

    `cache_dir` empty/None -> `default_cache_dir()`. With `keep=False`, `close()`
    deletes the unpacked database (never a `.db` that was passed in directly).
    """
    path = Path(glx_path)
    if not path.is_file():
        raise GlxError(f"not a file: {path}")
    if path.suffix.lower() == ".db":
        return GlxDb(path, source_file=str(path), delete_on_close=False)
    if not zipfile.is_zipfile(path):
        raise GlxError(f"{path} is not a ZIP (not a GLX)")
    cache = Path(cache_dir) if cache_dir else default_cache_dir()
    db = _extract(path, cache)
    return GlxDb(db, source_file=str(path), delete_on_close=not keep)


# ---------------------------------------------------------------------------
# The database
# ---------------------------------------------------------------------------
def _chunks(items: List, n: int = _BATCH):
    for i in range(0, len(items), n):
        yield items[i:i + n]


class GlxDb:
    def __init__(self, db_path: Path, source_file: str = "", delete_on_close: bool = False):
        self.db_path = Path(db_path)
        self.source_file = source_file or str(db_path)
        self._delete_on_close = delete_on_close
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        # One owner thread is not enforced: the GUI opens a result in one worker thread and
        # reads it from later ones. The file is read-only; the lock keeps queries from
        # interleaving on the shared connection.
        self._con = sqlite3.connect(uri, uri=True, check_same_thread=False)
        self._lock = threading.Lock()
        self._parts: Optional[set] = None
        # Why a series was refused (e.g. time/value length differ), by (part, name, case).
        self.skipped: Dict[Tuple[str, str, int], str] = {}

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        with self._lock:
            if self._con is not None:
                self._con.close()
                self._con = None
        if self._delete_on_close:
            for p in (self.db_path, self.db_path.with_name(self.db_path.name + ".part")):
                try:
                    p.unlink()
                except OSError:
                    pass
            try:
                self.db_path.parent.rmdir()     # the key folder, only when now empty
            except OSError:
                pass
            self._delete_on_close = False

    def _rows(self, sql: str, args=()) -> List[tuple]:
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    def query(self, sql: str, args=()) -> List[tuple]:
        """Run a read-only query on the one connection (under its lock); all rows."""
        return self._rows(sql, args)

    def _one(self, sql: str, args=()) -> Optional[tuple]:
        with self._lock:
            return self._con.execute(sql, args).fetchone()

    def __enter__(self) -> "GlxDb":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- cases -------------------------------------------------------------
    def cases(self) -> Dict[int, str]:
        """Case number -> label, in case-number order, for cases that hold data.

        `tblgpcase` also lists case 0, a data-less duplicate of a real label; the
        cases with results are the ones in `tblsimulationcase`. Some files (2032.glx)
        have an empty `tblsimulationcase`: the case numbers then come from the result
        tables themselves, labelled from `tblgpcase`, "Case N" where it has no label
        (empty or "ign").
        """
        rows = self._rows(
            "SELECT case_number, label FROM tblgpcase WHERE case_number IN "
            "(SELECT casenumber FROM tblsimulationcase) ORDER BY case_number")
        if rows:
            return {int(n): label for n, label in rows}
        numbers = sorted({int(r[0]) for r in self._rows(
            "SELECT casenumber FROM tblcaserlt UNION SELECT casenumber FROM tbltimerlt")
            if r[0] is not None})
        labels = {int(n): lab for n, lab in self._rows("SELECT case_number, label FROM tblgpcase")}
        return {n: (labels[n] if labels.get(n) is not None and labels[n] not in _NO_LABEL
                    else f"Case {n}") for n in numbers}

    # -- parts -------------------------------------------------------------
    def _part_set(self) -> set:
        if self._parts is None:
            self._parts = {r[0] for r in self._rows("SELECT DISTINCT partid FROM tblcaserlt")}
        return self._parts

    def has_part(self, partid: str) -> bool:
        return partid in self._part_set()

    def parts_like(self, pattern: str) -> List[str]:
        """Part ids with case results matching `pattern`, sorted. Only `%` and `*` are
        wildcards (any run of characters); `_` and `!` match literally, as part names
        such as `Exh-DN125-1!Res` or `SN_PT_RX_P_601` contain them."""
        rx = re.compile("^" + ".*".join(re.escape(p) for p in re.split(r"[%*]", pattern)) + "$")
        return sorted(p for p in self._part_set() if rx.match(p))

    def parts_ending_with(self, last_segment: str) -> List[str]:
        """Part ids with case results whose last `%` segment equals `last_segment` (the
        part itself at top level, `inst%part` / `a%b%part` inside external subassemblies),
        sorted. Case-sensitive. Uses the cached part set: no query per call."""
        return sorted(p for p in self._part_set() if p.rpartition("%")[2] == last_segment)

    # -- case results ------------------------------------------------------
    def case_results(self, partids: Iterable[str], names: Optional[Iterable[str]] = None
                     ) -> Dict[str, Dict[str, Dict[int, Tuple[float, int]]]]:
        """partid -> result name -> case number -> (value, unitid); only what is asked."""
        parts = list(dict.fromkeys(partids))
        wanted = list(dict.fromkeys(names)) if names is not None else None
        out: Dict[str, Dict[str, Dict[int, Tuple[float, int]]]] = {}
        if wanted is not None and not wanted:
            return out
        for chunk in _chunks(parts):
            sql = ("SELECT partid, name, casenumber, value, unitid FROM tblcaserlt "
                   f"WHERE partid IN ({','.join('?' * len(chunk))})")
            args: List = list(chunk)
            if wanted is None:
                self._collect(sql, args, out)
            else:
                for nchunk in _chunks(wanted, _NAME_BATCH):
                    self._collect(sql + f" AND name IN ({','.join('?' * len(nchunk))})",
                                  args + nchunk, out)
        return out

    def _collect(self, sql: str, args: List, out: dict) -> None:
        for partid, name, case, value, unitid in self._rows(sql, args):
            out.setdefault(partid, {}).setdefault(name, {})[int(case)] = (value, unitid)

    # -- labels ------------------------------------------------------------
    def rlt_labels(self, partids: Iterable[str]) -> Dict[str, Dict[str, Tuple[str, int]]]:
        """partid -> rlt short name -> (description, unitid): the labels of `Res-` values."""
        out: Dict[str, Dict[str, Tuple[str, int]]] = {}
        for chunk in _chunks(list(dict.fromkeys(partids))):
            sql = ("SELECT part_name, rlt_short_name, override_rlt_description, override_rlt_unitid "
                   f"FROM tblgprlt_name_overrides WHERE part_name IN ({','.join('?' * len(chunk))})")
            for part, short, desc, unit in self._rows(sql, chunk):
                out.setdefault(part, {})[short] = (desc, unit)
        return out

    # -- time series -------------------------------------------------------
    def time_series_names(self, partid: str, case: int) -> List[str]:
        rows = self._rows(
            "SELECT name FROM tbltimerlt WHERE partid=? AND casenumber=? ORDER BY name",
            (partid, case))
        return [r[0] for r in rows]

    def _circuit_of(self, partid: str, name: str, case: int) -> Optional[str]:
        """The circuit whose `time` axis belongs to this part's result.

        part -> `tblpartcircuitmappart.id` -> `tblpartcircuitmapparent` rows for the
        case (one per `variable`) -> `tblcircuitinfo.part` is the circuit name. A
        variable named like the result wins; otherwise the default (variable 1),
        otherwise any row.
        """
        row = self._one("SELECT id FROM tblpartcircuitmappart WHERE value=?", (partid,))
        if row is None:
            return None
        parents = self._rows(
            "SELECT variable, circuit_number FROM tblpartcircuitmapparent "
            "WHERE casenumber=? AND part=?", (case, row[0]))
        if not parents:
            return None
        var = self._one("SELECT id FROM tblpartcircuitmapvariable WHERE value=?", (name,))
        pick = None
        for want in ([var[0]] if var else []) + [1]:
            pick = next((c for v, c in parents if v == want), None)
            if pick is not None:
                break
        if pick is None:
            pick = parents[0][1]
        info = self._one("SELECT part FROM tblcircuitinfo WHERE casenumber=? AND circuit_number=?",
                         (case, pick))
        return info[0] if info else None

    def time_series(self, partid: str, name: str, case: int) -> Optional[TimeSeries]:
        """The time result `name` of `partid` with its time axis, or None.

        None when the result does not exist, no time axis can be found, or the axis and
        the values differ in length; in the last two cases the reason is in `skipped`.
        """
        key = (partid, name, case)
        row = self._one(
            "SELECT unitid, vector FROM tbltimerlt WHERE partid=? AND name=? AND casenumber=?",
            (partid, name, case))
        if row is None:
            return None
        unitid, blob = row
        values = decode_java_array(blob)
        circuit = self._circuit_of(partid, name, case)
        if circuit is None:
            self.skipped[key] = "no circuit found for the part (tblpartcircuitmap*)"
            return None
        trow = self._one(
            "SELECT vector FROM tbltimerlt WHERE name='time' AND partid=? AND casenumber=?",
            (circuit, case))
        if trow is None:
            self.skipped[key] = f"circuit {circuit!r} has no 'time' row"
            return None
        time = decode_java_array(trow[0])
        if len(time) != len(values):
            self.skipped[key] = (f"time axis of circuit {circuit!r} has {len(time)} points, "
                                 f"the result {len(values)}")
            return None
        return TimeSeries(time=time, values=values, unitid=unitid, time_unit="s", circuit=circuit)


# ---------------------------------------------------------------------------
# Labels and values shared by the extractors
# ---------------------------------------------------------------------------
# last underscore token of a signal / plot label (a unit suffix such as `_kgh`, `_bar`)
_DEF_TOK_RE = re.compile(r"_([A-Za-z0-9/\^]+)$")


def last_token_after_underscore(text: Optional[str]) -> Optional[str]:
    """The token after the last `_` of `text` (None without one)."""
    if not text or '_' not in text:
        return None
    m = _DEF_TOK_RE.search(text.strip())
    if m:
        return m.group(1)
    return text.rsplit('_', 1)[-1].strip()


def map_case_label(x, case_map: Dict[int, str]) -> str:
    """Case number -> label: the state-of-charge numbers named by `soc.extraction_label`
    come first, then the case map, else the plain text is kept. `case_map` is
    case number -> label (`GlxDb.cases()`)."""
    from write_results.Pipeline import soc     # lazy: the ruling lives in one place
    s = str(x).strip()
    try:
        i = int(round(float(s)))
    except Exception:
        return s
    label = soc.extraction_label(i)
    if label:
        return label
    if s.isdigit() and int(s) in case_map:
        return case_map[int(s)]
    if i in case_map:
        return case_map[i]
    return s


def case_labels(db_or_map) -> Dict[int, str]:
    """Case number -> `map_case_label`, for a `GlxDb` or an already read case map."""
    case_map = db_or_map.cases() if hasattr(db_or_map, "cases") else dict(db_or_map)
    return {n: map_case_label(n, case_map) for n in case_map}


def last_case_value(per_case: Dict[int, Any], case_order: List[int]) -> Optional[float]:
    """The value of the last case (in `case_order`) that has one; `per_case` maps
    case number -> (value, unitid)."""
    for number in reversed(case_order):
        entry = per_case.get(number)
        if entry is not None and entry[0] is not None:
            return entry[0]
    return None
