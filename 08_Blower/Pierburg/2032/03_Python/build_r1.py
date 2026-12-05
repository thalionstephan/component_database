"""Build revision R1 of the 2032 blower compound and its test bench from the originals.

    "C:\\Program Files\\GTI\\v2026\\GTsuite\\python\\3_12_12\\win64\\python.exe" build_r1.py

Reads  02_ExternalSubassembly/2032.gtc and 01_StandAlone/2032.gtm (never written),
writes 02_ExternalSubassembly/2032-R1.gtc, 01_StandAlone/2032-R1.gtm and docs/R1_CHANGES.md.
Needs output/reference/reference_data.json (extract_reference_data.py).

Every change is an explicit text edit of the GT XML, listed in R1_CHANGES.md. The layout is kept:
existing parts stay where they are; the few new parts are placed in free space next to the parts
they belong to.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

from blower2032.gas import FLOWCHART_GAS, mixture_props
from blower2032.gtc_edit import edit_object, max_id, obj_block, set_va, sub1  # noqa: F401
from blower2032.paths import DOCS, ORIG_GTM as SRC_GTM, REFERENCE_JSON as REF, bench_gtm, compound_gtc, original_gtc, ORIG_SOURCE_COMMIT

SRC_GTC = original_gtc()             # raw supplier compound (2032.gtc or its git original)
DST_GTC = compound_gtc("r1")
DST_GTM = bench_gtm("r1")

# ----------------------------------------------------------------------------- parameters
T_MAP = 273.15 + 80.0                 # inlet temperature of the measured flowcharts [K]
R_MAP = mixture_props(FLOWCHART_GAS, T_MAP)["R"]   # H2 80 / N2 19.9 / H2O 0.1 vol-% [J/kg K]
UA_GAS_COOLANT = 10.5                 # W/K, fitted to bench points C0/C2/C4 at 60 degC coolant
TAU_SPEED = 3.0 / math.log(10.0)      # s: first-order filter reaching 90 % in 3 s (spec PS-H18-209)
COOLANT_FLOW_LPM = 10.0               # spec PS-H18-117
CHANGES: list[str] = []


def log(item: str):
    CHANGES.append(item)


def build_gtc(txt: str, ref: dict) -> str:
    # 1 speed input: rpm in, rpm out
    txt = edit_object(txt, "60208", [dict(a_id="2993", text="1")], "Gain-2")
    log("**Gain-2** (part Gain-2-1): Gain `=22000/100` -> `1`. The compound now takes the speed "
        "request in rpm, as the bench supplies it (item 1).")

    # 2 power lookup gets dP in Pa
    m = re.search(r'<link [^>]*id="l70061"[^>]*>', txt)
    txt = sub1(txt, m.group(0), m.group(0).replace('unitEnd="285"', 'unitEnd="23"'), "l70061")
    log("**Link l70061** (deltaP-Blower -> Lookup-BlowerElectricPower input 3, DeltaP): declared unit "
        "mbar (285) -> Pa (23). The lookup now sees the real pressure rise (item 2).")

    # 3 FanMap reference conditions consistent with how the maps were built
    info = ref["map_info"]
    for rho, oid, name in ((0.3, "60079", "Map3"), (0.5, None, "Map4"), (0.7, None, "Map5")):
        if oid is None:
            oid = re.search(r'<object id="o(\d+)" name="%s" t_id="116">' % name, txt).group(1)
        mi = info[str(rho)]
        rho_ref = mi["k_m"] * rho                      # corrected mass flow = rho_ref * volume flow
        p_ref = rho_ref * R_MAP * T_MAP                # Pa, so that PREF/(RREF*TREF) = rho_ref
        rpm_mult = 1.0 / mi["speed_ratio"]
        txt = edit_object(txt, oid, [
            dict(a_id="1434", text=f"{p_ref / 1e5:.6f}", unit="25"),
            dict(a_id="1435", text=f"{T_MAP:.2f}", unit="32"),
            dict(a_id="1436", text=f"{R_MAP:.3f}", unit="130"),
            dict(a_id="1439", text=f"{rpm_mult:.6f}", unit="0"),
        ], name)
        log(f"**{name}** (FanMap, rho {rho}): Reference Pressure def -> {p_ref / 1e5:.4f} bar, Reference "
            f"Temperature def -> {T_MAP:.2f} K, Reference Gas Constant def -> {R_MAP:.2f} J/kg K, Speed "
            f"Multiplier def -> {rpm_mult:.5f}. With the Incompressible option GT looks up the map at "
            f"dP*rho_ref/rho with rho_ref = PREF/(RREF*TREF) = {rho_ref:.4f} kg/m3 and returns volume flow = "
            "corrected mass flow / rho_ref; the map speeds were stored as 0.458*N. These values make all "
            "three conversions reproduce the measured points (item 3).")

    # 4 density -> blade position: interpolate between the three maps
    txt = edit_object(txt, "60007", [
        dict(a_id="967001", cdata="Density<=0.3|Density>=0.7"),
        dict(a_id="967003", cdata="0.3|0.7|Density"),
    ], "IfThenElse (DensityToRackPosition)")
    log("**IfThenElse** (part DensityToRackPosition): conditions `Density<0.3 | Density>0.3 && "
        "Density<=0.5` with outputs `0.3|0.5|0.7` -> `Density<=0.3 | Density>=0.7` with outputs "
        "`0.3|0.7|Density`. Between 0.3 and 0.7 kg/m3 the blade position equals the density, so the "
        "Fan template interpolates between Map3/4/5; there is no gap at exactly 0.3 and no jump (item 4).")

    # 6 friction counted once
    txt = edit_object(txt, "60003", [dict(a_id="1937", text="1")], "ShaftTurbo")
    log("**ShaftTurbo** (part ShaftTurbo-1): Friction Mechanical Efficiency 0.94 -> 1. The map efficiency "
        "was derived as P_is/(0.9024*P_el), so the FanSpecs Driveline Efficiency 0.96*0.94 already covers "
        "all losses between electrical input and gas; the second 0.94 counted them again (item 6).")

    # 7 speed dynamics
    txt = edit_object(txt, "60022", [dict(a_id="3037", text=f"{TAU_SPEED:.4f}", unit="36")],
                      "007.002.0040-SignalFilter")
    log(f"**007.002.0040-SignalFilter** (part ElEngineDelay): Time Constant `=2.2/5` (0.44 s) -> "
        f"{TAU_SPEED:.4f} s, so a step reaches 90 % after 3 s (spec PS-H18-209) (item 7).")

    # 8 speed controller: reachable overblown branch, filter after the switch
    txt = edit_object(txt, "60019", [
        dict(a_id="967001", cdata="SumTorque<0 && EngineSpeedRequest<=0|EngineSpeedRequest<=0"),
        dict(a_id="967003", cdata="OverblownEngineSpeed|0|EngineSpeedRequest"),
        dict(a_id="967672", cdata="If blower is overblown (no request, gas drives the rotor)|"
                                  "If no speed request (coast down)|If engine speed request is valid"),
    ], "IfThenElse-1")
    for lid, old, new in (
            ("l70019", ('end_id="65555"', 'name_end="1"'), ('end_id="65541"', 'name_end="2"')),
            ("l70020", ('end_id="65541"', 'name_end="2"', 'start_id="65555"'),
             ('end_id="65555"', 'name_end="1"', 'start_id="65541"')),
            ("l70140", ('start_id="65541"',), ('start_id="65555"',))):
        m = re.search(r'<link [^>]*id="%s"[^>]*>' % lid, txt)
        s = m.group(0)
        for o, n in zip(old, new):
            if o not in s:
                raise RuntimeError(f"{lid}: {o} not in {s}")
            s = s.replace(o, n)
        s = re.sub(r' points="[^"]*"', "", s)
        txt = sub1(txt, m.group(0), s, lid)
    log("**IfThenElse-1** (part IfThenElse-1-1): conditions `EngineSpeedRequest<=0 | SumTorque<0 && "
        "EngineSpeedRequest<=0` (second never reachable) -> `SumTorque<0 && EngineSpeedRequest<=0 | "
        "EngineSpeedRequest<=0`; outputs `OverblownEngineSpeed|OverblownEngineSpeed|EngineSpeedRequest` -> "
        "`OverblownEngineSpeed|0|EngineSpeedRequest` (item 8).")
    log("**Links l70019, l70020, l70140** rewired: SpeedTarget node 7 -> IfThenElse-1-1 input 2 -> "
        "ElEngineDelay -> Gain-2-1 (was 7 -> ElEngineDelay -> IfThenElse-1-1 -> Gain-2-1). The filter now "
        "acts after the switch, so changing branch (overblown hold, coast down, request) never makes the "
        "imposed speed jump, and holding the measured speed no longer runs away (gain 1) (item 8).")

    # 5 heat: bounded gas->coolant transfer + driveline losses to the coolant
    txt = add_heat_model(txt)
    return txt


SENSOR_GENERAL = """                <link end_id="{end}" id="l{lid}" name_start="{sig}" start_id="{start}" t_id="16360" type="3" unitStart="{unit}">
                    <value>
                        <va a_id="979632" on="true" text="" unitID="0"/>
                        <va a_id="979633" text="" unitID="0"/>
                        <va a_id="979634" text="ign" unitID="36"/>
                        <va a_id="979635" text="" unitID="36"/>
                        <va a_id="979636" text="def" unitID="0"/>
                        <va a_id="979637" text="" unitID="36"/>
                        <va a_id="1041364" text="" unitID="141"/>
                    </value>
                </link>
