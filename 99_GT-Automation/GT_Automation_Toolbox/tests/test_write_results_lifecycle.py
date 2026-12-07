"""
Write Results — lifecycle (BoL / EoL) merge, register D-WR-1 / group A.

Owner's rule (2026-11-02, verbatim in the register): one file selected -> use everything
in it; a BoL file and an EoL file -> use from each only the cases that match its
definition and neglect the rest. The review added that neglected cases are REPORTED.
Until now a case name present in both result sets was overwritten by the later one,
silently; that defect is gone and the test that pinned it was replaced by these.

Owner-confirmed: one file -> everything in it; two files -> each contributes only its own
lifecycle; no case overwritten silently. PROPOSED, pinned here so a change is visible and NOT
approved (register D-WR-1 table): reporting a neglected case as a run error, the SoC rule
(`SoC-HP` / `SoC-LP` keep their file's lifecycle in two-file mode), the clash handling, the
metadata policy, and that the component tables do not follow the GUI export mode.
"""
import pytest

import write_results_world as world_mod
from glx_fakes import FakePart, dataset
from write_results.Pipeline.lifecycle_merge import (
    MergeReport, case_lifecycle, merge_glx_data, merge_lifecycles, merge_meta,
)
from write_results.Pipeline.Population import template_populator as tp
from write_results_world import (
    FB_T, FEEDBACK, PV_PIN, PV_POUT, PV_T, VALVE, LabelledGlxDoc, build_world, long_name, op_cell,
    path_of, run,
)


def block(cases=None, **meta):
    return {"cases": cases or {}, "meta": meta}


def value_at(merged, res_key, case):
    return merged[res_key]["cases"][case][""]["pressure"]["value"]


def pressure(value):
    return {"": {"pressure": {"value": value}}}


# ------------------------------------------------------------------ the label

class TestCaseLifecycle:

    @pytest.mark.parametrize("name, expected", [
        ("BoL_100", "BoL"), ("EoL_50", "EoL"), ("bol_100", "BoL"), ("EOL_20", "EoL"),
        ("SoC-HP", None), ("SoC-LP", None), ("Base_100", None), ("Boleyn_1", None), ("BoL", None)])
    def test_the_label_is_the_text_before_the_first_underscore(self, name, expected):
        assert case_lifecycle(name) == expected


# ------------------------------------------------------------------ one file

class TestOneFile:

    def test_every_case_is_used_whatever_it_is_called(self):
        bol = {"Res-A": block({"BoL_100": pressure(1.0), "EoL_100": pressure(2.0),
                               "SoC-HP": pressure(3.0)})}

        merged, report = merge_lifecycles(bol, None, two_files=False, bol_file="all.glx")

        assert set(merged["Res-A"]["cases"]) == {"BoL_100", "EoL_100", "SoC-HP"}
        assert report.errors() == [] and report.excluded == [] and report.relabelled == []


# ------------------------------------------------------------------ two files

