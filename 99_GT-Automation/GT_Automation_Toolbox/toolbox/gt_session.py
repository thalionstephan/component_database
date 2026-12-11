"""
The one place that loads the GT-SUITE Python API, waits for its gateway and
closes a session.

Nothing here starts GT-SUITE: `load_gt_api` only makes `gtisoft` importable and
returns `Application`; the caller decides when to call `get_instance`.
"""
from __future__ import annotations

import importlib
import os
import re
import socket
import sys
import threading
import time
from typing import Callable

DEFAULT_GT_VERSION = "v2027"


def _default_version() -> str:
    try:
        from toolbox.config_loader import load_settings
        return load_settings().gt_version or DEFAULT_GT_VERSION
    except Exception:
        return DEFAULT_GT_VERSION


_GT_VERSION_RE = re.compile(r"^v\d{4}$")

# Absolute path of the gtsuite.jar whose `gtisoft` package is imported now (None: none yet).
_loaded_jar: str | None = None


def _jar_path(gtihome: str, version: str) -> str:
    return os.path.abspath(os.path.join(gtihome, version, "GTsuite", "ext", "gtsuite.jar"))


def installed_gt_versions(gtihome: str | None = None) -> list[str]:
    """
    Sorted names of the `vNNNN` folders under GTIHOME that hold
    `GTsuite/ext/gtsuite.jar`; [] when GTIHOME is unset or not a folder.
    """
    gtihome = gtihome or os.environ.get("GTIHOME")
    if not gtihome or not os.path.isdir(gtihome):
        return []
    try:
        names = os.listdir(gtihome)
    except OSError:
        return []
    return sorted(n for n in names
                  if _GT_VERSION_RE.match(n) and os.path.exists(_jar_path(gtihome, n)))


