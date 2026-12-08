"""Find GT models (a .dat with a sibling .glx) below a root folder. Pure stdlib, no Tk."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

# Folders that never hold models but can hold thousands of files.
_PRUNE = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", ".claude"})


@dataclass
class ModelEntry:
    dat: Path
    glx: Path
    glx_mtime: float
    glx_size: int


def glx_for_dat(dat) -> Path | None:
    """Sibling .glx with the same stem (suffix case-insensitive), or None."""
    dat = Path(dat)
    try:
        names = os.listdir(dat.parent)
    except OSError as exc:
        log.debug("cannot list %s: %s", dat.parent, exc)
        return None
    for name in sorted(names):
        p = Path(name)
        # stem must match exactly; only the suffix is case-insensitive
        if p.stem == dat.stem and p.suffix.lower() == ".glx":
            return dat.parent / name
    return None


def find_models(root, cancel: Callable[[], bool] | None = None) -> list[ModelEntry]:
    """Scan root for .dat/.glx pairs; sorted by dat path, case-insensitive."""
    found: list[ModelEntry] = []

    def on_error(exc: OSError) -> None:
        # unreadable directory: skip it, the scan goes on
        log.debug("skipping unreadable directory: %s", exc)

    for dirpath, dirnames, filenames in os.walk(str(root), onerror=on_error):
        if cancel is not None and cancel():
            break
        # in-place edit is the only way to stop os.walk descending
        dirnames[:] = [d for d in dirnames if d not in _PRUNE]
        glx_by_stem: dict[str, str] = {}
        for f in sorted(filenames):
            stem, suffix = os.path.splitext(f)
            if suffix.lower() == ".glx":
                glx_by_stem.setdefault(stem, f)
        for f in filenames:
            stem, suffix = os.path.splitext(f)
            if suffix.lower() != ".dat" or stem not in glx_by_stem:
                continue
            glx = Path(dirpath) / glx_by_stem[stem]
            try:
                st = os.stat(glx)
            except OSError as exc:
                log.debug("cannot stat %s: %s", glx, exc)
                continue
            found.append(ModelEntry(Path(dirpath) / f, glx, st.st_mtime, st.st_size))

    found.sort(key=lambda e: str(e.dat).lower())
    return found
