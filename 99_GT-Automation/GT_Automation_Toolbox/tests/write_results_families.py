"""
The four populators that WP-2 made reachable for the first time: heater (HT),
compressor (CO), heat exchanger (HE) and reactor (CR). Used by
write_results_world.build_world(with_families=True).

Each family carries
  * a generated template whose OperatingPoints headers are COPIED from the real
    template (read 2026-11-02), because the header text decides which columns the
    populators can fill, so a header written to suit the code would prove nothing;
  * the GLX signals its populator reads, with a value for each of the three cases
    the world has: (BoL_100, BoL_50, EoL_100). Pressures are absolute bar.

The fakes are shaped by reading the extractor and the populators; no real GLX was
opened (see glx_fakes.py).
"""
import openpyxl

from glx_fakes import FakePart, dataset

DEGREE_C = "°C"

HT = ("AS", "AX_HT_401")
CO = ("AS", "AX_CO_501")
HE = ("AS", "AX_HE_601")
CR = ("AS", "AX_CR_701")
FAMILIES = (HT, CO, HE, CR)

OP_ROWS = ["SOC-LP", "SOC-HP", "0", "20", "30", "40", "50", "60", "70", "80", "90", "100"]
GENERAL = {2: "Date of file creation", 3: "Simulation file name", 4: "Project",
           5: "P&ID Revision", 6: "P&ID Number", 7: "Designation"}


def _headers(*texts):
    return [t.replace("{C}", DEGREE_C) for t in texts]


# ---- real OperatingPoints headers --------------------------------------------------

HT_HEADERS = _headers("Temperature at inlet [{C}]", "Temperature at outlet [{C}]", "Heat [W]",
                      "Pressure at inlet [barg]", "Pressure outlet [barg]", "Pressure drop [bar]",
                      "Density at inlet [kg/m3]", "Mixture [mole fraction]",
                      "cp at inlet [J/(kgK)]", "Mass flow [kg/h]")
CO_HEADERS = _headers("Temperature at inlet [{C}]", "Pressure at inlet [barg]",
                      "Pressure at outlet [barg]", "Density at inlet [kg/m3]",
                      "Mixture [molefraction]", "Mass flow [kg/h]", "Coolant heat [W]",
                      "Coolant temperature at inlet [C]", "Coolant pressure at inlet [barg]",
                      "Coolant mass flow [kg/h]")
HE_HOT_HEADERS = _headers("Temperature inlet [{C}]", "Temperature outlet [{C}]", "Heat [W]",
                          "Pressure inlet [barg]", "Pressure outlet [barg]", "Pressure drop [bar]",
                          "Density inlet [kg/m3]", "Mixture [mole fraction]",
                          "cp inlet [J/(kgK)]", "Mass flow [kg/h]")
HE_COLD_HEADERS = _headers("Temperature inlet [{C}]", "Temperature outlet [{C}]", "Heat [W]",
                           "Pressure inlet [barg]", "Pressure outlet [barg]", "Pressure drop [bar]",
                           "Density inlet [kg/m3]", "Mixture [mole fraction]",
                           "cp inlet [W/(mK)]", "Mass flow [kg/h]")
CR_HEADERS = _headers("Fluid inlet temperature [{C}]", "Temperature outlet [{C}]",
                      "Pressure at inlet [barg]", "Pressure outlet [barg]",
                      "Fluid density at inlet [kg/m3]", "Volume flow [m3/h]",
                      "Density inlet [kg/m3]", "Mixture inlet [mole fraction]",
                      "Mixture outlet [molefraction]", "Heat [W]")


def _op_sheet(ws, headers):
    for col, text in enumerate(["System state", "Operating point"] + list(headers), 1):
        ws.cell(1, col, text)
    row = 2
    for state in ("BoL", "EoL"):
        for op in OP_ROWS:
            ws.cell(row, 1, state)
            ws.cell(row, 2, op)
            row += 1


