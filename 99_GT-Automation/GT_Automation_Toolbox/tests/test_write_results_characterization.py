"""
Write Results — characterization tests (WP-0, layer 1).

These assert what the code does TODAY, including behaviour that is wrong, for the
findings that are still open (the CSV headers, the same-unit signal collision, the
time-series document, and the case-name overwrite that decision group A has not
settled). They pass now. When a fix lands, the matching test here fails: update or
delete it in the same change, and let the acceptance test in
test_write_results_acceptance.py (`xfail(strict=True)` until then) take over.
The tests for what WP-2 fixed (merge, header contract, unit literals, type O) were
removed with the fix; test_write_results_wp2.py holds their replacements.
Findings are numbered as in write_results/DECISIONS_AND_WORK_PACKAGES.md, section 5.

Nothing here opens a GLX file or a GT session; the extractor runs against the
fake result tree in glx_fakes.py.
"""
import csv
import importlib
from pathlib import Path

import openpyxl
import pytest

from glx_fakes import FakeGlxDoc, FakePart, dataset

DEGREE_C = "°C"        # the real unit text, written as an escape so the test
                            # does not depend on this file's own encoding


@pytest.fixture
def extractor(monkeypatch, tmp_path, fake_gtisoft):
    """The extractor module. It needs GTIHOME and a gtisoft module at import."""
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    return importlib.import_module(
        "write_results.Pipeline.Results_Extraction.glx_res_extractor")


# ----------------------------------------------------------------------
# I-2  valve and sensor populators call the header helper with one argument
# ----------------------------------------------------------------------

def _helpers_with_the_real_contract():
    """What template_populator.populate_templates_from_memory() hands out."""
    return {"map_horizontal_headers": lambda ws, labels, *, diag=False: {}}


# ----------------------------------------------------------------------
# I-3  the extractor's unit tables hold double-encoded literals
# ----------------------------------------------------------------------

class TestUnitTables:

    def test_a_plain_c_unit_is_classified_as_temperature(self, extractor):
        assert extractor._param_from_unit("C") == "temperature"

# ----------------------------------------------------------------------
# I-4  feedback components get no template
# ----------------------------------------------------------------------

def _template_dir_with_o(tmp_path):
    """A template folder holding an `O.xlsx` shaped like the real one."""
    folder = tmp_path / "templates"
    folder.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "GeneralInformation"
    wb.active["A1"] = "General Information"
    ws = wb.create_sheet("OperatingPoints")
    ws.append(["System state", "Operating point", "Pressure [barg]", f"Temperature [{DEGREE_C}]"])
    ws.append(["BoL", "100"])
    wb.save(folder / "O.xlsx")
    return folder


class TestFeedbackTemplates:

    @pytest.mark.parametrize("raw", ["OPV", "OBV", "OSV", "OCO"])
    def test_feedback_types_normalise_to_o(self, raw):
        from write_results.Pipeline.Results_Extraction.excel_io import normalize_type

        assert normalize_type(raw) == "O"

# ----------------------------------------------------------------------
# I-5  time series: document selection and CSV headers
# ----------------------------------------------------------------------

class TestTimeSeries:

    def test_every_export_mode_reads_the_bol_document(self, monkeypatch, tmp_path):
        import write_results.Pipeline.orchestrator as orch

        seen = []
        monkeypatch.setattr(orch, "_detect_sensors", lambda components: ["AS_AX_P_201"])
        monkeypatch.setattr(orch, "extract_sensor_timeseries",
                            lambda *, doc, sensor_names, case_mode: seen.append((case_mode, doc)) or {})
        monkeypatch.setattr(orch, "write_sensor_timeseries_csvs", lambda data, *, base_dir: None)
        monkeypatch.setattr(orch, "OUTPUT_TIME_SERIES", tmp_path)

        bol = object()
        for mode in ("all", "bol", "bol100", "eol", "eol100"):
            orch._run_timeseries_phase(bol, [], mode)

        assert [doc for _, doc in seen] == [bol] * 5

    def test_csv_header_carries_the_units(self, tmp_path):
        from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import (
            write_sensor_timeseries_csvs,
        )

        data = {"BoL_100": {"AS_AX_P_201": {"Pressure": {
            "x": [0.0, 1.0], "y": [1.0, 2.0], "x_unit": "s", "y_unit": "bar"}}}}

        write_sensor_timeseries_csvs(data, base_dir=tmp_path)

        written = next(Path(tmp_path).rglob("*.csv"))
        with written.open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert rows == [["time [s]", "value [bar]"], ["0.0", "1.0"], ["1.0", "2.0"]]

    def test_csv_header_is_bare_for_a_missing_or_empty_unit(self, tmp_path):
        from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import (
            write_sensor_timeseries_csvs,
        )

        data = {"BoL_100": {"S": {"NoY": {"x": [0.0], "y": [5.0], "x_unit": "s"},
                                  "NoX": {"x": [0.0], "y": [5.0], "y_unit": ""}}}}

        write_sensor_timeseries_csvs(data, base_dir=tmp_path)

        heads = {}
        for p in Path(tmp_path).rglob("*.csv"):
            with p.open(newline="", encoding="utf-8") as f:
                heads[p.stem] = next(csv.reader(f))
        assert heads == {"S_NoY": ["time [s]", "value"], "S_NoX": ["time", "value"]}


# ----------------------------------------------------------------------
# I-6  two signals with the same unit and position share one key
# ----------------------------------------------------------------------

class TestSignalCollision:

    def _extract(self, extractor, datasets):
        doc = FakeGlxDoc(["BoL_100"], [FakePart("Res-P1", datasets)])
        result = extractor.extract_res_results(doc=doc, parts=["Res-P1"])
        return result["data"]["Res-P1"]["cases"]["BoL_100"][""]

    def test_the_first_bar_signal_keeps_the_quantity_key_and_the_next_is_kept_too(self, extractor):
        """Was: only the first bar signal survived (I-6). Now the later distinct signal is
        stored under its own label (I-6 / I-19)."""
        pmap = self._extract(extractor, [
            dataset("Pressure_bar", [1], [2.0]),
            dataset("PressureDrop_bar", [1], [0.3]),
        ])

        assert list(pmap) == ["pressure", "PressureDrop_bar"]
        assert pmap["pressure"]["signal"] == "Pressure_bar"
        assert pmap["pressure"]["value"] == 2.0
        assert pmap["PressureDrop_bar"]["value"] == 0.3

    def test_the_dataset_order_decides_which_one_survives(self, extractor):
        pmap = self._extract(extractor, [
            dataset("PressureDrop_bar", [1], [0.3]),
            dataset("Pressure_bar", [1], [2.0]),
        ])

        assert pmap["pressure"]["signal"] == "PressureDrop_bar"
        assert pmap["pressure"]["value"] == 0.3