class TestTwoFiles:

    def merge(self, bol, eol, **kwargs):
        return merge_lifecycles(bol, eol, two_files=True, bol_file=r"C:\runs\BoL.glx",
                                eol_file=r"C:\runs\EoL.glx", **kwargs)

    def test_each_file_contributes_its_own_lifecycle(self):
        merged, report = self.merge(
            {"Res-A": block({"BoL_100": pressure(1.0), "BoL_50": pressure(1.5)})},
            {"Res-A": block({"EoL_100": pressure(2.0)})})

        assert set(merged["Res-A"]["cases"]) == {"BoL_100", "BoL_50", "EoL_100"}
        assert value_at(merged, "Res-A", "BoL_100") == 1.0
        assert value_at(merged, "Res-A", "EoL_100") == 2.0
        assert report.errors() == []

    def test_a_stale_case_of_the_other_lifecycle_never_overwrites_and_is_reported(self):
        """The EoL file also carries a BoL_100 (an old run). It must neither replace the
        BoL file's BoL_100 nor disappear without a word."""
        merged, report = self.merge(
            {"Res-A": block({"BoL_100": pressure(1.0)})},
            {"Res-A": block({"BoL_100": pressure(9.0), "EoL_100": pressure(2.0)})})

        assert value_at(merged, "Res-A", "BoL_100") == 1.0               # not the later 9.0
        assert value_at(merged, "Res-A", "EoL_100") == 2.0
        assert report.excluded == [("EoL.glx", "EoL", "BoL_100", "Res-A")]
        message = report.errors()[0]
        assert "EoL file EoL.glx" in message and "BoL_100" in message

    def test_the_report_names_the_file_and_counts_components_not_cases_per_component(self):
        bol = {f"Res-{n}": block({"BoL_100": pressure(1.0), "EoL_100": pressure(1.0)})
               for n in "ABC"}

        _, report = self.merge(bol, {})

        assert len(report.errors()) == 1
        assert "BoL file BoL.glx" in report.errors()[0]
        assert "1 case(s)" in report.errors()[0] and "3 component(s)" in report.errors()[0]

    def test_the_state_of_charge_cases_keep_their_file_and_do_not_overwrite_each_other(self):
        merged, report = self.merge(
            {"Res-A": block({"BoL_100": pressure(1.0), "SoC-HP": pressure(11.0), "SoC-LP": pressure(12.0)})},
            {"Res-A": block({"EoL_100": pressure(2.0), "SoC-HP": pressure(21.0), "SoC-LP": pressure(22.0)})})

        cases = merged["Res-A"]["cases"]
        assert value_at(merged, "Res-A", "BoL_SoC-HP") == 11.0
        assert value_at(merged, "Res-A", "EoL_SoC-HP") == 21.0
        assert value_at(merged, "Res-A", "BoL_SoC-LP") == 12.0
        assert value_at(merged, "Res-A", "EoL_SoC-LP") == 22.0
        assert "SoC-HP" not in cases
        assert report.errors() == []                               # information, not an error
        assert len(report.relabelled) == 4

    def test_with_two_files_selected_the_bol_file_is_filtered_even_when_the_eol_file_is_empty(self):
        merged, report = self.merge({"Res-A": block({"BoL_100": pressure(1.0), "EoL_100": pressure(2.0)})}, {})

        assert set(merged["Res-A"]["cases"]) == {"BoL_100"}
        assert report.excluded == [("BoL.glx", "BoL", "EoL_100", "Res-A")]

    def test_a_component_present_in_one_file_only_is_still_merged_and_filtered(self):
        merged, _ = self.merge({"Res-A": block({"BoL_100": pressure(1.0)})},
                               {"Res-B": block({"EoL_100": pressure(2.0), "BoL_50": pressure(3.0)})})

        assert set(merged) == {"Res-A", "Res-B"}
        assert set(merged["Res-B"]["cases"]) == {"EoL_100"}

    def test_the_sources_are_not_modified(self):
        bol = {"Res-A": block({"BoL_100": pressure(1.0), "SoC-HP": pressure(11.0)})}

        self.merge(bol, {})

        assert set(bol["Res-A"]["cases"]) == {"BoL_100", "SoC-HP"}


class TestNoSilentOverwrite:

    def test_a_clash_between_sources_keeps_the_first_and_is_reported(self):
        report = MergeReport()

        merged = merge_glx_data({"Res-A": block({"X": pressure(1.0)})},
                                {"Res-A": block({"X": pressure(9.0)})}, report=report)

        assert value_at(merged, "Res-A", "X") == 1.0
        assert report.clashes == [("Res-A", "X")]
        assert "more than one source" in report.errors()[0]

    def test_without_a_report_a_clash_raises(self):
        with pytest.raises(ValueError, match="more than one source"):
            merge_glx_data({"Res-A": block({"X": pressure(1.0)})},
                           {"Res-A": block({"X": pressure(9.0)})})


# ------------------------------------------------------------------ block metadata

