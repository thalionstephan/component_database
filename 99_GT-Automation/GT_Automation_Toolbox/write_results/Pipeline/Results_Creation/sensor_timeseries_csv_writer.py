# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Any
from pathlib import Path
import csv
from dataclasses import dataclass, field
from typing import List


def sanitize_filename(text: str) -> str:
    """
    Removes/replaces characters that are invalid
    in Windows file names.
    """

    text = str(text)

    replacements = {
        "/": "_",
        "\\": "_",
        ":": "_",
        "*": "_",
        "?": "_",
        "\"": "_",
        "<": "_",
        ">": "_",
        "|": "_",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    return text.strip()


def header_label(name: str, unit: Any) -> str:
    """`name [unit]`; the bare name when the unit is missing or empty."""
    unit = "" if unit is None else str(unit).strip()
    return f"{name} [{unit}]" if unit else name


@dataclass
class ExportOutcome:
    """What the export actually did, file by file.

    written  files that were opened and fully written
    skipped  series with no time or no value data, which the export leaves out
    failed   one message per file that could not be written
    """
    written: int = 0
    skipped: int = 0
    failed: List[str] = field(default_factory=list)


def write_sensor_timeseries_csvs(
    timeseries_data: Dict[str, Any],
    *,
    base_dir: Path
):
    """
    Writes CSV files:

    base_dir/
        CaseName/
            Sensor_Signal.csv

    CSV content:

        time [<x_unit>],value [<y_unit>]
        (a missing or empty unit leaves the bare `time` / `value`)
        ...
    """

    base_dir = Path(base_dir)

    base_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    skipped = 0
    failures = []
    total_files = 0
    total_failed = 0

    print("\n========================================")
    print("[TS-CSV] START CSV EXPORT")
    print("========================================")

    print(
        f"[TS-CSV] Output directory: {base_dir}"
    )

    for case_name, sensors in timeseries_data.items():

        safe_case_name = sanitize_filename(
            case_name
        )

        case_dir = (
            base_dir
            / safe_case_name
        )

        case_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        print(
            f"[TS-CSV] Writing case: "
            f"{case_name}"
        )

        for sensor, signals in sensors.items():

            safe_sensor = sanitize_filename(
                sensor
            )

            for signal_name, data in signals.items():

                x_vals = data.get("x", [])
                y_vals = data.get("y", [])

                if not x_vals or not y_vals:
                    skipped += 1
                    continue

                safe_signal = sanitize_filename(
                    signal_name
                )

                filename = (
                    f"{safe_sensor}_"
                    f"{safe_signal}.csv"
                )

                filepath = (
                    case_dir
                    / filename
                )

                try:

                    with filepath.open(
                        "w",
                        newline="",
                        encoding="utf-8"
                    ) as f:

                        writer = csv.writer(f)

                        writer.writerow(
                            [
                                header_label("time", data.get("x_unit")),
                                header_label("value", data.get("y_unit")),
                            ]
                        )

                        for x, y in zip(
                            x_vals,
                            y_vals
                        ):
                            writer.writerow(
                                [x, y]
                            )

                    total_files += 1

                except Exception as e:

                    total_failed += 1
                    failures.append(f"{case_name}/{filename}: {type(e).__name__}: {e}")

                    print(
                        f"[TS-CSV] Failed: "
                        f"{filename} "
                        f"→ {e}"
                    )

        print(
            f"[TS-CSV] Case complete: "
            f"{case_name}"
        )

    print("\n========================================")
    print("[TS-CSV] EXPORT COMPLETE")
    print("========================================")

    print(
        f"[TS-CSV] Files written: "
        f"{total_files}"
    )

    print(
        f"[TS-CSV] Files failed: "
        f"{total_failed}"
    )

    return ExportOutcome(written=total_files, skipped=skipped, failed=failures)