# -*- coding: utf-8 -*-
"""Signal catalog: media map, actuator prefixes, state tables and signal categorisation.

Ported as data from the old `Events_Media_GT_v3.py` (`MEDIA_MAP`, `ACTUATOR_PREFIXES`,
`SENSOR_CATEGORIES`, `state_tooltips`, `gt_sim_state_name`, `categorize_signals`,
`get_media_code_from_signal`, `categorize_gt_sensors`). Kept as plain module data so the
GUI and the tests share one source and a rename needs one edit.
"""
from __future__ import annotations

import logging
from typing import Dict, Iterable, List

logger = logging.getLogger(__name__)

MEDIA_MAP: Dict[str, str] = {
    '1': 'Reformate', '2': 'Air', '3': 'Cooling Water', '4': 'Process Water',
    '5': 'Methanol', '6': 'Offgas', '7': 'Nitrogen', '8': 'Others',
}

# Substring match, as in the old tool (so e.g. "co" also hits "cooling"): kept for
# fidelity; see the open issue in the module report.
ACTUATOR_PREFIXES: List[str] = ['pu', 'co', 'pv', 'ht', 'sv', 'bv', 'pc']

SENSOR_CATEGORIES: Dict[str, List[str]] = {
    'Pressure': ['_p_'],
    'Temperature': ['_t_'],
    'Mass Flow': ['_f_'],
}

# State machine of the simulation (GT) -> "main/sub/step" name.
GT_SIM_STATE_NAME: Dict[int, str] = {
    1: "0/0/0", 2: "20/15/0", 3: "20/20/15", 4: "20/20/20",
    5: "20/20/30", 6: "20/20/40", 7: "20/20/50", 8: "20/30/10",
    9: "20/30/20", 10: "20/30/40", 11: "20/40/0", 12: "25/0/0",
    13: "60/10/10", 14: "60/20/0", 15: "60/30/0",
}

# "main/sub/step" -> "<main> / <sub> / <step>" description (typos of the old tool fixed).
STATE_TOOLTIPS: Dict[str, str] = {
    "5/0/0": "System off /  / ",
    "10/0/0": "Ready to Start /  / ",
    "20/10/20": "Start H2MO / Selftest / Pressure barrier start",
    "20/10/30": "Start H2MO / Selftest / Comp cathode test",
    "20/10/50": "Start H2MO / Selftest / H2MO Purge Reformate path",
    "20/10/55": "Start H2MO / Selftest / H2MO Drain",
    "20/10/60": "Start H2MO / Selftest / Init Purge (FCMO)",
    "20/10/70": "Start H2MO / Selftest / Pressurize",
    "20/10/75": "Start H2MO / Selftest / Pressure Test (FCMO Individually)",
    "20/10/80": "Start H2MO / Selftest / Pressure Test (FCMO) succeeded",
    "20/10/85": "Start H2MO / Selftest / Pressure test (H2MO + Interface area)",
    "20/10/90": "Start H2MO / Selftest / De-pressurize",
    "20/15/0": "Start H2MO / Electrical heating / ",
    "20/20/15": "Start H2MO / Chemical heating / All FCMO comp.run-up",
    "20/20/20": "Start H2MO / Chemical heating / B Chemical heating ",
    "20/20/30": "Start H2MO / Chemical heating / Pressurize Reformate path",
    "20/20/40": "Start H2MO / Chemical heating / N2-Circulation & HT-Coolant Heating",
    "20/20/50": "Start H2MO / Chemical heating / End N2-Circulation",
    "20/30/10": "Start H2MO / Reforming / Start Reforming",
    "20/30/20": "Start H2MO / Reforming / Decrease Secondary Air heater",
    "20/30/40": "Start H2MO / Reforming / Start Selox Operation ",
    "20/40/0": "Start H2MO / SOC / ",
    "30/5/0": "Start FCMO / HT-Preheating / ",
    "30/10/0": "Start FCMO / OCV / ",
    "30/20/0": "Start FCMO / Initial Ramp-up / ",
    "40/10/0": "Operation / Steady Operation / ",
    "40/30/0": "Operation / Ramp-up  / ",
    "40/20/0": "Operation / Ramp-down / ",
    "50/10/0": "Shutdown FCMO / Decrease MeOH / ",
    "50/20/0": "Shutdown FCMO / Bleeding FCMO / ",
    "50/30/0": "Shutdown FCMO / Purging and cooling / ",
    "25/0/0": "Standby /  / ",
    "60/10/0": "Shutdown H2MO / Reforming Ramp-down / ",
    "60/20/0": "Shutdown H2MO / Purging / ",
    "60/30/0": "Shutdown H2MO / Draining / ",
    "99/5/0": "Error / Shutdown waiting for N2 / ",
    "99/10/0": "Error / Purging / ",
    "99/15/0": "Error / Draining / ",
    "99/20/0": "Error / Inertization finished waiting for acknowledge /",
}