class TestMetaPolicy:

    def test_provenance_differences_are_never_conflicts(self):
        merged = merge_glx_data(
            {"Res-A": block(created="t1", source_file="BoL.glx", source_path=r"C:\a\BoL.glx",
                            resolved_via="top_level")},
            {"Res-A": block(created="t2", source_file="EoL.glx", source_path=r"C:\b\EoL.glx",
                            resolved_via="subassembly")})

        meta = merged["Res-A"]["meta"]
        assert "meta_conflicts" not in meta
        assert meta["source_files"] == ["BoL.glx", "EoL.glx"]
        assert meta["source_paths"] == [r"C:\a\BoL.glx", r"C:\b\EoL.glx"]
        assert meta["created"] == "t1" and meta["resolved_via"] == "top_level"

    def test_a_value_missing_in_one_source_is_not_a_disagreement(self):
        merged = merge_glx_data({"Res-A": block(fail_position="")},
                                {"Res-A": block(fail_position="NC")})

        assert merged["Res-A"]["meta"]["fail_position"] == "NC"
        assert "meta_conflicts" not in merged["Res-A"]["meta"]

    def test_equal_values_are_kept(self):
        merged = merge_glx_data({"Res-A": block(valve={"d": 15}, fail_position="NC")},
                                {"Res-A": block(valve={"d": 15}, fail_position="NC")})

        meta = merged["Res-A"]["meta"]
        assert meta["valve"] == {"d": 15} and meta["fail_position"] == "NC"

    def test_different_valve_geometry_is_withheld_not_picked(self):
        """A conflict note does not make the picked value right: if the two files give a
        different nominal diameter, writing either would be a guess."""
        report = MergeReport()

        merged = merge_glx_data({"Res-A": block(valve={"upstream_diameter": 15})},
                                {"Res-A": block(valve={"upstream_diameter": 25})}, report=report)

        meta = merged["Res-A"]["meta"]
        assert "valve" not in meta
        assert meta["meta_conflicts"] == ["valve"]
        assert report.meta_conflicts == {"Res-A": ["valve"]}
        assert "disagree on 'valve'" in report.errors()[0]

    def test_a_withheld_key_stays_withheld_when_a_third_source_arrives(self):
        merged = merge_glx_data({"Res-A": block(fail_position="NC")},
                                {"Res-A": block(fail_position="NO")},
                                {"Res-A": block(fail_position="NC")})

        assert "fail_position" not in merged["Res-A"]["meta"]

    def test_an_unknown_property_is_treated_as_one_that_must_agree(self):
        merged = merge_glx_data({"Res-A": block(something_new="a")}, {"Res-A": block(something_new="b")})

        assert "something_new" not in merged["Res-A"]["meta"]
        assert merged["Res-A"]["meta"]["meta_conflicts"] == ["something_new"]

    def test_plot_labels_keep_the_first_sources_order_and_append_the_new_ones(self):
        merged = merge_glx_data({"Res-A": block(plot_labels=["P", "T"])},
                                {"Res-A": block(plot_labels=["T", "Rho"])})

        assert merged["Res-A"]["meta"]["plot_labels"] == ["P", "T", "Rho"]

    def test_a_different_order_of_the_common_labels_is_a_note_not_an_error(self):
        report = MergeReport()

        merged = merge_glx_data({"Res-A": block(plot_labels=["P", "T"])},
                                {"Res-A": block(plot_labels=["T", "P"])}, report=report)

        assert merged["Res-A"]["meta"]["plot_labels"] == ["P", "T"]
        assert "meta_conflicts" not in merged["Res-A"]["meta"]
        assert report.errors() == []
        assert len(report.notes) == 1 and "different order" in report.notes[0]

    def test_positions_are_a_sorted_union(self):
        merged = merge_glx_data({"Res-A": block(positions=["Outlet"])},
                                {"Res-A": block(positions=["Inlet", "Outlet"])})

        assert merged["Res-A"]["meta"]["positions"] == ["Inlet", "Outlet"]

    def test_merge_meta_alone_returns_its_notes(self):
        target = {"plot_labels": ["P", "T"]}

        notes = merge_meta(target, {"plot_labels": ["T", "P"]})

        assert len(notes) == 1


