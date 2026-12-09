"""One recursive file search and one retrying delete, shared by the tools."""
from __future__ import annotations

import os
import time
from typing import Callable, Iterable

# Files a GT-SUITE run leaves next to a model (the Delete Files tab's output group).
SIM_OUTPUT_SUFFIXES = (".dat", ".glx", ".out", ".err", ".wrn", ".sim", ".glxlog")

# Folders that never hold models but can hold thousands of files.
DEFAULT_PRUNE = frozenset({".git", ".venv", "venv", "__pycache__", "node_modules", ".claude"})


def find_files(root, suffixes: Iterable[str], *, prune=frozenset(),
               cancel: Callable[[], bool] | None = None, sort: bool = False,
               onerror: Callable[[OSError], None] | None = None) -> list[str]:
    """
    Paths below `root` whose name ends with one of `suffixes` (case-insensitive).

    os.walk order unless `sort`, which sorts the result case-insensitively.
    `prune` names folders not descended into; `cancel()` is checked once per
    folder and stops the scan (returning what was found so far).
    """
    wanted = tuple(s.lower() for s in suffixes)
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(str(root), onerror=onerror):
        if cancel is not None and cancel():
            break
        if prune:
            dirnames[:] = [d for d in dirnames if d not in prune]
        for name in filenames:
            if name.lower().endswith(wanted):
                found.append(os.path.join(dirpath, name))
    if sort:
        found.sort(key=str.lower)
    return found


def safe_remove(path, retries=10, delay=2.0) -> bool:
    """Delete `path`, waiting and retrying while it is locked. True when deleted."""
    for attempt in range(retries):
        try:
            os.remove(path)
            print(f"[DELETE] {os.path.basename(path)}")
            return True
        except PermissionError:
            print(f"[WAIT] File locked: {os.path.basename(path)} ({attempt + 1}/{retries})")
            time.sleep(delay)
        except Exception as e:
            print(f"[WARNING] Could not delete {path}: {e}")
            return False
    print(f"[ERROR] Failed deleting {path}")
    return False
