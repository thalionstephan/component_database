# -*- coding: utf-8 -*-
"""
units.py
--------
The one place for engineering units and sizes in the toolbox (WP-R4):

    canonical(text)                 a unit's internal matching key ("°C" -> "degC"), or None
    DN_TO_MM, OD_TO_MM, G_INCH_TO_DN  the component library's port-size tables (inner bores)
    convert_dn_to_mm(cell)          a port-size cell ("DN15", "OD6", "G 1/2", "12.5") -> mm
    map_dn(d_mm)                    the DN whose inner diameter is nearest to `d_mm`
    convert_flow_to_m3h(v, unit)    a flow value to m^3/h (None and a message when unknown)
    convert_pressure_to_bar(v, unit) a pressure value to bar (None and a message when unknown)

The GT unit ids (the unit table of a GT result file) are in `toolbox.gt_units`.

Spelling (S-6): the text shown or written for a temperature is "°C" everywhere. The key
"degC" that `canonical` returns is an internal matching key only; it is never written.

DN table (D-RF-2): the whole toolbox uses the component library's INNER diameters
(`DN_TO_MM`), also to turn a measured pipe diameter into a DN (`map_dn`).
"""
import re
from typing import Optional

# ---------------------------------------------------------------------------
# Unit normalisation: spelling -> internal key (matching only, never written)
# ---------------------------------------------------------------------------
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


def canonical(text) -> Optional[str]:
    """The unit's canonical key, or None when the spelling is not recognised."""
    key = re.sub(r"\s+", " ", str(text or "")).strip().lower()
    return _CANONICAL.get(key)


# ---------------------------------------------------------------------------
# Port sizes
# ---------------------------------------------------------------------------
DN_TO_MM = {
    "DN2": 2,
    "DN6": 6,
    "DN10": 13.6,
    "DN15": 17.3,
    "DN20": 22.3,
    "DN25": 28.5,
    "DN32": 37.2,
    "DN40": 43.1,
    "DN50": 54.5,
    "DN65": 70.3,
    "DN80": 82.5,
    "DN100": 107.1,
    "DN125": 131.7,
    "DN150": 159.3,
    "DN175": 182.9,
    "DN200": 206.5,
    "DN250": 260.4,
    "DN300": 309.7
}

# DN8 is intentionally absent above. It occurs in supplier data and the
# numeric fallback in convert_dn_to_mm already resolves it to 8.0 mm;
# inventing a DIN 2448 inner diameter here would silently change those cells.

# ----------------------------------------------------------------------
# OD tube sizes (EN 10216-5 / EN ISO 1127 D4-T4) support
# ----------------------------------------------------------------------
# The threaded connections of the port-size definition are named by the tube's
# OUTER diameter ("OD6" = tube 6 x 1.5), but a flow model needs the bore. Each
# entry is therefore OD - 2 x wall, taken from the definition rather than
# computed: the wall thickness does not follow from the nominal size (1.5 mm up
# to OD8, 2 mm to OD22, 2.5 mm at OD28), so it cannot be derived.
#
# Unlike DN there is no numeric fallback for an unlisted OD - reading "OD35" as
# 35 mm would hand the model an outer diameter as a bore, which is the one
# mistake this table exists to prevent.
OD_TO_MM = {
    "OD6":   3.0,    # tube  6 x 1.5
    "OD8":   5.0,    # tube  8 x 1.5
    "OD10":  6.0,    # tube 10 x 2
    "OD12":  8.0,    # tube 12 x 2
    "OD15": 11.0,    # tube 15 x 2
    "OD18": 14.0,    # tube 18 x 2
    "OD22": 18.0,    # tube 22 x 2
    "OD28": 23.0,    # tube 28 x 2.5
    "OD32": 28.0,    # tube 32 x 2    - withdrawn, see OD_WITHDRAWN
    "OD42": 38.0,    # tube 42 x 2    - withdrawn, see OD_WITHDRAWN
}

# Struck from the port-size definition. They stay resolvable on purpose: a
# withdrawn size in a supplier sheet is a data problem, and returning None
# would hand the model no diameter at all. Resolving one warns instead.
OD_WITHDRAWN = frozenset({"OD32", "OD42"})

