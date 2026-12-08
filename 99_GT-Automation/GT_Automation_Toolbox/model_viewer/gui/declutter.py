# -*- coding: utf-8 -*-
"""
declutter.py
------------
Overlap avoidance for the drawn model map. Pure Python (no Tk): everything works on
screen-space rectangles (x0, y0, x1, y1) so it can be tested with hand-written geometry.

    resolve_symbols(items)                    -> {key: rect}
    place_labels(labels, obstacles, bounds)   -> {key: (x, y, anchor) | None}

GT part positions are never moved. Symbols are first shrunk (towards their floor size), then
connection icons - the only movable symbols - slide along their wire. A label that finds no
free spot is hidden (None); the caller keeps the name in the hover tooltip.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Hashable, Iterable, List, Optional, Sequence, Tuple

Rect = Tuple[float, float, float, float]
Point = Tuple[float, float]

EPS = 1e-6
SYMBOL_GAP = 1.0           # minimum clear distance between two symbols, px
LABEL_GAP = 2.0            # distance between a label and its own symbol, px
LABEL_MARGIN = 0.5         # minimum clear distance of a label to anything else, px
SLIDE_STEP = 0.5
SLIDE_PASSES = 3
SHRINK_PASSES = 6
HARD_RATIO = 0.6           # last resort: shrink to this fraction of the floor size


@dataclass(frozen=True)
class SymbolItem:
    """One drawn symbol. `floor` is the smallest (w, h) it may shrink to (default: its size,
    i.e. it never shrinks). `anchor` is the wire segment ((x0, y0), (x1, y1)) a movable icon
    may slide along."""
    key: Hashable
    rect: Rect
    movable: bool = False
    floor: Optional[Tuple[float, float]] = None
    anchor: Optional[Tuple[Point, Point]] = None


@dataclass(frozen=True)
class LabelItem:
    """One label to place. `w`, `h` are the full box (text plus background padding), `pad` the
    horizontal padding inside it (the text anchor sits `pad` inside the box edge)."""
    key: Hashable
    w: float
    h: float
    symbol: Rect
    priority: int = 1          # 0 key parts and compounds, 1 other parts, 2 ports
    pad: float = 2.0


# ------------------------------------------------------------------ rect helpers
def overlaps(a: Rect, b: Rect, gap: float = 0.0) -> bool:
    """True when the rectangles come closer than `gap` (gap 0: they share area)."""
    return (a[0] < b[2] + gap - EPS and b[0] < a[2] + gap - EPS
            and a[1] < b[3] + gap - EPS and b[1] < a[3] + gap - EPS)


def find_overlaps(rects: Dict[Hashable, Rect], gap: float = 0.0) -> List[Tuple[Hashable, Hashable]]:
    """All overlapping pairs (in dict order);."""
    keys = list(rects)
    out = []
    for i, ka in enumerate(keys):
        a = rects[ka]
        for kb in keys[i + 1:]:
            if overlaps(a, rects[kb], gap):
                out.append((ka, kb))
    return out


def _size(r: Rect) -> Tuple[float, float]:
    return r[2] - r[0], r[3] - r[1]


def _centre(r: Rect) -> Point:
    return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2


def _with_size(r: Rect, w: float, h: float) -> Rect:
    cx, cy = _centre(r)
    return cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2


# ------------------------------------------------------------------ step a: shrink
def _axis_scale(wa: float, wb: float, la: float, lb: float, dist: float, gap: float) -> Tuple[float, bool]:
    """Scale s (<= 1) so that max(wa*s, la) + max(wb*s, lb) <= 2 * (dist - gap).
    Returns (s, feasible); when even the floors do not fit, (floor scale, False)."""
    need = 2.0 * (dist - gap)
    if wa + wb <= need:
        return 1.0, True
    if la + lb > need:
        return 0.0, False
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if max(wa * mid, la) + max(wb * mid, lb) <= need:
            lo = mid
        else:
            hi = mid
    return lo, True


def _shrunk(r: Rect, s: float, floor: Tuple[float, float]) -> Rect:
    w, h = _size(r)
    return _with_size(r, max(w * s, min(floor[0], w)), max(h * s, min(floor[1], h)))


def _shrink_pair(ra: Rect, rb: Rect, fa: Tuple[float, float], fb: Tuple[float, float],
                 gap: float) -> Tuple[Rect, Rect]:
    """Shrink both (centres kept) just enough to clear each other, never below the floors."""
    (ax, ay), (bx, by) = _centre(ra), _centre(rb)
    (wa, ha), (wb, hb) = _size(ra), _size(rb)
    sx, okx = _axis_scale(wa, wb, min(fa[0], wa), min(fb[0], wb), abs(ax - bx), gap)
    sy, oky = _axis_scale(ha, hb, min(fa[1], ha), min(fb[1], hb), abs(ay - by), gap)
    cands = [(s, ok) for s, ok in ((sx, okx), (sy, oky))]
    feasible = [s for s, ok in cands if ok]
    s = max(feasible) if feasible else 0.0
    return _shrunk(ra, s, fa), _shrunk(rb, s, fb)


def _floor_of(it: SymbolItem) -> Tuple[float, float]:
    if it.floor is not None:
        return it.floor
    return _size(it.rect)


# ------------------------------------------------------------------ step b: slide
def _slide(it: SymbolItem, rect: Rect, others: Iterable[Rect], gap: float) -> Rect:
    """Translate an icon along its anchor segment by the smallest distance that clears every
    other rectangle (both directions tried); unchanged when no free position exists."""
    if it.anchor is None:
        return rect
    (x0, y0), (x1, y1) = it.anchor
    length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
    if length < EPS:
        return rect
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    cx, cy = _centre(rect)
    t0 = (cx - x0) * ux + (cy - y0) * uy              # position of the centre along the segment
    near = list(others)

    def free(d: float) -> bool:
        r = (rect[0] + ux * d, rect[1] + uy * d, rect[2] + ux * d, rect[3] + uy * d)
        return not any(overlaps(r, o, gap) for o in near)

    best = None
    for sign in (1.0, -1.0):
        d = SLIDE_STEP
        while True:
            t = t0 + sign * d
            if t < 0.0 or t > length:
                break
            if free(sign * d):
                if best is None or d < abs(best) - EPS:
                    best = sign * d
                break
            d += SLIDE_STEP
    if best is None:
        return rect
    return rect[0] + ux * best, rect[1] + uy * best, rect[2] + ux * best, rect[3] + uy * best


def _shrink_all(keys, rects, floors, gap) -> None:
    for _ in range(SHRINK_PASSES):
        changed = False
        for i, ka in enumerate(keys):
            for kb in keys[i + 1:]:
                if overlaps(rects[ka], rects[kb], gap):
                    na, nb = _shrink_pair(rects[ka], rects[kb], floors[ka], floors[kb], gap)
                    if na != rects[ka] or nb != rects[kb]:
                        rects[ka], rects[kb] = na, nb
                        changed = True
        if not changed:
            break


def _slide_all(keys, by_key, rects, gap) -> None:
    movable = [k for k in keys if by_key[k].movable and by_key[k].anchor is not None]
    for _ in range(SLIDE_PASSES):
        moved = False
        for k in movable:
            others = [rects[o] for o in keys if o != k]
            if any(overlaps(rects[k], o, gap) for o in others):
                new = _slide(by_key[k], rects[k], others, gap)
                if new != rects[k]:
                    rects[k] = new
                    moved = True
        if not moved:
            break


def resolve_symbols(items: Sequence[SymbolItem], gap: float = SYMBOL_GAP,
                    hard_ratio: float = HARD_RATIO) -> Dict[Hashable, Rect]:
    """Resolved rectangle per key. (a) Overlapping symbols shrink about their centres down to
    their floor sizes; (b) overlaps that remain are cleared by sliding movable icons along their
    wire (at most `SLIDE_PASSES` rounds); (c) last resort, where the GT layout leaves less room
    than the floors need (a wire shorter than its icon): shrink further down to `hard_ratio` of
    the floors and slide once more. Non-movable symbols never move. Remaining overlaps can be
    listed with `find_overlaps`."""
    keys = [it.key for it in items]
    by_key = {it.key: it for it in items}
    rects: Dict[Hashable, Rect] = {it.key: it.rect for it in items}
    floors = {k: _floor_of(by_key[k]) for k in keys}
    _shrink_all(keys, rects, floors, gap)
    _slide_all(keys, by_key, rects, gap)
    if find_overlaps(rects, gap):
        # only symbols that declared a floor may go below it; the others (frames, ports) stay fixed
        hard = {k: floors[k] if by_key[k].floor is None else (floors[k][0] * hard_ratio, floors[k][1] * hard_ratio)
                for k in keys}
        _shrink_all(keys, rects, hard, gap)
        _slide_all(keys, by_key, rects, gap)
    return rects


# ------------------------------------------------------------------ labels
def _candidates(lb: LabelItem) -> List[Tuple[Rect, Tuple[float, float, str]]]:
    """(label box, text anchor) in preference order: below, above, right, left, then the
    corner-aligned variants below / above."""
    sx0, sy0, sx1, sy1 = lb.symbol
    cx, cy = (sx0 + sx1) / 2, (sy0 + sy1) / 2
    w, h, g, p = lb.w, lb.h, LABEL_GAP, lb.pad
    out = []
    out.append(((cx - w / 2, sy1 + g, cx + w / 2, sy1 + g + h), (cx, sy1 + g, "n")))
    out.append(((cx - w / 2, sy0 - g - h, cx + w / 2, sy0 - g), (cx, sy0 - g, "s")))
    out.append(((sx1 + g, cy - h / 2, sx1 + g + w, cy + h / 2), (sx1 + g + p, cy, "w")))
    out.append(((sx0 - g - w, cy - h / 2, sx0 - g, cy + h / 2), (sx0 - g - p, cy, "e")))
    out.append(((sx0, sy1 + g, sx0 + w, sy1 + g + h), (sx0 + p, sy1 + g, "nw")))
    out.append(((sx1 - w, sy1 + g, sx1, sy1 + g + h), (sx1 - p, sy1 + g, "ne")))
    out.append(((sx0, sy0 - g - h, sx0 + w, sy0 - g), (sx0 + p, sy0 - g, "sw")))
    out.append(((sx1 - w, sy0 - g - h, sx1, sy0 - g), (sx1 - p, sy0 - g, "se")))
    return out


def label_box(lb: LabelItem, spot: Tuple[float, float, str]) -> Rect:
    """The box a placed label occupies, from its (x, y, anchor) result."""
    x, y, a = spot
    p = lb.pad
    if "w" in a:                                  # text starts at the left: box starts `pad` before it
        x0 = x - p
    elif "e" in a:
        x0 = x + p - lb.w
    else:
        x0 = x - lb.w / 2
    if a.startswith("n"):
        y0 = y
    elif a.startswith("s"):
        y0 = y - lb.h
    else:
        y0 = y - lb.h / 2
    return x0, y0, x0 + lb.w, y0 + lb.h


def place_labels(labels: Sequence[LabelItem], obstacles: Sequence[Rect], bounds: Rect
                 ) -> Dict[Hashable, Optional[Tuple[float, float, str]]]:
    """Choose a free spot for every label. Labels are handled by priority (stable), each takes
    the first candidate that stays inside `bounds` and clear of all obstacles and of the labels
    placed before it; `None` when every candidate is blocked."""
    order = sorted(range(len(labels)), key=lambda i: (labels[i].priority, i))
    placed: List[Rect] = []
    result: Dict[Hashable, Optional[Tuple[float, float, str]]] = {}
    for i in order:
        lb = labels[i]
        chosen = None
        for box, spot in _candidates(lb):
            if box[0] < bounds[0] or box[1] < bounds[1] or box[2] > bounds[2] or box[3] > bounds[3]:
                continue
            if any(overlaps(box, o, LABEL_MARGIN) for o in obstacles):
                continue
            if any(overlaps(box, o, LABEL_MARGIN) for o in placed):
                continue
            chosen = spot
            placed.append(box)
            break
        result[lb.key] = chosen
    return {lb.key: result[lb.key] for lb in labels}
