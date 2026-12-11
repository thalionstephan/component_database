"""
One GT session per GUI, not per run: the session is started once, reused by later
runs, emptied (documents only) at the end of a run and closed by release_gt_session().

No GT-SUITE: a fake Application with counters stands in for gtisoft.
"""
import pytest

from toolbox.gt_session import GTSessionCache, is_connection_failure, session_alive


class FakeApp:
    def __init__(self, events, name, docs=("a", "b")):
        self.events = events
        self.name = name
        self.alive = True
        self.fail_close = False
        self.gtt = _Gtt()
        self.documents = {d: _Doc(events, f"{name}:{d}") for d in docs}

    @property
    def version(self):
        if not self.alive:
            raise RuntimeError("Application instance is closed.")
        return "2027"

    def close(self, force=False):
        self.events.append(f"{self.name}.close(force={force})")
        if self.fail_close:
            raise RuntimeError("close failed")


class _Gtt:
    units = {"unit": 1}
    unit_categories = {"cat": 2}


class _Doc:
    def __init__(self, events, name):
        self.events, self.name = events, name

    def close(self):
        self.events.append(f"doc_close:{self.name}")


class FakeApplication:
    def __init__(self, events):
        self.events = events
        self.calls = []        # (application_type, port)
        self.made = []

    def get_instance(self, application_type=None, port=None, from_application=None):
        self.calls.append((application_type, port))
        app = FakeApp(self.events, f"{application_type}{len(self.made)}")
        self.made.append(app)
        return app


@pytest.fixture
def gt(ccc, tmp_path, monkeypatch):
    (tmp_path / "1_ProportionalValves" / "Sup").mkdir(parents=True)
    events = []
    Application = FakeApplication(events)
    monkeypatch.setattr(ccc, "load_gt_api", lambda: Application)

    seen = []

    def sequence(run, *a, **k):
        seen.append(run)
        if hooks.get("sequence"):
            hooks["sequence"](run)

    hooks = {}
    monkeypatch.setattr(ccc, "creating_model_sequence", sequence)

    def run(ise=25333, post=25335):
        return ccc.run_model_generation(str(tmp_path), ["1"], True, ise, post, "m.xlsx")

    return run, Application, events, seen, hooks


def _apps_closed(events):
    return [e for e in events if ".close(" in e]


def test_second_run_with_same_ports_reuses_the_session(gt):
    run, Application, events, seen, _ = gt
    run()
    run()
    assert Application.calls == [("gtise", 25333), ("gtpost", 25335)]  # started once in total
    assert seen[0].ise_app is seen[1].ise_app and seen[0].post_app is seen[1].post_app
    assert _apps_closed(events) == []


def test_run_context_is_populated_from_the_reused_session(gt):
    run, Application, events, seen, hooks = gt
    run()
    run()
    for ctx in seen:
        assert ctx.app is ctx.ise_app is Application.made[0]
        assert ctx.post_app is Application.made[1]
        assert ctx.units == {"unit": 1} and ctx.unit_categories == {"cat": 2}


def test_different_ports_close_the_old_session_and_start_a_new_one(gt):
    run, Application, events, seen, _ = gt
    run(25333, 25335)
    run(25400, 25401)
    assert Application.calls == [("gtise", 25333), ("gtpost", 25335),
                                 ("gtise", 25400), ("gtpost", 25401)]
    # old pair closed: POST adapter released (not forced), then ISE forced
    assert _apps_closed(events) == ["gtpost1.close(force=False)", "gtise0.close(force=True)"]
    assert seen[1].ise_app is not seen[0].ise_app


def test_a_dead_session_is_restarted(gt):
    run, Application, events, seen, _ = gt
    run()
    Application.made[0].alive = False          # ISE process gone: liveness raises
    run()
    assert [c[0] for c in Application.calls] == ["gtise", "gtpost", "gtise", "gtpost"]
    assert seen[1].ise_app is Application.made[2]


def test_end_of_run_closes_documents_but_not_the_apps(gt):
    run, Application, events, seen, _ = gt
    run()
    closed_docs = sorted(e for e in events if e.startswith("doc_close"))
    assert closed_docs == sorted(["doc_close:gtise0:a", "doc_close:gtise0:b",
                                  "doc_close:gtpost1:a", "doc_close:gtpost1:b"])
    assert _apps_closed(events) == []


