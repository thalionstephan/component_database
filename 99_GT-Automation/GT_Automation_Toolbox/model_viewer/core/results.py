# -*- coding: utf-8 -*-
"""
results.py
----------
The results side of the model viewer: reads the case results and time signals of a
GT result file (`.glx`) for the parts of one model, without GT-SUITE / GT-POST and so
without a licence. Pure stdlib on top of `glx_sqlite` (which does the unpacking and
the SQL); this module adds what a viewer needs and `glx_sqlite` does not:

    ModelResults(glx, part_names, cache_dir, keep)   context manager
        .cases()                 the cases (label from the file, "Case N" if none)
        .case_results(part)      ResultValue per result name, one value per case
        .signal_names(part)      (name, unit text) of the time signals, over all cases
        .series(part, name, case) TimeSeries incl. its time axis, or None
        .has_results(part)       anything to show for the part after filtering
    unit_text / unit_category    GT unit id -> text / category name
    EXCLUDED_NAMES               solver and bookkeeping results that are never shown

Only physical values are offered: a result is shown when its part is named in the model
(`part_names`, taken from the `.dat`) and its name is not in `EXCLUDED_NAMES`.

Opening a large GLX can take minutes (first extraction of the database): callers run
the constructor in a worker thread.
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from write_results.Pipeline.Results_Extraction import glx_sqlite
from write_results.Pipeline.Results_Extraction.glx_sqlite import GlxDb, TimeSeries, open_glx

from . import gt_units

log = logging.getLogger(__name__)

# Result names that describe the solver, not the physics: circuit bookkeeping, step and
# iteration counters, convergence monitors, run-time statistics and the time vectors.
# The viewer is asked for physical values only, so these are dropped on real parts.
# (Rows that belong to no part of the model - GLOBAL, `Flow 1 (Column 1)` circuits,
# PARAMETER - are dropped one level earlier by the `part_names` restriction.)
EXCLUDED_NAMES: frozenset = frozenset({
    "circ", "circ_phy", "jvol", "num_i", "onum_i", "odecn", "odescn", "pcfr_i", "pcht_i",
    "trancf", "tranhg", "pinstabmx", "resh", "resp", "respp", "activevent", "shaftimb",
    "Convergence", "dfmax", "dpmax", "dtmax", "cputime", "elapsedtime", "rtfactor",
    "time", "time_shifted", "istep", "avgiter", "cumiter",
})

# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------
def _units() -> Dict[int, Tuple[str, str]]:
    """The vendored GT unit table (id -> (unit name, category)).

    A copy of GT's own table ships as a Python module (the repository tracks only
    Python and GT sources) so the runtime never needs the GT install.
    """
    return gt_units.UNITS


def _as_int(unit_id) -> Optional[int]:
    try:
        return int(unit_id)
    except (TypeError, ValueError):
        return None


def unit_text(unit_id) -> str:
    """The text for a GT unit id: the pipeline's own spelling (`glx_sqlite.UNIT_NAMES`,
    e.g. "°C" for 34) first, then GT's unit table, else the id itself."""
    key = _as_int(unit_id)
    if key is None:
        return str(unit_id)
    if key in glx_sqlite.UNIT_NAMES:
        return glx_sqlite.UNIT_NAMES[key]
    entry = _units().get(key)
    return entry[0] if entry else str(key)


def unit_category(unit_id) -> str:
    """GT's category name for a unit id ("PRESSURE", ...), '' if unknown."""
    key = _as_int(unit_id)
    entry = _units().get(key) if key is not None else None
    return entry[1] if entry else ""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class CaseInfo:
    number: int
    label: str


@dataclass
class ResultValue:
    name: str
    unit: str
    description: str
    values: Dict[int, float] = field(default_factory=dict)     # case -> value


# Labels that mean "no label was given" in tblgpcase.
_NO_LABEL = ("", "ign")


