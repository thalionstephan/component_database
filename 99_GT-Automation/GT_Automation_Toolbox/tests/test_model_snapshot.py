"""The snapshot comparator ignores run-to-run noise and catches real model changes."""
import json

import pytest

from toolbox.model_snapshot import (
    build_manifest, compare_dirs, diff_models, diff_results,
)

HEADER = ('<?xml version="1.0" encoding="ISO-8859-1"?><!--Internal Information:\n'
          'Time Stamp: {stamp}\nClient Hostname: {host}\n-->')

OBJECT_A = """<object id="o60001" name="Pipe_A" t_id="19">
      <value><va a_id="165" text="{diameter}" unitID="3"/><va a_id="166" text="def" unitID="3"/></value>
    </object>"""

OBJECT_B = """<object id="o60002" name="Pipe_B" t_id="19">
      <value><va a_id="165" text="30" unitID="3"/></value>
    </object>"""

LINK = '<link from="{uuid}" to="o60001"/>'


def build_body(objects=(OBJECT_A, OBJECT_B), links=(LINK,)):
    return (
        '<gtc category="9" desc="KNF Pump">\n'
        '  <compound_icons><compound_icon id="{uuid}" name="icon">{image}</compound_icon></compound_icons>\n'
        '  <object_table>\n    ' + "\n    ".join(objects) + '\n  </object_table>\n'
        '  <comments><comment date="{date}">note</comment></comments>\n'
        '  ' + "".join(links) + '\n</gtc>'
    )


def model(tmp_path, name="m.gtc", *, stamp="03/11/2025", host="PC-1", diameter="20.7",
          uuid="49fb29f1-8ed0-4b07-8137-be56680037ca", image="AAAA",
          date="2022-05-04T14:14:48", body=None):
    text = HEADER.format(stamp=stamp, host=host) + (body or build_body()).format(
        diameter=diameter, uuid=uuid, image=image, date=date)
    path = tmp_path / name
    path.write_text(text, encoding="latin-1")
    return path


class TestNoiseIsIgnored:

    def test_header_host_dates_images_and_uuids_do_not_matter(self, tmp_path):
        a = model(tmp_path, "a.gtc")
        b = model(tmp_path, "b.gtc", stamp="26/10/2026", host="PC-2",
                  uuid="11111111-2222-3333-4444-555555555555", image="ZZZZ",
                  date="2026-10-26T09:00:00")
        assert diff_models(a, b) == []

    def test_sibling_order_is_not_a_difference(self, tmp_path):
        a = model(tmp_path, "a.gtc")
        b = model(tmp_path, "b.gtc", body=build_body(objects=(OBJECT_B, OBJECT_A)))
        assert diff_models(a, b) == []


class TestRealChangesAreCaught:

    def test_changed_value_is_reported_with_its_path(self, tmp_path):
        found = diff_models(model(tmp_path, "a.gtc"), model(tmp_path, "b.gtc", diameter="25"))
        assert len(found) == 1
        assert "Pipe_A" in found[0] and "'20.7' -> '25'" in found[0]

    def test_float_noise_within_tolerance_is_equal(self, tmp_path):
        a = model(tmp_path, "a.gtc", diameter="20.7")
        b = model(tmp_path, "b.gtc", diameter="20.700000000001")
        assert diff_models(a, b, rel_tol=1e-9) == []
        assert diff_models(a, b, rel_tol=1e-15)

    def test_missing_element_is_reported(self, tmp_path):
        a = model(tmp_path, "a.gtc")
        b = model(tmp_path, "b.gtc", body=build_body(objects=(OBJECT_A,)))
        assert any("Pipe_B" in line and "0 in new" in line for line in diff_models(a, b))

    def test_changed_reference_structure_between_uuids_is_caught(self, tmp_path):
        # Two distinct ids in the baseline, the same id twice in the new model:
        # renaming by first appearance keeps that distinction.
        distinct = LINK + '<link from="22222222-2222-2222-2222-222222222222" to="o60002"/>'
        repeated = LINK + '<link from="{uuid}" to="o60002"/>'
        a = model(tmp_path, "a.gtc", body=build_body(links=(distinct,)))
        b = model(tmp_path, "b.gtc", body=build_body(links=(repeated,)))
        assert diff_models(a, b)


class TestResults:

    def test_tolerance_and_missing_keys(self):
        base = {"dp_bar": 1.0, "flow": 5.0, "gone": 1}
        new = {"dp_bar": 1.0000000001, "flow": 5.5, "extra": 2}
        assert diff_results(base, new, rel_tol=1e-6) == [
            "result 'extra' not in baseline",
            "result 'flow': 5.0 -> 5.5",
            "result 'gone' missing from new",
        ]


