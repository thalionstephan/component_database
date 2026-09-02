# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Any
from pathlib import Path
import csv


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

        time,value
        ...
    """

    base_dir = Path(base_dir)

    base_dir.mkdir(
        parents=True,
        exist_ok=True
    )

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
                            ["time", "value"]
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