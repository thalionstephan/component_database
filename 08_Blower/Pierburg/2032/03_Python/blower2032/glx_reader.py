"""Read case RLTs straight from a .glx without the GT-POST API (no GTautomation seat needed).

A .glx is a zip archive holding ``<model>.db`` (SQLite), the model and metadata. Scalar case
results are in table ``tblcaserlt(name, partid, casenumber, unitid, value)``; ``partid`` is
the part name, prefixed with ``<compound part>!`` for parts inside a compound. ``name`` is the
short RLT symbol GT uses internally (e.g. ``fan-masa`` = average mass flow of a Fan part).

Values are returned in SI (Pa, K, kg/s, W, fraction) using the unit ids below.
"""
from __future__ import annotations

import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Optional

B = "HydrogenRecirculationBlower"  # compound part in the test bench
ARB = f"{B}!Pierburg-ARB"

# key -> (part id, short RLT name).  Checked against 01_StandAlone/2032.glx (GT v2026.2).
CASE_RLTS_DB = {
    "speed": (ARB, "fan-rpma"),             # fan speed [rpm]
    "mdot": (ARB, "fan-masa"),              # mass flow [kg/s]
    "p_in_fan": (ARB, "fan-pia"),
    "p_out_fan": (ARB, "fan-poa"),
    "dp_fan": (ARB, "fan-pdif"),            # pressure rise
    "T_in_fan": (ARB, "fan-tia"),
    "T_out_fan": (ARB, "fan-toa"),
    "eff": (ARB, "fan-effa"),               # isentropic efficiency
    "P_is": (ARB, "fan-pwri"),              # isentropic power
    "P_fluid": (ARB, "fan-pwra"),           # total power into the fluid (= P_is / eff)
    "P_drive": (ARB, "fan-pwrd"),           # driveline loss (mechanical efficiency)
    "P_total": (ARB, "fan-totpwr"),         # fluid + driveline
    "N_corr": (ARB, "fan-rca"),             # corrected speed as GT computes it
    "mdot_corr": (ARB, "fan-mca"),          # corrected mass flow as GT computes it
    "blade": (ARB, "fan-ang"),              # blade position = selected map (0.3/0.5/0.7)
    "pr_fan": (ARB, "fan-prma"),            # pressure ratio
    "n_norm": (ARB, "fan-rpmnmx"),          # speed normalised by the map range
    "rho_sensed": (f"{B}!DensityToRackPosition", "input1"),
    "map_pos": (f"{B}!DensityToRackPosition", "output1"),
    "speed_req": (f"{B}!IfThenElse-1-1", "input2"),
    "speed_cmd": (f"{B}!IfThenElse-1-1", "output1"),
    "speed_branch": (f"{B}!IfThenElse-1-1", "activevent"),
    "dp_signal": (f"{B}!deltaP-Blower", "output1"),          # Pout - Pin [Pa]
    "dp_lookup_in": (f"{B}!Lookup-BlowerElectricPower", "input3"),  # what the power lookup sees
    "P_el": (f"{B}!Lookup-BlowerElectricPower", "output1"),  # electrical power [W]
    "Q_table": (f"{B}!HeatTransfereCoolant-1", "output1"),   # original: HeatInput lookup; R1: heat gas -> coolant [W]
    "Q_coolant": (f"{B}!HeatToCoolant", "output1"),          # R1 only: total heat into the coolant [W]
    "T_gas_cooled": (f"{B}!HeatAddition-1-1", "tavl"),
    "Q_gas": (f"{B}!HeatAddition-1-1", "htav"),              # heat added to the gas (negative)
    "cp_gas": (f"{B}!HeatAddition-1-1", "cpavl"),
    "R_gas": (f"{B}!HeatAddition-1-1", "gasconavl"),
    "T_cool": (f"{B}!HeatAddition-1", "tavl"),
    "Q_cool": (f"{B}!HeatAddition-1", "htav"),
    "mdot_cool": ("5", "mflav"),
    "T_cool_out": ("5", "tll"),
    "T_outlet_port": ("13", "tll"),          # gas leaving the compound
    "rho_in": ("Hydrogen", "rhav"),
    "shaft_loss": (f"{B}!ShaftTurbo-1", "powrloss"),
    "ebal": ("Flow 1 (Column 1)", "ebal"),
    "converged": ("Flow 1 (Column 1)", "Convergence"),
    "sim_time": ("Flow 1 (Column 1)", "time"),
}

# GT unit id -> factor to SI
UNIT_TO_SI = {
    0: 1.0, 23: 1.0, 25: 1e5, 285: 100.0,      # -, Pa, bar, mbar
    32: 1.0,                                   # K
    79: 1.0, 80: 1e-3,                         # kg/s, g/s
    102: 1.0, 104: 1e3,                        # W, kW
    264: 0.01,                                 # %
    66: 1.0, 139: 1.0, 115: 1.0, 130: 1.0, 36: 1.0, 19: 1.0,
}


# Fan RLT -> Compressor RLT (R2 replaces the Fan by a Compressor of the same name). Names from the
# RLTVariable table of resrc/gtise2026_db.gtt (template 2). No Compressor RLT for the pressure rise,
# isentropic power or driveline loss: dp_fan is derived from p_out - p_in in read_case_rlts.
FAN_TO_COMPRESSOR = {
    "fan-rpma": "cmp-rpma", "fan-masa": "cmp-masa", "fan-pia": "cmp-pia", "fan-poa": "cmp-poa",
    "fan-tia": "cmp-tia", "fan-toa": "cmp-tot", "fan-effa": "cmp-effa", "fan-pwra": "cmp-pwra-fl",
    "fan-totpwr": "cmp-pwra", "fan-rca": "cmp-rca", "fan-mca": "cmp-mca", "fan-ang": "cmp-rack",
    "fan-prma": "cmp-prsa", "fan-rpmnmx": "cmp-rpmnmx",
}
COMPRESSOR = False
FAN_CASE_RLTS_DB = dict(CASE_RLTS_DB)   # the original bench .glx always uses the Fan names


