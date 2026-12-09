# -*- coding: utf-8 -*-
"""
WP-R4: one unit table and spelling, one converter, one DN table (toolbox/units.py,
toolbox/gt_units.py). The old import paths stay valid.
"""
import math

import pytest

from toolbox import gt_units, units

DEGC = "\u00b0C"

# The four former GT unit-id tables, as they were before WP-R4 (id -> text).
OLD_GLX_DB = {
    0: "", 3: "mm", 7: "m^2", 17: "L", 19: "kg", 20: "g", 23: "Pa", 25: "bar",
    32: "K", 34: DEGC, 41: "m/s", 66: "kg/m^3", 70: "m^3/h", 74: "L/s",
    79: "kg/s", 80: "g/s", 81: "kg/h", 90: "Delta K", 102: "W", 104: "kW",
    130: "J/kg-K", 144: "kg/m-s", 150: "J/kg", 154: "W/(m-K)",
    161: "W/(m^2-K)", 264: "%", 265: "fraction", 295: "kJ",
}
OLD_SENSOR_TOPOLOGY = {
    "25": "bar", "32": "K", "79": "kg/s", "264": "%", "265": "fraction",
    "104": "kW", "102": "W", "130": "J/kg-K", "74": "L/s",
}


class TestGtUnitTable:
    def test_every_old_glx_db_id_gives_the_same_name(self):
        for uid, name in OLD_GLX_DB.items():
            assert gt_units.unit_name(uid) == name
            assert gt_units.unit_name(str(uid)) == name

    def test_every_old_sensor_topology_id_gives_the_same_name(self):
        for uid, name in OLD_SENSOR_TOPOLOGY.items():
            assert gt_units.unit_name(uid) == name

    def test_the_two_old_tables_never_disagreed(self):
        for uid, name in OLD_SENSOR_TOPOLOGY.items():
            assert OLD_GLX_DB[int(uid)] == name

    def test_temperature_is_one_spelling(self):
        assert gt_units.unit_name(34) == DEGC == gt_units.unit_text(34)
        assert "degC" not in gt_units.UNIT_NAMES.values()

    def test_unknown_and_non_numeric_ids_keep_their_text(self):
        assert gt_units.unit_name(9999) == "9999"
        assert gt_units.unit_name("bogus") == "bogus"
        assert gt_units.unit_name(None) == "None"

    def test_viewer_text_falls_back_to_gts_table(self):
        assert gt_units.unit_text(139) == "RPM"
        assert gt_units.unit_category(139) == "ANGULAR VELOCITY"
        assert gt_units.unit_text(99999) == "99999" and gt_units.unit_category(None) == ""

    def test_the_pipeline_table_is_a_subset_of_ids_gt_knows(self):
        assert set(gt_units.UNIT_NAMES) <= set(gt_units.UNITS)

    def test_old_names_are_the_same_objects(self):
        from toolbox import glx_db
        from write_results.Pipeline.Results_Extraction import glx_sqlite
        from model_viewer.core import gt_units as old_mv, results
        assert glx_db.UNIT_NAMES is gt_units.UNIT_NAMES
        assert glx_sqlite.UNIT_NAMES is gt_units.UNIT_NAMES
        assert glx_db.unit_name is gt_units.unit_name and glx_sqlite.unit_name is gt_units.unit_name
        assert old_mv.UNITS is gt_units.UNITS
        assert results.unit_text is gt_units.unit_text and results.unit_category is gt_units.unit_category

    def test_visualization_default_for_temperature_is_degc_sign(self):
        from visualization.core import gt_source
        assert gt_source._DEFAULT_UNIT["T"] == DEGC

    def test_sensor_topology_names_come_from_the_one_table(self):
        from write_results.Pipeline.Results_Extraction import sensor_topology as st
        assert st.unit_name("34") == DEGC and st.unit_name("999") == "999"


class TestCanonical:
    @pytest.mark.parametrize("text, key", [
        ("C", "degC"), (DEGC, "degC"), ("degC", "degC"), (" DEGC ", "degC"), ("K", "K"),
        ("m^3/h", "m3/h"), ("m\u00b3/h", "m3/h"), ("kg/m^3", "kg/m3"), ("Mole Fraction", "fraction"),
        ("J/kg-K", "J/(kgK)"), ("bara", "bara"), ("nonsense", None), (None, None), ("", None),
    ])
    def test_spellings(self, text, key):
        assert units.canonical(text) == key

    def test_old_import_path(self):
        from write_results.Pipeline.Population import units as old
        assert old.canonical is units.canonical and old._CANONICAL is units._CANONICAL

    def test_header_units_are_still_matched_loosely(self):
        from write_results.Pipeline.Population import sheet_helpers
        keys = {sheet_helpers.header_key(h) for h in
                ("Temperature outlet [degC]", "Temperature outlet [" + DEGC + "]", "Temperature outlet [C]")}
        assert len(keys) == 1


