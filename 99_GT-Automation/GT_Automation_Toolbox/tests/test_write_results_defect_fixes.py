"""Regression tests: pandas 3 pipe-list fill, cp1252 diagnostics, `_summarise` wording."""
import io
import sys

import pandas as pd


def test_pipe_fill_writes_numbers_into_text_typed_columns(tmp_path):
    from write_results.Pipeline.Results_Creation.write_pipe_table import (
        filled_path, write_pipe_table,
    )

    # Target columns hold text (or nothing), so pandas 3 infers str dtype for them.
    frame = pd.DataFrame({f"c{i}": ["txt", "txt"] for i in range(23)})
    frame["c0"] = ["AX201 (1)", "AX210 (2)"]
    frame["c11"] = ["", ""]
    source = tmp_path / "PipeList.xlsx"
    frame.to_excel(source, index=False)
    out_dir = tmp_path / "out"

    pipes = {"AX201": {"DN": 125, "Diameter": 133.0, "Temperature BoL": 20.5,
                       "Pressure BoL": 3.0, "Massflow BoL": 0.1,
                       "Max Temperature": 80.0, "Max Pressure": 5.0, "Max Massflow": 0.2}}
    write_pipe_table(pipes=pipes, out_dir=out_dir, source_excel=source)

    from openpyxl import load_workbook
    ws = load_workbook(filled_path(out_dir, source)).active
    row = [c.value for c in ws[2]]
    assert row[4] == 125 and isinstance(row[4], int)
    assert row[5] == 133.0 and row[11] == 20.5 and row[16] == 0.2
    assert ws["E3"].value == "txt"          # unmatched row untouched


def test_summary_writer_diagnostics_survive_a_cp1252_stream(monkeypatch):
    from write_results.Pipeline.Results_Creation import summary_writer

    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)

    summary_writer.dbg("No failed rows \u2192 XLSX not written")
    summary_writer.banner("done \u2192 ok")
    stream.flush()

    out = raw.getvalue().decode("cp1252")
    assert "No failed rows ? XLSX not written" in out
    assert "done ? ok" in out


def test_missing_sensor_overflow_line_is_not_prefixed_with_sensor_text():
    from write_results.Pipeline.orchestrator import _summarise

    messages = _summarise([f"no time series data for sensor S{i}" for i in range(7)])
    assert messages[-1] == "... and 2 more"
    assert all(m.startswith("no time series data for sensor S") for m in messages[:-1])
