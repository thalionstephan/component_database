"""
Component Creation keeps its run state in an explicit RunContext, one per
run_model_generation call - not in module globals. Fakes only, no GT-SUITE.
"""
import dataclasses
import inspect

import pytest

from component_creation.core.run_context import RunContext
from conftest import FakeDoc, FakePart

REMOVED_GLOBALS = [
    "RootDirectory", "overwrite_yes_no", "selected_input", "ise_app", "post_app",
    "app", "supplier_folder_path", "supplier_name", "component_type_folder",
    "short_name", "component_type", "component_number", "root", "UNITS",
    "UNIT_CATEGORIES", "UNITS_POST", "UNIT_CATEGORIES_POST", "ModelName",
    "doc_gtc", "doc_gtm", "GTCmodel", "GTMmodel", "df", "results_list",
]


class _Gtt:
    units = {"mm": "<mm>"}
    unit_categories = {}


class _FakeApp:
    gtt = _Gtt()


@pytest.fixture
def fake_run(ccc, tmp_path, monkeypatch):
    """run_model_generation() over an empty supplier tree with GT faked out."""
    (tmp_path / "1_ProportionalValves" / "Sup").mkdir(parents=True)

    class FakeApplication:
        @staticmethod
        def get_instance(application_type=None, **kwargs):
            return _FakeApp()

    closed = []
    monkeypatch.setattr(ccc, "load_gt_api", lambda: FakeApplication)
    monkeypatch.setattr(ccc, "_close_gt_sessions",
                        lambda ise, post: closed.append((ise, post)))

    def run(sequence):
        monkeypatch.setattr(ccc, "creating_model_sequence", sequence)
        return ccc.run_model_generation(
            str(tmp_path), ["1"], True, 25333, 25335, "mapping.xlsx")

    return run, closed


def test_the_module_keeps_no_run_state(ccc):
    for name in REMOVED_GLOBALS:
        assert hasattr(ccc, name) is False, name


def test_no_global_statement_is_left(ccc):
    assert "global " not in inspect.getsource(ccc).replace("global-", "")


def test_run_context_has_a_field_per_state_item():
    fields = {f.name for f in dataclasses.fields(RunContext)}
    assert {"root_dir", "overwrite", "ise_app", "post_app", "app",
            "supplier_folder_path", "supplier_name", "component_type_folder",
            "short_name", "component_type", "component_number", "root", "units",
            "unit_categories", "units_post", "unit_categories_post",
            "model_name", "doc_gtc", "doc_gtm", "gtc_model", "gtm_model", "df",
            "results"} <= fields


def test_two_contexts_do_not_share_the_results_list():
    first, second = RunContext(), RunContext()
    first.results.append({"pdm": "1"})
    assert second.results == []


def test_two_runs_share_neither_results_nor_model_state(ccc, fake_run):
    run, closed = fake_run
    seen = []

    def first(ctx, *args, **kwargs):
        seen.append(ctx)
        ccc.save_result(ctx, ctx.supplier_name, "007.001.0001", ctx.short_name, 1.5)
        ctx.doc_gtc = FakeDoc([])
        ctx.model_name = "007-001-0001"

    def second(ctx, *args, **kwargs):
        seen.append(ctx)
        assert ctx.results == []
        assert ctx.doc_gtc is None and ctx.model_name is None

    results_1 = run(first)
    results_2 = run(second)

    assert [r["pdm"] for r in results_1] == ["007.001.0001"]
    assert results_2 == []
    assert seen[0] is not seen[1]
    assert seen[0].supplier_name == seen[1].supplier_name == "Sup"
    assert seen[0].short_name == "PV"
    assert seen[0].units == _FakeApp.gtt.units
    # _FakeApp has no `version`, so the end-of-run liveness probe finds it dead and
    # drops the session each time (reuse itself is covered in test_gt_session_reuse.py)
    assert len(closed) == 2


def test_a_function_gets_its_gt_document_from_the_context(ccc, make_ctx):
    part = FakePart("Gain-1", "MathEquation")
    ctx = make_ctx("PV", [("Normally Open/Close", "NC", None),
                          ("Max. valve angle", 90.0, None)])
    ctx.run.doc_gtc = FakeDoc([part])

    ccc.process_math_equation("Gain-1", "MathEquation", "007.001.0001", ctx)

    assert "EQUATION" in part.attribute_values.written


def test_without_a_document_in_the_context_nothing_else_is_consulted(ccc, make_ctx):
    ctx = make_ctx("PV", [("Normally Open/Close", "NC", None),
                          ("Max. valve angle", 90.0, None)])
    ctx.run.doc_gtc = None
    with pytest.raises(AttributeError):
        ccc.process_math_equation("Gain-1", "MathEquation", "007.001.0001", ctx)
