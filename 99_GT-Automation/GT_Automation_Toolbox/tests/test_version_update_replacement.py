"""
Version Update only deletes an old-version file when its replacement exists.

The pre-pass deletion is irreversible and the data files have no backup, so an
`X-V2026.gtc` with no `X.gtc` beside it is the only copy and must survive.
"""
import re

import pytest

PATTERN = re.compile(r"-V(202[4-6]|2[4-6])", re.IGNORECASE)


@pytest.fixture
def run_update(fake_gtisoft, monkeypatch):
    # fake_gtisoft yields (events, fake_app_cls); tests flip fake_app_cls.fail_save.
    monkeypatch.setenv("GTIHOME", r"C:\Program Files\GTI")
    from version_updated.core.model_update_core import run_model_update
    _, fake_app_cls = fake_gtisoft
    run = lambda folder: run_model_update(str(folder), 25333, True, True, False, None)
    run.fake_app_cls = fake_app_cls
    return run


class TestReplacementPath:

    @pytest.mark.parametrize("name,expected", [
        ("X-V2026.gtc", "X.gtc"),
        ("X-v26.gtsub", "X.gtsub"),
        ("A-V2025_Ncrpt.gtc", "A_Ncrpt.gtc"),
    ])
    def test_token_is_removed_from_the_name(self, tmp_path, name, expected):
        from version_updated.core.model_update_core import _replacement_path
        assert _replacement_path(str(tmp_path / name), PATTERN) == str(tmp_path / expected)


class TestDeletionNeedsAReplacement:

    def test_file_with_a_replacement_is_deleted(self, run_update, tmp_path):
        (tmp_path / "X.gtc").write_text("new")
        (tmp_path / "X-V2026.gtc").write_text("old")

        run_update(tmp_path)

        assert not (tmp_path / "X-V2026.gtc").exists()
        assert (tmp_path / "X.gtc").exists()

    def test_file_without_a_replacement_survives_and_is_reported(self, run_update, tmp_path):
        (tmp_path / "Y-V2026.gtc").write_text("only copy")

        results = run_update(tmp_path)

        assert (tmp_path / "Y-V2026.gtc").exists()
        kept = [r for r in results if r.get("status") == "kept_no_replacement"]
        assert [r["file"] for r in kept] == [str(tmp_path / "Y-V2026.gtc")]

    def test_kept_file_is_still_converted(self, run_update, tmp_path):
        (tmp_path / "Y-V2026.gtc").write_text("only copy")

        results = run_update(tmp_path)

        assert any(r.get("status") == "updated" and r["file"].endswith("Y-V2026.gtc")
                   for r in results)


class TestDeletionWaitsForTheConversion:

    def test_old_copy_is_kept_when_the_replacement_fails_to_convert(self, run_update, tmp_path):
        (tmp_path / "X.gtc").write_text("new")
        (tmp_path / "X-V2026.gtc").write_text("old")
        run_update.fake_app_cls.fail_save = True

        results = run_update(tmp_path)

        assert (tmp_path / "X-V2026.gtc").exists(), "recovery copy deleted despite failed conversion"
        assert any(r.get("status") == "kept_replacement_not_converted" for r in results)

    def test_old_copy_is_deleted_only_after_the_replacement_converted(self, run_update, tmp_path):
        (tmp_path / "X.gtc").write_text("new")
        (tmp_path / "X-V2026.gtc").write_text("old")

        results = run_update(tmp_path)

        updated = [r["file"] for r in results if r.get("status") == "updated"]
        assert updated == [str(tmp_path / "X.gtc")]
        assert not (tmp_path / "X-V2026.gtc").exists()
        assert [r for r in results if r.get("summary")][0]["deleted_old_versions"] == 1