def media_of(name: str) -> str:
    """Media name of an H2MO signal name ('Others' when no media digit is found).

    The media code is the first '_'-separated token that is a key of `MEDIA_MAP`
    (e.g. `..._h1_2_p_201` -> '2' -> 'Air').
    """
    for part in name.lower().split('_'):
        if part in MEDIA_MAP:
            return MEDIA_MAP[part]
    return MEDIA_MAP['8']


def _sensor_category(lower: str) -> str:
    for cat, keywords in SENSOR_CATEGORIES.items():
        if any(kw in lower for kw in keywords):
            return cat
    return 'Other'


def categorize_signals(names: Iterable[str]) -> dict:
    """Group measurement channel names like the old tool's sensor tabs.

    Returns ``{'FCMO': [names], 'ELMO': [names], 'H2MO': {media: {'Sensors':
    {'Pressure': [], 'Temperature': [], 'Mass Flow': [], 'Other': []},
    'Actuators': []}}}``. Names are de-duplicated and sorted (the old tool iterated a
    set, so its order was random). A name matching none of fcmo/elmo/h2mo/_h1_ is
    not categorised.
    """
    categories: dict = {'FCMO': [], 'H2MO': {}, 'ELMO': []}
    for signal in sorted(set(names)):
        lower = signal.lower()
        if 'fcmo' in lower:
            categories['FCMO'].append(signal)
        elif 'elmo' in lower:
            categories['ELMO'].append(signal)
        elif 'h2mo' in lower or '_h1_' in lower:
            media = media_of(lower)
            entry = categories['H2MO'].setdefault(media, {
                'Sensors': {'Pressure': [], 'Temperature': [], 'Mass Flow': [], 'Other': []},
                'Actuators': []})
            if any(prefix in lower for prefix in ACTUATOR_PREFIXES):
                entry['Actuators'].append(signal)
            else:
                entry['Sensors'][_sensor_category(lower)].append(signal)
    return categories


def categorize_gt_names(names: Iterable[str]) -> dict:
    """Group legacy-pickle GT sensor names (port of `categorize_gt_sensors`).

    Module by substring ('fx' -> FCMO, 'h1'/'h2mo' -> H2MO, 'elmo' -> ELMO); H2MO is
    split by the media code found as a '.'-separated token. Returns
    ``{'FCMO': [names], 'ELMO': [names], 'H2MO': {media: [names]}}`` (all media keys
    present, as in the old tool).
    """
    result: dict = {'FCMO': [], 'ELMO': [], 'H2MO': {m: [] for m in MEDIA_MAP.values()}}
    for name in sorted(set(names)):
        lower = name.lower()
        if 'fx' in lower:
            result['FCMO'].append(name)
        elif 'h1' in lower or 'h2mo' in lower:
            code = next((p for p in lower.split('.') if p in MEDIA_MAP), '8')
            result['H2MO'][MEDIA_MAP[code]].append(name)
        elif 'elmo' in lower:
            result['ELMO'].append(name)
    return result
