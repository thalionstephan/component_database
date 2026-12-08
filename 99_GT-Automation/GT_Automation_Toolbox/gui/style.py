"""
One look for every tab of the toolbox GUI.

Why: the design review found start buttons in five different styles (bright
green, pure blue, dark green, #FF0000 with white text at 4.0:1, plain), forms
that do not line up, fixed-width fields, a hint colour (#888888 on #F0F0F0,
about 3.2:1) and tk/ttk widgets mixed at random (findings 4-7). Tabs build
their widgets through these helpers instead of choosing colours, fonts and
paddings themselves.

Buttons that carry a colour are tk.Button, because the native Windows ttk theme
ignores button colours. Everything else is ttk. Contrast ratios (WCAG 2.x
relative luminance) are measured, and the test suite re-computes them.
"""
import tkinter as tk
from tkinter import ttk

# Colours. Ratios are for the text colour named on the same line.
PRIMARY_BG = "#1565C0"          # white on it: 5.75:1
PRIMARY_ACTIVE_BG = "#0D47A1"   # white on it: 8.63:1
DANGER_BG = "#C62828"           # white on it: 5.62:1
DANGER_ACTIVE_BG = "#8E0000"    # white on it: 9.77:1
ON_ACCENT_FG = "#FFFFFF"
HINT_FG = "#5F6368"             # on the default #F0F0F0: 5.31:1
DISABLED_ACCENT_BG = "#9E9E9E"  # disabled buttons; text #212121 on it: 6.01:1
_DISABLED_FG = "#212121"        # white on #9E9E9E would be only 2.68:1

# The colour scheme (owner, 2026-12-08: "don't make it too colourful, keep a colour
# scheme and stick to it, make it professional"). One accent (the blue above) for the
# single main action of a tab and for selection; red ONLY for the destructive Delete
# button; everything else neutral. Tabs use these names and no other colour values.
TEXT_FG = "#212121"             # body text on the default #F0F0F0 / white
PANEL_BG = "#FFFFFF"            # text areas, lists, the log
SELECT_TINT = "#E3F2FD"         # selected rows (light accent); #212121 on it: 14.6:1
NEUTRAL_TINT = "#ECEFF1"        # rows that need a second look (e.g. tied pairs)
# Plot lines: a muted palette led by the accent; measurement solid, GT dashed.
PLOT_COLORS = ("#1565C0", "#455A64", "#00838F", "#8D6E63", "#5E35B1", "#9E9D24")

# Spacing (pixels).
PAD_X = 8
PAD_Y = 4
SECTION_PAD = 8

FONT = ("Segoe UI", 9)
_BOLD = ("Segoe UI", 9, "bold")


class _AccentButton(tk.Button):
    """A coloured button that greys itself out when disabled (Tk keeps `bg` otherwise).

    `configure` is overridden as a METHOD on purpose. An earlier version replaced it on
    the instance with a closure that referred back to the button; that made every
    button a reference cycle, which the garbage collector could then free on a worker
    thread, where deleting a Tk object aborts the process (Windows fatal exception
    0x80000003, seen in the test suite on 2026-12-08)."""

    def __init__(self, parent, accent_bg, **kw):
        self._accent_bg = accent_bg
        super().__init__(parent, **kw)
        self._sync_state_look()

    def configure(self, cnf=None, **kw):
        result = super().configure(cnf, **kw)
        if "state" in kw or (isinstance(cnf, dict) and "state" in cnf):
            self._sync_state_look()
        return result

    config = configure

    def _sync_state_look(self):
        disabled = str(self.cget("state")) == "disabled"
        super().configure(bg=DISABLED_ACCENT_BG if disabled else self._accent_bg,
                          cursor="arrow" if disabled else "hand2")


def _accent_button(parent, text, command, bg, active_bg):
    # Callers just use button.config(state="disabled"/"normal").
    return _AccentButton(
        parent, bg, text=text, command=command, bg=bg, fg=ON_ACCENT_FG,
        activebackground=active_bg, activeforeground=ON_ACCENT_FG,
        disabledforeground=_DISABLED_FG, font=_BOLD, relief="flat", bd=0,
        padx=14, pady=4, cursor="hand2")


def primary_button(parent, text, command) -> tk.Button:
    """The one main action of a tab (Start, Run, Generate)."""
    return _accent_button(parent, text, command, PRIMARY_BG, PRIMARY_ACTIVE_BG)


def danger_button(parent, text, command) -> tk.Button:
    """Destructive actions only (Delete). Never for an ordinary start."""
    return _accent_button(parent, text, command, DANGER_BG, DANGER_ACTIVE_BG)


def secondary_button(parent, text, command, **kw) -> ttk.Button:
    """Browse, Cancel and other supporting actions."""
    return ttk.Button(parent, text=text, command=command, **kw)


def section(parent, title) -> ttk.LabelFrame:
    """A titled group; column 1 stretches so entry fields fill the width."""
    frame = ttk.LabelFrame(parent, text=title, padding=SECTION_PAD)
    frame.columnconfigure(1, weight=1)
    return frame


def form_row(parent, row, label, widget=None, *, browse=None, browse_text="Browse…"):
    """Label (col 0), field (col 1, stretching), optional Browse button (col 2).

    `widget` must already have `parent` as its master; None creates a ttk.Entry.
    Returns the widget.
    """
    if widget is None:
        widget = ttk.Entry(parent)
    ttk.Label(parent, text=label).grid(
        row=row, column=0, sticky="w", padx=(0, PAD_X), pady=PAD_Y)
    widget.grid(row=row, column=1, sticky="ew", padx=PAD_X, pady=PAD_Y)
    if browse is not None:
        secondary_button(parent, browse_text, browse).grid(
            row=row, column=2, sticky="e", padx=(PAD_X, 0), pady=PAD_Y)
    parent.columnconfigure(1, weight=1)
    return widget


def hint_label(parent, text) -> ttk.Label:
    """Small explanatory line in the AA-contrast hint colour."""
    return ttk.Label(parent, text=text, foreground=HINT_FG, wraplength=640,
                     justify="left")


def action_bar(parent, primary, cancel=None) -> ttk.Frame:
    """Primary button with Cancel directly beside it. The caller grids/packs the frame."""
    bar = ttk.Frame(parent)
    primary.grid(in_=bar, row=0, column=0, sticky="w")
    if cancel is not None:
        cancel.grid(in_=bar, row=0, column=1, sticky="w", padx=(PAD_X, 0))
    # The buttons were created before `bar` (they share its parent), so in the stacking
    # order they sit BELOW it and the bar would hide them; raise them above it.
    primary.lift(bar)
    if cancel is not None:
        cancel.lift(bar)
    return bar


def status_row(parent):
    """(frame, progressbar, label): bar stretches, label ("Idle") sits to its right.

    ProgressReporter sets bar["maximum"], bar["value"] and label.config(text=...).
    """
    frame = ttk.Frame(parent)
    frame.columnconfigure(0, weight=1)
    bar = ttk.Progressbar(frame, mode="determinate")
    bar.grid(row=0, column=0, sticky="ew", padx=(0, PAD_X))
    label = ttk.Label(frame, text="Idle", width=40, anchor="w")
    label.grid(row=0, column=1, sticky="e")
    return frame, bar, label


def apply_theme(root) -> None:
    """Global ttk defaults: platform theme kept, one font. Safe to call repeatedly."""
    style = ttk.Style(root)
    for name in ("TLabel", "TButton", "TEntry", "TCheckbutton", "TRadiobutton",
                 "TCombobox", "TLabelframe.Label", "TNotebook.Tab"):
        style.configure(name, font=FONT)
