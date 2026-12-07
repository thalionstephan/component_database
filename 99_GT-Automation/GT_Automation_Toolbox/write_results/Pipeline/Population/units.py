"""
Unit compatibility between a template header and the signal written under it (WP-2b).

Matching a header to a signal by the quantity it names (`header_key`) is not enough to
write the value: `cp inlet [W/(mK)]` names specific heat and carries a conductivity unit,
`Pressure [bara]` would receive a gauge value, `Temperature [K]` a degree-Celsius one. The
unit written in the header's brackets and the unit the signal is in have to agree BEFORE
the value is written. When they do not, nothing is written and the mismatch is reported.

Only what is needed to decide that is here. A conversion (Pa to bar, K to degC, kg/s to
kg/h) is deliberately NOT done: it belongs to WP-4, and until then a convertible but
different unit is treated like an incompatible one, never converted by guess.

    canonical(text)               the unit's canonical spelling, or None when not recognised
    bracket_unit(header)          the text inside the header's last square brackets, or None
    signal_unit(label)            the unit a canonical GLX label (`PressureInlet_bar`) is in
    header_problem(label, header) None when the header's unit fits the label, else why not
    unit_problem(label, unit)     None when a dataset's unit fits its label, else why not
"""
import re
from typing import Optional

from write_results.Pipeline.Population.pressure import is_absolute_pressure

_CANONICAL = {
    "c": "degC", "°c": "degC", "degc": "degC", "k": "K",
    "bar": "bar", "barg": "barg", "bara": "bara", "mbar": "mbar",
    "pa": "Pa", "kpa": "kPa", "mpa": "MPa",
    "kg/h": "kg/h", "kg/s": "kg/s",
    "m3/h": "m3/h", "m^3/h": "m3/h", "m³/h": "m3/h", "m3/s": "m3/s", "m^3/s": "m3/s",
    "kg/m3": "kg/m3", "kg/m^3": "kg/m3", "kg/m³": "kg/m3",
    "w": "W", "kw": "kW", "mw": "MW",
    "j/(kgk)": "J/(kgK)", "j/kgk": "J/(kgK)", "j/kg-k": "J/(kgK)", "j/(kg-k)": "J/(kgK)",
    "j/(kg·k)": "J/(kgK)", "j/kg·k": "J/(kgK)", "kj/(kgk)": "kJ/(kgK)",
    "w/(mk)": "W/(mK)", "w/mk": "W/(mK)",
    "mole fraction": "fraction", "molefraction": "fraction", "mol/mol": "fraction",
    "fraction": "fraction", "molefrac": "fraction",
}

# The unit a canonical label's trailing token stands for (`PressureInlet_bar` -> bar).
_SUFFIX = {
    "c": "degC", "bar": "bar", "kgh": "kg/h", "m3h": "m3/h", "kgm3": "kg/m3", "w": "W",
    "jkgk": "J/(kgK)", "molf": "fraction", "molefrac": "fraction", "molefraction": "fraction",
}


def canonical(text) -> Optional[str]:
    key = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    return _CANONICAL.get(key)


def bracket_unit(header) -> Optional[str]:
    found = re.findall(r"\[([^\]]*)\]", str(header or ""))
    return found[-1].strip() if found else None


def signal_unit(label) -> Optional[str]:
    text = str(label or "")
    if "_" not in text:
        return None
    return _SUFFIX.get(text.rsplit("_", 1)[1].strip().lower())


def _is_difference(label) -> bool:
    low = str(label or "").lower()
    return "pressure" in low and not is_absolute_pressure(label)


def header_problem(label, header) -> Optional[str]:
    """Why the unit in `header` does not fit the signal `label`; None when it fits or
    when there is nothing to compare (no unit in the header, a label with no unit)."""
    unit = bracket_unit(header)
    expected = signal_unit(label)
    if unit is None or expected is None:
        return None
    found = canonical(unit)
    if found is None:
        return f"the unit [{unit}] of '{header}' is not recognised"
    if is_absolute_pressure(label):
        want = "barg"                       # an absolute pressure is written as gauge pressure
    elif _is_difference(label):
        want = "bar"                        # a pressure drop stays a difference in bar
    else:
        want = expected
    if found != want:
        return f"'{header}' is in {unit} but {label} is written in {want}"
    return None


def unit_problem(label, unit) -> Optional[str]:
    """Why a dataset in `unit` does not fit its plot `label` (the unit its name implies);
    None when they agree, or when either is not known."""
    expected = signal_unit(label)
    found = canonical(unit)
    if expected is None or found is None:
        return None
    if found != expected:
        return f"{label} is expected in {expected} but the dataset is in {unit}"
    return None