class TestCompareDirs:

    def test_noise_only_matches(self, tmp_path):
        base, new = tmp_path / "base", tmp_path / "new"
        base.mkdir()
        new.mkdir()
        model(base, "BV.gtc")
        model(new, "BV.gtc", host="OTHER")
        (base / "results.json").write_text(json.dumps({"dp": 1.0}))
        (new / "results.json").write_text(json.dumps({"dp": 1.0}))
        assert compare_dirs(base, new) == {}

    def test_difference_and_manifest_warning(self, tmp_path):
        base, new = tmp_path / "base", tmp_path / "new"
        base.mkdir()
        new.mkdir()
        model(base, "BV.gtc")
        model(new, "BV.gtc", diameter="99")
        (base / "manifest.json").write_text(json.dumps({"gt_version": "2026"}))
        (new / "manifest.json").write_text(json.dumps({"gt_version": "2027"}))
        assert set(compare_dirs(base, new)) == {"BV.gtc", "manifest.json"}

    def test_file_missing_from_new(self, tmp_path):
        base, new = tmp_path / "base", tmp_path / "new"
        base.mkdir()
        new.mkdir()
        model(base, "BV.gtc")
        assert compare_dirs(base, new) == {"BV.gtc": ["missing from new"]}


def test_manifest_fingerprints_inputs(tmp_path):
    f = tmp_path / "in.xlsx"
    f.write_bytes(b"abc")
    manifest = build_manifest([f], "2026")
    assert manifest["gt_version"] == "2026"
    assert manifest["files"]["in.xlsx"]["bytes"] == 3
    assert len(manifest["files"]["in.xlsx"]["sha256"]) == 64


class TestRealGtSuiteNoise:
    """Noise seen between two real GT-SUITE generations of the same inputs."""

    def test_pipe_separated_tables_compare_element_wise(self, tmp_path):
        a = model(tmp_path, "a.gtc", diameter="0.0|1.62|6.569999999999999")
        b = model(tmp_path, "b.gtc", diameter="0.0|1.6200000000000001|6.57")
        assert diff_models(a, b) == []

    def test_a_changed_table_element_is_still_caught(self, tmp_path):
        a = model(tmp_path, "a.gtc", diameter="0.0|1.62|6.57")
        b = model(tmp_path, "b.gtc", diameter="0.0|1.62|6.99")
        assert diff_models(a, b)

    def test_a_table_of_different_length_is_caught(self, tmp_path):
        a = model(tmp_path, "a.gtc", diameter="0.0|1.62|6.57")
        b = model(tmp_path, "b.gtc", diameter="0.0|1.62")
        assert diff_models(a, b)

    def test_absolute_path_heads_are_masked_up_to_the_layout_anchor(self, tmp_path):
        body = build_body().replace(
            'note</comment>', r'File Saved from:[{where}\04_Valves\4_CheckValve\CV_1.gtc]</comment>')
        a = model(tmp_path, "a.gtc", body=body.replace("{where}", r"C:\Users\a\run1"))
        b = model(tmp_path, "b.gtc", body=body.replace("{where}", r"D:\other\place\run2"))
        assert diff_models(a, b) == []

    def test_a_different_path_below_the_anchor_is_caught(self, tmp_path):
        body = build_body().replace('note</comment>', 'Saved:[{where}]</comment>')
        a = model(tmp_path, "a.gtc", body=body.replace("{where}", r"C:\x\04_Valves\A\CV_1.gtc"))
        b = model(tmp_path, "b.gtc", body=body.replace("{where}", r"C:\y\04_Valves\B\CV_1.gtc"))
        assert diff_models(a, b)

    def test_user_masks_apply(self, tmp_path):
        a = model(tmp_path, "a.gtc", host="PC-1", diameter="20.7 (run 1)")
        b = model(tmp_path, "b.gtc", host="PC-1", diameter="20.7 (run 2)")
        assert diff_models(a, b)
        assert diff_models(a, b, masks=[r"\(run \d\)"]) == []


import base64

from toolbox.model_snapshot import CaptureError, main


def _embedded(inner: str, root_id="111") -> str:
    xml = f'<?xml version="1.0" encoding="ISO-8859-1"?><gtc id="{root_id}">{inner}</gtc>'
    return base64.b64encode(xml.encode("latin-1")).decode()


def _gtm_with_embedded(tmp_path, name, *entries):
    body = "".join(f'<on_the_fly_gtc file="{f}" value="{v}"/>' for f, v in entries)
    path = tmp_path / name
    path.write_text(f'<gtm><on_the_fly_gtc_list>{body}</on_the_fly_gtc_list></gtm>', encoding="latin-1")
    return path


