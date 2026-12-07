"""
Write Results — the path of `Position Feedback`, from source to cell (investigation).

Owner rule (2026-11-02): an association that is not established must not be displayed as `No`.
The cell therefore says `Yes` where a feedback is established and `unresolved` otherwise, and
the run reports every valve left unresolved. The authoritative SOURCE of the pairing is still
undecided (register D-WR-6); nothing below picks one.

The valve templates PV, SV and TV carry a GeneralInformation row `Position Feedback`
(real templates read 2026-11-02; BV, CV, RV, VV and PC have none). Every saved valve
workbook says `No`. These tests reproduce why, link by link, and pin it. They change
nothing and there is deliberately NO acceptance test: what the cell should say, and from
which source, is an open owner decision (see DECISIONS_AND_WORK_PACKAGES.md), and a test
written against a guessed source would only freeze the guess.

The chain, as the code has it:
  1. The valve populator learns which valves have a feedback from the feedback
     components passing through IT (`feedback_registry`), which only works if they come
     first and arrive as OPV/OTV/OBV/OSV.
  2. Since WP-2, OPV/OBV/OSV/OCO normalise to type `O` and go to the generic populator
     (decision D-WR-2), so none of them reaches the valve populator: the registry stays
     empty.
  3. Even if one did, the registry key is built from the text after the FIRST underscore
     of the long name ("AX_OPV_201" for AS_AX_OPV_201), prefixed `PV_`, while the valve
     is looked up by its long name (AS_AX_PV_201): the two cannot meet with the current
     naming.
  4. The extractor copies a GT part attribute `position_feedback` into the block meta
     when the part has one, and nothing reads it.
"""
import openpyxl
import pytest

import write_results_world as world_mod
from write_results_world import (
    FEEDBACK, VALVE, build_world, general_information, long_name, path_of, run,
)
from write_results.Pipeline.Population import template_populator as tp
from write_results.Pipeline.Population import valve_populator as valve


@pytest.fixture
def world(tmp_path, monkeypatch):
    return build_world(tmp_path, monkeypatch, with_feedback=True, with_position_feedback=True)


def position_feedback_cell(world, component=VALVE):
    return general_information(path_of(world, component))["Position Feedback"][0]


class TestTodaysCell:

    def test_a_valve_with_a_feedback_component_is_unresolved_not_no(self, world):
        """AX_PV_201 and AX_OPV_201: same unit, same number, matching kind. The pairing is not
        established by any decided source, so the cell must not claim `No`."""
        run(world)

        assert long_name(FEEDBACK).endswith("OPV_201") and long_name(VALVE).endswith("PV_201")
        assert position_feedback_cell(world) == "unresolved"

    def test_the_run_reports_the_unresolved_valve(self, world):
        result = run(world)

        assert result.status == "partial"
        assert any("left unresolved: Position Feedback" in e and long_name(VALVE) in e
                   for e in result.errors), result.errors

    def test_no_is_never_written(self):
        assert valve.position_feedback_text(False) == "unresolved"
        assert valve.position_feedback_text(True) == "Yes"

    def test_the_valve_populator_never_sees_the_feedback_component(self, world, monkeypatch):
        seen = {}
        real = tp.populate_valve

        def spy(*args, **kwargs):
            seen.setdefault("valves", []).append(kwargs["component_obj"]["meta"]["component_long"])
            return real(*args, **kwargs)

        monkeypatch.setattr(tp, "populate_valve", spy)
        run(world)

        assert seen["valves"] == [long_name(VALVE)]

    def test_the_registry_the_valve_populator_reads_stays_empty(self, world):
        tp.VALVE_FEEDBACK_REGISTRY.clear()

        run(world)

        assert tp.VALVE_FEEDBACK_REGISTRY == {}


def valve_workbook():
    wb = openpyxl.Workbook()
    info = wb.active
    info.title = "GeneralInformation"
    info["A1"] = "Position Feedback"
    ops = wb.create_sheet("OperatingPoints")
    for column, text in enumerate(["System state", "Operating point", "Pressure at inlet [barg]"], 1):
        ops.cell(1, column, text)
    return wb, info


def valve_block(long_name_, component_type, **meta):
    return {"meta": {"component_long": long_name_, "component_type": component_type, **meta},
            "cases": {"BoL_100": {"Inlet": {"pressure": {
                "signal": "PressureInlet_bar", "value": 3.0, "unit": "bar"}}}}}


def populate(block, registry):
    wb, info = valve_workbook()
    helpers = {
        "map_horizontal_headers":
            lambda ws, labels, *, diag=False: tp.map_horizontal_headers(ws, labels, diag=diag),
        "parse_case_label": tp.parse_case_label,
        "write_first_page": tp.write_first_page,
    }
    valve.populate_valve(
        wb=wb, component_obj=block, project="P", pid_revision="R", pid_number="N",
        helpers=helpers, var_to_label=tp.VAR_TO_LABEL, fluid_name_map={},
        fluid_info_by_component_and_case={}, feedback_registry=registry)
    return info["B1"].value


class TestTheRegistryKeyCannotMatchTheCurrentNaming:

    def test_a_feedback_valve_that_does_reach_the_populator_registers_a_key_nothing_looks_up(self):
        registry = {}

        populate(valve_block("AS_AX_OPV_201", "OPV"), registry)

        # The text after the first underscore is "AX_OPV_201", so the keys are these:
        assert set(registry) == {"PV_AX_OPV_201", "TV_AX_OPV_201", "BV_AX_OPV_201"}

    def test_so_the_matching_valve_stays_unresolved_even_when_the_feedback_came_first(self):
        registry = {}
        populate(valve_block("AS_AX_OPV_201", "OPV"), registry)

        assert populate(valve_block("AS_AX_PV_201", "PV"), registry) == "unresolved"

    def test_the_registry_is_the_only_input_the_valve_populator_reads(self):
        """A key spelled the way the lookup spells it does turn the cell to Yes; this is
        what the original, shorter naming (PV_33 and OPV_33) relied on."""
        assert populate(valve_block("AS_AX_PV_201", "PV"), {"AS_AX_PV_201": True}) == "Yes"


class TestThePartAttributeIsCopiedButNeverRead:

    def test_the_extractor_copies_a_position_feedback_attribute_into_the_block_meta(self):
        from glx_fakes import FakePart
        from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

        part = FakePart("Res-AX_PV_201", [])
        part.position_feedback = True
        doc = world_mod.FakeGlxDoc(["BoL_100"], [part])

        block = extract_res_results(doc=doc, parts=["Res-AX_PV_201"])["data"]["Res-AX_PV_201"]

        assert block["meta"]["position_feedback"] is True

    def test_a_part_without_the_attribute_leaves_the_meta_key_out(self):
        from glx_fakes import FakePart
        from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

        doc = world_mod.FakeGlxDoc(["BoL_100"], [FakePart("Res-AX_PV_201", [])])

        block = extract_res_results(doc=doc, parts=["Res-AX_PV_201"])["data"]["Res-AX_PV_201"]

        assert "position_feedback" not in block["meta"]

    def test_the_valve_populator_ignores_it(self):
        block = valve_block("AS_AX_PV_201", "PV", position_feedback=True)

        assert populate(block, {}) == "unresolved"
