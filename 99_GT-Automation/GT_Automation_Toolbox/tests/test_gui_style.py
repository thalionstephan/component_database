"""gui.style: contrast (computed here from the WCAG formula) and layout helpers.

Real Tk root, withdrawn; skipped where Tk cannot start.
"""
import tkinter as tk
from tkinter import ttk

import pytest

from gui import style
from toolbox.progress import ProgressReporter


def _lum(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.fixture(scope="module")
def root():
    # The process-wide shared root (tests/mv_tk.py): creating and destroying a Tk() per
    # module makes a later Tk() in the same process fail at random.
    from mv_tk import get_root
    window = get_root()
    if window is None:
        pytest.skip("Tk cannot start here")
    style.apply_theme(window)
    yield window


@pytest.mark.parametrize("fg,bg", [
    (style.ON_ACCENT_FG, style.PRIMARY_BG),
    (style.ON_ACCENT_FG, style.PRIMARY_ACTIVE_BG),
    (style.ON_ACCENT_FG, style.DANGER_BG),
    (style.ON_ACCENT_FG, style.DANGER_ACTIVE_BG),
    (style.HINT_FG, "#F0F0F0"),
])
def test_text_colours_meet_wcag_aa(fg, bg):
    assert contrast(fg, bg) >= 4.5


def test_buttons_use_the_accent_colours_and_grey_out_when_disabled(root):
    button = style.primary_button(root, "Start", lambda: None)
    assert button.cget("bg") == style.PRIMARY_BG
    button.config(state="disabled")
    assert button.cget("bg") == style.DISABLED_ACCENT_BG
    assert contrast(str(button.cget("disabledforeground")), style.DISABLED_ACCENT_BG) >= 4.5
    button.config(state="normal")
    assert button.cget("bg") == style.PRIMARY_BG
    assert style.danger_button(root, "Delete", lambda: None).cget("bg") == style.DANGER_BG


def test_form_row_grid_and_stretch(root):
    frame = style.section(root, "Inputs")
    entry = style.form_row(frame, 2, "Path:", browse=lambda: None)
    assert isinstance(entry, ttk.Entry)
    info = entry.grid_info()
    assert (int(info["row"]), int(info["column"]), info["sticky"]) == (2, 1, "ew")
    cells = {int(w.grid_info()["column"]): w for w in frame.grid_slaves(row=2)}
    assert sorted(cells) == [0, 1, 2]
    assert cells[0].cget("text") == "Path:" and cells[0].grid_info()["sticky"] == "w"
    assert cells[2].cget("text") == "Browse…"
    assert int(frame.columnconfigure(1)["weight"]) == 1


def test_form_row_without_browse_has_no_third_column(root):
    frame = style.section(root, "x")
    combo = ttk.Combobox(frame)
    assert style.form_row(frame, 0, "Mode:", combo) is combo
    assert sorted(int(w.grid_info()["column"]) for w in frame.grid_slaves(row=0)) == [0, 1]


def test_action_bar_puts_cancel_next_to_primary(root):
    go = style.primary_button(root, "Go", lambda: None)
    cancel = style.secondary_button(root, "Cancel", lambda: None)
    bar = style.action_bar(root, go, cancel)
    assert go.master is root and go.grid_info()["in"] is bar
    assert int(go.grid_info()["row"]) == int(cancel.grid_info()["row"])
    assert int(cancel.grid_info()["column"]) == int(go.grid_info()["column"]) + 1


def test_status_row_shows_idle_and_works_with_the_progress_reporter(root):
    frame, bar, label = style.status_row(root)
    assert label.cget("text") == "Idle"
    assert bar.grid_info()["sticky"] == "ew"
    reporter = ProgressReporter(bar, label, [False], root)
    reporter.update(3, 10, "working")      # main thread: applied directly
    assert float(bar["value"]) == 3 and "3/10" in str(label.cget("text"))


def test_hint_label_colour_and_apply_theme_idempotent(root):
    assert str(style.hint_label(root, "hint").cget("foreground")) == style.HINT_FG
    style.apply_theme(root)
    style.apply_theme(root)