# ----------------------------------------------------------------------
# G-thread (Whitworth pipe thread, ISO 228) support
# ----------------------------------------------------------------------
# Supplier sheets increasingly give the port size as a G thread instead of a
# DN size. Each G size maps onto its equivalent DN size and is then resolved
# through DN_TO_MM, so "G 1/2" and "DN15" can never disagree about a port.
G_INCH_TO_DN = {
    0.125: "DN6",     # G 1/8"
    0.25:  "DN8",     # G 1/4"
    0.375: "DN10",    # G 3/8"
    0.5:   "DN15",    # G 1/2"
    0.75:  "DN20",    # G 3/4"
    1.0:   "DN25",    # G 1"
    1.25:  "DN32",    # G 1 1/4"
    1.5:   "DN40",    # G 1 1/2"
    2.0:   "DN50",    # G 2"
    2.5:   "DN65",    # G 2 1/2"
    3.0:   "DN80",    # G 3"
    4.0:   "DN100",   # G 4"
}

# Vulgar fractions, as datasheets print them ('G 11/2"').
_VULGAR_FRACTIONS = {
    "⅛": " 1/8",
    "¼": " 1/4",
    "⅜": " 3/8",
    "½": " 1/2",
    "⅝": " 5/8",
    "¾": " 3/4",
    "⅞": " 7/8",
}

# One size designation. Cells sometimes hold two ("G 3/4 G3/4",
# "DN20/DN25"), so designations are matched rather than split - "/" is both a
# fraction bar and a value separator, so splitting on it cannot work.
_DESIGNATION_RE = re.compile(
    r"DN[\s-]*\d+(?:\.\d+)?"                      # DN15, DN 20, DN-15, DN20.0
    r"|\bOD[\s-]*\d+(?:\.\d+)?"                   # OD6, OD 12, OD-22, OD12.0
    r"|G[\s-]*\d+(?:\s*[-\s]\s*\d+\s*/\s*\d+"      # G1 1/2, G1-1/2
    r"|\s*/\s*\d+)?",                             # G1/2, G3/8
    re.IGNORECASE,
)

# The size part of a G designation: optional whole inches, then either a
# fraction or a plain number.
_G_SIZE_RE = re.compile(r"^(?:(\d+)[\s-]+)?(?:(\d+)\s*/\s*(\d+)|(\d+(?:\.\d+)?))$")


def _g_thread_inches(size_text):
    """
    Inches named by the size part of a G designation ("1 1/2" -> 1.5).

    Returns None when the text is not a size, so callers can fall through.
    """
    match = _G_SIZE_RE.match(size_text.strip(" -"))

    if not match:
        return None

    whole, numerator, denominator, plain = match.groups()

    if plain is not None:
        inches = float(plain)
    else:
        try:
            inches = float(numerator) / float(denominator)
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    if whole:
        inches += float(whole)

    return inches


def _designation_to_mm(token):
    """Resolve a single DN, OD or G designation to millimetres, or None."""
    text = token.strip().upper()

    # ---- DN size -----------------------------------------------------
    if text.startswith("DN"):
        digits = text[2:].strip(" -")

        try:
            size = float(digits)
        except ValueError:
            return None

        # Only a whole nominal size may hit the table: int() would map DN2.4 to DN2.
        key = "DN" + str(int(size)) if size.is_integer() else None

        if key in DN_TO_MM:
            return DN_TO_MM[key]

        # Not in the table (e.g. DN8): read the nominal size as millimetres.
        try:
            return float(digits)
        except ValueError:
            return None

    # ---- OD tube size ------------------------------------------------
    if text.startswith("OD"):
        digits = text[2:].strip(" -")

        try:
            size = float(digits)
        except ValueError:
            return None

        # A fractional tube size must not resolve through its truncated entry.
        key = "OD" + str(int(size)) if size.is_integer() else None

        if key not in OD_TO_MM:
            print(f"[WARNING] No bore listed for tube size {token.strip()!r}")
            return None

        if key in OD_WITHDRAWN:
            print(f"[WARNING] {key} is struck from the port-size definition; "
                  f"resolving it to its bore {OD_TO_MM[key]} mm anyway")

        return OD_TO_MM[key]

    # ---- G thread ----------------------------------------------------
    if text.startswith("G"):
        inches = _g_thread_inches(text[1:])

        if inches is None:
            return None

        dn = G_INCH_TO_DN.get(round(inches, 4))

        if dn is None:
            print(f"[WARNING] No DN equivalent for thread size {token.strip()!r}")
            return None

        return _designation_to_mm(dn)

    return None


