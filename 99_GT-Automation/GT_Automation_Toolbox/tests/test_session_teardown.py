"""
Tests for the 2026-08 GT-SUITE session / license-seat teardown fixes.

Three of the five tools used to leak a license seat. These tests assert the
invariant that matters: **however a run ends, the session gets closed.**
"""
import pathlib

import pytest


# ======================================================================
# Version Update — run_model_update()
# ======================================================================

@pytest.fixture
def gt_tree(tmp_path):
    """A folder tree with one normal .gtc and one old-version .gtc."""
    sub = tmp_path / "Supplier" / "007.001.0001"
    sub.mkdir(parents=True)
    (sub / "PV_007-001-0001.gtc").write_text("x")
    (sub / "PV_007-001-0001-V2025.gtc").write_text("x")   # deleted by the pre-pass
    return tmp_path


@pytest.fixture
def run_update(fake_gtisoft, gt_tree, monkeypatch):
    """Call run_model_update() against the fake GT session."""
    monkeypatch.setenv("GTIHOME", r"C:\Program Files\GTI")
    events, fake_app_cls = fake_gtisoft
    from version_updated.core.model_update_core import run_model_update

    def _run(progress_callback=None):
        return run_model_update(
            str(gt_tree), 25333, True, True, False, progress_callback
        )

    return _run, events, fake_app_cls


def _session_closed(events):
    return any(e.startswith("app_closed") for e in events)


class TestVersionUpdateTeardown:

    def test_session_closed_on_success(self, run_update):
        run, events, _ = run_update
        run()
        assert _session_closed(events), "session leaked on the success path"

    def test_session_force_closed(self, run_update):
        """force=True is what actually ends the process and frees the seat."""
        run, events, _ = run_update
        run()
        assert "app_closed:force=True" in events

    def test_session_closed_when_save_as_fails(self, run_update):
        run, events, fake_app_cls = run_update
        fake_app_cls.fail_save = True
        run()
        assert _session_closed(events), "session leaked when save_as raised"

    def test_document_closed_when_save_as_fails(self, run_update):
        """
        doc.close() used to sit AFTER save_as() in the same try, so every
        failed file left another document open inside the session.
        """
        run, events, fake_app_cls = run_update
        fake_app_cls.fail_save = True
        run()
        assert any(e.startswith("doc_closed") for e in events)

    def test_failed_file_is_reported_not_swallowed(self, run_update):
        run, _, fake_app_cls = run_update
        fake_app_cls.fail_save = True
        results = run()
        assert any(r.get("status") == "error" for r in results)

    def test_session_closed_on_cancellation(self, run_update):
        from toolbox.progress import OperationCancelled

        run, events, _ = run_update

        def cancel_immediately(current, total, message):
            raise OperationCancelled("User cancelled")

        with pytest.raises(OperationCancelled):
            run(cancel_immediately)

        assert _session_closed(events), "session leaked when the user cancelled"

    def test_old_version_file_is_deleted(self, run_update, gt_tree):
        run, _, _ = run_update
        run()
        remaining = [p.name for p in gt_tree.rglob("*.gtc")]
        assert "PV_007-001-0001-V2025.gtc" not in remaining
        assert "PV_007-001-0001.gtc" in remaining

    def test_gtihome_validated_before_any_deletion(self, gt_tree, monkeypatch, fake_gtisoft):
        """
        Deletion is irreversible, so a missing GTIHOME must fail BEFORE the
        pre-pass removes anything.
        """
        monkeypatch.delenv("GTIHOME", raising=False)
        from version_updated.core.model_update_core import run_model_update

        with pytest.raises(Exception, match="GTIHOME"):
            run_model_update(str(gt_tree), 25333, True, True, False, None)

        # The old-version file must still be there.
        assert (gt_tree / "Supplier" / "007.001.0001" /
                "PV_007-001-0001-V2025.gtc").exists()


# ======================================================================
# Piping Automation — HeadlessPipingAutomation.close()
# ======================================================================

class _Doc:
    def __init__(self, log, name, fail=False):
        self._log, self._name, self._fail = log, name, fail

    def close(self):
        if self._fail:
            raise RuntimeError("GT refused to close this document")
        self._log.append(f"closed:{self._name}")


class _App:
    def __init__(self, log):
        self._log = log

    def close(self, force=False):
        self._log.append(f"app_closed:force={force}")


@pytest.fixture
def automation():
    """
    A HeadlessPipingAutomation built WITHOUT __init__ (which would need a live
    GT-SUITE), so we can drive close() over arbitrary partial state.
    """
    from piping_creation.core.automation_core import HeadlessPipingAutomation
    return lambda: object.__new__(HeadlessPipingAutomation)


class TestPipingAutomationTeardown:

    def test_closes_all_three_documents_and_the_app(self, automation):
        log = []
        obj = automation()
        obj.doc = _Doc(log, "template")
        obj.CompLib = _Doc(log, "complib")
        obj.FluidLib = _Doc(log, "fluidlib")
        obj.app = _App(log)

        obj.close()

        assert log == [
            "closed:template", "closed:complib", "closed:fluidlib",
            "app_closed:force=True",
        ]

    def test_bare_instance_does_not_raise(self, automation):
        """
        A run that died before load_libraries_and_documents() has no doc
        attributes. Teardown must never be the thing that raises — note this
        class's __getattr__ imports PipingAutomation on every miss and can
        raise ModuleNotFoundError, which is why close() uses __dict__.
        """
        automation().close()   # must simply return

    def test_app_still_closed_when_a_document_refuses(self, automation):
        """A stuck document must not strand the license seat."""
        log = []
        obj = automation()
        obj.doc = _Doc(log, "template", fail=True)
        obj.app = _App(log)

        obj.close()

        assert "app_closed:force=True" in log

    def test_app_only_instance_is_closed(self, automation):
        """Failure between initialize_gt_environment() and loading libraries."""
        log = []
        obj = automation()
        obj.app = _App(log)
        obj.close()
        assert log == ["app_closed:force=True"]
