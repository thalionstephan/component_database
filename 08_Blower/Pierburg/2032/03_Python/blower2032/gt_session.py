"""GT-SUITE session handling for the 2032 blower test automation.

* Puts the matching ``gtsuite.jar`` on ``sys.path`` (gtisoft is never pip-installed).
* Checks that the running interpreter's py4j matches the py4j jar that ships with
  the selected GT-SUITE version. Use the Python that ships with that version:
  ``%GTIHOME%\\v20xx\\GTsuite\\python\\<ver>\\win64\\python.exe``.
* Starts its OWN headless GT-ISE on an ephemeral port (``get_instance()`` without a
  port) and force-closes it on exit, so no licence seat is left behind and an
  instance someone has open by hand is never attached to or closed.
"""
from __future__ import annotations

import contextlib
import glob
import os
import re
import sys
from pathlib import Path

from .paths import MODEL_DIR  # noqa: F401  (kept for the legacy scripts)


def gtihome() -> Path:
    home = os.environ.get("GTIHOME")
    if not home:
        raise RuntimeError("GTIHOME is not set; GT-SUITE is required.")
    return Path(home)


def prepare_gtisoft(version: str) -> None:
    jar = gtihome() / f"v{version}" / "GTsuite" / "ext" / "gtsuite.jar"
    if not jar.is_file():
        raise RuntimeError(f"GT-SUITE v{version} not installed: {jar} missing")
    # py4j check: the interpreter's py4j must match the jar GT ships for this version
    import py4j  # noqa: F401
    from py4j.version import __version__ as py4j_ver
    shipped = glob.glob(str(gtihome() / f"v{version}" / "GTsuite" / "python" / "*" / "win64"
                            / "share" / "py4j" / "py4j*.jar"))
    shipped += glob.glob(str(gtihome() / f"v{version}" / "GTsuite" / "ext" / "libs" / "py4j-*.jar"))
    wanted = {m.group(1) for s in shipped if (m := re.search(r"py4j-?(\d+\.\d+\.\d+\.\d+)\.jar", s))}
    if wanted and py4j_ver not in wanted:
        raise RuntimeError(
            f"py4j {py4j_ver} in this interpreter does not match GT-SUITE v{version} "
            f"({', '.join(sorted(wanted))}). Run with "
            f"{gtihome() / f'v{version}' / 'GTsuite' / 'python'}\\<ver>\\win64\\python.exe")
    if str(jar) not in sys.path:
        sys.path.append(str(jar))


@contextlib.contextmanager
def gt_application(version: str, app_type: str = "gtise"):
    """Yield a headless GT application of the given version that this process owns."""
    prepare_gtisoft(version)
    from gtisoft.core.application import Application  # noqa: E402 (jar on path now)
    app = Application.get_instance(application_type=app_type)
    try:
        yield app
    finally:
        try:
            app.close(force=True)
        except Exception as exc:  # noqa: BLE001
            print(f"warning: closing GT application failed: {exc}", file=sys.stderr)


def post_from(ise_app):
    """GT-POST API view on the same headless session (no second licence/application)."""
    from gtisoft.core.application import Application
    return Application.get_instance(application_type="gtpost", from_application=ise_app)