"""
SENSOR_PIPE = """                <link end_id="{end}" id="l{lid}" name_start="{sig}" start_id="{start}" t_id="16179" type="3" unitStart="{unit}">
                    <value>
                        <va a_id="970725" text="0.5" unitID="0"/>
                        <va a_id="970726" text="h967279" unitID="0"/>
                        <va a_id="979699" on="true" text="" unitID="0"/>
                        <va a_id="979700" text="" unitID="0"/>
                        <va a_id="979701" text="ign" unitID="36"/>
                        <va a_id="979702" text="" unitID="36"/>
                        <va a_id="979703" text="" unitID="36"/>
                        <va a_id="979704" text="def" unitID="0"/>
                    </value>
                </link>
"""


def math_object(oid: int, name: str, equation: str, names: list, descs: list, out_label: str) -> str:
    return f"""        <object id="o{oid}" name="{name}" t_id="184875">
            <value>
                <va a_id="185420" text="{equation}" unitID="0"/>
                <va a_id="185424" unitID="0"><![CDATA[{'|'.join(names)}]]></va>
                <va a_id="203325" text="h203326" unitID="0"/>
                <va a_id="639990" unitID="0"><![CDATA[{'|'.join(descs)}]]></va>
                <va a_id="966827" text="{out_label}" unitID="0"/>
                <va a_id="967422" unitID="0"><![CDATA[{'|'.join('ign' for _ in names)}]]></va>
                <va a_id="972936" unitID="0"><![CDATA[ign]]></va>
                <va a_id="972937" unitID="0"><![CDATA[ign]]></va>
                <va a_id="986796" text="0" unitID="0"/>
                <va a_id="987344" text="def" unitID="0"/>
                <va a_id="988575" unitID="0"><![CDATA[def]]></va>
                <va a_id="988576" unitID="0"><![CDATA[ign]]></va>
                <va a_id="1002933" text="h977515" unitID="0"/>
                <va a_id="1002934" on="true" text="" unitID="0"/>
                <va a_id="1002935" text="" unitID="0"/>
                <va a_id="1002971" text="off" unitID="0"/>
            </value>
        </object>
