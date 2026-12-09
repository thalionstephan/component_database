"""
Absolute-to-gauge pressure, defined once (WP-3, decision D-WR-3).

The owner ruled 1.0 bar everywhere (`config.ABS_TO_GAUGE_OFFSET`): gauge pressure is
absolute pressure minus 1.0 bar, for every component family. Before this module the
pump, heater and compressor each carried their own 1.01325, the generic populator
subtracted it inline in one place and not at all in another, and the sensor writer
subtracted it from every signal whose name contained "Pressure".

The rule that matters most: the offset belongs to an ABSOLUTE pressure that becomes a
gauge pressure. A pressure DROP is a difference of two pressures; the offset cancels
out of it, so it is never applied to one. `is_absolute_pressure` is what tells the two
apart, by the canonical GLX label ("PressureInlet_bar", "Pressure_bar", ... against
"PressureDrop_bar", "PressureLoss_bar", "Coolant_PressureDrop_bar").
"""
from typing import Any, Optional

from write_results.Pipeline.config import ABS_TO_GAUGE_OFFSET

_DIFFERENCE_WORDS = ("drop", "loss", "diff", "delta")


def is_pressure_drop(label: Any) -> bool:
    """True for a label that names a pressure difference ("PressureDrop_bar",
    "Pressure drop [bar]", "Coolant_PressureDrop_bar")."""
    text = str(label or "").lower()
    return "pressure" in text and any(word in text for word in _DIFFERENCE_WORDS)


def _as_number(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def pressure_drop(p_in: Any, p_out: Any, *, direct: Any = None) -> Optional[float]:
    """The pressure drop of a case: `direct` when the simulation delivered a number,
    otherwise inlet minus outlet when both are numbers, otherwise None.

    The result is NOT clamped (D-RF-3): a negative drop is a real finding of the model and
    is written as it is; the populators list it (`sheet_helpers.report_negative_drop`).
    Inlet and outlet must be on the same basis (both absolute or both gauge); the offset
    cancels out of the difference."""
    drop = _as_number(direct)
    if drop is not None:
        return drop
    a, b = _as_number(p_in), _as_number(p_out)
    if a is None or b is None:
        return None
    return a - b


def to_barg(p_abs: Optional[float]) -> Optional[float]:
    """Absolute pressure [bar(a)] -> gauge pressure [bar(g)]; None when not a number."""
    if p_abs is None:
        return None
    try:
        return float(p_abs) - ABS_TO_GAUGE_OFFSET
    except (TypeError, ValueError):
        return None


def to_bara(p_barg: Optional[float]) -> Optional[float]:
    """Gauge pressure [bar(g)] -> absolute pressure [bar(a)]; None when not a number."""
    if p_barg is None:
        return None
    try:
        return float(p_barg) + ABS_TO_GAUGE_OFFSET
    except (TypeError, ValueError):
        return None


def is_absolute_pressure(label: Any) -> bool:
    """True for a label that names an absolute pressure, False for a drop or any other
    quantity ("PressureInlet_bar", "Pressure_bar", "Coolant_PressureInlet_bar" are
    absolute; "PressureDrop_bar", "PressureLoss_bar", "MassFlow_kgh" are not)."""
    text = str(label or "").lower()
    return "pressure" in text and not any(word in text for word in _DIFFERENCE_WORDS)


def gauge_if_absolute(label: Any, value: Any) -> Any:
    """`value` as gauge pressure when `label` names an absolute pressure; otherwise
    (a drop, a temperature, ...) exactly as it came. A value that is not a number is
    returned unchanged rather than hidden."""
    if not is_absolute_pressure(label):
        return value
    converted = to_barg(value)
    return value if converted is None else converted
