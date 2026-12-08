# -*- coding: utf-8 -*-
"""Overlap avoidance of the model map: hand-written geometry for model_viewer.gui.declutter, then
every real model of the repository (every map level) drawn headless through MapCanvas.

Real-model check (skipped without a display or without models): no two visible labels overlap, no
label overlaps a symbol, port square, subassembly frame or the legend, and symbols overlap only
where their GT boxes themselves overlap.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path

import pytest

from mv_tk import get_root

from model_viewer.core.dat_layout import read_layout
from model_viewer.core.discovery import find_models
from model_viewer.gui import declutter as dc
from model_viewer.gui.declutter import LabelItem, SymbolItem, find_overlaps, overlaps


def _area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


# ---------------------------------------------------------------------------
# resolve_symbols
# ---------------------------------------------------------------------------
def test_overlapping_fixed_symbols_shrink_to_floor():
    # two 22 x 22 squares, centres 18 px apart (overlap of 4 px); floor 14 x 14 each
    a = SymbolItem("a", (0, 0, 22, 22), floor=(14, 14))
    b = SymbolItem("b", (18, 0, 40, 22), floor=(14, 14))
    out = dc.resolve_symbols([a, b])
    for k, old in (("a", a.rect), ("b", b.rect)):
        w = out[k][2] - out[k][0]
        assert 14 - 1e-6 <= w < 22                                  # shrunk, not below its floor
        # centre kept
        assert (out[k][0] + out[k][2]) / 2 == pytest.approx((old[0] + old[2]) / 2)
        assert (out[k][1] + out[k][3]) / 2 == pytest.approx((old[1] + old[3]) / 2)
    assert not find_overlaps(out)


def test_shrink_stops_at_floor_when_still_overlapping():
    # 6 px apart: cannot clear at floor 14 x 14; hard fallback (60 %) is allowed to go below it,
    # but a symbol with its floor equal to its size (default) never shrinks.
    a = SymbolItem("a", (0, 0, 22, 22))                              # no floor given: fixed
    b = SymbolItem("b", (6, 0, 28, 22), floor=(14, 14))
    out = dc.resolve_symbols([a, b])
    assert out["a"] == a.rect
    assert out["b"][2] - out["b"][0] < 22
    assert dc.resolve_symbols([a, b], hard_ratio=1.0)["b"][2] - dc.resolve_symbols([a, b], hard_ratio=1.0)["b"][0] \
        == pytest.approx(14)                                         # without the fallback: floor


def test_non_overlapping_symbols_untouched():
    items = [SymbolItem("a", (0, 0, 20, 20), floor=(10, 10)), SymbolItem("b", (30, 0, 50, 20), floor=(10, 10))]
    out = dc.resolve_symbols(items)
    assert out == {"a": (0, 0, 20, 20), "b": (30, 0, 50, 20)}


def test_movable_icon_slides_along_horizontal_wire():
    # a part at floor size sits over the icon; the wire runs y = 10 from x = 0 to x = 200
    part = SymbolItem("p", (40, 0, 62, 22), floor=(22, 22))
    icon = SymbolItem("i", (50, 2, 66, 18), movable=True, floor=(16, 16), anchor=((0, 10), (200, 10)))
    out = dc.resolve_symbols([part, icon])
    assert out["p"] == part.rect                                     # never moves
    assert not find_overlaps(out)
    r = out["i"]
    assert r[1] == icon.rect[1] and r[3] == icon.rect[3]             # stayed on the wire (y unchanged)
    assert r[2] - r[0] == pytest.approx(16)                          # same size, only moved
    cx = (r[0] + r[2]) / 2
    assert 0 <= cx <= 200                                            # inside the segment
    # minimal distance: the icon sits one gap from the part, on the nearer (right) side
    assert r[0] == pytest.approx(62 + dc.SYMBOL_GAP, abs=dc.SLIDE_STEP)


def test_slide_tries_both_directions_and_stays_inside_segment():
    # blocked on the right by a wall of parts, free on the left
    wall = SymbolItem("w", (60, 0, 90, 22), floor=(30, 22))
    icon = SymbolItem("i", (52, 3, 68, 19), movable=True, floor=(16, 16), anchor=((0, 11), (100, 11)))
    out = dc.resolve_symbols([wall, icon])
    assert not find_overlaps(out)
    assert (out["i"][0] + out["i"][2]) / 2 < 60                      # went left
    # a segment too short to clear: stays within it and the overlap is reported, not hidden
    tiny = SymbolItem("t", (52, 3, 68, 19), movable=True, floor=(16, 16), anchor=((56, 11), (70, 11)))
    out = dc.resolve_symbols([wall, tiny], hard_ratio=1.0)
    assert 56 <= (out["t"][0] + out["t"][2]) / 2 <= 70
    assert find_overlaps(out)


def test_only_movable_icons_move():
    a = SymbolItem("a", (0, 0, 22, 22), floor=(22, 22))
    b = SymbolItem("b", (10, 0, 32, 22), floor=(22, 22), anchor=((0, 11), (100, 11)))   # anchor but not movable
    out = dc.resolve_symbols([a, b], hard_ratio=1.0)
    assert out == {"a": a.rect, "b": b.rect}


def test_resolve_is_deterministic():
    items = [SymbolItem(i, (i * 15, 0, i * 15 + 22, 22), movable=(i % 2 == 1), floor=(14, 14),
                        anchor=((0, 11), (300, 11)) if i % 2 else None) for i in range(10)]
    assert dc.resolve_symbols(items) == dc.resolve_symbols(items)


# ---------------------------------------------------------------------------
# place_labels
# ---------------------------------------------------------------------------
BOUNDS = (-1000.0, -1000.0, 1000.0, 1000.0)
SYM = (100.0, 100.0, 120.0, 120.0)


def _label(key="a", w=40.0, h=10.0, symbol=SYM, priority=1):
    return LabelItem(key, w, h, symbol, priority)


def test_label_below_when_free():
    out = dc.place_labels([_label()], [SYM], BOUNDS)
    x, y, anchor = out["a"]
    assert (x, y, anchor) == (110.0, 122.0, "n")                     # centred, 2 px under the symbol


def test_label_above_when_below_blocked():
    blocker = (80.0, 121.0, 140.0, 140.0)
    out = dc.place_labels([_label()], [SYM, blocker], BOUNDS)
    assert out["a"] == (110.0, 98.0, "s")


def test_label_right_then_left_then_hidden():
    below = (80.0, 121.0, 140.0, 140.0)
    above = (80.0, 60.0, 140.0, 99.0)
    out = dc.place_labels([_label()], [SYM, below, above], BOUNDS)
    assert out["a"][2] == "w" and out["a"][0] > SYM[2]
    right = (122.0, 90.0, 200.0, 130.0)
    out = dc.place_labels([_label()], [SYM, below, above, right], BOUNDS)
    assert out["a"][2] == "e" and out["a"][0] < SYM[0]
    left = (30.0, 90.0, 98.0, 130.0)
    # the corner variants below / above are blocked by `below` / `above`, all four sides blocked
    out = dc.place_labels([_label()], [SYM, below, above, right, left], BOUNDS)
    assert out["a"] is None


def test_label_hidden_when_outside_bounds():
    out = dc.place_labels([_label()], [SYM], (60.0, 80.0, 200.0, 124.0))      # no room below
    assert out["a"] is not None and out["a"][2] != "n"
    out = dc.place_labels([_label()], [SYM], (95.0, 95.0, 125.0, 125.0))      # no room anywhere
    assert out["a"] is None


def test_label_priority_order():
    # two labels compete for the same free spot below a shared symbol area: the key part wins
    sym1 = (100.0, 100.0, 120.0, 120.0)
    sym2 = (104.0, 100.0, 124.0, 120.0)
    # surround so that only the "below" spot exists
    walls = [(0.0, 0.0, 300.0, 98.0), (0.0, 0.0, 99.0, 121.0), (125.0, 0.0, 300.0, 121.0)]
    port = _label("port", symbol=sym1, priority=2)
    other = _label("other", symbol=sym2, priority=1)
    key = _label("key", symbol=sym2, priority=0)
    out = dc.place_labels([port, other, key], [sym1, sym2] + walls, (0.0, 0.0, 300.0, 300.0))
    assert out["key"] is not None and out["other"] is None and out["port"] is None
    assert list(out) == ["port", "other", "key"]                    # result keeps the input order
    out = dc.place_labels([port, other], [sym1, sym2] + walls, (0.0, 0.0, 300.0, 300.0))
    assert out["other"] is not None and out["port"] is None


def test_label_avoids_legend_and_other_labels():
    legend = (0.0, 121.0, 400.0, 140.0)
    out = dc.place_labels([_label()], [SYM, legend], BOUNDS)         # legend covers the "below" spot
    assert out["a"] is not None
    box = dc.label_box(_label(), out["a"])
    assert not overlaps(box, legend) and not overlaps(box, SYM)
    # two labels of neighbouring symbols never overlap
    labels = [_label("a", symbol=(100, 100, 120, 120)), _label("b", symbol=(125, 100, 145, 120))]
    out = dc.place_labels(labels, [l.symbol for l in labels], BOUNDS)
    boxes = [dc.label_box(l, out[l.key]) for l in labels if out[l.key]]
    assert len(boxes) == 2 and not overlaps(boxes[0], boxes[1])


def test_place_labels_deterministic():
    labels = [_label(i, symbol=(i * 30.0, 0.0, i * 30.0 + 20.0, 20.0), priority=i % 3) for i in range(12)]
    obstacles = [l.symbol for l in labels]
    assert dc.place_labels(labels, obstacles, BOUNDS) == dc.place_labels(labels, obstacles, BOUNDS)


# ---------------------------------------------------------------------------
# real models
# ---------------------------------------------------------------------------
_REPO = Path(__file__).resolve().parents[3]
_MODELS = find_models(_REPO) if (_REPO / "99_GT-Automation").is_dir() else []


@pytest.fixture(scope="module")
def root():
    r = get_root()
    if r is None:
        pytest.skip("no display")
    return r


def _gt_rects(mc):
    return {k: mc._rect(b, 0.0 if k[0] in ("part", "link") else 14.0) for k, b in mc._boxes.items()}


@pytest.mark.skipif(not _MODELS, reason="no models in the repository")
@pytest.mark.parametrize("entry", _MODELS, ids=[str(m.dat.relative_to(_REPO)) for m in _MODELS])
def test_real_model_levels_have_no_overlaps(root, entry):
    from model_viewer.gui.viewer_window import MapCanvas

    try:
        layout = read_layout(entry.dat)
    except (ValueError, OSError) as exc:
        pytest.skip(f"unreadable: {exc}")
    top = tk.Toplevel(root)
    top.withdraw()
    try:
        mc = MapCanvas(top, layout, lambda s: None, lambda n: None)
        mc.configure(width=1300, height=800)
        mc.pack()
        problems = []
        for level in [""] + sorted(layout.containers):
            mc.set_container(level)
            syms = mc.symbol_rects()
            gts = _gt_rects(mc)
            labels = dict(mc._label_boxes)
            legend = mc._legend_rect
            tag = f"{entry.dat.name}[{level or 'Main'}]"
            for (ka, a), (kb, b) in ((p, q) for i, p in enumerate(labels.items()) for q in list(labels.items())[i + 1:]):
                if overlaps(a, b, -0.5):
                    problems.append(f"{tag}: labels {ka} / {kb}")
            for kl, box in labels.items():
                for ks, rect in syms.items():
                    if overlaps(box, rect, -0.5):
                        problems.append(f"{tag}: label {kl} over symbol {ks}")
                if legend and overlaps(box, legend, -0.5):
                    problems.append(f"{tag}: label {kl} over the legend")
            for ka, kb in find_overlaps(syms, -0.5):
                if not (ka in gts and kb in gts and overlaps(gts[ka], gts[kb])):
                    problems.append(f"{tag}: symbols {ka} / {kb} overlap but their GT boxes do not")
            # the measured text fits the box it was placed in
            for part_id, item in mc._labels.items():
                bb = mc.bbox(item)
                box = labels[("part", part_id)]
                assert bb[0] >= box[0] - 1 and bb[2] <= box[2] + 1 and bb[1] >= box[1] - 1 and bb[3] <= box[3] + 1
        assert not problems, "\n".join(problems[:15])
    finally:
        top.destroy()
