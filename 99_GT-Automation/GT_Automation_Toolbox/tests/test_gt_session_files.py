"""toolbox.gt_session and toolbox.gt_files, without GT-SUITE."""
import os
import socket
import sys

import pytest

from toolbox import gt_files, gt_session


@pytest.fixture
def fake_gt(tmp_path, monkeypatch):
    """A fake GTIHOME with a `gtisoft` package where the jar would be (a folder stands in)."""
    jar = tmp_path / "v2099" / "GTsuite" / "ext" / "gtsuite.jar"
    pkg = jar / "gtisoft" / "core"
    pkg.mkdir(parents=True)
    (jar / "gtisoft" / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "application.py").write_text("class Application:\n    marker = 'fake'\n")
    monkeypatch.setenv("GTIHOME", str(tmp_path))
    monkeypatch.setattr(sys, "path", [p for p in sys.path if "gtsuite.jar" not in p])
    for name in ("gtisoft", "gtisoft.core", "gtisoft.core.application"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield jar
    for name in ("gtisoft", "gtisoft.core", "gtisoft.core.application"):
        sys.modules.pop(name, None)


class TestLoadGtApi:
    def test_returns_application_from_the_jar_path(self, fake_gt):
        app_cls = gt_session.load_gt_api("v2099")
        assert app_cls.marker == "fake"
        assert os.path.abspath(str(fake_gt)) in sys.path

    def test_path_is_appended_once(self, fake_gt):
        gt_session.load_gt_api("v2099")
        gt_session.load_gt_api("v2099")
        assert sys.path.count(os.path.abspath(str(fake_gt))) == 1

    def test_missing_gtihome(self, monkeypatch):
        monkeypatch.delenv("GTIHOME", raising=False)
        with pytest.raises(EnvironmentError, match="GTIHOME environment variable is not set"):
            gt_session.load_gt_api("v2099")

    def test_version_defaults_to_the_setting(self, fake_gt, monkeypatch):
        from toolbox import config_loader
        monkeypatch.setattr(config_loader, "load_settings",
                            lambda *a, **k: config_loader.Settings(gt_version="v2099"))
        assert gt_session.load_gt_api().marker == "fake"

    def test_default_setting_is_v2026(self):
        from toolbox.config_loader import Settings
        assert Settings().gt_version == "v2026"


class TestWaitForPort:
    def test_true_when_something_listens(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            assert gt_session.wait_for_port(server.getsockname()[1], timeout=1)

    def test_false_when_nothing_listens(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        assert not gt_session.wait_for_port(port, timeout=0, interval=0.01)


class _Doc:
    def __init__(self, events, name, fail=False):
        self.events, self.name, self.fail = events, name, fail

    def close(self):
        self.events.append(f"doc:{self.name}")
        if self.fail:
            raise RuntimeError("boom")


class _App:
    def __init__(self, events, name="app", docs=("a", "b"), fail_doc=None, fail_close=False):
        self.events, self.name, self.fail_close = events, name, fail_close
        self.documents = {d: _Doc(events, f"{name}.{d}", d == fail_doc) for d in docs}

    def close(self, force=False):
        self.events.append(f"close:{self.name}:force={force}")
        if self.fail_close:
            raise RuntimeError("boom")


class TestCloseSession:
    def test_documents_then_app_forced(self):
        ev = []
        assert gt_session.close_session(_App(ev)) is True
        assert ev == ["doc:app.a", "doc:app.b", "close:app:force=True"]

    def test_force_false(self):
        ev = []
        gt_session.close_session(_App(ev), force=False)
        assert ev[-1] == "close:app:force=False"

    def test_never_raises_and_logs(self):
        ev, logs = [], []
        app = _App(ev, fail_doc="a", fail_close=True)
        assert gt_session.close_session(app, log=logs.append) is False
        assert "close:app:force=True" in ev and "doc:app.b" in ev
        assert len(logs) == 2

    def test_broken_documents_mapping(self):
        class Bad:
            documents = None
            def close(self, force=False):
                raise RuntimeError
        assert gt_session.close_session(Bad(), log=lambda m: None) is False

    def test_none_is_a_no_op(self):
        assert gt_session.close_session(None) is False

    def test_documents_first_then_view_unforced_then_owner_forced(self):
        # The order component creation used before WP-R5, kept exactly.
        ev = []
        assert gt_session.close_sessions(_App(ev, "post", ("p",)), _App(ev, "ise", ("i",))) is True
        assert ev == ["doc:post.p", "doc:ise.i",
                      "close:post:force=False", "close:ise:force=True"]

    def test_view_close_failure_does_not_stop_the_owner(self):
        ev = []
        gt_session.close_sessions(_App(ev, "post", (), fail_close=True), _App(ev, "ise", ()),
                                  log=lambda m: None)
        assert ev[-1] == "close:ise:force=True"

    def test_a_view_alone_is_never_forced(self):
        ev = []
        assert gt_session.close_sessions(_App(ev, "post", ()), None) is False
        assert ev == ["close:post:force=False"]


class TestOpenDocument:
    def test_none_raises(self):
        class Docs:
            def open_document(self, path, *a):
                return None
        app = type("A", (), {"documents": Docs()})()
        with pytest.raises(RuntimeError, match="x.glx"):
            gt_session.open_document(app, "x.glx")

    def test_passes_extra_args(self):
        seen = []
        class Docs:
            def open_document(self, *a):
                seen.append(a)
                return "doc"
        app = type("A", (), {"documents": Docs()})()
        assert gt_session.open_document(app, "m.gtc", "rec", True) == "doc"
        assert seen == [("m.gtc", "rec", True)]


@pytest.fixture
def tree(tmp_path):
    for rel in ("a/x.DAT", "a/y.glx", "a/z.txt", "b/c/w.Glx", ".git/k.dat", "b/.venv/v.dat"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    return tmp_path


class TestFindFiles:
    def test_case_insensitive_suffix(self, tree):
        got = {os.path.relpath(p, tree).replace("\\", "/")
               for p in gt_files.find_files(tree, (".dat", ".GLX"))}
        assert got == {"a/x.DAT", "a/y.glx", "b/c/w.Glx", ".git/k.dat", "b/.venv/v.dat"}

    def test_prune(self, tree):
        got = {os.path.relpath(p, tree).replace("\\", "/")
               for p in gt_files.find_files(tree, (".dat",), prune=gt_files.DEFAULT_PRUNE)}
        assert got == {"a/x.DAT"}

    def test_cancel_stops_the_scan(self, tree):
        assert gt_files.find_files(tree, (".dat",), cancel=lambda: True) == []

    def test_sort(self, tree):
        got = gt_files.find_files(tree, (".dat", ".glx"), sort=True)
        assert got == sorted(got, key=str.lower)

    def test_sim_output_suffixes_include_glxlog(self):
        assert ".glxlog" in gt_files.SIM_OUTPUT_SUFFIXES


class TestSafeRemove:
    def test_retries_while_locked(self, monkeypatch):
        calls = []
        def remove(path):
            calls.append(path)
            if len(calls) < 3:
                raise PermissionError
        monkeypatch.setattr(os, "remove", remove)
        monkeypatch.setattr(gt_files.time, "sleep", lambda s: None)
        assert gt_files.safe_remove("f.dat", retries=5, delay=0) is True
        assert len(calls) == 3

    def test_gives_up_after_retries(self, monkeypatch):
        def remove(path):
            raise PermissionError
        monkeypatch.setattr(os, "remove", remove)
        monkeypatch.setattr(gt_files.time, "sleep", lambda s: None)
        assert gt_files.safe_remove("f.dat", retries=2, delay=0) is False

    def test_other_error_is_not_retried(self, monkeypatch):
        calls = []
        def remove(path):
            calls.append(1)
            raise FileNotFoundError
        monkeypatch.setattr(os, "remove", remove)
        assert gt_files.safe_remove("f.dat") is False
        assert len(calls) == 1
