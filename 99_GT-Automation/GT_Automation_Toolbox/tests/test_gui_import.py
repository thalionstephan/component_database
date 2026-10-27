"""The GUI must import without GT-SUITE configured (GTIHOME unset)."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_gui_app_imports_without_gtihome():
    env = {k: v for k, v in os.environ.items() if k != "GTIHOME"}
    # Fresh interpreter: an in-process import would be served from sys.modules.
    proc = subprocess.run(
        [sys.executable, "-c", "import gui.app"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
