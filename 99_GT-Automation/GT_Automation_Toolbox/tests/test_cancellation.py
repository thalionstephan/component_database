"""
Tests for the 2026-08 cancellation work.

`OperationCancelled` exists so a deliberate cancellation can be told apart from
a genuine failure — both by the GUI (informational dialog, not a red error) and
by backends whose blanket `except Exception` would otherwise swallow it.
"""
import pathlib

import pytest

from toolbox.progress import OperationCancelled, ProgressReporter


class _Widget:
    """Minimal stand-in for a Progressbar / Label."""

    def __init__(self):
        self.state = {}

    def __setitem__(self, key, value):
        self.state[key] = value

    def config(self, **kwargs):
        self.state.update(kwargs)


class _Root:
    def update_idletasks(self):
        pass


class TestOperationCancelledContract:
    """
    The exception type is load-bearing for backwards compatibility: it MUST
    stay a RuntimeError subclass, or existing `except RuntimeError` handlers
    (e.g. around running_simulation()) would stop catching it and change
    behaviour.
    """

    def test_is_a_runtime_error(self):
        assert issubclass(OperationCancelled, RuntimeError)

    def test_is_caught_by_generic_exception_handlers(self):
        try:
            raise OperationCancelled("User cancelled")
        except Exception as exc:
            assert isinstance(exc, OperationCancelled)
        else:
            pytest.fail("should have been caught")


class TestProgressReporter:

    def _reporter(self, cancel_ref):
        return ProgressReporter(_Widget(), _Widget(), cancel_ref, _Root())

    def test_update_passes_through_when_not_cancelled(self):
        self._reporter([False]).update(1, 10, "working")

    def test_update_raises_operation_cancelled(self):
        with pytest.raises(OperationCancelled):
            self._reporter([True]).update(1, 10, "working")

    def test_is_cancelled_reflects_the_flag(self):
        flag = [False]
        reporter = self._reporter(flag)
        assert reporter.is_cancelled() is False
        flag[0] = True
        assert reporter.is_cancelled() is True

    def test_cancel_flag_is_observed_mid_run(self):
        """The GUI thread sets the flag while the worker is already running."""
        flag = [False]
        reporter = self._reporter(flag)
        reporter.update(1, 10, "step 1")
        flag[0] = True
        with pytest.raises(OperationCancelled):
            reporter.update(2, 10, "step 2")


class TestExtractingDataPropagation:
    """
    extracting_data()'s blanket `except Exception` keeps one bad component from
    aborting the whole run — but its Postprocess progress_callback fires INSIDE
    that try, so a cancellation was being swallowed and the run just continued
    to the next component.
    """

    @pytest.fixture
    def glx_dir(self, tmp_path):
        path = tmp_path / "01_Standalone"
        path.mkdir()
        (path / "PV_007-001-0001.glx").write_text("fake glx")
        return path

    @pytest.fixture
    def prepared(self, ccc, glx_dir, tmp_path, monkeypatch):
        # simulation_result_excel is a bare relative filename.
        monkeypatch.chdir(tmp_path)
        from component_creation.core.run_context import RunContext
        run = RunContext(component_type_folder="1_ProportionalValves",
                         supplier_name="Buerkert")
        return ccc, glx_dir, run

    def test_cancellation_propagates(self, prepared):
        ccc, glx_dir, run = prepared

        def cancel(current, total, message):
            raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled):
            ccc.extracting_data(
                run, "007.001.0001", str(glx_dir), "irrelevant.xlsx", 25335, "PV",
                cancel, 1, 10,
            )

    def test_unrelated_error_is_still_swallowed(self, prepared):
        """Regression guard: per-component failures must stay non-fatal."""
        ccc, glx_dir, run = prepared

        def boom(current, total, message):
            raise ValueError("unrelated extraction failure")

        ccc.extracting_data(
            run, "007.001.0001", str(glx_dir), "irrelevant.xlsx", 25335, "PV",
            boom, 1, 10,
        )   # must return normally


class TestProgressReporterThreading:
    """Widgets belong to the Tk thread; a worker must only queue work onto it."""

    class _QueueingRoot:
        def __init__(self):
            self.queued = []
            self.idle_calls = 0

        def after(self, delay, fn):
            self.queued.append(fn)

        def update_idletasks(self):
            self.idle_calls += 1

    def _run_in_worker(self, fn):
        import threading
        errors = []

        def target():
            try:
                fn()
            except BaseException as exc:      # noqa: BLE001 - re-raised below
                errors.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        thread.join()
        return errors

    def test_main_thread_updates_the_widgets_directly(self):
        bar, label, root = _Widget(), _Widget(), self._QueueingRoot()
        ProgressReporter(bar, label, [False], root).update(2, 10, "working")

        assert bar.state == {"maximum": 10, "value": 2}
        assert "20%" in label.state["text"] and "working" in label.state["text"]
        assert root.queued == []

    def test_worker_thread_touches_no_widget_until_the_tk_thread_runs_the_callback(self):
        bar, label, root = _Widget(), _Widget(), self._QueueingRoot()
        reporter = ProgressReporter(bar, label, [False], root)

        errors = self._run_in_worker(lambda: reporter.update(3, 10, "from worker"))

        assert errors == []
        assert bar.state == {} and label.state == {} and root.idle_calls == 0
        assert len(root.queued) == 1

        root.queued[0]()                         # what the Tk main loop does

        assert bar.state == {"maximum": 10, "value": 3}
        assert "from worker" in label.state["text"]
        assert root.idle_calls == 1

    def test_cancellation_still_raises_on_the_worker_thread(self):
        root = self._QueueingRoot()
        reporter = ProgressReporter(_Widget(), _Widget(), [True], root)

        errors = self._run_in_worker(lambda: reporter.update(1, 10, "x"))

        assert len(errors) == 1 and isinstance(errors[0], OperationCancelled)
        assert root.queued == []

    def test_reset_from_a_worker_is_queued_too(self):
        bar, label, root = _Widget(), _Widget(), self._QueueingRoot()
        reporter = ProgressReporter(bar, label, [False], root)

        self._run_in_worker(reporter.reset)
        assert bar.state == {} and len(root.queued) == 1

        root.queued[0]()
        assert bar.state == {"value": 0} and label.state == {"text": "Idle"}
