# -*- coding: utf-8 -*-
"""
CalcKv.py — compute Kv per valve/loadpoint (canonical by LONG), fluid-aware
- Prefers meta.fluid from extractor; falls back to parsing fluid code from long name if absent.
- Water/Methanol decided by saturation p(T) when p/T available; else density heuristic.
- Converts gauge (bar g) → absolute internally for physics; PressureDrop already bar (diff).
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Tuple

P_STD = 1.01325
T_STD_K = 273.15
RHO_AIR_STD = 1.293
MMHG_TO_BAR = 0.001333223684

FLUID_RULES = {
    1: {"name": "Reformat",              "rule": "gas"},
    2: {"name": "Air",                   "rule": "gas"},
    3: {"name": "Coolant Water Glycol 50/50", "rule": "liquid"},
    4: {"name": "Water",                 "rule": "sat_based"},
    5: {"name": "Methanol",              "rule": "sat_based"},
    6: {"name": "Exhaust",               "rule": "gas"},
    7: {"name": "Nitrogen",              "rule": "gas"},
    8: {"name": "Hydrogen",              "rule": "gas"},
    9: {"name": "Coolant Glysantin",     "rule": "liquid"},
}

_digit_re = re.compile(r"(\d+)")

def _parse_fluid_code(tag_or_name: str) -> int|None:
    if not tag_or_name:
        return None
    gs = _digit_re.findall(str(tag_or_name))
    if not gs:
        return None
    last = gs[-1]
    if not last:
        return None
    return int(last[0]) if last[0].isdigit() else None

# ---- units helpers ----

def _get_sig(pos_bucket: Dict[str, Any], key_prefix: str):
    if not isinstance(pos_bucket, dict):
        return (None, None)
    for k, payload in pos_bucket.items():
        if isinstance(k, str) and k.startswith(key_prefix) and isinstance(payload, dict):
            return (payload.get("value"), payload.get("unit"))
    return (None, None)

def _to_abs_if_gauge(p_val: float|None, unit: str|None, p_atm_bar: float = 1.0) -> float|None:
    if p_val is None:
        return None
    uk = (unit or "").strip().lower().replace(" ", "")
    if uk in ("barg", "bar_g", "bargauge"):
        return p_val + p_atm_bar
    return p_val

# ---- saturation utilities ----

def _psat_bar_antoine(T_C: float, A: float, B: float, C: float) -> float:
    mmHg = 10.0**(A - B / (C + T_C))
    return mmHg * MMHG_TO_BAR

def _psat_bar_water(T_C: float) -> float|None:
    if 1.0 <= T_C <= 100.0:
        A, B, C = 8.07131, 1730.63, 233.426
        return _psat_bar_antoine(T_C, A, B, C)
    if 100.0 < T_C <= 374.0:
        A, B, C = 8.14019, 1810.94, 244.485
        return _psat_bar_antoine(T_C, A, B, C)
    return None

def _psat_bar_methanol(T_C: float) -> float|None:
    if 10.0 <= T_C <= 150.0:
        A, B, C = 8.08097, 1582.271, 239.726
        return _psat_bar_antoine(T_C, A, B, C)
    return None

def _decide_phase(fluid_code: int|None, p1_abs: float|None, T1_K: float|None, rho_in: float|None) -> Tuple[str, str]:
    def _density_phase():
        if rho_in is None:
            return 'liquid', 'density missing → default liquid'
        return ('liquid', '') if rho_in >= 150.0 else ('gas', '')

    if fluid_code is None or fluid_code not in FLUID_RULES:
        return _density_phase()

    rule = FLUID_RULES[fluid_code]["rule"]
    if rule == 'gas':
        return 'gas', ''
    if rule == 'liquid':
        return 'liquid', ''

    if T1_K is None or p1_abs is None:
        ph, note = _density_phase()
        return ph, 'missing p/T → ' + note

    T_C = T1_K - 273.15
    psat = _psat_bar_water(T_C) if fluid_code == 4 else _psat_bar_methanol(T_C) if fluid_code == 5 else None
    if psat is None:
        ph, note = _density_phase()
        return ph, 'psat correlation out of range → ' + note

    band = 0.02
    if p1_abs > psat + band:
        return 'liquid', ''
    if p1_abs < psat - band:
        return 'gas', ''
    return 'gas', 'near saturation boundary'

# ---- Kv formulas ----

def _kv_liquid(Q_m3h: float, rho_in: float, dp_bar: float) -> float|None:
    if Q_m3h is None or rho_in is None or dp_bar is None:
        return None
    if dp_bar <= 0 or rho_in <= 0 or Q_m3h < 0:
        return None
    return Q_m3h * math.sqrt( (rho_in/1000.0) / dp_bar )

def _kv_gas_from_qN_subcritical(qN_m3h: float, rhoN: float, T1_K: float, p1_bar: float, p2_bar: float) -> float|None:
    if min(qN_m3h, rhoN, T1_K, p1_bar, p2_bar) is None:
        return None
    dp = p1_bar - p2_bar
    if dp <= 0 or p2_bar <= 0:
        return None
    return 0.0019 * qN_m3h * math.sqrt( (rhoN * T1_K)/(p2_bar * dp) )

def _kv_gas_from_qN_choked(qN_m3h: float, rhoN: float, T1_K: float, p1_bar: float) -> float|None:
    if min(qN_m3h, rhoN, T1_K, p1_bar) is None:
        return None
    if p1_bar <= 0:
        return None
    return 0.0039 * qN_m3h * math.sqrt(rhoN * T1_K) / p1_bar

# ---- main API ----

def compute_kv(res_by_long: Dict[str, Any], rhoN_gas: float = RHO_AIR_STD) -> Dict[str, Any]:
    results: Dict[str, Any] = {}

    for comp_key, comp in (res_by_long or {}).items():
        meta = (comp or {}).get('meta', {})
        cases = (comp or {}).get('cases', {})

        valve_type = None
        long_name = str(meta.get('component_long') or comp_key)
        for tok in ("BV","SV","PV","CV","RV"):
            if tok in long_name.upper():
                valve_type = tok; break

        # prefer extractor-provided fluid meta
        fluid_meta = meta.get('fluid') or {}
        fluid_code = fluid_meta.get('code')
        if fluid_code is None:
            fluid_code = _parse_fluid_code(long_name)
        fluid_info = FLUID_RULES.get(fluid_code, {"name": "", "rule": "unknown"}) if fluid_code else {"name": "", "rule": "unknown"}

        if not cases:
            continue

        p_atm_bar = float(meta.get("p_atm_bar", 1.0))
        comp_out = {
            "kv": {}, "method": {}, "notes": {}, "units": {"Kv": "m^3/h"},
            "valve_type": valve_type,
            "fluid": {"code": fluid_code, "name": fluid_info.get("name", ''), "rule": fluid_info.get("rule", ''), "phase": {}}
        }

        for case_name, pos_map in cases.items():
            inlet = (pos_map or {}).get('Hot-Inlet') or (pos_map or {}).get('Cold-Inlet') or (pos_map or {}).get('Inlet') or {}
            outlet = (pos_map or {}).get('Hot-Outet') or (pos_map or {}).get('Cold-Outet') or (pos_map or {}).get('Outlet') or {}

            Q_act, uQ = _get_sig(inlet, 'VolumeFlow')
            m_dot, um = _get_sig(inlet, 'MassFlow')
            rho_in, ur = _get_sig(inlet, 'DensityInlet')
            Tin_C, uT = _get_sig(inlet, 'TemperatureInlet')

            p1_val, u1 = _get_sig(inlet, 'PressureInlet')
            p2_val, u2 = _get_sig(outlet, 'PressureOutlet')
            dp_drop, udp = _get_sig(inlet, 'PressureDrop')

            p1_abs = _to_abs_if_gauge(p1_val, u1, p_atm_bar=p_atm_bar)
            p2_abs = _to_abs_if_gauge(p2_val, u2, p_atm_bar=p_atm_bar)

            if (p1_abs is not None) and (p2_abs is not None):
                dp_bar = p1_abs - p2_abs
            else:
                dp_bar = dp_drop

            if Q_act is None and (m_dot is not None) and (rho_in and rho_in > 0):
                Q_act = m_dot / rho_in

            T1_K = (Tin_C + 273.15) if (Tin_C is not None) else None

            phase, phase_note = _decide_phase(fluid_code, p1_abs, T1_K, rho_in)
            comp_out["fluid"]["phase"][case_name] = phase

            kv_val = None
            method = 'insufficient_data'
            note = phase_note or ''

            if phase == 'liquid':
                if Q_act is not None and rho_in and dp_bar and dp_bar > 0:
                    kv_val = _kv_liquid(Q_m3h=Q_act, rho_in=rho_in, dp_bar=dp_bar)
                    method = 'liquid'
                else:
                    note = (note + '; ' if note else '') + 'Missing Q_act/rho_in/dp for liquid Kv'
            else:
                if Q_act is None and (m_dot is not None) and (rho_in and rho_in > 0):
                    Q_act = m_dot / rho_in
                if (Q_act is not None) and (p1_abs and T1_K):
                    qN = Q_act * (p1_abs / P_STD) * (T_STD_K / T1_K)
                    rhoN_use = rhoN_gas
                    if (rho_in is not None) and (p1_abs) and (T1_K):
                        rhoN_use = rho_in * (T_STD_K / T1_K) * (P_STD / p1_abs)
                    if (p2_abs is not None) and (p1_abs is not None):
                        if p2_abs > p1_abs/2.0:
                            kv_val = _kv_gas_from_qN_subcritical(qN, rhoN_use, T1_K, p1_abs, p2_abs)
                            method = 'gas_sub' if kv_val is not None else 'insufficient_data'
                        else:
                            kv_val = _kv_gas_from_qN_choked(qN, rhoN_use, T1_K, p1_abs)
                            method = 'gas_choked' if kv_val is not None else 'insufficient_data'
                    else:
                        note = (note + '; ' if note else '') + 'Missing p1/p2 for gas Kv'
                else:
                    note = (note + '; ' if note else '') + 'Missing Q_act or p1/T1 for gas Kv'

            comp_out["kv"][case_name] = kv_val
            comp_out["method"][case_name] = method
            if note:
                comp_out["notes"][case_name] = note

        results[comp_key] = comp_out

    return results

# ---- CLI ----

def main():
    ap = argparse.ArgumentParser(description='Compute Kv per valve per case from extractor JSON (by_long).')
    ap.add_argument('--in', dest='inp', required=True, help='Path to canonical res_by_long JSON (output of main pipeline).')
    ap.add_argument('--out', dest='outp', required=True, help='Where to write kv_results.json')
    ap.add_argument('--rhoN', dest='rhoN', type=float, default=RHO_AIR_STD, help='Default standard gas density (kg/m^3) if normalization not possible.')
    args = ap.parse_args()

    data = json.loads(Path(args.inp).read_text(encoding='utf-8'))
    kv = compute_kv(data, rhoN_gas=args.rhoN)
    Path(args.outp).parent.mkdir(parents=True, exist_ok=True)
    Path(args.outp).write_text(json.dumps(kv, indent=2), encoding='utf-8')
    print(f"Wrote {args.outp} with Kv results for {len(kv)} components.")

if __name__ == '__main__':
    main()
