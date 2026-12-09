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
def _safe_print(text: str) -> None:
    """print() that never raises on text the stdout encoding cannot represent
    (e.g. an arrow on a cp1252 stream): unencodable characters are replaced."""
    try:
        print(text)
    except UnicodeEncodeError:
        import sys
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"))


def dbg(msg: str):
    _safe_print(f"[SUMMARY] {msg}")


def banner(msg: str):
    _safe_print("\n" + "=" * 65)
    _safe_print(f"[SUMMARY] {msg}")
    _safe_print("=" * 65 + "\n")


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

        # Files THIS run wrote successfully. A path that merely exists on disk may
        # be a previous run's file, so existence is never used to say it was produced.
        self.produced: Dict[str, str] = {}

        self.failed_rows: List[Dict[str, Any]] = []
        self.empty_parts: List[str] = []
        self.extra_summary: Dict[str, Any] = {}
        # [{"file","sensor","reason","detail"}]; shown as its own section in the
        # diagnostics file and counted in the summary JSON.
        self.missing_sensors: List[Dict[str, Any]] = []
        # [{"component","case","value"}]: every pressure drop below zero that was written
        # (D-RF-3). The value is written as the model delivered it; this is the list that
        # says so. Own heading in the diagnostics file, counted in the summary JSON.
        self.negative_pressure_drops: List[Dict[str, Any]] = []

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

    def add_negative_pressure_drops(self, issues) -> None:
        """Take the `(component, "negdp|<case>|<value>")` entries out of the population issues
        (`sheet_helpers.report_negative_drop` makes them) and keep them as
        `negative_pressure_drops`. Any other entry is left to the caller. Repeats are kept
        once."""
        seen = {(d["component"], d["case"], d["value"]) for d in self.negative_pressure_drops}
        for component, reason in issues or ():
            kind, _, rest = str(reason).partition("|")
            if kind != "negdp":
                continue
            case, _, value = rest.rpartition("|")
            try:
                number = float(value)
            except ValueError:
                continue
            key = (component, case, number)
            if key in seen:
                continue
            seen.add(key)
            self.negative_pressure_drops.append(
                {"component": component, "case": case, "value": number})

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
            # A clean run must not leave the previous run's failures to be read as
            # current. If the old file cannot be removed that is an error, and
            # finalize() reports it.
            self.produced.pop("failed_xlsx", None)
            if out_path.exists():
                dbg("No failed rows → removing the previous run's failure report")
                out_path.unlink()
            else:
                dbg("No failed rows → XLSX not written")
            return

        dbg(f"Writing failed rows to: {out_path}")
        dbg(f"Row count: {len(self.failed_rows)}")

        self.produced.pop("failed_xlsx", None)
        df = pd.DataFrame(self.failed_rows)
        df.to_excel(out_path, index=False)
        self.produced["failed_xlsx"] = str(out_path)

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
            if self.missing_sensors:
                f.write(f"\n# Missing sensors ({len(self.missing_sensors)}):\n")
                for m in self.missing_sensors:
                    f.write(f"{m.get('sensor','')} [{m.get('file','')}] "
                            f"{m.get('reason','')}: {m.get('detail','')}\n")
            if self.negative_pressure_drops:
                f.write(f"\n# Negative pressure drops ({len(self.negative_pressure_drops)}):\n")
                for d in self.negative_pressure_drops:
                    f.write(f"{d.get('component','')} {d.get('case','')}: {d.get('value')} bar\n")

        size = out_path.stat().st_size
        dbg(f"DIAGNOSTICS TXT written (size={size} bytes)")

    def write_summary_json(self):
        banner("WRITE SUMMARY JSON")

        out_path = self.summary_json
        parent = out_path.parent
        parent.mkdir(parents=True, exist_ok=True)

        if self.missing_sensors:
            self.extra_summary["missing_sensors"] = list(self.missing_sensors)
            self.extra_summary["missing_sensors_count"] = len(self.missing_sensors)
        if self.negative_pressure_drops:
            self.extra_summary["negative_pressure_drops"] = list(self.negative_pressure_drops)
            self.extra_summary["negative_pressure_drops_count"] = len(self.negative_pressure_drops)

        dbg(f"Writing JSON: {out_path}")
        dbg(f"Contents: {self.extra_summary}")

        self.produced.pop("summary_json", None)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(self.extra_summary, f, indent=2, ensure_ascii=False)
        self.produced["summary_json"] = str(out_path)

        size = out_path.stat().st_size
        dbg(f"SUMMARY JSON written (size={size} bytes)")

    # ----------------------------------------------------------
    # FINALIZATION
    # ----------------------------------------------------------
    def write_reports(self):
        """Write the failure report and the diagnostics file. Returns the errors
        that occurred (empty when both were written); one failing does not stop
        the other."""
        errors = []
        for label, write in (("failure report", self.write_failed_xlsx),
                             ("diagnostics", self.write_diagnostics_txt)):
            try:
                write()
            except Exception as exc:
                dbg(f"ERROR writing {label}!")
                traceback.print_exc()
                errors.append(f"{label} could not be written: {type(exc).__name__}: {exc}")
        return errors

    def write_summary(self):
        """Write the summary file. Returns an error message, or None."""
        try:
            self.write_summary_json()
        except Exception as exc:
            dbg("ERROR writing SUMMARY JSON!")
            traceback.print_exc()
            return f"summary could not be written: {type(exc).__name__}: {exc}"
        return None

    def finalize(self):
        """Write all three files and return the errors (empty when all were
        written). The summary file records the problems with the files before it."""
        banner("SUMMARY FINALIZATION")

        dbg("Failed rows count : " + str(len(self.failed_rows)))
        dbg("Empty GLX parts   : " + str(len(self.empty_parts)))
        dbg("Summary fields    : " + str(self.extra_summary))

        errors = self.write_reports()
        if errors:
            self.extra_summary["write_errors"] = list(errors)

        summary_error = self.write_summary()
        if summary_error:
            errors.append(summary_error)

        return errors