"""


def add_heat_model(txt: str) -> str:
    po, pp, pl = max_id(txt, "o") + 1, max_id(txt, "p") + 1, max_id(txt, "l") + 1
    ids = {}

    def new_part(name, x, y, o_id, t_id, size=""):
        nonlocal pp
        ids[name] = pp
        s = f'                <part center_x="{x}" center_y="{y}" id="p{pp}" name="{name}" o_id="{o_id}"{size} t_id="{t_id}"/>\n'
        pp += 1
        return s

    o_gas, o_cool = po, po + 1
    eq_gas = (f"=max(abs(mdot),1e-9)*cp*(1-exp(-{UA_GAS_COOLANT:g}/(max(abs(mdot),1e-9)*cp)))"
              "*(Tgas-Tcool)")
    objs = (math_object(o_gas, "HeatGasToCoolant", eq_gas, ["mdot", "cp", "Tgas", "Tcool"],
                        ["Gas mass flow (kg/s)", "Gas specific heat (J/kg-K)",
                         "Gas temperature at fan outlet (K)", "Coolant temperature (K)"],
                        "Heat gas to coolant (W)")
            + math_object(o_cool, "HeatToCoolant", "=Qgc+max(Ptot-Pfluid,0)", ["Qgc", "Ptot", "Pfluid"],
                          ["Heat gas to coolant (W)", "Fan total power (fluid + driveline) (W)",
                           "Fan fluid power (W)"], "Heat into coolant (W)"))
    # objects: append to the object table
    txt = sub1(txt, "    </object_table>", objs + "    </object_table>", "object_table end")

    # part HeatTransfereCoolant-1: LookupMD -> MathEquation (same name and position)
    old = re.search(r'<part [^>]*name="HeatTransfereCoolant-1"[^>]*/>', txt).group(0)
    new = (old.replace('o_id="60201"', f'o_id="{o_gas}"').replace('t_id="659"', 't_id="184875"')
           .replace('size_x="332" size_y="62"', 'size_x="52" size_y="52"'))
    txt = sub1(txt, old, new, "part HeatTransfereCoolant-1")
    htc = re.search(r'id="p(\d+)" name="HeatTransfereCoolant-1"', txt).group(1)

    parts = (new_part("T_FanOutlet", 1250, 1010, "60005", "311")
             + new_part("cp_FanOutlet", 1180, 1010, "60005", "311")
             + new_part("T_Coolant", 1200, 1760, "60005", "311")
             + new_part("P_FanTotal", 1200, 1180, "60005", "311")
             + new_part("P_FanFluid", 1270, 1220, "60005", "311")
             + new_part("HeatToCoolant", 1150, 1590, str(o_cool), "184875", ' size_x="52" size_y="52"'))
    txt = sub1(txt, "            </part_table>", parts + "            </part_table>", "part_table end")

    pid = lambda n: re.search(r'id="p(\d+)" name="%s"' % re.escape(n), txt).group(1)  # noqa: E731
    outlet, fan, ha_cool = pid("Outlet"), pid("Pierburg-ARB"), pid("HeatAddition-1")
    act20 = pid("20")

    # remove the dP input of the heat part (was the second lookup input)
    m = re.search(r'\s*<link [^>]*id="l70112"[^>]*/>', txt)
    txt = txt[:m.start()] + txt[m.end():]
    # l70111 MassFlowRate -> HTC input 1 stays (mdot)
    # coolant actuator now driven by HeatToCoolant
    m = re.search(r'<link [^>]*id="l70113"[^>]*/>', txt)
    txt = sub1(txt, m.group(0), m.group(0).replace(f'start_id="{htc}"', f'start_id="{ids["HeatToCoolant"]}"')
               .replace(' points="(1340,1490)"', ""), "l70113")

    links = []

    def L(s):
        nonlocal pl
        links.append(s.replace("{lid}", str(pl)))
        pl += 1

    # sensors
    L(SENSOR_PIPE.format(end=ids["T_FanOutlet"], lid="{lid}", sig=2, start=outlet, unit=32))
    L(SENSOR_PIPE.format(end=ids["cp_FanOutlet"], lid="{lid}", sig=18, start=outlet, unit=130))
    L(SENSOR_GENERAL.format(end=ids["T_Coolant"], lid="{lid}", sig=2, start=ha_cool, unit=32))
    L(SENSOR_GENERAL.format(end=ids["P_FanTotal"], lid="{lid}", sig=10, start=fan, unit=102))
    L(SENSOR_GENERAL.format(end=ids["P_FanFluid"], lid="{lid}", sig=5, start=fan, unit=102))
    # sensors -> equations (values passed in the sensor unit: K, J/kg K, W)
    for sname, end, k in (("cp_FanOutlet", htc, 2), ("T_FanOutlet", htc, 3), ("T_Coolant", htc, 4),
                          ("P_FanTotal", ids["HeatToCoolant"], 2), ("P_FanFluid", ids["HeatToCoolant"], 3)):
        L(f'                <link end_id="{end}" id="l{{lid}}" name_end="{k}" start_id="{ids[sname]}" type="2" unitEnd="0"/>\n')
    # gas heat -> coolant equation
    L(f'                <link end_id="{ids["HeatToCoolant"]}" id="l{{lid}}" name_end="1" name_start="1" start_id="{htc}" type="8" unitEnd="0" unitStart="0"/>\n')
    txt = sub1(txt, "            </port_link_table>", "".join(links) + "            </port_link_table>",
               "port_link_table end")
    # GT keeps id counters in <map_info>; new ids must lie below them
    mi = re.search(r'<map_info [^>]*>', txt).group(0)
    new_mi = re.sub(r'next_misc="\d+"', f'next_misc="{pl}"', mi)
    new_mi = re.sub(r'next_obj="\d+"', f'next_obj="{o_cool + 1}"', new_mi)
    new_mi = re.sub(r'next_part="\d+"', f'next_part="{pp}"', new_mi)
    txt = sub1(txt, mi, new_mi, "map_info counters")

    log(f"**Heat model** (item 5). Part HeatTransfereCoolant-1 keeps its name and position but is now a "
        f"MathEquation (new object HeatGasToCoolant) instead of the LookupMD on HeatInput: "
        f"Q_gc = m*cp*(1-exp(-UA/(m*cp)))*(T_fan,out - T_coolant), UA = {UA_GAS_COOLANT:g} W/K. "
        "It is a heat exchanger with effectiveness 1-exp(-NTU): it can never cool the gas below the "
        "coolant temperature, goes to zero at zero flow, and uses the actual cp of the gas (composition). "
        "T_fan,out and cp are sensed in pipe Outlet upstream of HeatAddition-1-1, so there is no explicit "
        "self-coupling with the 0.1 L gas volume. Gain-1 (-1) still removes Q_gc from the gas in HeatAddition-1-1.")
    log("**New part HeatToCoolant** (MathEquation, object HeatToCoolant): Q_coolant = Q_gc + max(P_fan,total - "
        "P_fan,fluid, 0). The driveline loss of the fan (motor and electronics, 9.76 % of the fan total power) "
        "now goes to the coolant instead of leaving the energy balance. Its output drives actuator 20 -> "
        "HeatAddition-1 (link l70113 now starts here).")
    log("**New sensors**: T_FanOutlet (pipe Outlet, Temperature (Static) [K]), cp_FanOutlet (pipe Outlet, "
        "Specific Heat [J/kg K]), T_Coolant (HeatAddition-1, Temperature [K]), P_FanTotal and P_FanFluid "
        "(Pierburg-ARB, Total Power (Fluid + Driveline) and Total Power (Fluid) [W]).")
    log("**Removed link l70112** (deltaP-Blower -> HeatTransfereCoolant-1 input 2). Link l70111 (MassFlowRate "
        "-> input 1) stays and now carries the mass flow of the heat equation. The HeatInput table and the "
        "HeatTransfereCoolant LookupMD object stay in the file but are no longer used.")
    return txt


# ----------------------------------------------------------------------------- bench
def build_gtm(txt: str) -> str:
    old = re.search(r'(<va a_id="3079" on="true" text="&lt;)[^&]*(&gt;")', txt)
    txt = sub1(txt, old.group(0), old.group(1) + str(DST_GTC) + old.group(2), "SBASFILE")
    txt = txt.replace('templateName="2032"', 'templateName="2032-R1"')
    txt = txt.replace('file="..\\02_ExternalSubassembly\\2032.gtc"', 'file="..\\02_ExternalSubassembly\\2032-R1.gtc"')
    log(f"**Bench**: compound reference (ARB object, attribute 3079) -> {DST_GTC.name}; templateName 2032 -> "
        "2032-R1 (object ARB, part HydrogenRecirculationBlower, on-the-fly compound entry).")
    txt = edit_object(txt, "60047", [dict(a_id="40", text=f"{COOLANT_FLOW_LPM:g}", unit="75")], "Coolant")
    log(f"**Bench: Coolant** (BoundaryFlow, part Coolant-1): Volumetric Flow Rate 25 -> {COOLANT_FLOW_LPM:g} "
        "L/min (spec PS-H18-117). Inlet temperature stays 60 degC (spec nominal 60 degC; the UA fit uses it).")
    txt = edit_object(txt, "60072", [dict(a_id="21", text="333.15", unit="32")], "CoolantOutlet")
    log("**Bench: CoolantOutlet** (BoundaryPressure, part CoolantOutlet-1): Temperature 60 K -> 333.15 K "
        "(60 degC).")
    return txt


def main():
    ref = json.loads(REF.read_text(encoding="utf-8"))
    if "map_info" not in ref:
        raise SystemExit("run extract_reference_data.py first (needs map_info)")
    gtc = build_gtc(SRC_GTC.read_text(encoding="latin-1"), ref)
    DST_GTC.write_text(gtc, encoding="latin-1")
    gtm = build_gtm(SRC_GTM.read_text(encoding="latin-1"))
    DST_GTM.write_text(gtm, encoding="latin-1")
    md = ["# 2032 revision R1: every change", "",
          f"Built by `03_Python/build_r1.py` from the original `2032.gtc` (git {ORIG_SOURCE_COMMIT}) and `{SRC_GTM.name}` (unchanged).", ""]
    md += [f"{i}. {c}" for i, c in enumerate(CHANGES, 1)]
    DOCS.mkdir(exist_ok=True)
    (DOCS / "R1_CHANGES.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{DST_GTC}\n{DST_GTM}\n{len(CHANGES)} changes -> {DOCS / 'R1_CHANGES.md'}")


if __name__ == "__main__":
    sys.exit(main())
