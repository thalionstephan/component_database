"""The Delete Files confirmation preview counts what the delete would remove."""
from delete_files.core.delete_files_core import find_files, summarize_by_extension


def test_counts_are_per_requested_extension(tmp_path):
    for name in ("a.gtsub", "b.GTSUB", "c.dat", "keep.gtc"):
        (tmp_path / name).write_text("x")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "d.dat").write_text("x")

    files = find_files(str(tmp_path), [".gtsub", ".dat", ".glx"])

    assert summarize_by_extension(files, [".gtsub", ".dat", ".glx"]) == {".gtsub": 2, ".dat": 2}


def test_preview_matches_what_delete_files_removes(tmp_path):
    from delete_files.core.delete_files_core import delete_files
    for name in ("a.gtsub", "b.dat", "keep.gtc"):
        (tmp_path / name).write_text("x")
    exts = [".gtsub", ".dat"]

    expected = sum(summarize_by_extension(find_files(str(tmp_path), exts), exts).values())
    deleted = [r for r in delete_files(str(tmp_path), exts) if r["status"] == "Deleted"]

    assert len(deleted) == expected
    assert (tmp_path / "keep.gtc").exists()


def test_delete_only_touches_the_approved_files(tmp_path):
    from delete_files.core.delete_files_core import delete_files
    (tmp_path / "a.dat").write_text("x")
    approved = find_files(str(tmp_path), [".dat"])
    (tmp_path / "late.dat").write_text("x")      # appears after the preview

    results = delete_files(str(tmp_path), [".dat"], files=approved)

    assert [r["status"] for r in results] == ["Deleted"]
    assert (tmp_path / "late.dat").exists()
    assert not (tmp_path / "a.dat").exists()
