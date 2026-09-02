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
        ccc.component_type_folder = "1_ProportionalValves"
        ccc.supplier_name = "Buerkert"
        return ccc, glx_dir

    def test_cancellation_propagates(self, prepared):
        ccc, glx_dir = prepared

        def cancel(current, total, message):
            raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled):
            ccc.extracting_data(
                "007.001.0001", str(glx_dir), "irrelevant.xlsx", 25335, "PV",
                cancel, 1, 10,
            )

    def test_unrelated_error_is_still_swallowed(self, prepared):
        """Regression guard: per-component failures must stay non-fatal."""
        ccc, glx_dir = prepared

        def boom(current, total, message):
            raise ValueError("unrelated extraction failure")

        ccc.extracting_data(
            "007.001.0001", str(glx_dir), "irrelevant.xlsx", 25335, "PV",
            boom, 1, 10,
        )   # must return normally
