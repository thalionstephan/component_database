# -*- coding: utf-8 -*-
"""Measurement data from MDF/MF4 files (asammdf), read lazily per channel.

Port of `load_mdf_files`, `find_signal`, `search_events` and `build_signal_data_map` of
the old tool. A file that cannot be opened does not stop the others: it is listed in
`MeasurementSet.problems` (the old tool popped up a message box per file).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from .signals import Trace
from .states import StateEvent, state_events

logger = logging.getLogger(__name__)

STATE_SIGNALS = {"main": "mainstate", "sub": "substate", "step": "stepstate"}


class MeasurementSet:
    """One or more MDF files treated as one pool of channels (first file wins on a clash)."""

    def __init__(self, paths: Sequence):
        from asammdf import MDF      # deferred: the package is only needed when measuring
        self.paths: List[Path] = [Path(p) for p in paths]
        self.problems: List[str] = []
        self._files: List[tuple] = []          # (path, MDF)
        self._index: Dict[str, int] = {}       # channel name -> index into _files
        for path in self.paths:
            try:
                mdf = MDF(str(path))
            except Exception as exc:           # asammdf raises many kinds; collect, do not stop
                self.problems.append(f"{path}: {type(exc).__name__}: {exc}")
                logger.warning("MDF load failed for %s: %s", path, exc)
                continue
            self._files.append((path, mdf))
            n = len(self._files) - 1
            for name in mdf.channels_db:
                self._index.setdefault(name, n)

    def channels(self) -> List[str]:
        """All channel names, sorted."""
        return sorted(self._index)

    def find(self, fragment: str) -> Optional[str]:
        """Channel for a name fragment: exact (any case) first, else the shortest
        containing it (ties alphabetical). Deterministic, unlike `mdf.search(...)[0]`."""
        low = fragment.lower()
        names = self._index
        exact = sorted(n for n in names if n.lower() == low)
        if exact:
            return exact[0]
        hits = sorted((n for n in names if low in n.lower()), key=lambda n: (len(n), n))
        return hits[0] if hits else None

    def trace(self, name: str) -> Optional[Trace]:
        """Read one channel; None (and a problem entry) if absent or not numeric."""
        n = self._index.get(name)
        if n is None:
            return None
        path, mdf = self._files[n]
        try:
            sig = mdf.get(name)
            values = np.asarray(sig.samples)
            if values.dtype.kind not in "biuf":
                raise TypeError(f"non-numeric channel (dtype {values.dtype})")
            return Trace(name=name, time=np.asarray(sig.timestamps, dtype=float),
                         values=values.astype(float), unit=str(sig.unit or ""),
                         source="measurement", case=path.stem)
        except Exception as exc:
            self.problems.append(f"{name}: {type(exc).__name__}: {exc}")
            logger.warning("channel %s unreadable: %s", name, exc)
            return None

    def state_events(self) -> List[StateEvent]:
        """Rows {"Name": "main/sub/step", "Start Time", "End Time", "Duration"}.

        Empty when the files hold none of MainState/SubState/StepState.
        """
        series = []
        for key in ("main", "sub", "step"):
            ch = self.find(STATE_SIGNALS[key])
            tr = self.trace(ch) if ch else None
            series.append((tr.time, tr.values) if tr is not None else None)
        return state_events(*series)

    def close(self) -> None:
        """Release the file handles (needed on Windows before the files can be deleted)."""
        for _, mdf in self._files:
            try:
                mdf.close()
            except Exception:                   # closing must not raise
                logger.debug("close failed", exc_info=True)
        self._files.clear()
        self._index.clear()

    def __enter__(self) -> "MeasurementSet":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
