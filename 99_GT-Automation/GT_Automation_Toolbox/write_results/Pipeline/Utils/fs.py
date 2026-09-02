"""
fs.py
-----
Filesystem helpers for safe directory creation and file writing.
"""

from __future__ import annotations
from pathlib import Path
from typing import Union


def ensure_dir(path: Union[str, Path]) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_join(dirpath: Union[str, Path], filename: str) -> Path:
    return Path(dirpath) / filename


def ensure_parent(file_path: Union[str, Path]):
    Path(file_path).parent.mkdir(parents=True, exist_ok=True)