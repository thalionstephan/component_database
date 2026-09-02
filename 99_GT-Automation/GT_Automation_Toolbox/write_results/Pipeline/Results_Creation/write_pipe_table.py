import sys
import os
from pathlib import Path
from datetime import datetime
import pandas as pd

from toolbox import excel_cache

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
    df_pipe = excel_cache.read_sheet(source_excel, 0)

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

    filled_file = out_dir / (source_excel.stem + "_filled.xlsx")
    df_pipe.to_excel(filled_file, index=False)

    print("✅ Pipe List filled:", filled_file)

    return out_file