"""
Write Results — acceptance tests (WP-0, layer 2).

Each test states the DESIRED behaviour and is `xfail(strict=True)` until the
work package named in its reason fixes it. Strict means that when the fix
lands the test XPASSes, which fails the run, and the marker must be removed in
that change.

They assert only what is already decided. Where the desired shape depends on a
pending decision (register groups A to E) there is no test here:
  * I-5 time-series document selection: the fix needs a new argument on
    `_run_timeseries_phase`, which is a WP-6 design point, so none is invented.
Findings are numbered as in write_results/DECISIONS_AND_WORK_PACKAGES.md.
"""
import csv
import importlib
from pathlib import Path

import pytest

from glx_fakes import FakeGlxDoc, FakePart, dataset
from test_write_results_characterization import (
    DEGREE_C, _helpers_with_the_real_contract, _template_dir_with_o,
)


@pytest.fixture
def extractor(monkeypatch, tmp_path, fake_gtisoft):
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    return importlib.import_module(
        "write_results.Pipeline.Results_Extraction.glx_res_extractor")


def pending(work_package, why):
    return pytest.mark.xfail(strict=True, reason=f"{work_package}: {why}")


@pending("WP-6", "I-5: CSV headers carry no units")
def test_csv_header_names_the_time_and_value_units(tmp_path):
    from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import (
        write_sensor_timeseries_csvs,
    )

    data = {"BoL_100": {"AS_AX_P_201": {"Pressure": {
        "x": [0.0, 1.0], "y": [1.0, 2.0], "x_unit": "s", "y_unit": "bar"}}}}

    write_sensor_timeseries_csvs(data, base_dir=tmp_path)

    written = next(Path(tmp_path).rglob("*.csv"))
    with written.open(newline="", encoding="utf-8") as f:
        header = " ".join(next(csv.reader(f)))
    # Format-agnostic: the layout of the header is a WP-6 decision.
    assert "s" in header.replace("time", "").replace("value", "")
    assert "bar" in header


@pending("WP-4", "I-6: the second signal with the same unit and position is dropped")
def test_pressure_and_pressure_drop_are_both_kept(extractor):
    doc = FakeGlxDoc(["BoL_100"], [FakePart("Res-P1", [
        dataset("Pressure_bar", [1], [2.0]),
        dataset("PressureDrop_bar", [1], [0.3]),
    ])])

    pmap = extractor.extract_res_results(doc=doc, parts=["Res-P1"])[
        "data"]["Res-P1"]["cases"]["BoL_100"][""]

    assert {entry["signal"] for entry in pmap.values()} == {"Pressure_bar", "PressureDrop_bar"}


# ----------------------------------------------------------------------
# WP-5: the pipe-list fill and pandas 3
# ----------------------------------------------------------------------

@pytest.mark.xfail(strict=True, raises=TypeError,
                   reason="WP-5: pandas 3 rejects text assigned into an all-empty column")
def test_the_pipe_fill_handles_a_nominal_diameter_column_with_no_text_yet(tmp_path):
    """
    Focused reproducer. write_pipe_table() assigns the DN text into column 4 of the
    pipe list. When that column holds no text yet, pandas reads it as float64 and pandas
    3 refuses the assignment: TypeError: Invalid value DN40 for dtype float64.

    The real pipe list does not trigger it today because its nominal-diameter column
    is already populated (checked with write_results/tools/evidence_checks.py), so this
    is a robustness gap and not a current failure. The desired behaviour is that the
    fill writes the DN text anyway.
    """
    import pandas as pd

    from write_results.Pipeline.Results_Creation.write_pipe_table import (
        confirm_filled_rows, filled_path, write_pipe_table,
    )

    frame = pd.DataFrame({f"c{i}": [None, None] for i in range(23)})
    frame["c0"] = ["AX201 (1)", "AX210 (2)"]            # column c4 stays empty
    source = tmp_path / "PipeList.xlsx"
    frame.to_excel(source, index=False)
    out_dir = tmp_path / "out"

    write_pipe_table(pipes={"AX201": {"DN": "DN40", "Diameter": 42.0}},
                     out_dir=out_dir, source_excel=source)

    assert confirm_filled_rows(filled_path(out_dir, source), ["AX201"]) == {"AX201"}
