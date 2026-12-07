"""
Reproduces the measured claims in DECISIONS_AND_WORK_PACKAGES.md (section 2).

Run from the GT_Automation_Toolbox folder:

    .venv\\Scripts\\python.exe write_results\\tools\\evidence_checks.py

Read-only: opens the input workbooks and prints SHA-256, counts and the
pressure-offset search. It needs no GT-SUITE session and writes nothing.
Counts describe the input versions whose hashes are printed first; a different
hash means the numbers may legitimately differ.
"""
import collections
import contextlib
import hashlib
import io
import logging
import re
import sys
from pathlib import Path

TOOLBOX = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLBOX))
logging.disable(logging.CRITICAL)

from write_results.Pipeline import config as C                              # noqa: E402
from write_results.Pipeline.Results_Extraction.data_loader import (         # noqa: E402
    load_components_and_templates,
)
from write_results.Pipeline.Results_Extraction.excel_io import (            # noqa: E402
    read_piping_from_excel,
)
from toolbox import excel_cache                                              # noqa: E402

PIPE_NAME = re.compile(r"[A-Z]{2}\d{3}")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def inputs():
    print("== input versions (SHA-256) ==")
    for label, path in (("P&ID list", C.PID_EXCEL),
                        ("pipe list", C.PIPING_EXCEL),
                        ("template O.xlsx", Path(C.TEMPLATE_DIR) / "O.xlsx")):
        print(f"  {label}: {Path(path).name}  {sha256(path)}")


def e1_components():
    print("\n== E-1 components and missing templates ==")
    comps = quiet(load_components_and_templates, C.PID_EXCEL, C.TEMPLATE_DIR)
    by_type = collections.Counter(c.component_type for c in comps)
    missing = collections.Counter(c.component_type for c in comps if not c.template)
    print(f"  components: {len(comps)}")
    print(f"  without template: {sum(missing.values())}  {dict(missing)}")
    print(f"  by type: {dict(by_type.most_common())}")


def e2_pipes():
    print("\n== E-2 pipe names ==")
    df = excel_cache.read_sheet(C.PIPING_EXCEL, 0, header=0, engine="openpyxl")
    df["_id"] = df["Name"].astype(str).str.split("(").str[0].str.strip()
    ok = df["_id"].str.fullmatch(PIPE_NAME)
    rejected = df[~ok]
    valid = df[ok]
    keys = quiet(read_piping_from_excel, C.PIPING_EXCEL)
    print(f"  sheet rows: {len(df)}   pass pattern: {len(valid)}   rejected: {len(rejected)}")
    print(f"  rejected names: {rejected['Name'].astype(str).value_counts().to_dict()}")
    print(f"  distinct pipes: {valid['_id'].nunique()}   reader keys: {len(keys)}")
    multi = [g for _, g in valid.groupby("_id") if len(g) > 1]
    print(f"  pipes with more than one row: {len(multi)}")
    for column in ("Nominal Diameter", "Inner Diameter [mm]", "Fluid"):
        differing = [g["_id"].iloc[0] for g in multi if g[column].astype(str).nunique() > 1]
        print(f"  rows disagree on {column}: {len(differing)} {differing}")


def e3_offsets():
    print("\n== E-3 pressure offset sites (static search) ==")
    pipeline = TOOLBOX / "write_results" / "Pipeline"
    pattern = re.compile(r"1\.01325|101325|ABS_TO_GAUGE_OFFSET\s*=|def to_barg")
    for path in sorted(pipeline.rglob("*.py")):
        if "00_Archive" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pattern.search(line):
                print(f"  {path.relative_to(pipeline)}:{number}: {line.strip()[:90]}")


if __name__ == "__main__":
    inputs()
    e1_components()
    e2_pipes()
    e3_offsets()