def py4j_jar_version(version: str, gtihome: str | None = None) -> str | None:
    """Version of the py4j jar shipped with a GT install ("0.10.9.7"), None when not found."""
    gtihome = gtihome or os.environ.get("GTIHOME")
    if not gtihome:
        return None
    libs = os.path.join(gtihome, version, "GTsuite", "ext", "libs")
    try:
        names = sorted(os.listdir(libs))
    except OSError:
        return None
    for name in names:
        m = re.match(r"^py4j-(\d+(?:\.\d+)*)\.jar$", name, re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def py4j_package_version() -> str | None:
    """Version of the Python py4j package, None when it is not installed."""
    try:
        from importlib.metadata import version
        return version("py4j")
    except Exception:
        return None


def py4j_mismatch_warning(version: str, gtihome: str | None = None) -> str | None:
    """A warning line when GT `version`'s py4j jar differs from the Python package, else None."""
    jar, pkg = py4j_jar_version(version, gtihome), py4j_package_version()
    if jar and pkg and jar != pkg:
        return (f"[WARNING] GT {version} ships py4j {jar} but the Python py4j package is "
                f"{pkg}; the GT gateway may fail to connect.")
    return None


def _gtisoft_comes_from(jar: str) -> bool:
    """True when the imported `gtisoft` package was loaded from `jar` (a stub is not)."""
    module = sys.modules.get("gtisoft")
    where = os.path.abspath(getattr(module, "__file__", None) or "")
    return bool(module) and where.startswith(jar)


def load_gt_api(version: str | None = None):
    """
    Put `<GTIHOME>/<version>/GTsuite/ext/gtsuite.jar` on sys.path and return
    `gtisoft.core.application.Application`.

    Raises EnvironmentError when GTIHOME is not set. `version` defaults to the
    `gt_version` setting ("v2027"). The same version twice does not reload; a
    different one removes the previous jar from sys.path, purges every `gtisoft`
    module and imports from the new jar (the caller must have closed any session
    of the old version first).
    """
    global _loaded_jar
    gtihome = os.environ.get("GTIHOME")
    if not gtihome:
        raise EnvironmentError("GTIHOME environment variable is not set")
    jar = _jar_path(gtihome, version or _default_version())
    if _loaded_jar is not None and _loaded_jar != jar:
        while _loaded_jar in sys.path:
            sys.path.remove(_loaded_jar)
        if _gtisoft_comes_from(_loaded_jar):
            for name in [n for n in sys.modules if n == "gtisoft" or n.startswith("gtisoft.")]:
                del sys.modules[name]
            importlib.invalidate_caches()
    if jar not in sys.path:
        sys.path.append(jar)
    from gtisoft.core.application import Application  # noqa: PLC0415
    _loaded_jar = jar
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


# Evolution option for templates saved by an older GT-SUITE: 'rec' (GT's
# recommended settings), the same option the Version Update tab uses.
TEMPLATE_EVOLUTION_OPTION = "rec"


def open_template(app, path, log: Callable[[str], None] | None = None):
    """
    Open a template, evolving it when it was saved by an older GT-SUITE.

    GT-ISE refuses an older document unless `open_document` is given an
    evolution option. With renaming off, GT-ISE writes the evolved template
    back over the same file (observed with v2027, 2026-12-11), so the first
    run after a version change upgrades the template in place; later runs open
    it directly. Any other open error is raised unchanged.
    """
    try:
        return app.documents.open_document(path)
    except Exception as exc:
        if "requires evolution" not in str(exc):
            raise
    _warn(log, f"[INFO] {os.path.basename(path)} is from an older GT-SUITE version; "
               f"evolving it in place ('{TEMPLATE_EVOLUTION_OPTION}', not renamed)")
    return app.documents.open_document(path, TEMPLATE_EVOLUTION_OPTION, False)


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


# ----------------------------------------------------------------------
# One GT session per GUI, not per run
# ----------------------------------------------------------------------

def session_alive(*apps) -> bool:
    """
    Cheap liveness probe; never raises. True only when every app answers.

    Uses `app.version` (gtisoft.core.application.Application): a plain property
    that raises RuntimeError("Application instance is closed.") once the
    application was closed and otherwise makes one `getVersion()` call over the
    py4j gateway, which fails with a network error when the process is gone.
    `documents` and `gtt` are NOT usable for this: they are `lazy_property`
    values, cached after the first access, and would keep "working" on a closed
    or dead application until the first real call.
    """
    try:
        for app in apps:
            if app is None:
                return False
            app.version
        return True
    except Exception:
        return False


def is_connection_failure(exc: BaseException | None) -> bool:
    """True when `exc` says the GT connection itself is gone (not a model error)."""
    if exc is None:
        return False
    if isinstance(exc, (ConnectionError, EOFError)):
        return True
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "Py4JNetworkError" in names:
        return True
    return "Application instance is closed" in str(exc)


class GTSessionCache:
    """
    Keeps the GT-ISE application and the GT-POST view adapted from it between runs.

    The site has one automation licence and a start costs about 30 s, so the GUI
    starts the session once. A `threading.Lock` guards the four fields: runs
    execute in a worker thread, `release` is called from the Tk thread. The lock
    is held while a session is being started or inspected, never during a run.
    """

    RELEASE_LOCK_TIMEOUT = 15.0   # seconds the Tk thread waits for a start in progress

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.ise_app = None
        self.post_app = None
        self.port_ise = None
        self.port_post = None
        self.version = None

    def has_session(self) -> bool:
        return self.ise_app is not None or self.post_app is not None

    def _clear(self) -> None:
        self.ise_app = self.post_app = self.port_ise = self.port_post = self.version = None

    def acquire(self, port_ise, port_post, start, close, *, version=None,
                log: Callable[[str], None] | None = None):
        """
        Return `(ise_app, post_app)` for these ports: the cached pair when it is for
        the same ports and GT `version` and alive, else a new one from `start(port_ise, port_post)`
        (a stale pair is closed first with `close(ise, post)`, which must not raise).
        """
        with self._lock:
            if self.has_session():
                if (self.port_ise, self.port_post, self.version) \
                        == (port_ise, port_post, version) \
                        and session_alive(self.ise_app, self.post_app):
                    _warn(log, "[INIT] Reusing the running GT session.")
                    return self.ise_app, self.post_app
                _warn(log, "[INIT] Closing the previous GT session "
                           "(ports or GT version changed, or session no longer alive).")
                self._close_locked(close)
            ise, post = start(port_ise, port_post)
            self.ise_app, self.post_app = ise, post
            self.port_ise, self.port_post = port_ise, port_post
            self.version = version
            return ise, post

    def end_of_run(self, close, error: BaseException | None = None, *,
                   log: Callable[[str], None] | None = None) -> None:
        """
        Leave the session clean for the next run: close every open document of both
        apps but not the apps. A session that failed with a connection error, or
        that no longer answers, is dropped (closed quietly) so the next run starts
        a fresh one. Never raises.
        """
        try:
            with self._lock:
                if not self.has_session():
                    return
                if is_connection_failure(error):
                    _warn(log, "[WARNING] GT connection failed; dropping the GT session.")
                    self._close_locked(close)
                    return
                close_documents(self.post_app, label="GT POST", log=log)
                close_documents(self.ise_app, label="GT ISE", log=log)
                if not session_alive(self.ise_app, self.post_app):
                    _warn(log, "[WARNING] GT session no longer answers; dropping it.")
                    self._close_locked(close)
        except Exception:
            _warn(log, "[WARNING] Could not finish the GT session after the run.")

    def release(self, close) -> bool:
        """
        Close both apps with `close(ise, post)` and forget them. True when a session
        was released. Never raises; a start still in progress is waited for at most
        RELEASE_LOCK_TIMEOUT seconds so the Tk thread cannot hang.
        """
        if not self._lock.acquire(timeout=self.RELEASE_LOCK_TIMEOUT):
            return False
        try:
            if not self.has_session():
                return False
            self._close_locked(close)
            return True
        finally:
            self._lock.release()

    def _close_locked(self, close) -> None:
        ise, post = self.ise_app, self.post_app
        self._clear()
        try:
            close(ise, post)
        except Exception:
            print("[WARNING] Could not close the GT session cleanly.")
