"""
WP-D: choosing the GT-SUITE version the creation runs in.

Fake GTIHOME trees in tmp_path; each fake gtsuite.jar is a real zip holding a
`gtisoft` package, so switching the imported package is tested for real.
"""
import sys
import zipfile

import pytest

from toolbox import gt_session
from toolbox.gt_session import GTSessionCache


def _make_install(home, version, marker, py4j=None, with_jar=True):
    ext = home / version / "GTsuite" / "ext"
    ext.mkdir(parents=True)
    if with_jar:
        with zipfile.ZipFile(ext / "gtsuite.jar", "w") as z:
            z.writestr("gtisoft/__init__.py", "")
            z.writestr("gtisoft/core/__init__.py", "")
            z.writestr("gtisoft/core/application.py",
                       f"class Application:\n    VERSION = {marker!r}\n")
    if py4j:
        (ext / "libs").mkdir()
        (ext / "libs" / f"py4j-{py4j}.jar").write_bytes(b"")


def _purge_gtisoft():
    for n in [n for n in sys.modules if n == "gtisoft" or n.startswith("gtisoft.")]:
        del sys.modules[n]


@pytest.fixture
def gtihome(tmp_path, monkeypatch):
    home = tmp_path / "GTI"
    home.mkdir()
    monkeypatch.setenv("GTIHOME", str(home))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(gt_session, "_loaded_jar", None)
    _purge_gtisoft()
    yield home
    _purge_gtisoft()


class TestListing:
    def test_sorted_and_filtered(self, gtihome):
        _make_install(gtihome, "v2027", "27")
        _make_install(gtihome, "v2026", "26")
        _make_install(gtihome, "v2025", "25", with_jar=False)   # no jar
        _make_install(gtihome, "v20xx", "x")                    # name does not match
        _make_install(gtihome, "2024", "24")                    # name does not match
        _make_install(gtihome, "v20266", "5digits")             # name does not match
        (gtihome / "v2030").mkdir()                             # no GTsuite at all
        assert gt_session.installed_gt_versions() == ["v2026", "v2027"]
        assert gt_session.installed_gt_versions(str(gtihome)) == ["v2026", "v2027"]

    def test_unset_or_missing_gtihome(self, monkeypatch, tmp_path):
        monkeypatch.delenv("GTIHOME", raising=False)
        assert gt_session.installed_gt_versions() == []
        assert gt_session.installed_gt_versions(str(tmp_path / "nope")) == []


class TestPy4jJarVersion:
    def test_parses_the_jar_name(self, gtihome):
        _make_install(gtihome, "v2026", "26", py4j="0.10.9.7")
        _make_install(gtihome, "v2027", "27", py4j="0.10.9.9")
        assert gt_session.py4j_jar_version("v2026") == "0.10.9.7"
        assert gt_session.py4j_jar_version("v2027", str(gtihome)) == "0.10.9.9"

    def test_none_when_absent(self, gtihome):
        _make_install(gtihome, "v2026", "26")
        assert gt_session.py4j_jar_version("v2026") is None
        assert gt_session.py4j_jar_version("v2099") is None

    def test_warning_names_both_versions(self, gtihome, monkeypatch):
        _make_install(gtihome, "v2026", "26", py4j="0.10.9.7")
        monkeypatch.setattr(gt_session, "py4j_package_version", lambda: "0.10.9.9")
        msg = gt_session.py4j_mismatch_warning("v2026")
        assert "0.10.9.7" in msg and "0.10.9.9" in msg and "v2026" in msg
        monkeypatch.setattr(gt_session, "py4j_package_version", lambda: "0.10.9.7")
        assert gt_session.py4j_mismatch_warning("v2026") is None


