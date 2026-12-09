# -*- coding: utf-8 -*-
"""
results.py
----------
The results side of the model viewer: reads the case results and time signals of a
GT result file (`.glx`) for the parts of one model, without GT-SUITE / GT-POST and so
without a licence. Pure stdlib on top of `toolbox.glx_db` (which does the unpacking and
the SQL, over one connection); this module adds what a viewer needs and it does not:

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
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from toolbox import glx_db
from toolbox.glx_db import GlxDb, TimeSeries, open_glx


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
# The GT unit table is toolbox/gt_units.py (WP-R4); the names stay importable here.
from toolbox.gt_units import unit_text, unit_category  # noqa: E402,F401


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
        self._cases: Optional[List[CaseInfo]] = None
        self._results: Dict[str, List[ResultValue]] = {}
        self._signals: Dict[str, List[Tuple[str, str]]] = {}
        log.info("opened %s (%d model parts)", glx_path, len(self._parts))

    # -- lifecycle ---------------------------------------------------------
    @property
    def skipped(self) -> dict:
        return self._db.skipped

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "ModelResults":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- cases -------------------------------------------------------------
    def cases(self) -> List[CaseInfo]:
        """The cases that hold data. `GlxDb.cases()` covers files with an empty
        `tblsimulationcase` (2032.glx) itself; labels that mean "none" become "Case N"."""
        if self._cases is None:
            self._cases = [CaseInfo(n, label if label not in _NO_LABEL and label is not None
                                    else f"Case {n}")
                           for n, label in sorted(self._db.cases().items())]
        return list(self._cases)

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
            rows = self._db.query(
                "SELECT name, unitid FROM tbltimerlt WHERE partid=? ORDER BY name, casenumber",
                (part_name,))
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