# GeneralInformation rows 8 onward, copied from the real templates: (row, label, text
# the template already holds in column C). Rows 1 to 7 are the same in all four.
GI = {
    "HT": [
        (9, "Fluid", "-"), (10, "Fluid composition", "vol%"), (11, "Fluid min density", None),
        (12, "Fluid max density", None), (13, "Fluid phase transition", "-"),
        (14, "Fluid aggregate state", "-"), (15, "Fluid inlet min temperature", DEGREE_C),
        (16, "Fluid inlet max temperature", DEGREE_C), (17, "Fluid inlet min pressure", None),
        (18, "Fluid inlet max pressure", None), (19, "Fluid max pressure drop", "mbar"),
        (20, "Fluid min mass flow", "kg/h"), (21, "Fluid max mass flow", "kg/h"),
        (24, "Acceptance certification", "-"),
    ],
    "CO": [
        (9, "Fluid", "-"), (10, "Fluid inlet min temperature", DEGREE_C),
        (11, "Fluid inlet max temperature", DEGREE_C), (12, "Fluid inlet min pressure", "barg"),
        (13, "Fluid inlet max pressure", "barg"), (14, "Fluid outlet min pressure", "barg"),
        (15, "Fluid outlet max pressure", "barg"), (16, "Fluid min density", "kg/m³"),
        (17, "Fluid max density", "kg/m³"), (18, "Fluid min mass flow", "kg/h"),
        (19, "Fluid max mass flow", "kg/h"), (21, "Coolant", "-"),
        (22, "Coolant composition", "vol%"), (23, "Coolant inlet min temperature", DEGREE_C),
        (24, "Coolant inlet max temperature", DEGREE_C), (25, "Coolant inlet min pressure", "barg"),
        (26, "Coolant inlet max pressure", "barg"), (27, "Coolant max pressure drop", "mbar"),
        (28, "Coolant max mass flow", "kg/h"), (32, "Acceptance certification", "-"),
    ],
    "HE": [
        (9, "Hot side", None), (10, "Fluid 1", "-"), (11, "Fluid 1 composition", "vol%"),
        (12, "Fluid 1 min density", None), (13, "Fluid 1 max density", None),
        (14, "Fluid 1 phase transition", "-"), (15, "Fluid 1 aggregate state", "-"),
        (16, "Fluid 1 inlet min temperature", DEGREE_C), (17, "Fluid 1 inlet max temperature", DEGREE_C),
        (18, "Fluid 1 inlet min pressure", None), (19, "Fluid 1 inlet max pressure", None),
        (20, "Fluid 1 max pressure drop", "mbar"), (21, "Fluid 1 min mass flow", "kg/h"),
        (22, "Fluid 1 max mass flow", "kg/h"), (24, "Cold side", None), (25, "Fluid 2", "-"),
        (26, "Fluid 2 composition", "vol%"), (27, "Fluid 2 min density", None),
        (28, "Fluid 2 max density", None), (29, "Fluid 2 phase transition", "-"),
        (30, "Fluid 2 aggregate state", "-"), (31, "Fluid 2 inlet min temperature", DEGREE_C),
        (32, "Fluid 2 inlet max temperature", DEGREE_C), (33, "Fluid 2 inlet min pressure", None),
        (34, "Fluid 2 inlet max pressure", None), (35, "Fluid 2 max pressure drop", "mbar"),
        (36, "Fluid 2 min mass flow", "kg/h"), (37, "Fluid 2 max mass flow", "kg/h"),
        (39, "Acceptance certification", "-"),
        (40, "Fluid 1 inlet min worst case temperature", DEGREE_C),
        (41, "Fluid 1 inlet max worst case temperature", DEGREE_C),
        (42, "Fluid 1 inlet min worst case pressure", "barg"),
        (43, "Fluid 1 inlet max worst case pressure", "barg"),
        (44, "Fluid 2 inlet min worst case temperature", DEGREE_C),
        (45, "Fluid 2 inlet max worst case temperature", DEGREE_C),
        (46, "Fluid 2 inlet min worst case pressure", "barg"),
        (47, "Fluid 2 inlet max worst case pressure", "barg"),
    ],
    "CR": [
        (9, "Nominal diameter 1", None), (10, "Nominal diameter 2", None), (11, "Fluid", "-"),
        (12, "Fluid composition", "vol%"), (13, "Fluid min density", "kg/m³"),
        (14, "Fluid max density", "kg/m³"), (15, "Fluid inlet min temperature", DEGREE_C),
        (16, "Fluid inlet max temperature", DEGREE_C), (17, "Fluid inlet min pressure", "barg"),
        (18, "Fluid inlet max pressure", "barg"), (19, "Fluid max pressure drop", "mbar"),
        (20, "Fluid min mass flow", "kg/h"), (21, "Fluid max mass flow", "kg/h"),
        (25, "Acceptance certification", "-"),
    ],
}