# ------------------------------------------------------------------ the case label parser

class TestStateOfChargeLabels:
    """One assignment for everybody, in Pipeline/soc.py (register I-26). RULED 2026-11-03 by the
    owner: case -1 is SOC-LP and case -2 is SOC-HP."""

    def test_the_ruled_assignment(self):
        from write_results.Pipeline import soc

        assert soc.ASSIGNMENT == {-1: "SOC-LP", -2: "SOC-HP"}

    @pytest.mark.parametrize("label, number", [
        ("BoL_SoC-LP", -1), ("EoL_SoC-LP", -1), ("BoL_SoC-HP", -2), ("EoL_SoC-HP", -2),
        ("EoL_soc lp", -1), ("EoL_SOC-HP", -2)])
    def test_the_ruled_assignment_reaches_the_parser(self, label, number):
        assert tp.parse_case_label(label) == (label.split("_")[0], number)

    @pytest.mark.parametrize("label", ["BoL_SoC-HP", "EoL_SoC-LP", "BoL_SoC"])
    def test_undecided_a_soc_label_is_not_given_a_number(self, monkeypatch, label):
        from write_results.Pipeline import soc
        monkeypatch.setattr(soc, "ASSIGNMENT", None)

        assert tp.parse_case_label(label) == (label.split("_")[0], soc.UNASSIGNED)

    @pytest.mark.parametrize("label, expected", [
        ("BoL_100", ("BoL", 100)), ("EoL_20", ("EoL", 20)), ("EoL_-1", ("EoL", -1)),
        ("EoL_-2", ("EoL", -2)), ("SoC-HP", ("SoC-HP", 0))])
    def test_ordinary_labels_are_unchanged(self, label, expected):
        assert tp.parse_case_label(label) == expected

    @pytest.mark.parametrize("assignment, label, number", [
        ({-1: "SOC-HP", -2: "SOC-LP"}, "BoL_SoC-HP", -1), ({-1: "SOC-HP", -2: "SOC-LP"}, "EoL_SoC-LP", -2),
        ({-1: "SOC-LP", -2: "SOC-HP"}, "BoL_SoC-HP", -2), ({-1: "SOC-LP", -2: "SOC-HP"}, "EoL_SoC-LP", -1)])
    def test_the_parser_follows_whatever_the_single_assignment_says(self, monkeypatch, assignment, label, number):
        from write_results.Pipeline import soc
        monkeypatch.setattr(soc, "ASSIGNMENT", assignment)

        assert tp.parse_case_label(label) == (label.split("_")[0], number)

    def test_the_extractor_names_the_x_values_by_the_same_assignment(self, monkeypatch):
        from write_results.Pipeline import soc

        assert soc.extraction_label(-1) == "SoC-LP"                  # the ruling
        assert soc.extraction_label(-2) == "SoC-HP"
        assert soc.row_label(-1) == "SOC-LP" and soc.case_number("soc hp") == -2
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        assert soc.extraction_label(-1) is None                      # undecided: the plain number

    def test_no_second_definition_exists(self):
        """The conflicting definitions were removed: only soc.py may name the assignment."""
        import re
        from pathlib import Path

        pipeline = Path(world_mod.__file__).resolve().parents[1] / "write_results" / "Pipeline"
        literal = re.compile(r"""["'](?i:soc[- ]?[hl]p)["']""")
        offenders = []
        for path in pipeline.rglob("*.py"):
            if "00_Archive" in path.parts or path.name == "soc.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "SOC_MAP" in text or "SOC_ROWS_CONFIRMED" in text or literal.search(text):
                offenders.append(str(path.relative_to(pipeline)))

        assert offenders == []


# ------------------------------------------------------------------ the run

def valve_part(signals):
    """A valve part with one dataset per signal; `signals` = {label: (unit, [values])}."""
    xs = [1, 2]
    return FakePart("Res-AX_PV_201", [dataset(label, xs, values, unit=unit)
                                      for label, (unit, values) in signals.items()])


