# -*- coding: utf-8 -*-
"""GT results as traces: from a result `.glx` without a licence, or a legacy `.pkl`.

The GLX route reuses the write_results readers: `glx_sqlite.open_glx` for the time
series and `sensor_topology` for the sensor list. A sensor's value is the `actvar` of
its node `SN_<name>` and its unit is the user unit of its SensorConn (`unitUsr1`), the
same rule as `sensor_values.py`. Nothing is invented: a sensor without a node/`actvar`
is left out and noted in `problems`.
"""
from __future__ import annotations

import logging
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Union

import numpy as np

from write_results.Pipeline.Results_Extraction import glx_sqlite
from write_results.Pipeline.Results_Extraction.sensor_topology import (
    build_sensor_map, dat_for_glx,
)

from .signals import Trace
from .states import StateEvent, gt_state_events

logger = logging.getLogger(__name__)

# Measured unit text per sensor type when the .dat carries no usable user unit.
_DEFAULT_UNIT = {"P": "bar", "T": "degC", "H": "%", "F": "kg/h"}


@dataclass
class GtSensor:
    name: str            # e.g. PT_AX_P_201
    sensor_type: str     # P / T / F / H / ...
    node: str            # SN_<name>
    unit: str = ""


class GtResult:
    """A GT result file. `cache_dir`/`keep` are passed to `open_glx` (keep=True leaves
    the unpacked database for reuse, which makes reopening fast)."""

    def __init__(self, glx_path, cache_dir=None, keep: bool = True,
                 sensor_types=("P", "T", "H", "F")):
        self.glx_path = Path(glx_path)
        self.problems: List[str] = []
        self._sensor_types = tuple(sensor_types)
        self._db = glx_sqlite.open_glx(self.glx_path, cache_dir, keep)
        self._cases: Dict[int, str] = self._db.cases()
        self._sensors: Optional[Dict[str, GtSensor]] = None

    # -- cases ---------------------------------------------------------
    def cases(self) -> List[str]:
        """Case labels in case-number order."""
        return list(self._cases.values())

    def case_number(self, case: Union[int, str]) -> Optional[int]:
        """Number of a case given by number or label (first number for a repeated label)."""
        if isinstance(case, int) and case in self._cases:
            return case
        for num, label in self._cases.items():
            if label == case:
                return num
        return None

    # -- sensors -------------------------------------------------------
    def sensors(self) -> List[GtSensor]:
        """Sensors of the model that have a node in the results, sorted by name."""
        if self._sensors is None:
            self._sensors = self._load_sensors()
        return [self._sensors[k] for k in sorted(self._sensors)]

    def _load_sensors(self) -> Dict[str, GtSensor]:
        found: Dict[str, GtSensor] = {}
        try:
            dat = dat_for_glx(self.glx_path)
            smap = build_sensor_map(dat, sensor_types=self._sensor_types)
        except (OSError, ValueError, FileNotFoundError) as exc:
            self.problems.append(f"sensor list unavailable: {exc}")
            logger.warning("GT sensor map failed for %s: %s", self.glx_path, exc)
            return found
        from write_results.Pipeline.Results_Extraction.sensor_values import _Dat
        dat_items = _Dat(smap.source_file)
        for name, s in smap.sensors.items():
            node = s.node or f"SN_{name}"
            if not self._db.has_part(node):
                self.problems.append(f"{name}: node {node} has no results")
                continue
            unit = ""
            for src in s.sources:
                uid = dat_items.user_unit(src.conn_id) if src.conn_id else None
                if uid is not None:
                    unit = glx_sqlite.unit_name(uid)
                    break
            found[name] = GtSensor(name, s.sensor_type, node,
                                   unit or _DEFAULT_UNIT.get(s.sensor_type, ""))
        return found

    # -- data ----------------------------------------------------------
    def trace(self, sensor: str, case: Union[int, str]) -> Optional[Trace]:
        """The `actvar` series of the sensor in one case; None (see `problems`) if unreadable."""
        self.sensors()
        info = (self._sensors or {}).get(sensor)
        if info is None:
            self.problems.append(f"{sensor}: unknown sensor")
            return None
        num = self.case_number(case)
        if num is None:
            self.problems.append(f"{sensor}: unknown case {case!r}")
            return None
        ts = self._db.time_series(info.node, "actvar", num)
        if ts is None:
            reason = self._db.skipped.get((info.node, "actvar", num), "no actvar result")
            self.problems.append(f"{sensor} [{self._cases[num]}]: {reason}")
            return None
        return Trace(name=sensor, time=np.asarray(ts.time, dtype=float),
                     values=np.asarray(ts.values, dtype=float), unit=info.unit,
                     source="gt", case=self._cases[num])

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "GtResult":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


@dataclass
class PickleGt:
    traces: Dict[str, Trace] = field(default_factory=dict)
    states: List[StateEvent] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


def load_gt_pickle(path) -> PickleGt:
    """Legacy `.pkl`: ``{name: {"time", "value", "unit"?}, "state_machine": {"time","value"}}``.

    Only open pickles you made yourself (pickle can run code). Entries that are not
    time/value pairs of equal length are skipped and noted in `problems`.
    """
    with open(path, "rb") as fh:
        data = pickle.load(fh)
    out = PickleGt()
    if not isinstance(data, dict):
        out.problems.append(f"{path}: expected a dict, got {type(data).__name__}")
        return out
    for name, entry in data.items():
        if name == "state_machine":
            continue
        try:
            out.traces[name] = Trace(name=str(name), time=entry["time"], values=entry["value"],
                                     unit=str(entry.get("unit", "") or ""), source="gt")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            out.problems.append(f"{name}: {type(exc).__name__}: {exc}")
    sm = data.get("state_machine")
    if sm:
        out.states = gt_state_events(sm["time"], sm["value"])
    else:
        out.problems.append("no 'state_machine' in the GT data")
    return out
