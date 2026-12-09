# -*- coding: utf-8 -*-
"""The shared result interpreter: signal identity (I-6/I-19), species buckets (I-20),
fluid information and the unchanged result for a case without collisions."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from write_results.Pipeline.Population.template_populator import format_mixture_str  # noqa: E402
from write_results.Pipeline.Results_Extraction import result_interpreter as ri       # noqa: E402
from write_results.Pipeline.Results_Extraction import sqlite_res_extractor as sx     # noqa: E402

CASE = "BoL_100"


def block(entries, **kw):
    return ri.build_block("Res-P", "P", entries, source_file=None, resolved_via="top_level", **kw)


def pmap(entries, position=""):
    return block(entries)["cases"][CASE][position]


def test_pressure_and_pressure_drop_are_both_kept():
    m = pmap([("Pressure_bar", "bar", {CASE: 2.0}), ("PressureDrop_bar", "bar", {CASE: 0.3})])
    assert list(m) == ["pressure", "PressureDrop_bar"]
    assert m["pressure"]["value"] == 2.0 and m["PressureDrop_bar"]["value"] == 0.3


def test_coolant_and_fluid_signals_with_the_same_position_and_quantity_are_kept():
    m = pmap([
        ("TemperatureInlet_C", "°C", {CASE: 80.0}),
        ("Coolant_TemperatureInlet_C", "°C", {CASE: 60.0}),
        ("PressureInlet_bar", "bar", {CASE: 3.0}),
        ("Coolant_PressureInlet_bar", "bar", {CASE: 2.0}),
        ("MassFlow_kgh", "kg/h", {CASE: 10.0}),
        ("Coolant_MassFlow_kgh", "kg/h", {CASE: 500.0}),
    ], "Inlet")
    # the unpositioned mass flows sit under ""
    blk = block([("MassFlow_kgh", "kg/h", {CASE: 10.0}), ("Coolant_MassFlow_kgh", "kg/h", {CASE: 500.0})])
    assert {e["signal"] for e in blk["cases"][CASE][""].values()} == {"MassFlow_kgh", "Coolant_MassFlow_kgh"}
    assert {e["signal"] for e in m.values()} == {
        "TemperatureInlet_C", "Coolant_TemperatureInlet_C",
        "PressureInlet_bar", "Coolant_PressureInlet_bar"}
    assert m["temperature"]["signal"] == "TemperatureInlet_C"          # first keeps the quantity key
    assert m["Coolant_TemperatureInlet_C"]["value"] == 60.0


def test_the_same_label_twice_keeps_the_first():
    m = pmap([("DensityInlet_kgm3", "kg/m^3", {CASE: 1.0}), ("DensityInlet_kgm3", "kg/m^3", {CASE: 9.0})],
             "Inlet")
    assert list(m) == ["density"] and m["density"]["value"] == 1.0


def test_a_taken_label_key_gets_a_counter():
    pm = {"x": {"signal": "A"}, "B": {"signal": "other"}}
    ri._store_signal(pm, "x", "B", {"signal": "B"})
    ri._store_signal(pm, "x", "B", {"signal": "B2"})       # same label as a stored one -> dropped
    assert list(pm) == ["x", "B", "B#2"]
    assert pm["B#2"]["signal"] == "B"


def test_h2_is_extracted_and_h2og_is_not_read_as_h2():
    blk = block([("Inlet-Mixture_H2_molefrac", "", {CASE: 0.3}),
                 ("Inlet-Mixture_H2Og_molefrac", "", {CASE: 0.1}),
                 ("Inlet-Mixture_H2Ol_molefrac", "", {CASE: 0.05})])
    assert blk["cases"][CASE]["species"]["Inlet_Mixture"] == {"H2": 0.3, "H2Og": 0.1, "H2Ol": 0.05}


def test_outlet_species_do_not_overwrite_the_inlet_fraction():
    sp = block([("Inlet-Mixture_N2_molefrac", "", {CASE: 0.7}),
                ("Outlet-Mixture_N2_molefrac", "", {CASE: 0.5}),
                ("Hot_Mixture_N2_molefrac", "", {CASE: 0.2}),
                ("Cold_Mixture_N2_molefrac", "", {CASE: 0.1})])["cases"][CASE]["species"]
    assert sp == {"Inlet_Mixture": {"N2": 0.7}, "Outlet_Mixture": {"N2": 0.5},
                  "Hot_Mixture": {"N2": 0.2}, "Cold_Mixture": {"N2": 0.1}}


def test_fluid_info_shape_and_format_mixture_str():
    blk = block([("Inlet-Mixture_N2_molefrac", "", {CASE: 0.7}),
                 ("Inlet-Mixture_H2_molefrac", "", {CASE: 0.3}),
                 ("Outlet-Mixture_N2_molefrac", "", {CASE: 1.0}),
                 ("Pressure_bar", "bar", {CASE: 2.0, "EoL_100": 2.0})])
    info = ri.fluid_info_from_block(blk)
    assert info == {CASE: {"composition_inlet": {"N2": 0.7, "H2": 0.3},
                           "composition_outlet": {"N2": 1.0}}}       # no hot/cold, no species-free case
    by_comp = ri.fluid_info_for({"Res-P": blk})
    assert by_comp == {"P": info}
    assert format_mixture_str("P", CASE, "inlet", by_comp) == "N2:0.700; H2:0.300"
    assert format_mixture_str("P", CASE, "outlet", by_comp) == "N2:1.000"
    assert format_mixture_str("P", CASE, "hot", by_comp) == ""


def test_a_block_without_collisions_is_unchanged_and_sqlite_re_exports_the_interpreter():
    entries = [("PressureInlet_bar", "bar", {CASE: 2.0}), ("TemperatureOutlet_C", "°C", {CASE: 50.0}),
               ("MassFlow_kgh", "kg/h", {CASE: 7.0}), ("Inlet-Mixture_N2_molefrac", "", {CASE: 1.0})]
    cases = block(entries)["cases"]
    assert cases == {CASE: {
        "Inlet": {"pressure": {"value": 2.0, "unit": "bar", "signal": "PressureInlet_bar"}},
        "Outlet": {"temperature": {"value": 50.0, "unit": "°C", "signal": "TemperatureOutlet_C"}},
        "": {"mass": {"value": 7.0, "unit": "kg/h", "signal": "MassFlow_kgh"}},
        "species": {"Inlet_Mixture": {"N2": 1.0}}}}
    assert sx.build_block is ri.build_block and sx.Entry is ri.Entry


def test_a_four_tuple_short_name_drives_the_whitelist_and_the_fallback_key():
    entries = [("Some label", "", {CASE: 1.0}, "userrlt01"), ("Other label", "", {CASE: 2.0}, "userrlt02")]
    assert list(pmap(entries)) == ["userrlt01", "userrlt02"]
    only = block(entries, whitelist=["userrlt02"])["cases"][CASE][""]
    assert list(only) == ["userrlt02"]
