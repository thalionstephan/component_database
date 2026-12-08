"""Tests for model_viewer.core.discovery (hermetic, tmp_path only)."""

from __future__ import annotations

import os

from model_viewer.core.discovery import find_models, glx_for_dat


def _touch(path, data=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _tree(tmp_path):
    _touch(tmp_path / "b" / "deep" / "Beta.dat", b"x")
    _touch(tmp_path / "b" / "deep" / "Beta.glx", b"12345")
    _touch(tmp_path / "a" / "Alpha.dat", b"x")
    _touch(tmp_path / "a" / "Alpha.GLX", b"123")
    _touch(tmp_path / "lone" / "Only.dat", b"x")
    _touch(tmp_path / "lone2" / "Only.glx", b"x")
    _touch(tmp_path / ".venv" / "m" / "Hidden.dat", b"x")
    _touch(tmp_path / ".venv" / "m" / "Hidden.glx", b"x")


def test_pairs_only_sorted_and_pruned(tmp_path):
    _tree(tmp_path)
    res = find_models(tmp_path)
    assert [e.dat.name for e in res] == ["Alpha.dat", "Beta.dat"]
    assert all(".venv" not in str(e.dat) for e in res)


def test_entry_fields_match_stat(tmp_path):
    _tree(tmp_path)
    res = find_models(tmp_path)
    alpha, beta = res
    assert alpha.glx.name == "Alpha.GLX"
    assert alpha.glx_size == 3
    assert beta.glx_size == 5
    assert alpha.glx_mtime == os.stat(tmp_path / "a" / "Alpha.GLX").st_mtime
    assert beta.glx_mtime == os.stat(tmp_path / "b" / "deep" / "Beta.glx").st_mtime


def test_cancel_after_first_directory(tmp_path):
    _tree(tmp_path)
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 1  # let the root directory through, stop afterwards

    res = find_models(tmp_path, cancel=cancel)
    assert len(res) < len(find_models(tmp_path))


def test_glx_for_dat_hit_and_miss(tmp_path):
    _tree(tmp_path)
    assert glx_for_dat(tmp_path / "a" / "Alpha.dat") == tmp_path / "a" / "Alpha.GLX"
    assert glx_for_dat(tmp_path / "b" / "deep" / "Beta.dat") == tmp_path / "b" / "deep" / "Beta.glx"
    assert glx_for_dat(tmp_path / "lone" / "Only.dat") is None
    assert glx_for_dat(tmp_path / "nowhere" / "X.dat") is None


def test_nonexistent_root(tmp_path):
    assert find_models(tmp_path / "missing") == []
