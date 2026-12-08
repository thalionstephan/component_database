import sys
import os
from pathlib import Path
from datetime import datetime
import pandas as pd

from toolbox import excel_cache

# Columns of the pipe list that the fill writes: DN, diameter and the six results.
FILLED_COLUMNS = (4, 5, 11, 12, 13, 14, 15, 16)


def filled_path(out_dir, source_excel):
    """Where write_pipe_table() saves the filled copy of the pipe list."""
    return Path(out_dir) / (Path(source_excel).stem + "_filled.xlsx")


def confirm_filled_rows(filled_file, pipe_names):
    """
    The pipes that actually have a populated row in the SAVED filled pipe list.

    Reopens the file from disk and applies the same row-to-pipe matching the
    fill uses (first pipe whose name the row starts with), so a pipe counts as
    written only if a row was matched to it and holds a value in one of the
    filled columns. Having extracted values for a pipe is not enough: no row may
    match it, and a matched row may have received nothing. The matching rule is
    the fill's own, not a decision about pipe identity.
    """
    saved = pd.read_excel(filled_file, header=0)
    names = {str(p).upper().strip(): p for p in pipe_names}
    confirmed = set()

    for i in range(len(saved)):
        row_name = str(saved.iloc[i, 0]).upper().strip()
        for key, original in names.items():
            if row_name.startswith(key):
                if any(pd.notna(saved.iloc[i, c]) and str(saved.iloc[i, c]).strip() != ""
                       for c in FILLED_COLUMNS if c < saved.shape[1]):
                    confirmed.add(original)
                break

    return confirmed


def write_pipe_table(pipes, out_dir, source_excel):

    out_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------
    # NEW TABLE
    # ---------------------------
    rows = []

    for name, d in pipes.items():

        rows.append([
            name,
            "",
            "",
            "",
            d.get("DN"),
            d.get("Diameter"),
            "",
            "",
            "",
            "",
            "",
            d.get("Temperature BoL"),
            d.get("Pressure BoL"),
            d.get("Massflow BoL"),
            d.get("Max Temperature"),
            d.get("Max Pressure"),
            d.get("Max Massflow"),
        ])

    headers = [
        "Name","","","",
        "DN","Diameter","","","","","",
        "Temperature BoL",
        "Pressure BoL",
        "Massflow BoL",
        "Max Temperature",
        "Max Pressure",
        "Max Massflow"
    ]

    df = pd.DataFrame(rows, columns=headers)

    out_file = out_dir / f"{datetime.now():%y%m%d}_Pipe_Table.xlsx"
    df.to_excel(out_file, index=False)

    print("Pipe Table written:", out_file)

    # ---------------------------
    # FILL EXISTING FILE
    # ---------------------------
    # sheet_name=0 / header=0 / inferred engine — matches the original defaults.
    # object dtype: pandas 3 infers `str` (or float64 for an empty column) and then
    # rejects the numbers/text written below; object keeps each value as it is, so
    # numbers stay numbers in the saved workbook.
    df_pipe = excel_cache.read_sheet(source_excel, 0).astype(object)

    def norm(x):
        return str(x).upper().strip()

    pipes_n = {norm(k): v for k, v in pipes.items()}

    for i in range(len(df_pipe)):

        name = norm(df_pipe.iloc[i, 0])

        for p in pipes_n:
            if name.startswith(p):

                d = pipes_n[p]

                df_pipe.iloc[i, 4] = d.get("DN")
                df_pipe.iloc[i, 5] = d.get("Diameter")

                df_pipe.iloc[i, 11] = d.get("Temperature BoL")
                df_pipe.iloc[i, 12] = d.get("Pressure BoL")
                df_pipe.iloc[i, 13] = d.get("Massflow BoL")

                df_pipe.iloc[i, 14] = d.get("Max Temperature")
                df_pipe.iloc[i, 15] = d.get("Max Pressure")
                df_pipe.iloc[i, 16] = d.get("Max Massflow")

                break

    filled_file = filled_path(out_dir, source_excel)
    df_pipe.to_excel(filled_file, index=False)

    print("✅ Pipe List filled:", filled_file)

    return out_file