class TestEmbeddedModels:
    """The GTC copy inside a GTM is compared as a model, not ignored."""

    def test_only_the_session_id_of_the_embedded_root_is_noise(self, tmp_path):
        inner = '<object_table><object name="Pipe" id="o1"><va a_id="1" text="20.7"/></object></object_table>'
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("T.gtc", _embedded(inner, "111")))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("T.gtc", _embedded(inner, "999")))
        assert diff_models(a, b) == []

    def test_a_changed_value_inside_the_embedded_model_is_caught(self, tmp_path):
        mk = lambda v: _embedded(f'<object name="Pipe"><va a_id="1" text="{v}"/></object>')
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("T.gtc", mk("20.7")))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("T.gtc", mk("25")))
        found = diff_models(a, b)
        assert len(found) == 1 and "<embedded>" in found[0] and "'20.7' -> '25'" in found[0]

    def test_replacing_the_embedded_model_entirely_is_caught(self, tmp_path):
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("T.gtc", _embedded('<object name="A"/><object name="B"/>')))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("T.gtc", _embedded('<other/>')))
        assert diff_models(a, b)

    def test_a_changed_root_element_of_the_embedded_model_is_caught(self, tmp_path):
        # Same contents, different root tag: not a GTC any more.
        xml = lambda root: base64.b64encode(
            f'<{root} id="1"><object name="Pipe"/></{root}>'.encode()).decode()
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("T.gtc", xml("gtc")))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("T.gtc", xml("invalid_model_root")))
        found = diff_models(a, b)
        assert len(found) == 1 and "root element 'gtc' -> 'invalid_model_root'" in found[0]

    def test_embedded_entries_are_matched_by_file_not_position(self, tmp_path):
        one, two = _embedded('<object name="One"/>'), _embedded('<object name="Two"/>')
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("1.gtc", one), ("2.gtc", two))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("2.gtc", two), ("1.gtc", one))
        assert diff_models(a, b) == []

    def test_swapped_contents_between_files_are_caught(self, tmp_path):
        one, two = _embedded('<object name="One"/>'), _embedded('<object name="Two"/>')
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("1.gtc", one), ("2.gtc", two))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("1.gtc", two), ("2.gtc", one))
        assert diff_models(a, b)

    def test_undecodable_payloads_are_compared_as_text(self, tmp_path):
        a = _gtm_with_embedded(tmp_path, "a.gtm", ("T.gtc", "not base64 !!"))
        b = _gtm_with_embedded(tmp_path, "b.gtm", ("T.gtc", "not base64 ??"))
        assert any("not decodable" in line for line in diff_models(a, b))
        assert diff_models(a, a) == []


class TestIncompleteCapturesAreNeverAMatch:

    @pytest.fixture
    def dirs(self, tmp_path):
        base, new = tmp_path / "base", tmp_path / "new"
        base.mkdir()
        new.mkdir()
        model(base, "BV.gtc")
        model(new, "BV.gtc")
        return base, new

    def test_a_missing_baseline_directory_cannot_be_compared(self, dirs, tmp_path):
        with pytest.raises(CaptureError, match="baseline directory not found"):
            compare_dirs(tmp_path / "nope", dirs[1])

    def test_a_missing_new_directory_cannot_be_compared(self, dirs, tmp_path):
        with pytest.raises(CaptureError, match="new directory not found"):
            compare_dirs(dirs[0], tmp_path / "nope")

    def test_a_baseline_without_models_cannot_be_compared(self, tmp_path):
        empty, new = tmp_path / "empty", tmp_path / "new"
        empty.mkdir()
        new.mkdir()
        with pytest.raises(CaptureError, match="no .gtc/.gtm models"):
            compare_dirs(empty, new)

    def test_results_missing_from_new_is_reported(self, dirs):
        base, new = dirs
        (base / "results.json").write_text(json.dumps({"dp": 1.0}))
        assert compare_dirs(base, new) == {"results.json": ["results.json missing from new"]}

    def test_results_only_in_new_is_reported(self, dirs):
        base, new = dirs
        (new / "results.json").write_text(json.dumps({"dp": 1.0}))
        assert compare_dirs(base, new) == {"results.json": ["results.json not in baseline"]}

    def test_manifest_missing_from_new_is_reported(self, dirs):
        base, new = dirs
        (base / "manifest.json").write_text(json.dumps({"gt_version": "2026"}))
        assert compare_dirs(base, new) == {"manifest.json": ["manifest.json missing from new"]}

    def test_an_additional_generated_model_is_reported(self, dirs):
        base, new = dirs
        model(new, "EXTRA.gtc")
        assert compare_dirs(base, new) == {"EXTRA.gtc": ["generated model not in baseline"]}

    def test_copied_templates_are_not_generated_models(self, dirs):
        base, new = dirs
        model(new, "H_Template-GTC.gtc")
        model(new, "H_StandAlone.gtm")
        assert compare_dirs(base, new) == {}

    def test_a_complete_matching_capture_is_a_match(self, dirs):
        base, new = dirs
        for d in dirs:
            (d / "results.json").write_text(json.dumps({"dp": 1.0}))
            (d / "manifest.json").write_text(json.dumps({"gt_version": "2026"}))
        assert compare_dirs(base, new) == {}


class TestCliExitCodes:

    def test_0_match_1_difference_2_cannot_compare(self, tmp_path, capsys):
        base, new = tmp_path / "base", tmp_path / "new"
        base.mkdir()
        new.mkdir()
        model(base, "BV.gtc")
        model(new, "BV.gtc")
        assert main(["compare", str(base), str(new)]) == 0

        model(new, "BV.gtc", diameter="99")
        assert main(["compare", str(base), str(new)]) == 1

        assert main(["compare", str(tmp_path / "nope"), str(new)]) == 2
        assert "CANNOT COMPARE" in capsys.readouterr().err