OP_SHEETS = {
    "HT": [("OperatingPoints", HT_HEADERS)],
    "CO": [("OperatingPoints", CO_HEADERS)],
    "HE": [("OperatingPoints-HotSide", HE_HOT_HEADERS), ("OperatingPoints-ColdSide", HE_COLD_HEADERS)],
    "CR": [("OperatingPoints", CR_HEADERS)],
}


def write_family_templates(folder):
    for name in ("HT", "CO", "HE", "CR"):
        wb = openpyxl.Workbook()
        info = wb.active
        info.title = "GeneralInformation"
        info["A1"] = "General Information"
        for row, label in GENERAL.items():
            info.cell(row, 1, label)
        for row, label, unit in GI[name]:
            info.cell(row, 1, label)
            if unit is not None:
                info.cell(row, 3, unit)
        for title, headers in OP_SHEETS[name]:
            _op_sheet(wb.create_sheet(title), headers)
        wb.save(folder / f"{name}.xlsx")


# ---- the data: (BoL_100, BoL_50, EoL_100) ------------------------------------------

# label -> (GT unit, values)
HT_DATA = {
    "TemperatureInlet_C": ("C", (80.0, 81.0, 82.0)),
    # No TemperatureOutlet_C: the real heater (RX_HT_501, PipeDiams.glx) has none.
    "PressureInlet_bar": ("bar", (3.04, 3.24, 3.44)),
    "PressureOutlet_bar": ("bar", (2.64, 2.84, 3.04)),
    "PressureDrop_bar": ("bar", (0.4, 0.4, 0.4)),
    "DensityInlet_kgm3": ("kg/m^3", (900.0, 901.0, 902.0)),
    "MassFlow_kgh": ("kg/h", (1000.0, 1100.0, 1200.0)),
    "Heat_W": ("W", (5000.0, 5100.0, 5200.0)),
    "cpInlet_JkgK": ("", (2500.0, 2510.0, 2520.0)),
}
HT_MIXTURE = {"Mixture_MeOHl_molefraction": (0.30, 0.31, 0.32)}

CO_DATA = {
    "TemperatureInlet_C": ("C", (20.0, 21.0, 22.0)),
    "PressureInlet_bar": ("bar", (1.54, 1.64, 1.74)),
    "PressureOutlet_bar": ("bar", (4.54, 4.64, 4.74)),
    "DensityInlet_kgm3": ("kg/m^3", (1.234, 1.345, 1.456)),       # small values on purpose
    "MassFlow_kgh": ("kg/h", (200.0, 210.0, 220.0)),
    "Coolant_MassFlow_kgh": ("kg/h", (500.0, 510.0, 520.0)),
    "Coolant_PressureDrop_bar": ("bar", (0.05, 0.06, 0.07)),
    "Coolant_TemperatureInlet_C": ("C", (30.0, 31.0, 32.0)),
    "Coolant_PressureInlet_bar": ("bar", (2.0, 2.1, 2.2)),
}
CO_MIXTURE = {"Mixture_O2_molefrac": (0.21, 0.20, 0.19),
              "Mixture_N2_molefrac": (0.79, 0.78, 0.77),
              "Mixture_H2Og_molefrac": (0.001, 0.002, 0.003)}

