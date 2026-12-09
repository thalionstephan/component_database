"""process_trace range coordinates and build_pair unit mismatch (no Tk needed)."""
import sys
import types

import numpy as np
import pytest

try:
    import tkinter  # noqa: F401
    from gui.tabs import visualization_tab as vt
except Exception:  # pragma: no cover
    pytest.skip("visualization_tab not importable", allow_module_level=True)

from visualization.core import compare, signals

OPTS = {"mode": "None", "param": 0.0, "offset": 10.0}


def _gt():
    t = np.arange(0.0, 6.0, 0.5)
    return signals.Trace("x", t, t * 2, "K", "gt")


def test_native_gt_range_cut_before_shift():
    (p,) = vt.process_trace(_gt(), OPTS, [("S", 1.0, 3.0)], True, True)
    assert p.name == "x @ S"
    assert p.time.min() == 11.0 and p.time.max() == 13.0
    assert np.allclose(p.values, (p.time - 10.0) * 2)


def test_measurement_range_applies_after_shift():
    (p,) = vt.process_trace(_gt(), OPTS, [("S", 11.0, 13.0)], True, False)
    assert p.time.min() == 11.0 and p.time.max() == 13.0
    assert vt.process_trace(_gt(), OPTS, [("S", 1.0, 3.0)], True, False) == []


def test_no_ranges_whole_trace():
    (p,) = vt.process_trace(_gt(), OPTS, (), True, True)
    assert p.time.min() == 10.0 and len(p) == 12
    (m,) = vt.process_trace(_gt(), OPTS, (), False)
    assert m.time.min() == 0.0


def test_build_pair_unit_mismatch(monkeypatch):
    class Mismatch(ValueError):
        pass

    def boom(a, b):
        raise Mismatch("unit K vs bar")

    monkeypatch.setattr(compare, "UnitMismatch", Mismatch, raising=False)
    monkeypatch.setattr(compare, "difference", boom)
    t = np.arange(0.0, 3.0)
    meas = signals.Trace("m", t, t, "K")
    mset = types.SimpleNamespace(trace=lambda n: meas, problems=[])
    spec = {"mset": mset, "pkl": types.SimpleNamespace(traces={"g": signals.Trace("g", t, t, "bar", "gt")}),
            "opts": {"mode": "None", "param": 0.0, "offset": 0.0}}
    m, g, diff, problems = vt.build_pair(spec, "m", "g")
    assert m is not None and g is not None and diff is None
    assert "unit K vs bar" in problems