class TestLoadGtApiSwitch:
    def test_switching_version_reimports(self, gtihome):
        _make_install(gtihome, "v2026", "26")
        _make_install(gtihome, "v2027", "27")
        jar26 = str(gtihome / "v2026" / "GTsuite" / "ext" / "gtsuite.jar")
        jar27 = str(gtihome / "v2027" / "GTsuite" / "ext" / "gtsuite.jar")
        assert gt_session.load_gt_api("v2026").VERSION == "26"
        assert jar26 in sys.path
        assert gt_session.load_gt_api("v2027").VERSION == "27"
        assert jar26 not in sys.path and jar27 in sys.path
        assert gt_session.load_gt_api("v2026").VERSION == "26"
        assert jar27 not in sys.path

    def test_old_modules_are_purged(self, gtihome):
        _make_install(gtihome, "v2026", "26")
        _make_install(gtihome, "v2027", "27")
        gt_session.load_gt_api("v2026")
        old = sys.modules["gtisoft.core.application"]
        sys.modules["gtisoft.extra"] = object()
        gt_session.load_gt_api("v2027")
        assert "gtisoft.extra" not in sys.modules
        assert sys.modules["gtisoft.core.application"] is not old

    def test_same_version_does_not_reload(self, gtihome):
        _make_install(gtihome, "v2026", "26")
        first = gt_session.load_gt_api("v2026")
        second = gt_session.load_gt_api("v2026")
        assert first is second
        jar = str(gtihome / "v2026" / "GTsuite" / "ext" / "gtsuite.jar")
        assert sys.path.count(jar) == 1


class _Counter:
    def __init__(self, events, name):
        self.events, self.name = events, name

    @property
    def version(self):
        return "x"


def _cache_with_events():
    events = []

    def start(pi, pp):
        events.append("start")
        return _Counter(events, "ise"), _Counter(events, "post")

    def close(ise, post):
        events.append("close")

    return events, start, close


class TestCacheKeyedByVersion:
    def test_different_version_releases_old_session_first(self):
        events, start, close = _cache_with_events()
        cache = GTSessionCache()
        cache.acquire(1, 2, start, close, version="v2026", log=lambda m: None)
        cache.acquire(1, 2, start, close, version="v2027", log=lambda m: None)
        assert events == ["start", "close", "start"]
        assert cache.version == "v2027"

    def test_same_version_reuses(self):
        events, start, close = _cache_with_events()
        cache = GTSessionCache()
        cache.acquire(1, 2, start, close, version="v2026", log=lambda m: None)
        cache.acquire(1, 2, start, close, version="v2026", log=lambda m: None)
        assert events == ["start"]


class TestRunModelGenerationVersion:
    @pytest.fixture
    def env(self, ccc, tmp_path, monkeypatch):
        (tmp_path / "1_ProportionalValves" / "Sup").mkdir(parents=True)
        events, loads = [], []

        class App:
            version = "x"
            gtt = type("G", (), {"units": {}, "unit_categories": {}})()
            documents = {}

            def close(self, force=False):
                events.append("close")

        class Application:
            @staticmethod
            def get_instance(application_type=None, port=None, from_application=None):
                events.append(f"start:{application_type}")
                return App()

        def fake_load(version=None):
            loads.append(version)
            events.append(f"load:{version}")
            return Application

        monkeypatch.setattr(ccc, "load_gt_api", fake_load)
        monkeypatch.setattr(ccc, "creating_model_sequence", lambda *a, **k: None)
        monkeypatch.setattr(ccc, "_start_ise",
                            lambda Application_, port: Application_.get_instance(
                                application_type="gtise", port=port))

        def run(version):
            return ccc.run_model_generation(str(tmp_path), ["1"], True, 1, 2,
                                            "m.xlsx", gt_version=version)
        return run, events, loads

    def test_version_is_passed_to_load_and_cache(self, env, ccc):
        run, events, loads = env
        run("v2026")
        assert loads == ["v2026"]
        assert ccc._gt_session.version == "v2026"

    def test_version_change_releases_before_loading(self, env, ccc):
        run, events, loads = env
        run("v2026")
        run("v2027")
        # the old session is closed BEFORE the new gtisoft is loaded
        i_load2 = events.index("load:v2027")
        assert "close" in events[:i_load2]
        assert loads == ["v2026", "v2027"]
        assert ccc._gt_session.version == "v2027"

    def test_same_version_keeps_the_session(self, env):
        run, events, loads = env
        run("v2026")
        run("v2026")
        assert events.count("start:gtise") == 1


class TestDefaultSelection:
    @pytest.fixture
    def helper(self):
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import default_gt_version
        return default_gt_version

    def test_configured_when_installed(self, helper):
        assert helper(["v2026", "v2027"], "v2026") == "v2026"

    def test_newest_when_configured_missing(self, helper):
        assert helper(["v2025", "v2026"], "v2027") == "v2026"
        assert helper(["v2026"], None) == "v2026"

    def test_empty_when_none_installed(self, helper):
        assert helper([], "v2027") == ""
