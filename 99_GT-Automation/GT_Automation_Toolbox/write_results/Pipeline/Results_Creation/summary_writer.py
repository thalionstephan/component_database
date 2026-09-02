# summary_writer.py — FULL DEBUG VERSION
# --------------------------------------------------------------
# Enhancements:
# - High-visibility debug output for every step
# - Callstack for failed/empty events
# - Logging on every write (xlsx/json/txt)
# - File size + path confirmation
# - Full transparency when no rows exist
# --------------------------------------------------------------

from __future__ import annotations
from typing import Dict, Any, List, Optional
from pathlib import Path
import json
import pandas as pd
import traceback
import os


# ===============================================================
# Debug helper
# ===============================================================
def dbg(msg: str):
    print(f"[SUMMARY] {msg}")


def banner(msg: str):
    print("\n" + "=" * 65)
    print(f"[SUMMARY] {msg}")
    print("=" * 65 + "\n")


# ===============================================================
# SummaryWriter Class
# ===============================================================
class SummaryWriter:
    def __init__(
        self,
        summary_json: Path,
        failed_xlsx: Path,
        diagnostics_txt: Path,
    ):
        banner("SummaryWriter INITIALIZED")

        self.summary_json = summary_json
        self.failed_xlsx = failed_xlsx
        self.diagnostics_txt = diagnostics_txt

        dbg(f"JSON OUT  : {summary_json}")
        dbg(f"FAILED XLSX: {failed_xlsx}")
        dbg(f"DIAG TXT   : {diagnostics_txt}")

        self.failed_rows: List[Dict[str, Any]] = []
        self.empty_parts: List[str] = []
        self.extra_summary: Dict[str, Any] = {}

    # ----------------------------------------------------------
    # Failure & diagnostic collection
    # ----------------------------------------------------------
    def add_failed(
        self,
        *,
        comp_name_long: str,
        comp_name_short: str,
        pid: str,
        reason: str,
        details: str = "",
        template_path: str = "",
        part_key_used: str = "",
        block_cases_count: Optional[int] = None,
    ):
        dbg("ADDING FAILED ENTRY:")
        dbg(f"  Component long : {comp_name_long}")
        dbg(f"  Component short: {comp_name_short}")
        dbg(f"  PID            : {pid}")
        dbg(f"  Reason         : {reason}")
        dbg(f"  Details        : {details}")
        dbg(f"  Template path  : {template_path}")
        dbg(f"  Cases count    : {block_cases_count}")
        dbg("  Callstack:")
        traceback.print_stack(limit=4)

        self.failed_rows.append(
            {
                "component_name_long": comp_name_long,
                "component_name_short": comp_name_short,
                "pid": pid,
                "reason": reason,
                "details": details,
                "template_path": template_path,
                "part_key_used": part_key_used,
                "glx_cases_count": block_cases_count if block_cases_count is not None else "",
            }
        )

    def add_empty_part(self, part: str):
        dbg(f"EMPTY GLX PART DETECTED: {part}")
        traceback.print_stack(limit=3)
        self.empty_parts.append(part)

    def add_summary_field(self, key: str, value: Any):
        dbg(f"SUMMARY FIELD: {key} = {value}")
        self.extra_summary[key] = value

    # ----------------------------------------------------------
    # Output Writers
    # ----------------------------------------------------------
    def write_failed_xlsx(self):
        banner("WRITE FAILED XLSX")

        out_path = self.failed_xlsx
        parent = out_path.parent
        parent.mkdir(parents=True, exist_ok=True)

        if not self.failed_rows:
            dbg("No failed rows → XLSX not written")
            return

        dbg(f"Writing failed rows to: {out_path}")
        dbg(f"Row count: {len(self.failed_rows)}")

        df = pd.DataFrame(self.failed_rows)
        df.to_excel(out_path, index=False)

        size = out_path.stat().st_size
        dbg(f"FAILED XLSX written (size={size} bytes)")

    def write_diagnostics_txt(self):
        banner("WRITE DIAGNOSTICS TEXT")

        out_path = self.diagnostics_txt
        parent = out_path.parent
        parent.mkdir(parents=True, exist_ok=True)

        dbg(f"Writing diagnostics to: {out_path}")

        with open(out_path, "w", encoding="utf-8") as f:
            if not self.empty_parts:
                dbg("No empty GLX parts → writing OK message")
                f.write("# All requested parts have some data in cases.\n")
            else:
                dbg(f"{len(self.empty_parts)} empty GLX parts → writing")
                f.write("# Parts with no GLX case data:\n")
                for p in self.empty_parts:
                    dbg(f" - Empty: {p}")
                    f.write(p + "\n")

        size = out_path.stat().st_size
        dbg(f"DIAGNOSTICS TXT written (size={size} bytes)")

    def write_summary_json(self):
        banner("WRITE SUMMARY JSON")

        out_path = self.summary_json
        parent = out_path.parent
        parent.mkdir(parents=True, exist_ok=True)

        dbg(f"Writing JSON: {out_path}")
        dbg(f"Contents: {self.extra_summary}")

        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(self.extra_summary, f, indent=2, ensure_ascii=False)

        size = out_path.stat().st_size
        dbg(f"SUMMARY JSON written (size={size} bytes)")

    # ----------------------------------------------------------
    # FINALIZATION
    # ----------------------------------------------------------
    def finalize(self):
        banner("SUMMARY FINALIZATION")

        dbg("Failed rows count : " + str(len(self.failed_rows)))
        dbg("Empty GLX parts   : " + str(len(self.empty_parts)))
        dbg("Summary fields    : " + str(self.extra_summary))

        try:
            self.write_failed_xlsx()
        except Exception as exc:
            dbg("ERROR writing FAILED XLSX!")
            traceback.print_exc()

        try:
            self.write_diagnostics_txt()
        except Exception as exc:
            dbg("ERROR writing DIAGNOSTICS TXT!")
            traceback.print_exc()

        try:
            self.write_summary_json()
        except Exception as exc:
            dbg("ERROR writing SUMMARY JSON!")
            traceback.print_exc()

        banner("SUMMARY WRITER COMPLETE")