class ModelResults:
    """Case results and time signals of the parts of one model, read from its `.glx`."""

    def __init__(self, glx_path, part_names: Iterable[str], cache_dir=None, keep: bool = True):
        self._parts = frozenset(part_names)
        self._db: GlxDb = open_glx(glx_path, cache_dir=cache_dir, keep=keep)
        self._ro: Optional[sqlite3.Connection] = None
        self._cases: Optional[List[CaseInfo]] = None
        self._results: Dict[str, List[ResultValue]] = {}
        self._signals: Dict[str, List[Tuple[str, str]]] = {}
        log.info("opened %s (%d model parts)", glx_path, len(self._parts))

    # -- lifecycle ---------------------------------------------------------
    @property
    def skipped(self) -> dict:
        return self._db.skipped

    def close(self) -> None:
        if self._ro is not None:
            self._ro.close()
            self._ro = None
        self._db.close()

    def __enter__(self) -> "ModelResults":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _con(self) -> sqlite3.Connection:
        """Own read-only connection for the queries `GlxDb` has no method for."""
        if self._ro is None:
            self._ro = sqlite3.connect(Path(self._db.db_path).resolve().as_uri() + "?mode=ro", uri=True)
        return self._ro

    # -- cases -------------------------------------------------------------
    def cases(self) -> List[CaseInfo]:
        """The cases that hold data. Some files (2032.glx) have an empty
        `tblsimulationcase`, so `GlxDb.cases()` is empty; the case numbers then come
        from the result tables themselves."""
        if self._cases is None:
            found = self._db.cases()
            if not found:
                found = self._cases_from_results()
            self._cases = [CaseInfo(n, label if label not in _NO_LABEL and label is not None
                                    else f"Case {n}")
                           for n, label in sorted(found.items())]
        return list(self._cases)

    def _cases_from_results(self) -> Dict[int, Optional[str]]:
        con = self._con()
        numbers = [int(r[0]) for r in con.execute(
            "SELECT casenumber FROM tblcaserlt UNION SELECT casenumber FROM tbltimerlt")
            if r[0] is not None]
        labels = {int(n): lab for n, lab in con.execute("SELECT case_number, label FROM tblgpcase")}
        return {n: labels.get(n) for n in numbers}

    # -- case results ------------------------------------------------------
    def case_results(self, part_name: str) -> List[ResultValue]:
        if part_name not in self._parts:
            return []
        if part_name not in self._results:
            by_name = self._db.case_results([part_name]).get(part_name, {})
            labels = self._db.rlt_labels([part_name]).get(part_name, {})
            out = []
            for name in sorted(by_name):
                if name in EXCLUDED_NAMES:
                    continue
                per_case = by_name[name]
                first = min(per_case)                    # unit of the lowest case number
                out.append(ResultValue(
                    name=name,
                    unit=unit_text(per_case[first][1]),
                    description=(labels.get(name) or ("",))[0] or "",
                    values={c: v for c, (v, _) in sorted(per_case.items())}))
            self._results[part_name] = out
        return list(self._results[part_name])

    # -- time signals ------------------------------------------------------
    def signal_names(self, part_name: str) -> List[Tuple[str, str]]:
        if part_name not in self._parts:
            return []
        if part_name not in self._signals:
            # One query for all cases; the unit is the first one seen per name.
            rows = self._con().execute(
                "SELECT name, unitid FROM tbltimerlt WHERE partid=? ORDER BY name, casenumber",
                (part_name,)).fetchall()
            units: Dict[str, str] = {}
            for name, unitid in rows:
                if name not in EXCLUDED_NAMES and name not in units:
                    units[name] = unit_text(unitid)
            self._signals[part_name] = sorted(units.items())
        return list(self._signals[part_name])

    def series(self, part_name: str, name: str, case: int) -> Optional[TimeSeries]:
        if part_name not in self._parts or name in EXCLUDED_NAMES:
            return None
        return self._db.time_series(part_name, name, case)

    def has_results(self, part_name: str) -> bool:
        return bool(self.case_results(part_name) or self.signal_names(part_name))
