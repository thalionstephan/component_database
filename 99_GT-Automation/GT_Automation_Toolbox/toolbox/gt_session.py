"""
The one place that loads the GT-SUITE Python API, waits for its gateway and
closes a session.

Nothing here starts GT-SUITE: `load_gt_api` only makes `gtisoft` importable and
returns `Application`; the caller decides when to call `get_instance`.
"""
from __future__ import annotations

import os
import socket
import sys
import time
from typing import Callable

DEFAULT_GT_VERSION = "v2026"


def _default_version() -> str:
    try:
        from toolbox.config_loader import load_settings
        return load_settings().gt_version or DEFAULT_GT_VERSION
    except Exception:
        return DEFAULT_GT_VERSION


def load_gt_api(version: str | None = None):
    """
    Put `<GTIHOME>/<version>/GTsuite/ext/gtsuite.jar` on sys.path (once) and
    return `gtisoft.core.application.Application`.

    Raises EnvironmentError when GTIHOME is not set. `version` defaults to the
    `gt_version` setting ("v2026").
    """
    gtihome = os.environ.get("GTIHOME")
    if not gtihome:
        raise EnvironmentError("GTIHOME environment variable is not set")
    jar = os.path.abspath(os.path.join(gtihome, version or _default_version(),
                                       "GTsuite", "ext", "gtsuite.jar"))
    if jar not in sys.path:
        sys.path.append(jar)
    from gtisoft.core.application import Application  # noqa: PLC0415
    return Application


def wait_for_port(port, timeout, interval=1.0) -> bool:
    """True once something accepts connections on localhost:port, within `timeout`."""
    deadline = time.time() + timeout
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            pass
        if time.time() >= deadline:
            return False
        time.sleep(interval)


def open_document(app, path, *args):
    """`app.documents.open_document(path, *args)`; RuntimeError when GT returns None."""
    doc = app.documents.open_document(path, *args)
    if doc is None:
        raise RuntimeError(f" Failed to open GLX file: {path}")
    return doc


def _warn(log: Callable[[str], None] | None, message: str) -> None:
    (log or print)(message)


def close_documents(app, *, label: str = "GT", log: Callable[[str], None] | None = None) -> None:
    """Close every open document of `app`; never raises."""
    if app is None:
        return
    try:
        for name in list(app.documents.keys()):
            try:
                app.documents[name].close()
            except Exception:
                _warn(log, f"[WARNING] Could not close {label} document: {name}")
    except Exception:
        _warn(log, f"[WARNING] Could not enumerate open {label} documents.")


def close_session(app, *, force: bool = True, log: Callable[[str], None] | None = None,
                  label: str = "GT") -> bool:
    """
    Close every open document, then the application itself (`close(force=...)`).

    Never raises: problems go to `log` (default `print`). Returns True when the
    application close call succeeded. `app=None` is a no-op returning False.
    """
    if app is None:
        return False
    close_documents(app, label=label, log=log)
    try:
        if force:
            app.close(force=True)
        else:
            app.close()
        return True
    except Exception:
        _warn(log, f"[WARNING] Could not close {label} application session.")
        return False


def close_sessions(view, owner, *, log: Callable[[str], None] | None = None,
                   view_label: str = "GT POST", owner_label: str = "GT ISE") -> bool:
    """
    Close a GT-POST view and the GT-ISE session that owns it, in the order component
    creation has always used: every document of both first, then release the view
    (`close()`, never forced), then close the owner with `close(force=True)`, which
    ends the process. Either may be None. Never raises.
    Returns whether the owner's close call succeeded.
    """
    close_documents(view, label=view_label, log=log)
    close_documents(owner, label=owner_label, log=log)
    if view is not None:
        try:
            view.close()
        except Exception:
            _warn(log, f"[WARNING] Could not release {view_label} adapter.")
    if owner is None:
        return False
    try:
        owner.close(force=True)
        return True
    except Exception:
        _warn(log, f"[WARNING] Could not close {owner_label} application session.")
        return False
