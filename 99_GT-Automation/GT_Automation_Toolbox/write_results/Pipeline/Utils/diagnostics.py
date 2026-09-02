"""
diagnostics.py
---------------
Unified debug / diagnostic helper functions for the pipeline.
Keeps your style of printing, but provides controlled toggles.
"""

from __future__ import annotations
import os


def diag_enabled(flag: bool | None = None) -> bool:
    if flag is not None:
        return bool(flag)
    return os.environ.get("PIPELINE_DIAG", "1").lower() in ("1", "true", "yes")


def diag_print(msg: str, *, flag: bool | None = None):
    if diag_enabled(flag):
        print(msg)