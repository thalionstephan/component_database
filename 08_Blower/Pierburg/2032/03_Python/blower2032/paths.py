"""Every file and folder the 2032 blower automation reads or writes, in one place.

Model files (GT source, tracked in git where they are originals):
    01_StandAlone/2032[-R1|-R2].gtm          test bench
    02_ExternalSubassembly/2032[-R1|-R2].gtc blower compound

Generated data (03_Python/output/, not tracked, no backup):
    reference/   supplier map points read from the original compound (extract_reference_data.py)
    maps/        smoothed compressor maps (smooth_maps.py), read by build_r2.py
    results_<model>/  suite results, run log and report.html per model (cli_runner.py)
    runs/        GT run copies (.gtm/.glx/.out) per suite and model
"""
from __future__ import annotations

from pathlib import Path

PY_DIR = Path(__file__).resolve().parent.parent          # .../2032/03_Python
MODEL_DIR = PY_DIR.parent                                 # .../08_Blower/Pierburg/2032
STANDALONE = MODEL_DIR / "01_StandAlone"
SUBASSEMBLY = MODEL_DIR / "02_ExternalSubassembly"

DOCS = PY_DIR / "docs"
OUTPUT = PY_DIR / "output"
REFERENCE_DIR = OUTPUT / "reference"
REFERENCE_JSON = REFERENCE_DIR / "reference_data.json"
MAPS_DIR = OUTPUT / "maps"
SMOOTHED_JSON = MAPS_DIR / "2032_compressor_maps_smoothed.json"
RUNS_DIR = OUTPUT / "runs"

ORIG_GTC = SUBASSEMBLY / "2032.gtc"                     # compound the bench 2032.gtm references
ORIG_GTM = STANDALONE / "2032.gtm"                      # original bench, only ever read
BENCH_GLX = STANDALONE / "2032.glx"                     # results stored with the original bench

# The supplier's original compound with the raw maps Map3/4/5 and the XYZ measurement tables.
# Since 2026-12-04 the working file 2032.gtc holds the R2 content, so the raw data is taken from
# git (commit below) whenever 2032.gtc is no longer the original.
ORIG_SOURCE_COMMIT = "4f9a767"
ORIG_SOURCE_SHA256 = "68583d7461f2af27bab77e492c5dd667628d70660c5241892871aeb5a7a99d00"


def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def original_gtc() -> Path:
    """Path of the original supplier compound (raw maps): 2032.gtc if it is still the original,
    otherwise a copy extracted from git commit ORIG_SOURCE_COMMIT into output/reference/."""
    if ORIG_GTC.exists() and _sha256(ORIG_GTC) == ORIG_SOURCE_SHA256:
        return ORIG_GTC
    out = REFERENCE_DIR / f"2032_original_{ORIG_SOURCE_COMMIT}.gtc"
    if not out.exists() or _sha256(out) != ORIG_SOURCE_SHA256:
        import subprocess
        rel = ORIG_GTC.relative_to(MODEL_DIR).as_posix()
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=MODEL_DIR, check=True,
                             capture_output=True, text=True).stdout.strip()
        spec = f"{ORIG_SOURCE_COMMIT}:{Path(MODEL_DIR).resolve().relative_to(Path(top).resolve()).as_posix()}/{rel}"
        data = subprocess.run(["git", "show", spec], cwd=MODEL_DIR, check=True, capture_output=True).stdout
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        if _sha256(out) != ORIG_SOURCE_SHA256:
            raise RuntimeError(f"{out}: extracted file does not match the original's SHA-256")
    return out

MODELS = ("orig", "r1", "r2")
DEFAULT_MODEL = "r2"                                    # recommended model (user decision 2026-12-04)


def bench_gtm(model: str) -> Path:
    return ORIG_GTM if model == "orig" else STANDALONE / f"2032-{model.upper()}.gtm"


def compound_gtc(model: str, gt: str = "2026") -> Path:
    if model == "orig":
        return original_gtc() if gt == "2026" else SUBASSEMBLY / "2032-V2027.gtc"
    return SUBASSEMBLY / f"2032-{model.upper()}.gtc"


def results_dir(model: str) -> Path:
    return OUTPUT / f"results_{model}"
