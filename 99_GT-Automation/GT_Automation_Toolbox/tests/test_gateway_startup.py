"""
GT-ISE startup: bounded retry that never launches a second instance, and
session cleanup when acquisition fails partway.
"""
import socket
import sys

import pytest


class TestWaitForPort:

    def test_true_when_something_listens(self, ccc):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            assert ccc._wait_for_port(server.getsockname()[1], timeout=1)

    def test_false_when_nothing_listens(self, ccc):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            free_port = probe.getsockname()[1]
        assert not ccc._wait_for_port(free_port, timeout=0, interval=0.01)


class _Application:
    """Application stand-in whose get_instance outcomes are scripted."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def get_instance(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class TestStartIse:

    def test_first_success_needs_no_retry(self, ccc, monkeypatch):
        app = _Application(["ise"])
        monkeypatch.setattr(ccc, "_wait_for_port", lambda *a, **k: pytest.fail("waited"))

        assert ccc._start_ise(app, 25333) == "ise"
        assert len(app.calls) == 1

    def test_retry_waits_for_the_port_then_attaches(self, ccc, monkeypatch):
        waited = []
        monkeypatch.setattr(ccc, "_wait_for_port",
                            lambda port, timeout: waited.append((port, timeout)) or True)
        app = _Application([RuntimeError("Could not launch application"), "ise"])

        assert ccc._start_ise(app, 25333) == "ise"
        assert waited == [(25333, ccc.GATEWAY_RETRY_TIMEOUT)]
        assert [c["port"] for c in app.calls] == [25333, 25333]

    def test_no_second_launch_when_the_port_never_opens(self, ccc, monkeypatch):
        # Retrying while nothing listens would launch another instance.
        monkeypatch.setattr(ccc, "_wait_for_port", lambda *a, **k: False)
        app = _Application([RuntimeError("Could not launch application")])

        with pytest.raises(RuntimeError, match="Could not launch"):
            ccc._start_ise(app, 25333)
        assert len(app.calls) == 1

    def test_retry_is_bounded_to_one(self, ccc, monkeypatch):
        monkeypatch.setattr(ccc, "_wait_for_port", lambda *a, **k: True)
        app = _Application([RuntimeError("one"), RuntimeError("two")])

        with pytest.raises(RuntimeError, match="two"):
            ccc._start_ise(app, 25333)
        assert len(app.calls) == 2


class TestAcquisitionCleanup:

    def test_ise_is_closed_when_post_fails_to_start(self, ccc, fake_gtisoft, monkeypatch):
        events, fake_app_cls = fake_gtisoft
        monkeypatch.setenv("GTIHOME", r"C:\Program Files\GTI")
        # run_model_generation() appends the vendor jar to sys.path for good.
        monkeypatch.setattr(sys, "path", list(sys.path))

        def get_instance(application_type=None, **kwargs):
            if application_type == "gtpost":
                raise RuntimeError("POST would not start")
            return fake_app_cls()

        monkeypatch.setattr(fake_app_cls, "get_instance", staticmethod(get_instance))

        with pytest.raises(RuntimeError, match="POST would not start"):
            ccc.run_model_generation("root", [], True, 25333, 25335, "mapping.xlsx")

        assert "app_closed:force=True" in events, "ISE session leaked after POST failed"


class TestPipingConstructionCleanup:

    def test_session_is_closed_when_construction_fails_after_acquiring_it(
            self, fake_gtisoft, monkeypatch):
        events, fake_app_cls = fake_gtisoft
        monkeypatch.setenv("GTIHOME", r"C:\Program Files\GTI")
        monkeypatch.setattr(sys, "path", list(sys.path))
        # Give the fake session what initialize_gt_environment() reads.
        fake_app_cls.gtt = type("Gtt", (), {"units": {}, "unit_categories": {}})()

        from piping_creation.core.automation_core import HeadlessPipingAutomation

        def failing_initialize_variable(self):
            raise RuntimeError("variable init failed")

        monkeypatch.setattr(HeadlessPipingAutomation, "initialize_variable",
                            failing_initialize_variable)

        with pytest.raises(RuntimeError, match="variable init failed"):
            HeadlessPipingAutomation(25125)

        assert "app_closed:force=True" in events, "session leaked by a failed constructor"


class TestFailureNamesTheOrphan:

    @pytest.mark.parametrize("port_opens", [False, True])
    def test_final_error_warns_about_a_possibly_running_instance(
            self, ccc, monkeypatch, port_opens):
        monkeypatch.setattr(ccc, "_wait_for_port", lambda *a, **k: port_opens)
        app = _Application([RuntimeError("boom"), RuntimeError("boom again")])

        with pytest.raises(RuntimeError) as exc:
            ccc._start_ise(app, 25333)

        assert "may still be running on port 25333" in str(exc.value)
        assert "licence" in str(exc.value)
