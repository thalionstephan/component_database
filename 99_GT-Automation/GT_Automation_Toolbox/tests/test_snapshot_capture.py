"""build_sandbox.prepare_sandbox() must never delete a directory it did not build."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent / "snapshots" / "capture" / "build_sandbox.py"


@pytest.fixture(scope="module")
def build_sandbox():
    spec = importlib.util.spec_from_file_location("build_sandbox", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)      # top level only defines things; main is guarded
    return module


@pytest.fixture
def database(tmp_path):
    """A stand-in component database with a file that must survive every test."""
    root = tmp_path / "component-database"
    (root / "04_Valves").mkdir(parents=True)
    (root / "04_Valves" / "precious.gtc").write_text("irreplaceable")
    return root


def test_the_database_root_itself_is_refused_and_survives(build_sandbox, database):
    with pytest.raises(SystemExit, match="component database"):
        build_sandbox.prepare_sandbox(database, database_root=database)
    assert (database / "04_Valves" / "precious.gtc").read_text() == "irreplaceable"


def test_a_directory_above_the_database_is_refused(build_sandbox, database):
    with pytest.raises(SystemExit, match="component database"):
        build_sandbox.prepare_sandbox(database.parent, database_root=database)
    assert (database / "04_Valves" / "precious.gtc").exists()


def test_a_directory_inside_the_database_is_refused(build_sandbox, database):
    with pytest.raises(SystemExit, match="component database"):
        build_sandbox.prepare_sandbox(database / "04_Valves", database_root=database)
    assert (database / "04_Valves" / "precious.gtc").exists()


def test_a_non_empty_directory_without_the_marker_is_refused_and_untouched(
        build_sandbox, database, tmp_path):
    other = tmp_path / "somebody-elses-folder"
    other.mkdir()
    (other / "notes.txt").write_text("keep me")

    with pytest.raises(SystemExit, match="Nothing was deleted"):
        build_sandbox.prepare_sandbox(other, database_root=database)

    assert (other / "notes.txt").read_text() == "keep me"


def test_a_file_path_is_refused(build_sandbox, database, tmp_path):
    f = tmp_path / "file.txt"
    f.write_text("x")
    with pytest.raises(SystemExit, match="not a directory"):
        build_sandbox.prepare_sandbox(f, database_root=database)


def test_a_new_directory_is_created_and_marked(build_sandbox, database, tmp_path):
    target = tmp_path / "scratch" / "new"
    result = build_sandbox.prepare_sandbox(target, database_root=database)
    assert result == target.resolve()
    assert (target / build_sandbox.MARKER).is_file()


def test_an_empty_existing_directory_is_accepted(build_sandbox, database, tmp_path):
    target = tmp_path / "empty"
    target.mkdir()
    build_sandbox.prepare_sandbox(target, database_root=database)
    assert (target / build_sandbox.MARKER).is_file()


def test_a_marked_sandbox_is_rebuilt_clean(build_sandbox, database, tmp_path):
    target = tmp_path / "old-sandbox"
    build_sandbox.prepare_sandbox(target, database_root=database)
    (target / "stale.gtc").write_text("from the previous run")

    build_sandbox.prepare_sandbox(target, database_root=database)

    assert not (target / "stale.gtc").exists()
    assert (target / build_sandbox.MARKER).is_file()
