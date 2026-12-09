"""The single diagram palette of the model viewer.

Neutral roles come from the toolbox style (`gui.style`); selection uses the toolbox
accent blue (owner ruling D-RF-5: red only for Delete). Map artwork colours that have
no style equivalent keep their values. Every value is defined once; other names are
aliases.
"""
from gui import style

# Neutrals from the toolbox style.
WHITE = style.PANEL_BG
TEXT = style.TEXT_FG
HINT = style.HINT_FG
NEUTRAL_TINT = style.NEUTRAL_TINT

# Selection: accent blue, light blue for the parts at the other end of a selected part's wires.
SELECT_COLOUR = style.PRIMARY_BG
SELECT_LIGHT = "#90CAF9"
LINK_COLOUR = style.PRIMARY_BG

# Map artwork.
FLOW = "#2F5D8A"                 # flow-path equipment and flow wires
SLATE = "#3E4C59"                # labels, compound text, non-flow equipment
GREY = "#7B8794"                 # mechanical wires, "no results" labels
LIGHT_GREY = "#9AA5B1"           # control symbols, port stubs, compound frame, "loading"
CONTROL_TEXT = "#52606D"
CROSSHAIR = "#CBD2D9"
SIGNAL = "#C9A27A"
BLACK = "#000000"                # orifice ring, current breadcrumb

LABEL_COLOUR = SLATE
PORT_LABEL_COLOUR = SLATE
COMPOUND_TEXT = SLATE
LABEL_NO_RESULTS = GREY
COMPOUND_FRAME = LIGHT_GREY
COMPOUND_FILL = "#FAFBFC"
GRID_COLOUR = "#EEF1F4"
LEGEND_BORDER = "#D9DEE3"

# Wire kinds: (colour, base width in px at scale 1, dash). Flow is the strongest line.
WIRE_STYLES = {
    "flow": (FLOW, 1.5, None),
    "mechanical": (GREY, 1.5, None),
    "signal": (SIGNAL, 1, (4, 3)),
}
WIRE_OTHER = (GREY, 1.5, None)          # thermal, electrical, ... (not specified by the plan)
PORT_WIRE = (LIGHT_GREY, 1, (1, 3))     # boundary-port stubs and cross-map port wires

STATUS_COLOURS = {"loading": LIGHT_GREY, "loaded": "#2F8F46", "none": "#E0A020",
                  "error": "#D12B2B"}

# Tooltip.
TIP_TEXT = "#F5F7FA"
TIP_BG = "#323F4B"

# Symbol categories: (outline, fill).
SYMBOL_FLOW = (FLOW, WHITE)
SYMBOL_SLATE = (SLATE, WHITE)
SYMBOL_ORIFICE = (BLACK, WHITE)
SYMBOL_CONTROL = (LIGHT_GREY, WHITE)

# Fonts: families come from the toolbox style.
FONT_FAMILY = style.FONT[0]