HE_HOT = {
    "Hot_TemperatureInlet_C": ("C", (150.0, 151.0, 152.0)),
    "Hot_TemperatureOutlet_C": ("C", (120.0, 121.0, 122.0)),
    "Hot_PressureInlet_bar": ("bar", (5.0, 5.2, 5.4)),
    "Hot_PressureOutlet_bar": ("bar", (4.8, 5.0, 5.2)),
    "Hot_DensityInlet_kgm3": ("kg/m^3", (2.5, 2.6, 2.7)),
    "Hot_Heat_W": ("W", (10000.0, 10100.0, 10200.0)),
    "Hot_MassFlow_kgh": ("kg/h", (300.0, 310.0, 320.0)),
    "Hot_cpInlet_JkgK": ("", (1800.0, 1810.0, 1820.0)),
}
HE_COLD = {
    "Cold_TemperatureInlet_C": ("C", (40.0, 41.0, 42.0)),
    "Cold_TemperatureOutlet_C": ("C", (60.0, 61.0, 62.0)),
    "Cold_PressureInlet_bar": ("bar", (3.0, 3.1, 3.2)),
    "Cold_PressureOutlet_bar": ("bar", (2.9, 3.0, 3.1)),
    "Cold_DensityInlet_kgm3": ("kg/m^3", (995.0, 996.0, 997.0)),
    "Cold_Heat_W": ("W", (10000.0, 10100.0, 10200.0)),
    "Cold_MassFlow_kgh": ("kg/h", (2000.0, 2100.0, 2200.0)),
    "Cold_cpInlet_JkgK": ("", (4180.0, 4181.0, 4182.0)),
}

# The HE populator names its fluids from the first species of each side (a hot and a
# cold mixture bucket), so each side carries two species.
HE_MIXTURE = {"Hot_Mixture_H2Og_molefrac": (0.8, 0.7, 0.6),
              "Hot_Mixture_N2_molefrac": (0.2, 0.3, 0.4),
              "Cold_Mixture_H2Ol_molefrac": (0.6, 0.5, 0.4),
              "Cold_Mixture_CoolantWaterGlycol5050_molefrac": (0.4, 0.5, 0.6)}

CR_DATA = {
    "Inlet-Temperature": ("C", (200.0, 205.0, 210.0)),
    "Outlet-Temperature": ("C", (250.0, 255.0, 260.0)),
    "Inlet-Pressure": ("bar", (10.0, 10.5, 11.0)),
    "PressureOutlet_bar": ("bar", (9.5, 10.0, 10.5)),
    "MassFlow_kgh": ("kg/h", (400.0, 410.0, 420.0)),
    "VolumeFlow_m3h": ("m^3/h", (30.0, 31.0, 32.0)),
    "DensityInlet_kgm3": ("kg/m^3", (7.1, 7.2, 7.3)),
    "Heat_W": ("W", (-8000.0, -8100.0, -8200.0)),
}
CR_MIXTURE = {"Inlet-Mixture_N2_molefrac": (0.70, 0.69, 0.68),
              "Inlet-Mixture_H2_molefrac": (0.30, 0.31, 0.32),
              "Outlet-Mixture_N2_molefrac": (0.55, 0.54, 0.53),
              "Outlet-Mixture_H2_molefrac": (0.45, 0.46, 0.47)}


def family_parts(xs, pick):
    """One FakePart per family for the cases `xs` (GT case numbers), taking the
    value at each index of `pick` from the (BoL_100, BoL_50, EoL_100) tuples."""
    def series(label, unit, values):
        return dataset(label, xs, [values[i] for i in pick], unit=unit)

    def make(pid, data, mixture=None):
        sets = [series(label, unit, values) for label, (unit, values) in data.items()]
        sets += [series(label, "", values) for label, values in (mixture or {}).items()]
        return FakePart(f"Res-{pid[1]}", sets)

    return [make(HT, HT_DATA, HT_MIXTURE),
            make(CO, CO_DATA, CO_MIXTURE),
            make(HE, {**HE_HOT, **HE_COLD}, HE_MIXTURE),
            make(CR, CR_DATA, CR_MIXTURE)]