def test_end_of_run_after_an_error_also_keeps_the_apps(gt):
    run, Application, events, seen, hooks = gt
    from toolbox.progress import OperationCancelled

    def cancel(_run):
        raise OperationCancelled("stop")

    hooks["sequence"] = cancel
    with pytest.raises(OperationCancelled):
        run()
    assert _apps_closed(events) == []
    assert len([e for e in events if e.startswith("doc_close")]) == 4


def test_a_connection_failure_drops_the_cached_session(gt, ccc):
    run, Application, events, seen, hooks = gt

    # The per-supplier backstop swallows ordinary errors, so the failure is
    # observed through the liveness probe: the ISE dies in the middle of the run.
    hooks["sequence"] = lambda r: setattr(r.ise_app, "alive", False)
    run()
    assert ccc._gt_session.has_session() is False
    assert _apps_closed(events) == ["gtpost1.close(force=False)", "gtise0.close(force=True)"]
    hooks["sequence"] = None
    run()
    assert Application.calls[2:] == [("gtise", 25333), ("gtpost", 25335)]


def test_is_connection_failure_classifies_exceptions():
    class Py4JNetworkError(Exception):
        pass

    assert is_connection_failure(Py4JNetworkError("x"))
    assert is_connection_failure(ConnectionResetError())
    assert is_connection_failure(RuntimeError("Application instance is closed."))
    assert not is_connection_failure(ValueError("bad model"))
    assert not is_connection_failure(None)


def test_session_alive_probe_never_raises():
    events = []
    app = FakeApp(events, "x")
    assert session_alive(app, app) is True
    app.alive = False
    assert session_alive(app) is False
    assert session_alive(None) is False
    assert session_alive(object()) is False        # no .version at all


def test_release_closes_both_apps_in_the_original_order_and_clears(gt, ccc):
    run, Application, events, seen, _ = gt
    run()
    events.clear()
    assert ccc.release_gt_session() is True
    # documents of both, then the POST adapter (not forced), then ISE forced
    assert events == ["doc_close:gtpost1:a", "doc_close:gtpost1:b",
                      "doc_close:gtise0:a", "doc_close:gtise0:b",
                      "gtpost1.close(force=False)", "gtise0.close(force=True)"]
    assert ccc._gt_session.has_session() is False
    # a later run starts a new one
    run()
    assert len(Application.calls) == 4


def test_release_with_nothing_cached_is_a_noop(ccc):
    assert ccc.release_gt_session() is False


def test_release_never_raises_when_close_raises():
    cache = GTSessionCache()
    events = []
    cache.acquire(1, 2, lambda a, b: (FakeApp(events, "i"), FakeApp(events, "p")),
                  lambda i, p: None)

    def boom(ise, post):
        raise RuntimeError("close exploded")

    assert cache.release(boom) is True
    assert cache.has_session() is False


def test_release_never_raises_when_app_close_raises(gt, ccc):
    run, Application, events, seen, _ = gt
    run()
    for app in Application.made:
        app.fail_close = True
    assert ccc.release_gt_session() is True
    assert ccc._gt_session.has_session() is False


def test_failed_post_start_closes_the_ise_it_launched(ccc, monkeypatch):
    events = []

    class App(FakeApplication):
        def get_instance(self, application_type=None, port=None, from_application=None):
            if application_type == "gtpost":
                raise RuntimeError("POST would not start")
            return super().get_instance(application_type, port, from_application)

    Application = App(events)
    monkeypatch.setattr(ccc, "load_gt_api", lambda: Application)
    with pytest.raises(RuntimeError, match="POST would not start"):
        ccc.run_model_generation("root", [], True, 25333, 25335, "m.xlsx")
    assert "gtise0.close(force=True)" in events
    assert ccc._gt_session.has_session() is False


def test_release_waits_for_a_session_start_without_deadlock(monkeypatch):
    cache = GTSessionCache()
    monkeypatch.setattr(GTSessionCache, "RELEASE_LOCK_TIMEOUT", 0.05)
    cache._lock.acquire()            # a start in progress on the worker thread
    try:
        assert cache.release(lambda i, p: None) is False
    finally:
        cache._lock.release()


def test_end_of_run_with_a_connection_error_drops_the_session():
    events = []
    cache = GTSessionCache()
    ise, post = FakeApp(events, "i"), FakeApp(events, "p")
    cache.acquire(1, 2, lambda a, b: (ise, post), lambda i, p: events.append("closed"))
    cache.end_of_run(lambda i, p: events.append("closed"),
                     ConnectionResetError("gateway gone"))
    assert events == ["closed"] and cache.has_session() is False
