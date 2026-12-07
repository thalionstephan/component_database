"""
The one assignment of the state-of-charge cases to the template rows SOC-HP and SOC-LP
(register I-26).

Until 2026-11-02 four places each carried their own idea of it: the extractor turned X = -1
into `SoC-HP`, the generic writer read `SOC-LP` as -2 and `SOC-HP` as -1, `parse_case_label`
read `SoC-HP` as -1, and `config.SOC_MAP` (unused) said `SOC-LP` is -1. The real results name
these cases `EoL_-2` and `EoL_-1` and do not say which is high or low, so the assignment is
UNDECIDED, ASSIGNMENT was None: nothing under a SOC row was written, and every consumer asks
this module, so nobody can disagree.

RULED by the owner on 2026-11-03: "-1 is SOC LP and -2 is SOC HP". ASSIGNMENT below is that
ruling and the only place it is written down. Extraction, the case-label parser and the
generic writer follow it; to change it, change it here and nowhere else. Setting it to None
puts every consumer back into the undecided state (SoC rows held back and reported).
"""
from typing import Dict, Optional

ASSIGNMENT: Optional[Dict[int, str]] = {-1: "SOC-LP", -2: "SOC-HP"}

# What the case-label parser returns for a state-of-charge label while undecided. It is not a
# number, so no writer can mistake it for an operating point.
UNASSIGNED = "SOC?"


def confirmed() -> bool:
    return bool(ASSIGNMENT)


def _norm(text) -> str:
    return str(text or "").strip().upper().replace("_", "-").replace(" ", "-")


def row_label(case_number) -> Optional[str]:
    """`SOC-HP` or `SOC-LP` for a case number once the assignment is decided, else None."""
    if not ASSIGNMENT:
        return None
    try:
        return ASSIGNMENT.get(int(case_number))
    except (TypeError, ValueError):
        return None


def case_number(text) -> Optional[int]:
    """The case number a row or case label (`SOC-HP`, `SoC-HP`, `soc hp`) stands for, or
    None while the assignment is undecided or the text is not one of its labels."""
    if not ASSIGNMENT:
        return None
    wanted = _norm(text)
    for number, label in ASSIGNMENT.items():
        if _norm(label) == wanted:
            return number
    return None


def is_soc_label(text) -> bool:
    """Whether `text` reads like a state-of-charge label at all, decided or not."""
    t = _norm(text)
    return t.startswith("SOC") or t in ("HP", "LP")


def extraction_label(case_number) -> Optional[str]:
    """The name the extractor gives a result series whose X is a state-of-charge case
    number (`SoC-HP`), or None while undecided (it then keeps the plain number)."""
    label = row_label(case_number)
    if label is None:
        return None
    return "SoC-" + label.split("-", 1)[1]