def use_compressor():
    """Switch the blower result names from the Fan to the Compressor template (model R2)."""
    global COMPRESSOR
    COMPRESSOR = True
    for db in (CASE_RLTS_DB, TIME_RLTS_DB):
        for k, v in list(db.items()):
            if v[0] == ARB:
                if v[1] in FAN_TO_COMPRESSOR:
                    db[k] = (ARB, FAN_TO_COMPRESSOR[v[1]]) + tuple(x.replace("fan", "compressor") for x in v[2:])
                else:
                    del db[k]


def _open_db(glx: Path, tmpdir: str) -> sqlite3.Connection:
    with zipfile.ZipFile(glx) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".db"))
        z.extract(name, tmpdir)
    return sqlite3.connect(str(Path(tmpdir) / name))


def read_case_rlts(glx: Path, wanted: Optional[Dict[str, tuple]] = None) -> Dict:
    """{key: {case: value_SI}} plus 'cases': {case: label}."""
    wanted = wanted or CASE_RLTS_DB
    with tempfile.TemporaryDirectory() as td:
        con = _open_db(Path(glx), td)
        try:
            out: Dict = {"cases": {}}
            try:
                for row in con.execute("select * from tblsimulationcase"):
                    pass
            except sqlite3.Error:
                pass
            for key, (part, rlt) in wanted.items():
                vals = {}
                for case, unit, value in con.execute(
                        "select casenumber, unitid, value from tblcaserlt where partid=? and name=?",
                        (part, rlt)):
                    vals[int(case)] = float(value) * UNIT_TO_SI.get(int(unit), 1.0)
                out[key] = vals
            if COMPRESSOR and not out.get("dp_fan") and out.get("p_in_fan") and out.get("p_out_fan"):
                out["dp_fan"] = {c: out["p_out_fan"][c] - out["p_in_fan"][c]
                                 for c in out["p_in_fan"] if c in out["p_out_fan"]}
            if COMPRESSOR and not out.get("P_is") and out.get("P_fluid") and out.get("eff"):
                out["P_is"] = {c: out["P_fluid"][c] * out["eff"][c] for c in out["P_fluid"] if c in out["eff"]}
            cases = sorted({c for v in out.values() if isinstance(v, dict) for c in v})
            out["cases"] = {c: f"case {c}" for c in cases}
            return out
        finally:
            con.close()


# time series: key -> (part id, short RLT name, label used in the report)
TIME_RLTS_DB = {
    "speed": (ARB, "fan-rpma", "Pierburg-ARB :: fan speed [rpm]"),
    "speed_req": (f"{B}!ElEngineDelay", "output1", "ElEngineDelay :: filtered speed request (speed) [rpm]"),
    "mdot": (ARB, "fan-masa", "Pierburg-ARB :: mass flow [kg/s]"),
    "T_out_fan": (ARB, "fan-toa", "Pierburg-ARB :: fan outlet temperature [K]"),
    "T_outlet_port": ("13", "tll", "13 :: compound outlet temperature [K]"),
    "P_el": (f"{B}!Lookup-BlowerElectricPower", "output1", "Lookup :: electrical power [W]"),
    "Q_table": (f"{B}!HeatTransfereCoolant-1", "output1", "HeatTransfereCoolant :: heat to coolant [W]"),
    "eff": (ARB, "fan-effa", "Pierburg-ARB :: efficiency [-] (power)"),
    "Q_coolant": (f"{B}!HeatToCoolant", "output1", "HeatToCoolant :: heat into coolant (R1) [W]"),
    "speed_cmd": (f"{B}!IfThenElse-1-1", "output1", "IfThenElse-1-1 :: speed branch output [rpm]"),
}


def _decode_java_array(blob: bytes):
    import struct
    i = blob.find(b"xp") + 2
    n = struct.unpack(">i", blob[i:i + 4])[0]
    code = blob[blob.find(b"[") + 1:blob.find(b"[") + 2]
    fmt, size = {b"F": ("f", 4), b"D": ("d", 8), b"I": ("i", 4)}[code]
    return list(struct.unpack(f">{n}{fmt}", blob[i + 4:i + 4 + n * size]))


def read_time_series(glx: Path, wanted: Optional[Dict[str, tuple]] = None) -> Dict:
    """{case: {label: {'t': [...], 'y': [...] (SI)}}} for all cases in the .glx."""
    wanted = wanted or TIME_RLTS_DB
    out: Dict = {}
    with tempfile.TemporaryDirectory() as td:
        con = _open_db(Path(glx), td)
        try:
            times = {int(c): _decode_java_array(v) for c, v in con.execute(
                "select casenumber, vector from tbltimerlt where partid='GLOBAL' and name='time'")}
            for key, (part, rlt, label) in wanted.items():
                for case, unit, vec in con.execute(
                        "select casenumber, unitid, vector from tbltimerlt where partid=? and name=?", (part, rlt)):
                    y = _decode_java_array(vec)
                    f = UNIT_TO_SI.get(int(unit), 1.0)
                    t = times.get(int(case), list(range(len(y))))
                    out.setdefault(int(case), {})[label] = {"t": t[:len(y)], "y": [v * f for v in y]}
        finally:
            con.close()
    return out


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(read_case_rlts(Path(sys.argv[1])), indent=1))