def valve_cell(world, state, op, header="Fluid inlet temperature"):
    return op_cell(path_of(world, VALVE), state, op, header)


class TestInTheRun:

    def test_two_files_a_stale_case_in_the_eol_file_changes_nothing_and_is_reported(
            self, tmp_path, monkeypatch):
        world = build_world(tmp_path, monkeypatch)
        stale = LabelledGlxDoc("EoL", ["BoL_100", "EoL_100"], [valve_part({
            "TemperatureInlet_C": ("C", [99.0, PV_T[2]]),
            "PressureInlet_bar": ("bar", [9.0, PV_PIN[2]]),
            "PressureOutlet_bar": ("bar", [8.0, PV_POUT[2]])})])
        world.eol_doc = stale
        world.session.docs_by_path[world_mod.EOL_PATH] = stale

        result = run(world)

        assert valve_cell(world, "BoL", "100") == pytest.approx(PV_T[0])        # not the stale 99
        assert valve_cell(world, "EoL", "100") == pytest.approx(PV_T[2])
        assert result.status == "partial"
        assert any("EoL file EoL.glx" in e and "BoL_100" in e for e in result.errors), result.errors

    def test_two_files_that_agree_make_a_successful_run(self, tmp_path, monkeypatch):
        world = build_world(tmp_path, monkeypatch)

        result = run(world)

        assert result.status == "successful" and result.errors == []
        assert valve_cell(world, "BoL", "100") == pytest.approx(PV_T[0])
        assert valve_cell(world, "EoL", "100") == pytest.approx(PV_T[2])

    def test_one_file_uses_every_case_in_it(self, tmp_path, monkeypatch):
        world = build_world(tmp_path, monkeypatch)
        everything = LabelledGlxDoc("BoL", ["BoL_100", "BoL_50", "EoL_100"], world_mod._bol_core([1, 2, 3]))
        world.bol_doc = everything
        world.session.docs_by_path[world_mod.BOL_PATH] = everything

        result = run(world, glx_eol=None)

        assert result.status == "successful" and result.errors == []
        assert valve_cell(world, "EoL", "100") == pytest.approx(PV_T[2])        # from the one file

    def build_soc_world(self, tmp_path, monkeypatch):
        world = build_world(tmp_path, monkeypatch, with_feedback=True)

        def feedback(xs, temperatures):
            return FakePart("Res-AX_OPV_201", [dataset("Temperature_C", xs, temperatures, unit="C")])

        bol = LabelledGlxDoc("BoL", ["BoL_100", "BoL_50"],
                             world_mod._bol_core([1, 2]) + [feedback([1, 2, -1], [30.0, 31.0, 71.0])])
        eol = LabelledGlxDoc("EoL", ["EoL_100"],
                             world_mod._eol_core() + [feedback([1, -1], [32.0, 72.0])])
        world.bol_doc, world.eol_doc = bol, eol
        world.session.docs_by_path.update({world_mod.BOL_PATH: bol, world_mod.EOL_PATH: eol})
        return world

    def test_the_soc_rows_are_held_back_and_reported_while_the_assignment_is_undecided(
            self, tmp_path, monkeypatch):
        """Register I-26 before the ruling: nothing is written under SOC-HP / SOC-LP while it
        is not known which of the cases -1 and -2 is which. The ordinary rows are written."""
        from write_results.Pipeline import soc
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        world = self.build_soc_world(tmp_path, monkeypatch)

        result = run(world)

        path = path_of(world, FEEDBACK)
        assert op_cell(path, "BoL", "SOC-HP", "Temperature") is None
        assert op_cell(path, "EoL", "SOC-HP", "Temperature") is None
        assert op_cell(path, "BoL", "100", "Temperature") == pytest.approx(30.0)
        assert any("state-of-charge rows held back" in e and "BoL/case -1" in e and "EoL/case -1" in e
                   for e in result.errors), result.errors

    def test_with_the_ruling_the_soc_cases_of_the_two_files_land_in_their_own_rows(
            self, tmp_path, monkeypatch):
        """Owner's ruling (2026-11-03): case -1 is SOC-LP. Extraction, the parser and the writer
        follow it; the SoC cases of the two files keep their lifecycle and do not overwrite
        each other, and nothing lands in the SOC-HP rows."""
        world = self.build_soc_world(tmp_path, monkeypatch)

        result = run(world)

        path = path_of(world, FEEDBACK)
        assert op_cell(path, "BoL", "SOC-LP", "Temperature") == pytest.approx(71.0)
        assert op_cell(path, "EoL", "SOC-LP", "Temperature") == pytest.approx(72.0)
        assert op_cell(path, "BoL", "SOC-HP", "Temperature") is None
        assert op_cell(path, "EoL", "SOC-HP", "Temperature") is None
        assert not any("held back" in e or "excluded" in e or "disagree" in e for e in result.errors)

    def build_real_name_world(self, tmp_path, monkeypatch):
        """PipeDiams.glx names its state-of-charge cases `EoL_-2` and `EoL_-1` (case numbers
        1 and 2); the extractor's X = -1 / -2 branch never fires for it."""
        world = build_world(tmp_path, monkeypatch, with_feedback=True)
        names = ["EoL_-2", "EoL_-1", "BoL_100"]
        part = FakePart("Res-AX_OPV_201", [dataset("Temperature_C", [1, 2, 3], [61.0, 62.0, 30.0], unit="C")])
        doc = LabelledGlxDoc("BoL", names, world_mod._bol_core([1, 2, 3]) + [part])
        world.bol_doc = doc
        world.session.docs_by_path[world_mod.BOL_PATH] = doc
        return world

    def test_the_real_case_names_are_held_back_too_while_undecided(self, tmp_path, monkeypatch):
        from write_results.Pipeline import soc
        monkeypatch.setattr(soc, "ASSIGNMENT", None)
        world = self.build_real_name_world(tmp_path, monkeypatch)

        result = run(world, glx_eol=None)

        path = path_of(world, FEEDBACK)
        assert op_cell(path, "EoL", "SOC-HP", "Temperature") is None
        assert op_cell(path, "EoL", "SOC-LP", "Temperature") is None
        assert op_cell(path, "BoL", "100", "Temperature") == pytest.approx(30.0)
        assert any("EoL/case -1" in e and "EoL/case -2" in e for e in result.errors), result.errors

    def test_the_real_case_names_land_in_the_ruled_rows(self, tmp_path, monkeypatch):
        """PipeDiams.glx's `EoL_-1` (62) is SOC-LP and `EoL_-2` (61) is SOC-HP, as ruled."""
        world = self.build_real_name_world(tmp_path, monkeypatch)

        result = run(world, glx_eol=None)

        path = path_of(world, FEEDBACK)
        assert op_cell(path, "EoL", "SOC-LP", "Temperature") == pytest.approx(62.0)
        assert op_cell(path, "EoL", "SOC-HP", "Temperature") == pytest.approx(61.0)
        assert not any("held back" in e for e in result.errors)

    @pytest.mark.parametrize("assignment, hp, lp", [
        ({-1: "SOC-HP", -2: "SOC-LP"}, 62.0, 61.0), ({-1: "SOC-LP", -2: "SOC-HP"}, 61.0, 62.0)])
    def test_one_assignment_decides_the_rows(self, tmp_path, monkeypatch, assignment, hp, lp):
        """Case `EoL_-1` carries 62 and `EoL_-2` carries 61. Which row each lands in follows the
        single assignment, so swapping it swaps the rows; nothing else decides."""
        from write_results.Pipeline import soc
        monkeypatch.setattr(soc, "ASSIGNMENT", assignment)
        world = self.build_real_name_world(tmp_path, monkeypatch)

        run(world, glx_eol=None)

        path = path_of(world, FEEDBACK)
        assert op_cell(path, "EoL", "SOC-HP", "Temperature") == pytest.approx(hp)
        assert op_cell(path, "EoL", "SOC-LP", "Temperature") == pytest.approx(lp)
