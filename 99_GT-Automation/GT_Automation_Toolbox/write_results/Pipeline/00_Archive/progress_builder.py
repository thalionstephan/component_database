# progress_builder.py
# -----------------------------------------------------------
# Builds "progress_calculation.xlsx" with:
# - Sheet 1: progress table
# - Sheet 2: evaluation + pie charts
# -----------------------------------------------------------

import pandas as pd
from pathlib import Path
from openpyxl import Workbook
from openpyxl.chart import PieChart, Reference
from openpyxl.utils.dataframe import dataframe_to_rows


def build_progress_excel(components, written_paths, TYPE_MAP, out_dir: Path):
    """
    Creates an Excel file summarizing:
      - Progress of generated component templates
      - Chart-based evaluation of specification status

    Parameters:
        components      List[Component] from excel_io.read_components_from_excel
        written_paths   List[Path] of successfully generated template XLSX files
        TYPE_MAP        Dict[str,str] — conversion table from main.py
        out_dir         Path where the output Excel file will be stored
    """

    out_dir.mkdir(parents=True, exist_ok=True)
    out_xlsx = out_dir / "progress_calculation.xlsx"

    # -----------------------------------------
    # 1) Build DataFrame for progress sheet
    # -----------------------------------------
    rows = []
    written_stems = {p.stem for p in written_paths}   # long component names without .xlsx

    for c in components:
        short = c.extra.get("name_short")
        longname = c.name

        raw_type = (c.extra.get("raw_type") or "").upper()
        type_full = TYPE_MAP.get(raw_type, raw_type)

        status = "specified" if longname in written_stems else "not specified"

        rows.append([short, type_full, status])

    df = pd.DataFrame(rows, columns=["Component short", "Type", "Status"])

    # -----------------------------------------
    # 2) Write progress sheet
    # -----------------------------------------
    wb = Workbook()
    ws_progress = wb.active
    ws_progress.title = "progress"

    for r in dataframe_to_rows(df, index=False, header=True):
        ws_progress.append(r)

    # -----------------------------------------
    # 3) Evaluation sheet
    # -----------------------------------------
    ws_eval = wb.create_sheet("evaluation")

    # ----- overall summary -----
    total_spec = (df["Status"] == "specified").sum()
    total_unspec = (df["Status"] == "not specified").sum()

    ws_eval.append(["Overall", "Count"])
    ws_eval.append(["specified", total_spec])
    ws_eval.append(["not specified", total_unspec])

    chart = PieChart()
    labels = Reference(ws_eval, min_col=1, min_row=2, max_row=3)
    data = Reference(ws_eval, min_col=2, min_row=2, max_row=3)
    chart.add_data(data, titles_from_data=False)
    chart.set_categories(labels)
    chart.title = "Overall Specification Status"
    ws_eval.add_chart(chart, "E2")

    # -----------------------------------------
    # 4) Per-type pie charts
    # -----------------------------------------
    start_row = 6

    for comp_type in sorted(df["Type"].unique()):
        df_type = df[df["Type"] == comp_type]

        spec = (df_type["Status"] == "specified").sum()
        unspec = (df_type["Status"] == "not specified").sum()

        ws_eval.append([])
        ws_eval.append([f"{comp_type}", "Count"])
        ws_eval.append(["specified", spec])
        ws_eval.append(["not specified", unspec])

        # Determine where the data was just written
        r0 = ws_eval.max_row - 1  # "specified"
        r1 = ws_eval.max_row      # "not specified"

        c = PieChart()
        labels = Reference(ws_eval, min_col=1, min_row=r0, max_row=r1)
        data = Reference(ws_eval, min_col=2, min_row=r0, max_row=r1)
        c.add_data(data, titles_from_data=False)
        c.set_categories(labels)
        c.title = f"{comp_type} Status"

        # Place chart right of the data block
        ws_eval.add_chart(c, f"E{r0}")

    # Save
    wb.save(str(out_xlsx))
    print(f"[progress_builder] Created: {out_xlsx}")