"""
Stage result of process_gtm_model(): postprocessing (extracting_data) must only
run when THIS call ran the simulation, so stale .glx/.err files of an earlier
run can never decide the current component's outcome. Fakes only, no GT-SUITE.
"""
import pytest

from component_creation.core.run_context import RunContext


@pytest.fixture
def sequence(ccc, tmp_path, monkeypatch):
    """creating_model_sequence() with every collaborator faked; returns the call log."""
    calls = {"extract": [], "progress": [], "gtm": []}

    (tmp_path / "PV_x.xlsx").write_text("fake")
    ctx = RunContext(supplier_folder_path=str(tmp_path), supplier_name="Sup",
                     overwrite="yes")
    monkeypatch.setattr(ccc.pd, "ExcelFile", lambda path: object())
    monkeypatch.setattr(ccc, "input_supplier", lambda obj: ["007.001.0001"])
    monkeypatch.setattr(ccc, "sheets_to_build", lambda sheets, mode: list(sheets))
    monkeypatch.setattr(
        ccc, "creating_gtc_model",
        lambda *a, **k: ("x.gtc", str(tmp_path / "01"), "PV", None))
    monkeypatch.setattr(ccc, "extracting_data",
                        lambda *a, **k: calls["extract"].append(a))

    def run(gtm_result, do_simulation=True):
        def fake_gtm(*a, **k):
            calls["gtm"].append(k.get("run_simulation"))
            return gtm_result
        monkeypatch.setattr(ccc, "process_gtm_model", fake_gtm)
        ccc.creating_model_sequence(
            ctx, "PV", "ProportionalValve", None, 25335,
            progress_callback=lambda c, t, m: calls["progress"].append(m),
            current=1, total=1, do_simulation=do_simulation)
        return calls

    return ccc, run


def test_simulation_disabled_skips_extraction(sequence):
    ccc, run = sequence
    calls = run(ccc.GTM_SIM_DISABLED, do_simulation=False)
    assert calls["gtm"] == [False]
    assert calls["extract"] == []
    assert any("simulation disabled" in m for m in calls["progress"])


@pytest.mark.parametrize("reason", ["GTM_NO_TEMPLATE", "GTM_EXISTS"])
def test_early_return_skips_extraction(sequence, reason):
    ccc, run = sequence
    calls = run(getattr(ccc, reason))
    assert calls["extract"] == []
    assert any(getattr(ccc, reason) in m for m in calls["progress"])


def test_simulation_ran_extracts_once(sequence):
    ccc, run = sequence
    calls = run(ccc.GTM_SIMULATED)
    assert len(calls["extract"]) == 1
    assert not any("Postprocess skipped" in m for m in calls["progress"])


def test_process_gtm_model_no_template_returns_reason(ccc, monkeypatch):
    monkeypatch.setattr(ccc, "find_templates", lambda run, name: None)
    result = ccc.process_gtm_model(RunContext(), "x.gtc", "s", "p", "e.xlsx", "PV", "PV", "PV", None)
    assert result == ccc.GTM_NO_TEMPLATE


def test_running_simulation_removes_the_previous_runs_glx_and_err(ccc, tmp_path, monkeypatch):
    """extracting_data judges any .glx/.err in path_01, so the run must clear them first."""
    class _Stop(Exception):
        pass

    class _App:
        class documents:
            @staticmethod
            def open_document(path):
                return object()

        class simulations:
            @staticmethod
            def run_simulation(doc, **kw):
                raise _Stop

    class _Doc:
        def close(self):
            pass

    run = RunContext(app=_App, doc_gtm=_Doc(), model_name="M")
    monkeypatch.setattr(ccc.time, "sleep", lambda s: None)
    for ext in ("dat", "out", "sim", "wrn", "glx", "err"):
        (tmp_path / f"PV_M.{ext}").write_text("old")
    other = tmp_path / "other.glx"
    other.write_text("keep")
    with pytest.raises(_Stop):
        ccc.running_simulation(run, str(tmp_path / "PV_M.gtm"), str(tmp_path), "PV")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["other.glx"]
