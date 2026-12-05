"""Build revision R2 of the 2032 blower compound: R1 with the Fan replaced by a map-based Compressor.

    "C:\\Program Files\\GTI\\v2026\\GTsuite\\python\\3_12_12\\win64\\python.exe" build_r2.py

Reads  02_ExternalSubassembly/2032-R1.gtc and 01_StandAlone/2032-R1.gtm (run build_r1.py first; both
are only read), writes 02_ExternalSubassembly/2032-R2.gtc, 01_StandAlone/2032-R2.gtm and docs/R2_CHANGES.md.
Needs output/maps/2032_compressor_maps_smoothed.json (smooth_maps.py).

Why a Compressor (GT help, Fan > Fan Solution Method): "If high compressibility with the fluid flow
is possible ... it might be warranted to use a Compressor template instead." The measured lines reach
PR 1.17-1.20 and a temperature rise of about 105 K. The map data in Map3/4/5 is already SAE-corrected
compressor data (reference 1 bar, 298 K, 287 J/kg K: corrected speed = 0.4577 N and the corrected /
actual mass-flow ratio 1.79 / 1.07 / 0.77 at rho 0.3 / 0.5 / 0.7 follow exactly from these values), so
the data arrays are moved unchanged into CompressorMap objects with the default reference values.

Everything else of R1 stays: layout, part names, density-to-map selection (now the Rack Position),
speed path, controller, heat model. Every change is listed in R2_CHANGES.md.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from blower2032.gtc_edit import obj_block, set_va, sub1
from blower2032.paths import DOCS, SMOOTHED_JSON, bench_gtm, compound_gtc

SRC_GTC = compound_gtc("r1")
SRC_GTM = bench_gtm("r1")
DST_GTC = compound_gtc("r2")
DST_GTM = bench_gtm("r2")

FAN_PART, FAN_OBJ = "65573", "60069"          # Pierburg-ARB (Fan, t_id 808)
FANSPECS_OBJ = "60076"                        # Pierburg (FanSpecs, t_id 766)
MAPS = {"Map3": "60079", "Map4": "60078", "Map5": "60128"}   # FanMap (t_id 116), rho 0.3 / 0.5 / 0.7
RIGID_PART, RIGID_OBJ = "65574", "60075"      # RigidConn '3' between ShaftTurbo-1 and the fan
SHAFT_PART = "65544"                          # ShaftTurbo-1
DRIVE_EFF = "0.96*0.94"                       # FanSpecs mechanical efficiency (map eta = P_is / (0.9024 P_el))
EFF_MIN = "0.1"                               # floor for extrapolated efficiency (FanMap default); 0.01 let the
                                              # efficiency collapse to ~0 below 6000 rpm near PR 1 (R2 run 1)
CHOKE_EFF = "0.2"                             # Choke Margin Efficiency (CHOKEEFF); GT default 0.60 lies above the
                                              # map peak (0.31-0.34) -> "Choke margin set to -1" warnings. The
                                              # supplier lines end before choke, so the choke margin RLT is not
                                              # physically meaningful for this map; it only affects that RLT.
RPMMAX_FACTOR = 1.10                         # Maximum Speed (Extrapolated) = 1.1 x highest corrected speed line
CHANGES: list[str] = []


def log(item: str):
    CHANGES.append(item)


def va(a_id, text=None, unit="0", cdata=None, on=False):
    o = ' on="true"' if on else ""
    if cdata is not None:
        return f'                <va a_id="{a_id}"{o} unitID="{unit}"><![CDATA[{cdata}]]></va>'
    if text is None:
        return f'                <va a_id="{a_id}"{o} unitID="{unit}"/>'
    return f'                <va a_id="{a_id}"{o} text="{text}" unitID="{unit}"/>'


def obj(oid, name, t_id, rows, desc=""):
    d = f' desc="{desc}"' if desc else ""
    return (f'<object{d} id="o{oid}" name="{name}" t_id="{t_id}">\n            <value>\n'
            + "\n".join(rows) + "\n            </value>\n        </object>")


def compressor_object() -> str:
    """Compressor (t_id 2). Attribute set and option ids as in GT's own example
    SimpleTurbineCompressorTwoStageMeanValue.gtm; option values from the template database."""
    rows = [
        va(7, "h3"),                      # User Model Option: standard
        va(8, "ign"),                     # User Model Object Name
        va(9, "h5"),                      # Inlet Pressure Flag: static (maps hold static dP / p_in)
        va(10, "h7"),                     # Outlet Pressure Flag: static
        va(11, "1"),                      # Mass Multiplier
        va(12, "def"),                    # Efficiency Multiplier
        va(13, "h9"),                     # Efficiency: PR Lookup Definition: same-as-map
        va(14, "0.5"),                    # Rack Position (initial; the actuator sets it every step)
        va(16, cdata="0.3|0.5|0.7"),      # Rack Array = map densities, as FanSpecs blade positions
        va(17, cdata="|".join(f"{m}-smoothed" for m in MAPS)),   # Map Object or File: smoothed maps
        va(114222, "ign", "69"), va(114223, "ign"), va(114224, "def"), va(310675, "def", "265"),
        va(337975, "off"),                # Speed Lines with Slope>0
        va(623023, "def", "3"),           # Inlet Diameter (BoundaryPressure only)
        va(724812, "def"),                # Damping Multiplier
        va(801910, "def", "32"), va(801911, "def", "25", on=True),   # reference for corrected output
        va(873690, "h872905"),            # Specific Heat for Enthalpy Rise: inlet
        va(951582, "h950562"),            # Damping Model: standard
        va(951946, "h952350"), va(951947, "h952354"),                # map monitors (as example)
        va(971598, ""), va(971599, ""),
        va(982401, "def"),
        va(985565, "h971152"),            # Method of Look Up: Pressure Ratio Look Up
        va(985566, "", "1"),
        va(986805, "off"),
        va(988002, "def"),
        va(1034845, CHOKE_EFF, "265"),    # Choke Margin Efficiency (CHOKEEFF)
        va(1044818, "ign"),
    ]
    return obj(FAN_OBJ, "Pierburg-ARB", 2, rows)


def compressor_map(oid, name, fanmap_block, desc) -> str:
    def cd(a_id):
        m = re.search(r'<va a_id="%s"[^>]*><!\[CDATA\[(.*?)\]\]></va>' % a_id, fanmap_block, re.S)
        if not m:
            raise RuntimeError(f"{name}: FanMap array {a_id} missing")
        return m.group(1)
    rows = [
        va(1101, "ign"),                  # Create Compressor Map External File
        va(1103, "def", "25"),            # Reference Pressure = 1 bar (SAE), as the data is corrected
        va(1104, "def", "32"),            # Reference Temperature = 298 K
        va(1105, "def", "130"),           # Reference Gas Constant = 287 J/kg K
        va(1106, "ign"),
        va(1108, EFF_MIN, "265"),         # Minimum Efficiency
        va(1109, "def"), va(1110, "def"), va(1111, "def"), va(1112, "def"), va(1113, "def"),
        va(1115, cdata=cd(1445), unit="139"),   # Speed, Corrected      <- FanMap Speed
        va(1116, cdata=cd(973610), unit="79"),  # Mass Flow Rate, Corr. <- FanMap Mass Flow Rate
        va(1117, cdata=cd(973613)),             # Pressure Ratio        <- FanMap Pressure Ratio
        va(1118, cdata=cd(1448), unit="265"),   # Efficiency            <- FanMap Isentropic Efficiency
        va(79401, "on"),                  # pre-process plots
        va(239806, "h239807"),            # PR Storage Increment Method: equal
        va(433478, f"{RPMMAX_FACTOR * max(float(x) for x in cd(1445).split('|')):.0f}", "139"),  # Max Speed (extrapolated)
        va(433485, "ign"),
        va(819478, "ign", "69"), va(819479, "ign"), va(819480, "def"), va(819481, "def", "265"),
        va(826079, "def", "3"), va(826080, "ign", "3"), va(826081, ""), va(826082, ""),
        va(888925, "h998165"),            # Low RPM Efficiency Method: scaled
        va(951113, "def"),                # Reference Ratio of Specific Heats 1.4 (H2/N2 mix ~1.40)
        va(952287, "", "3"), va(952289, "", "9"), va(952303, ""),
        va(961224, "h951421"),            # Compressor Type: radial
        va(965033, "h952631"),            # Efficiency Extrapolation into Surge Region: endpoints
        va(970338, "ign", "265"),
        va(972279, ""), va(972280, "", on=True), va(972281, ""), va(972282, ""), va(972291, ""),
        va(972464, "h967778"),            # Pre-processing Message Level: detailed
        va(972477, "def"), va(972478, "h967784"),
        va(973128, ""), va(973129, "", "118"), va(973130, "", "32"),
        va(973404, ""), va(973407, "", "3"),
        va(976997, "h969151"),            # Flow Rate Input: Mass_Flow_Rate
        va(976998, unit="69"),
        va(977589, ""), va(977590, ""), va(977591, "", on=True), va(977592, "", "139"),
        va(979044, "ign", "265"),
        va(982028, "h970367"),            # Speed Extrapolation Method: radial compressor
        va(989367, ""), va(989368, "", on=True),
    ]
    return obj(oid, name, 90, rows, desc)


def remove_link(txt, lid):
    m = re.search(r'\n\s*<link [^>]*id="l%s"[^>]*?(/>|>.*?</link>)' % lid, txt, re.S)
    if not m:
        raise RuntimeError(f"link l{lid} not found")
    return txt[:m.start()] + txt[m.end():]


def build_gtc(t: str) -> str:
    # 1 Fan part -> Compressor part (same id, name, position)
    old = re.search(r'<part [^>]*id="p%s"[^>]*t_id="808"/>' % FAN_PART, t).group(0)
    t = sub1(t, old, old.replace('t_id="808"', 't_id="2"'), "fan part")
    t = sub1(t, obj_block(t, FAN_OBJ), compressor_object(), "fan object")
    log("**Pierburg-ARB** (part p65573, object o60069): template Fan (808) -> Compressor (2), same name, "
        "position and links. Rack Array 0.3|0.5|0.7 with Map3|Map4|Map5 (as the FanSpecs blade positions); "
        "pressure flags static/static; PR look-up; damping model standard (default multiplier). The actuator "
        "that set the Normalized Fan Blade Position now sets the Rack Position (input signal 1 in both). "
        f"Choke Margin Efficiency {CHOKE_EFF} instead of the default 0.60, which lies above the map peak "
        "efficiency (0.31-0.34) and made GT warn 'Choke margin set to -1'. It only feeds the choke margin "
        "result; the supplier lines end before choke, so that result is not physically meaningful here.")
    # 2 FanSpecs no longer used
    blk = re.search(r'\n\s*<object [^>]*id="o%s"[^>]*>.*?</object>' % FANSPECS_OBJ, t, re.S).group(0)
    fs = blk
    t = t.replace(blk, "")
    eff = re.search(r'a_id="5074" text="([^"]*)"', fs).group(1)
    log(f"**Pierburg** (FanSpecs, object o60076): removed, the Compressor references the maps directly. "
        f"Its mechanical efficiency {eff} moves into the heat equation (change 6).")
    # 3 FanMap -> CompressorMap, data unchanged
    for name, oid in MAPS.items():
        blk = obj_block(t, oid)
        desc = re.search(r'<object desc="([^"]*)" id="o%s"' % oid, t)
        full = re.search(r'<object[^>]*id="o%s"[^>]*>.*?</object>' % oid, t, re.S).group(0)
        t = sub1(t, full, compressor_map(oid, name, blk, desc.group(1) if desc else ""), name)
    log("**Map3 / Map4 / Map5** (objects o60079 / o60078 / o60128): template FanMap (116) -> CompressorMap (90). "
        "The arrays Speed, Mass Flow Rate, Pressure Ratio and Isentropic Efficiency are copied unchanged into "
        "Speed (Corrected), Mass Flow Rate (Corrected), Pressure Ratio and Efficiency. Reference values back to "
        "the SAE defaults (1 bar, 298 K, 287 J/kg K, gamma 1.4) the data was corrected with; the R1 reference "
        "values and Speed Multiplier 2.185 are no longer needed. Minimum Efficiency "
        f"{EFF_MIN} (floor for extrapolated efficiency; with 0.01 the efficiency collapsed to about 0 below "
        "6000 rpm at PR about 1 and the open-bench transients ran away thermally). Maximum Speed (Extrapolated) = "
        f"{RPMMAX_FACTOR:g} x the highest corrected speed line, so inlet gas colder than the 80 degC of the maps is "
        "not clipped (GT scaling-law extrapolation); "
        "no overblown model (default); radial compressor; pre-process plots on.")
    # 3b smoothed maps from smooth_maps.py as new CompressorMap objects; the Compressor uses these
    sm_path = SMOOTHED_JSON
    if not sm_path.exists():
        raise SystemExit(f"{sm_path} missing: run smooth_maps.py first")
    sm = json.loads(sm_path.read_text(encoding="utf-8"))
    mi = re.search(r'<map_info [^>]*next_obj="(\d+)"', t)
    next_obj = int(mi.group(1))
    for name, oid in MAPS.items():
        raw = obj_block(t, oid)
        d = sm["maps"][name]
        raw_pr = [float(x) for x in re.search(r'<va a_id="1117"[^>]*><!\[CDATA\[(.*?)\]\]>', raw, re.S).group(1).split("|")]
        if len(raw_pr) != len(d["pr"]) or max(abs(a - b) for a, b in zip(raw_pr, d["pr_raw"])) > 1e-9:
            raise SystemExit(f"{name}: smoothed file was made from different raw data ({sm['source']})")
        new = raw.replace(f'id="o{oid}" name="{name}"', f'id="o{next_obj}" name="{name}-smoothed"')
        new = set_va(new, "1117", cdata="|".join(f"{v:.12g}" for v in d["pr"]))
        new = set_va(new, "1118", cdata="|".join(f"{v:.9g}" for v in d["eff"]))
        full = re.search(r'<object[^>]*id="o%s"[^>]*>.*?</object>' % oid, t, re.S).group(0)
        t = sub1(t, full, full + "\n        " + re.sub(r'<object desc="[^"]*" ', "<object ", new), name + " smoothed")
        next_obj += 1
    for name, oid in MAPS.items():     # raw maps are not used any more; the raw data stays in 2032.gtc
        full = re.search(r'\n\s*<object[^>]*id="o%s"[^>]*>.*?</object>' % oid, t, re.S).group(0)
        t = sub1(t, full, "", f"remove raw {name}")
    t = sub1(t, mi.group(0), mi.group(0).replace(f'next_obj="{mi.group(1)}"', f'next_obj="{next_obj}"'), "next_obj")
    log("**Map3-smoothed / Map4-smoothed / Map5-smoothed** (new CompressorMap objects, ids from the map_info "
        f"counter): copies of Map3/4/5 with Pressure Ratio and Efficiency replaced by the smoothed values from "
        f"`03_Python/smooth_maps.py` (`output/maps/{SMOOTHED_JSON.name}`, created {sm['created']}): shape-constrained "
        "P-splines per speed line, PR strictly decreasing with flow, efficiency >= "
        f"{sm['eta_floor']}, smoothing by GCV; speed and flow values unchanged. The Compressor's Map Object "
        "array now points to the smoothed maps; the raw Map3/4/5 objects are removed (unused; the raw supplier data stays in the original 2032.gtc, git 4f9a767, which `smooth_maps.py` reads). Per-line "
        "changes: `output/maps/SMOOTHING.md`.")

    # 4 shaft: Compressor must link directly to the shaft, so the RigidConn goes
    t = remove_link(t, "70072")
    old = re.search(r'<link end_id="%s" id="l70071" name_start="1" start_id="%s" type="1"/>' % (RIGID_PART, SHAFT_PART), t).group(0)
    t = sub1(t, old, f'<link end_id="{FAN_PART}" id="l70071" name_end="1" name_start="1" start_id="{SHAFT_PART}" type="1"/>',
             "shaft link")
    t = re.sub(r'\n\s*<part [^>]*id="p%s"[^>]*/>' % RIGID_PART, "", t, count=1)
    if len(re.findall(r'o_id="%s"' % RIGID_OBJ, t)) == 0:
        t = re.sub(r'\n\s*<object id="o%s" name="def" t_id="205"/>' % RIGID_OBJ, "", t, count=1)
    log("**Shaft**: the RigidConn part '3' (p65574) between ShaftTurbo-1 and the blower is removed; link "
        "l70071 now goes directly from ShaftTurbo-1 to Pierburg-ARB (GT: 'Each Compressor part must link "
        "directly (without a connection) to a Shaft* part'). Link l70072 removed.")
    # 5 sensors: Fan signal ids -> Compressor signal ids
    for lid, old_sig, new_sig, what in (("70145", "10", "5", "P_FanTotal: Total Power (Fluid + Driveline) -> Power"),
                                        ("70146", "5", "5", "P_FanFluid: Total Power (Fluid) -> Power")):
        old = re.search(r'<link end_id="\d+" id="l%s" name_start="%s"' % (lid, old_sig), t).group(0)
        t = sub1(t, old, old.replace(f'name_start="{old_sig}"', f'name_start="{new_sig}"'), lid)
    log("**Sensors on the blower**: Speed (signal 1) and Torque (signal 11) keep their ids. P_FanTotal (l70145) "
        "and P_FanFluid (l70146) both read the Compressor 'Power' (signal 5): the Compressor has no driveline "
        "split.")
    # 6 heat equation: drive losses from the compressor power and the FanSpecs drive efficiency
    blk = obj_block(t, "60210")
    new = set_va(blk, "185420", text=f"=Qgc+max(Ptot/({DRIVE_EFF})-Pfluid,0)")
    new = set_va(new, "639990", cdata="Heat gas to coolant (W)|Compressor power (W)|Compressor power (W)")
    t = sub1(t, blk, new, "HeatToCoolant")
    log(f"**HeatToCoolant** (o60210): equation =Qgc+max(Ptot-Pfluid,0) -> =Qgc+max(Ptot/({DRIVE_EFF})-Pfluid,0). "
        "Both inputs are now the compressor power P, so the drive losses are P*(1/0.9024-1) = P_el - P, "
        "the same losses the Fan's driveline term gave in R1 (map eta = P_is/(0.9024 P_el)).")
    # 7 plots requested for the Fan part are template-specific
    t, n = re.subn(r'\n\s*<group id="%s">.*?</group>' % FAN_PART, "", t, count=1, flags=re.S)
    log("**Plots**: the 13 Fan plot requests on Pierburg-ARB (group 65573) are removed; they are Fan-template "
        "plots. GT's own compressor pre-processing plots are switched on in the maps.")
    # 8 template table
    tt = re.search(r'<template_table>.*?</template_table>', t, re.S).group(0)
    ids = set(re.findall(r'<tt id="(\d+)"/>', tt))
    used = set(re.findall(r't_id="(\d+)"', t))
    for tid in ("808", "766", "116", "205"):
        if tid not in used:
            ids.discard(tid)
    ids |= {"2", "90"}
    ind = re.search(r'\n(\s*)<tt ', tt).group(1)
    new_tt = "<template_table>" + "".join(f"\n{ind}<tt id=\"{i}\"/>" for i in sorted(ids, key=int)) + \
        "\n" + ind[:-4] + "</template_table>"
    t = sub1(t, tt, new_tt, "template_table")
    log("**Template table**: + Compressor (2), CompressorMap (90); Fan (808), FanSpecs (766), FanMap (116) and "
        "RigidConn (205) removed where no object uses them any more.")
    return t


def build_gtm(t: str) -> str:
    t = t.replace("2032-R1.gtc", "2032-R2.gtc").replace('templateName="2032-R1"', 'templateName="2032-R2"')
    if "2032-R1" in re.sub(r"<!\[CDATA\[.*?\]\]>", "", t, flags=re.S):
        raise RuntimeError("bench still references 2032-R1")
    log("**Bench** 2032-R2.gtm = 2032-R1.gtm with the compound reference and templateName changed to 2032-R2 "
        "(coolant 10 L/min and CoolantOutlet 60 degC from R1 stay).")
    return t


def main():
    if not SRC_GTC.exists():
        raise SystemExit("run build_r1.py first")
    DST_GTC.write_text(build_gtc(SRC_GTC.read_text(encoding="latin-1")), encoding="latin-1")
    DST_GTM.write_text(build_gtm(SRC_GTM.read_text(encoding="latin-1")), encoding="latin-1")
    md = ["# 2032 revision R2 (Compressor instead of Fan): every change", "",
          f"Built by `03_Python/build_r2.py` from `{SRC_GTC.name}` and `{SRC_GTM.name}` (R1, unchanged). "
          "All R1 changes (R1_CHANGES.md) are included.", ""]
    md += [f"{i}. {c}" for i, c in enumerate(CHANGES, 1)]
    DOCS.mkdir(exist_ok=True)
    (DOCS / "R2_CHANGES.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{DST_GTC}\n{DST_GTM}\n{len(CHANGES)} changes -> {DOCS / 'R2_CHANGES.md'}")


if __name__ == "__main__":
    sys.exit(main())
