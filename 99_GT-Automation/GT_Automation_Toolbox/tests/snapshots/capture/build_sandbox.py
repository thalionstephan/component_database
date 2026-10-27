"""
Build a sandbox component root holding only three components.

Usage: python build_sandbox.py <sandbox_dir>

Reads (never writes) the real database under REAL, copies the templates, and
writes a one-sheet copy of each supplier workbook into <sandbox_dir>. Generated
files then land in the sandbox, not in the component database, which has no backup.

<sandbox_dir> must be new, empty, or a sandbox this script built earlier (it
carries MARKER). Anything else - above all the component database itself - is
refused and never deleted.
"""
import shutil
import sys
from pathlib import Path

REAL = Path(r"D:\component-database\04_Valves")
DATABASE_ROOT = REAL.parent
MARKER = ".snapshot_sandbox"
ITEMS = [  # (type folder, supplier, workbook, sheet)
    ("7_HandValves", "Ari", "H_Ari.xlsx", "2412"),
    ("1_ProportionalValves", "Buerkert", "PV_Buerkert.xlsx", "007.001.0042"),
    ("4_CheckValve", "Hylok", "CV_Hylok.xlsx", "2248"),
]


def prepare_sandbox(sandbox, database_root=DATABASE_ROOT) -> Path:
    """
    Return `sandbox` as a clean, marked, empty directory, or raise.

    Deletes only a directory carrying MARKER. Refuses the database root and any
    directory above or below it.
    """
    sandbox = Path(sandbox).resolve()
    database_root = Path(database_root).resolve()

    if (sandbox == database_root
            or sandbox in database_root.parents
            or database_root in sandbox.parents):
        raise SystemExit(f"Refusing {sandbox}: it is, contains or lies inside the "
                         f"component database ({database_root}).")

    if sandbox.exists():
        if not sandbox.is_dir():
            raise SystemExit(f"Refusing {sandbox}: not a directory.")
        if any(sandbox.iterdir()):
            if not (sandbox / MARKER).is_file():
                raise SystemExit(f"Refusing {sandbox}: not empty and not a sandbox "
                                 f"this script built (no {MARKER}). Nothing was deleted.")
            shutil.rmtree(sandbox)

    sandbox.mkdir(parents=True, exist_ok=True)
    (sandbox / MARKER).write_text("built by build_sandbox.py; safe to delete\n")
    return sandbox


def build(sandbox: Path) -> None:
    from openpyxl import load_workbook

    for folder, supplier, book, sheet in ITEMS:
        dst = sandbox / "04_Valves" / folder
        (dst / supplier).mkdir(parents=True)
        for tpl in (REAL / folder).glob("*_Template-GTC.gtc"):
            shutil.copy2(tpl, dst / tpl.name)
        for tpl in (REAL / folder).glob("*_StandAlone.gtm"):
            shutil.copy2(tpl, dst / tpl.name)
        wb = load_workbook(REAL / folder / supplier / book, data_only=True)
        assert sheet in wb.sheetnames, (book, sheet, wb.sheetnames)
        for name in wb.sheetnames:
            if name != sheet:
                del wb[name]
        wb.save(dst / supplier / book)
        print("ok", folder, supplier, book, sheet, sorted(p.name for p in dst.glob("*")))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    build(prepare_sandbox(sys.argv[1]))