def is_size_designation(value):
    """
    True when a raw cell names a port size (DN15, OD6, G 1/2) rather than a
    number.

    Such a cell carries no unit of its own, which is why the unit handling in
    call_variable_mapping() has to recognise it.
    """
    if not isinstance(value, str):
        return False

    text = value.strip().upper()

    for glyph, replacement in _VULGAR_FRACTIONS.items():
        text = text.replace(glyph, replacement)

    return bool(_DESIGNATION_RE.match(text))


def convert_dn_to_mm(value):
    """
    Resolve a port-size cell to a diameter in millimetres.

    Accepts the three forms of the port-size definition:

      * DN sizes  - "DN15", "DN 20", "DN-15", "DN20.0" -> DIN 2448 bore.
      * OD sizes  - "OD6", "OD 12", "OD-22" -> the tube bore from OD_TO_MM,
        NOT the outer diameter the designation names.
      * G threads - "G1/2", "G 3/4", "G 1 1/2", "G2" -> mapped to the DN
        equivalent per ISO 228 and then resolved through DN_TO_MM, so the two
        spellings of one port always give the same diameter.

    A bare number is already a diameter in millimetres and passes through.

    A cell holding two designations resolves only when both mean the same size
    ("G 3/4 G3/4"). Genuinely different pairs ("G3/8 G1/2", "DN20/DN25") stay
    unresolved, because silently picking one of them would be a guess.
    """
    if value is None:
        return None

    raw = str(value).strip()

    if not raw:
        return None

    # German decimal commas, and vulgar fractions as datasheets print them.
    text = raw.replace(",", ".")

    for glyph, replacement in _VULGAR_FRACTIONS.items():
        text = text.replace(glyph, replacement)

    tokens = _DESIGNATION_RE.findall(text)

    if tokens:
        sizes = []

        for token in tokens:
            mm = _designation_to_mm(token)

            if mm is not None and mm not in sizes:
                sizes.append(mm)

        if len(sizes) == 1:
            return sizes[0]

        if len(sizes) > 1:
            print(f"[WARNING] {raw!r} names {len(sizes)} different sizes "
                  f"{sizes} - a port size cell must name exactly one")
            return None

        print(f"[WARNING] Could not resolve size designation {raw!r}")
        return None

    # A plain number is already in millimetres.
    try:
        return float(text)
    except ValueError:
        print(f"[WARNING] Could not resolve size designation {raw!r}")
        return None


def _dn_number(key: str) -> int:
    return int(key[2:])


# The sizes the pipe table offers: every DN of `DN_TO_MM` (D-RF-2 its inner diameters;
# Q-RF-1, owner 2026-12-08: DN2, DN6, DN10, DN175, DN250 and DN300 as well).
PIPE_TABLE_DNS = tuple(sorted(_dn_number(k) for k in DN_TO_MM))


def map_dn(d_mm):
    """The pipe-table DN (`PIPE_TABLE_DNS`) whose INNER diameter in `DN_TO_MM` is nearest
    to `d_mm`.

    Selection rule (unchanged from the two former copies; the diameters are the
    library's inner ones): the smallest absolute difference wins, in ascending DN order, so
    an exact tie goes to the smaller DN. `None` gives `None`. Example: 37.2 mm is DN32.
    """
    if d_mm is None:
        return None
    return min(PIPE_TABLE_DNS, key=lambda dn: abs(DN_TO_MM["DN%d" % dn] - d_mm))


# ---------------------------------------------------------------------------
# Flow and pressure
# ---------------------------------------------------------------------------
def convert_flow_to_m3h(value, unit):

    if unit in ["L/s", "l/s"]:
        return value * 3.6

    elif unit in ["L/min", "l/min"]:
        # 1 L/min = 0.06 m³/h. Used by 10 supplier sheets (filters, check
        # valves, mass-flow sensors) whose Volume Flow column is in L/min.
        return value * 0.06

    elif unit in ["L/h", "l/h"]:
        return value * 0.001

    elif unit in ["m^3/s", "m³/s"]:
        return value * 3600.0

    elif unit in ["m^3/h", "m³/h"]:
        return value

    else:
        print(f"[ERROR] Unknown flow unit: {unit}")
        return None


def convert_pressure_to_bar(value, unit):

    if unit in ["mbar"]:
        return value / 1000.0

    elif unit in ["bar"]:
        return value

    elif unit in ["Pa"]:
        return value / 100000.0

    else:
        print(f"[ERROR] Unknown pressure unit: {unit}")
        return None
