"""
Run Component Creation over a sandbox root (see build_sandbox.py), model only.

Usage (PowerShell):
    $env:PYTHONUTF8 = "1"        # the core prints '->' arrows; a redirected stdout is cp1252
    python run_generation.py <sandbox_root> <work_dir>

SAFETY - read before changing the ports: GT_PORT_ISE / GT_PORT_POST are private
ports, deliberately not the GUI defaults (25333/25335). `get_instance()` attaches
to whatever listens on a port and the run force-closes it at the end, so using a
port that a live GT-ISE session already holds would close that session. Check
`netstat -ano | findstr :<port>` first.

`work_dir` becomes the working directory: the run writes simulation_results.xlsx
there, so the real one in the toolbox folder is never touched. The simulation is
switched off; this captures generated models only.
"""
import os
import sys

TOOLBOX = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
GT_PORT_ISE, GT_PORT_POST = 25433, 25435
COMPONENT_TYPES = ["7", "1", "4"]      # hand valve, proportional valve, check valve

sandbox, work_dir = sys.argv[1], sys.argv[2]
os.makedirs(work_dir, exist_ok=True)
os.chdir(work_dir)
sys.path.insert(0, TOOLBOX)
os.environ.setdefault("GTIHOME", r"C:\Program Files\GTI")
from component_creation.core import component_creation_core as ccc  # noqa: E402

results = ccc.run_model_generation(
    sandbox, COMPONENT_TYPES, "yes", GT_PORT_ISE, GT_PORT_POST,
    os.path.join(TOOLBOX, "component_creation", "variable_mapping", "VariableMapping.xlsx"),
    progress_callback=lambda cur, tot, msg: print(f"[PROGRESS] {cur}/{tot} {msg}", flush=True),
    options={"do_generation": True, "do_simulation": False, "do_comparison": False},
)
print("[RESULTS]", results)
