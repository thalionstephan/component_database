"""One process-wide Tk root for all model-viewer tests.

Several modules each creating and destroying their own ``tk.Tk()`` makes a later ``Tk()`` in
the same process fail intermittently ("couldn't read file auto.tcl"). Tests therefore share
this single withdrawn root and create/destroy only Toplevel/Canvas/Frame children of it.
"""
from __future__ import annotations

import tkinter as tk

_root = None
_failed = False


def get_root():
    """The shared withdrawn root (created once, never destroyed); None if Tk cannot start."""
    global _root, _failed
    if _root is not None:
        return _root
    if _failed:
        return None
    try:
        r = tk.Tk()
    except tk.TclError:
        _failed = True
        return None
    r.withdraw()
    _root = r
    return _root