class TestConversions:
    @pytest.mark.parametrize("unit, factor", [
        ("L/s", 3.6), ("l/s", 3.6), ("L/min", 0.06), ("l/min", 0.06), ("L/h", 0.001), ("l/h", 0.001),
        ("m^3/s", 3600.0), ("m\u00b3/s", 3600.0), ("m^3/h", 1.0), ("m\u00b3/h", 1.0),
    ])
    @pytest.mark.parametrize("value", [0.0, 1.0, 12.5, 1000.0])
    def test_flow(self, unit, factor, value):
        assert units.convert_flow_to_m3h(value, unit) == pytest.approx(value * factor)

    @pytest.mark.parametrize("unit, factor", [("mbar", 1e-3), ("bar", 1.0), ("Pa", 1e-5)])
    @pytest.mark.parametrize("value", [0.0, 1.0, 250.0, 101325.0])
    def test_pressure(self, unit, factor, value):
        assert units.convert_pressure_to_bar(value, unit) == pytest.approx(value * factor)

    def test_unknown_units_give_none_and_a_message(self, capsys):
        assert units.convert_flow_to_m3h(1.0, "gal/min") is None
        assert units.convert_pressure_to_bar(1.0, "psi") is None
        out = capsys.readouterr().out
        assert "Unknown flow unit: gal/min" in out and "Unknown pressure unit: psi" in out

    def test_old_import_paths(self, ccc):
        assert ccc.convert_flow_to_m3h is units.convert_flow_to_m3h
        assert ccc.convert_pressure_to_bar is units.convert_pressure_to_bar
        assert ccc.convert_dn_to_mm is units.convert_dn_to_mm
        assert ccc.DN_TO_MM is units.DN_TO_MM and ccc.OD_TO_MM is units.OD_TO_MM

    @pytest.mark.parametrize("raw, mm", [
        ("DN15", 17.3), ("DN 20", 22.3), ("DN-25", 28.5), ("DN20.0", 22.3), ("DN8", 8.0),
        ("OD6", 3.0), ("OD 12", 8.0), ("G1/2", 17.3), ("G 3/4", 22.3), ("G 1 1/2", 43.1),
        ("G 3/4 G3/4", 22.3), ("12,5", 12.5), (7, 7.0), (None, None), ("", None),
        ("G3/8 G1/2", None), ("DN20/DN25", None), ("OD35", None), ("rubbish", None),
    ])
    def test_port_size_cells(self, raw, mm, capsys):
        assert units.convert_dn_to_mm(raw) == mm


class TestDnTable:
    def test_inner_diameter_of_dn32_maps_to_dn32(self):
        assert units.DN_TO_MM["DN32"] == 37.2
        assert units.map_dn(37.2) == 32

    @pytest.mark.parametrize("d_mm, dn", [
        (17.3, 15), (22.3, 20), (28.5, 25), (37.2, 32), (43.1, 40), (54.5, 50),
        (70.3, 65), (82.5, 80), (107.1, 100), (131.7, 125), (159.3, 150), (206.5, 200),
    ])
    def test_every_inner_diameter_maps_to_its_own_dn(self, d_mm, dn):
        assert units.map_dn(d_mm) == dn

    def test_every_pipe_table_size_maps_to_itself(self):
        for dn in units.PIPE_TABLE_DNS:
            assert units.map_dn(units.DN_TO_MM["DN%d" % dn]) == dn

    def test_every_library_size_is_a_candidate(self):
        # Q-RF-1 (owner 2026-12-08): all DN of DN_TO_MM, including the small and large ones.
        assert units.PIPE_TABLE_DNS == (2, 6, 10, 15, 20, 25, 32, 40, 50, 65, 80, 100,
                                        125, 150, 175, 200, 250, 300)
        assert units.map_dn(8.0) == 6            # 8 mm: DN6 (6) is nearer than DN10 (13.6)
        assert units.map_dn(2.0) == 2
        assert units.map_dn(182.9) == 175 and units.map_dn(309.7) == 300

    def test_nearest_not_nearest_larger(self):
        # between DN32 (37.2) and DN40 (43.1): the midpoint is 40.15
        assert units.map_dn(40.0) == 32
        assert units.map_dn(40.3) == 40
        assert units.map_dn(38.0) == 32          # a "nearest not smaller" rule would give 40

    def test_a_tie_goes_to_the_smaller_dn(self, monkeypatch):
        monkeypatch.setattr(units, "PIPE_TABLE_DNS", (15, 20))
        monkeypatch.setattr(units, "DN_TO_MM", {"DN15": 10.0, "DN20": 20.0})
        assert units.map_dn(15.0) == 15

    def test_beyond_the_ends(self):
        assert units.map_dn(0.0) == 2
        assert units.map_dn(1000.0) == 300
        assert units.map_dn(-5) == 2

    def test_none_gives_none(self):
        assert units.map_dn(None) is None

    def test_both_extractors_use_the_one_function(self):
        from write_results.Pipeline.Results_Extraction import sqlite_pipe_extractor as sp
        assert sp.map_dn is units.map_dn
        assert sp.map_dn(37.2) == 32 and sp.map_dn(131.7) == 125

    def test_the_gt_free_extractor_file_has_no_second_table(self):
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / "write_results" / "Pipeline" / "Results_Extraction"
        for name in ("glx_res_pipe_extractor.py", "sqlite_pipe_extractor.py"):
            text = (path / name).read_text(encoding="utf-8-sig")
            assert "dn_table" not in text and "17.3" not in text
