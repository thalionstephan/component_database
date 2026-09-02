"""
Tests for toolbox/excel_cache.py (added 2026-08).

The cache must be invisible: identical values to an uncached read, just fewer
disk hits. These tests pin both halves of that — equivalence AND that the reads
actually stop happening — plus the two traps that would make it silently wrong
(the `header` key, and handing out a shared mutable frame).
"""
import pandas as pd
import pytest

from toolbox import excel_cache


@pytest.fixture(autouse=True)
def clean_cache():
    excel_cache.clear()
    yield
    excel_cache.clear()


@pytest.fixture
def book(tmp_path):
    """A two-sheet workbook standing in for a supplier file."""
    path = tmp_path / "supplier.xlsx"
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(
            [["Normally Open/Close", "NC", None],
             ["Max. valve lift", 12.0, "mm"]]
        ).to_excel(writer, sheet_name="2283", index=False, header=False)
        pd.DataFrame(
            [["Normally Open/Close", "NO", None]]
        ).to_excel(writer, sheet_name="2284", index=False, header=False)
    return path


@pytest.fixture
def counted_reads(monkeypatch):
    """Count how many times the cache actually touches the disk."""
    calls = []
    real = excel_cache.pd.read_excel

    def counting(*args, **kwargs):
        calls.append((args, tuple(sorted(kwargs.items()))))
        return real(*args, **kwargs)

    monkeypatch.setattr(excel_cache.pd, "read_excel", counting)
    return calls


# ======================================================================
# Equivalence — the cache must not change what callers see
# ======================================================================

class TestEquivalence:

    def test_matches_an_uncached_read(self, book):
        expected = pd.read_excel(book, sheet_name="2283")
        pd.testing.assert_frame_equal(excel_cache.read_sheet(book, "2283"), expected)

    def test_matches_an_uncached_read_with_header_none(self, book):
        expected = pd.read_excel(book, sheet_name="2283", header=None)
        pd.testing.assert_frame_equal(
            excel_cache.read_sheet(book, "2283", header=None), expected
        )

    def test_repeated_reads_are_equal(self, book):
        pd.testing.assert_frame_equal(
            excel_cache.read_sheet(book, "2283"),
            excel_cache.read_sheet(book, "2283"),
        )


# ======================================================================
# The point of the exercise: fewer disk reads
# ======================================================================

class TestCaching:

    def test_second_read_does_not_touch_disk(self, book, counted_reads):
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2283")
        assert len(counted_reads) == 1

    def test_distinct_sheets_are_cached_separately(self, book, counted_reads):
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2284")
        excel_cache.read_sheet(book, "2283")
        assert len(counted_reads) == 2

    def test_stats_report_hits_and_misses(self, book):
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2283")
        assert excel_cache.stats() == {"hits": 1, "misses": 1}

    def test_clear_forces_a_fresh_read(self, book, counted_reads):
        excel_cache.read_sheet(book, "2283")
        excel_cache.clear()
        excel_cache.read_sheet(book, "2283")
        assert len(counted_reads) == 2


# ======================================================================
# Trap 1: `header` is part of the identity
# ======================================================================

class TestHeaderIsPartOfTheKey:
    """
    calculate_KVs_Value() reads header=None while everything else uses
    header=0. Collapsing them would hand a mis-shaped frame to the Kv
    comparison — wrong numbers, no exception.
    """

    def test_header_variants_do_not_collide(self, book, counted_reads):
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2283", header=None)
        assert len(counted_reads) == 2

    def test_header_variants_have_different_shapes(self, book):
        with_header = excel_cache.read_sheet(book, "2283")
        without = excel_cache.read_sheet(book, "2283", header=None)
        assert len(without) == len(with_header) + 1

    def test_header_none_keeps_the_first_row_as_data(self, book):
        without = excel_cache.read_sheet(book, "2283", header=None)
        assert without.iloc[0, 0] == "Normally Open/Close"


# ======================================================================
# Trap 2: callers mutate the frame they are given
# ======================================================================

class TestMutationIsolation:
    """
    get_excel_single() / get_attribute_value_and_unit() reassign
    `df.columns`. If the cache returned its stored object, that would leak
    into the next caller.
    """

    def test_column_rename_does_not_leak(self, book):
        first = excel_cache.read_sheet(book, "2283")
        first.columns = range(len(first.columns))
        second = excel_cache.read_sheet(book, "2283")
        assert list(second.columns) != list(range(len(second.columns)))

    def test_cell_edit_does_not_leak(self, book):
        # header=None so row 0 stays data (the fixture writes no header row).
        first = excel_cache.read_sheet(book, "2283", header=None)
        first.iloc[0, 1] = "TAMPERED"
        assert excel_cache.read_sheet(book, "2283", header=None).iloc[0, 1] == "NC"

    def test_each_call_returns_a_distinct_object(self, book):
        assert excel_cache.read_sheet(book, "2283") is not excel_cache.read_sheet(book, "2283")

    def test_mapping_dict_mutation_does_not_leak(self, mapping_xlsx):
        first = excel_cache.read_mapping(mapping_xlsx, "MappingValve")
        first["ValveOpeningTime"] = ("HACKED", "HACKED")
        second = excel_cache.read_mapping(mapping_xlsx, "MappingValve")
        assert second["ValveOpeningTime"] == ("Opening Time", "INPUT1")


# ======================================================================
# Staleness — the GUI is long-lived, workbooks get edited mid-session
# ======================================================================

class TestInvalidation:

    def _rewrite(self, path, value):
        pd.DataFrame(
            [["Normally Open/Close", value, None],
             ["Max. valve lift", 12.0, "mm"],
             ["Extra row to change the file size", 1, 2]]
        ).to_excel(path, sheet_name="2283", index=False, header=False)

    def test_edited_file_is_re_read(self, book):
        assert excel_cache.read_sheet(book, "2283", header=None).iloc[0, 1] == "NC"
        self._rewrite(book, "NO")
        assert excel_cache.read_sheet(book, "2283", header=None).iloc[0, 1] == "NO"

    def test_edit_does_not_grow_the_cache(self, book):
        excel_cache.read_sheet(book, "2283")
        for value in ("NO", "NC", "NO"):
            self._rewrite(book, value)
            excel_cache.read_sheet(book, "2283")
        # Stale stamps for the same (path, sheet, header) must be evicted.
        assert len(excel_cache._SHEET_CACHE) == 1

    def test_missing_file_still_raises(self, tmp_path):
        with pytest.raises(Exception):
            excel_cache.read_sheet(tmp_path / "nope.xlsx", "Sheet1")


# ======================================================================
# sheet_names() — added for write_results
# ======================================================================

class TestSheetNames:

    def test_returns_all_sheets(self, book):
        assert set(excel_cache.sheet_names(book)) == {"2283", "2284"}

    def test_returns_a_tuple(self, book):
        """Immutable, so a caller can't corrupt the cached value."""
        assert isinstance(excel_cache.sheet_names(book), tuple)

    def test_second_call_does_not_touch_disk(self, book, monkeypatch):
        calls = []
        real = excel_cache.pd.ExcelFile

        def counting(*args, **kwargs):
            calls.append(args)
            return real(*args, **kwargs)

        monkeypatch.setattr(excel_cache.pd, "ExcelFile", counting)
        excel_cache.sheet_names(book)
        excel_cache.sheet_names(book)
        excel_cache.sheet_names(book)
        assert len(calls) == 1

    def test_engine_is_part_of_the_key(self, book, monkeypatch):
        calls = []
        real = excel_cache.pd.ExcelFile

        def counting(*args, **kwargs):
            calls.append(kwargs.get("engine"))
            return real(*args, **kwargs)

        monkeypatch.setattr(excel_cache.pd, "ExcelFile", counting)
        excel_cache.sheet_names(book)
        excel_cache.sheet_names(book, engine="openpyxl")
        assert len(calls) == 2

    def test_edited_file_is_re_read(self, book):
        before = excel_cache.sheet_names(book)
        pd.DataFrame([[1, 2]]).to_excel(book, sheet_name="Renamed", index=False)
        assert excel_cache.sheet_names(book) != before


class TestEngineKey:
    """
    write_results pins engine="openpyxl"; component_creation lets pandas infer.
    Two engines can parse a sheet differently, so they must not share an entry.
    """

    def test_engine_variants_do_not_collide(self, book, counted_reads):
        excel_cache.read_sheet(book, "2283")
        excel_cache.read_sheet(book, "2283", engine="openpyxl")
        assert len(counted_reads) == 2

    def test_engine_is_only_passed_when_given(self, book, counted_reads):
        """Omitting it must preserve pandas' own engine inference."""
        excel_cache.read_sheet(book, "2283")
        assert all("engine" not in dict(kwargs) for _, kwargs in counted_reads)


# ======================================================================
# write_results template-parameter parsing
# ======================================================================

class TestWriteResultsTemplateParsing:
    """
    attach_templates() parses a template once per COMPONENT, but components
    share templates by type — on the real data 332 components resolved to just
    26 template files, so ~90% of the reads were redundant.
    """

    @pytest.fixture
    def template(self, tmp_path):
        path = tmp_path / "PV.xlsx"
        with pd.ExcelWriter(path) as writer:
            pd.DataFrame(
                [["pos", "unit", "Pressure", "Temperature"],
                 ["", "", 1.0, 2.0]]
            ).to_excel(writer, sheet_name="OperatingPoints", index=False, header=False)
        return path

    @pytest.fixture
    def legacy_template(self, tmp_path):
        path = tmp_path / "CV.xlsx"
        pd.DataFrame({"Parameter": ["Flow", "DeltaP"]}).to_excel(
            path, sheet_name="Parameters", index=False
        )
        return path

    def test_operatingpoints_parameters_are_found(self, template):
        from write_results.Pipeline.Results_Extraction import excel_io

        params = excel_io._read_parameters_from_operatingpoints(template)
        assert set(params) == {"Pressure", "Temperature"}

    def test_repeated_parses_read_the_file_once(self, template, monkeypatch):
        """The whole point: 50 valves must not re-read PV.xlsx 50 times."""
        from write_results.Pipeline.Results_Extraction import excel_io

        reads = []
        real_read = excel_cache.pd.read_excel
        real_xf = excel_cache.pd.ExcelFile
        monkeypatch.setattr(excel_cache.pd, "read_excel",
                            lambda *a, **k: (reads.append("r"), real_read(*a, **k))[1])
        monkeypatch.setattr(excel_cache.pd, "ExcelFile",
                            lambda *a, **k: (reads.append("x"), real_xf(*a, **k))[1])

        for _ in range(10):
            excel_io._read_parameters_from_operatingpoints(template)

        assert reads.count("r") == 1 and reads.count("x") == 1

    def test_legacy_parameters_sheet_is_found(self, legacy_template):
        from write_results.Pipeline.Results_Extraction import excel_io

        params = excel_io._read_template_parameters_legacy(legacy_template)
        assert set(params) == {"Flow", "DeltaP"}

    def test_legacy_missing_sheet_returns_empty(self, template):
        """
        The original relied on read_excel raising per candidate; the rewrite
        checks the sheet list instead. Same result for a template with no
        Parameters sheet.
        """
        from write_results.Pipeline.Results_Extraction import excel_io

        assert excel_io._read_template_parameters_legacy(template) == {}

    def test_legacy_missing_sheet_does_not_hit_disk_repeatedly(self, template, monkeypatch):
        """
        A raise stores nothing, so the old miss path re-read the file on every
        component. The sheet-list check must make repeated misses free.
        """
        from write_results.Pipeline.Results_Extraction import excel_io

        reads = []
        real_read = excel_cache.pd.read_excel
        monkeypatch.setattr(excel_cache.pd, "read_excel",
                            lambda *a, **k: (reads.append(1), real_read(*a, **k))[1])

        for _ in range(10):
            excel_io._read_template_parameters_legacy(template)

        assert reads == []      # sheet list says no Parameters sheet — never read

    def test_he_sides_absent_returns_empty(self, template):
        from write_results.Pipeline.Results_Extraction import excel_io

        assert excel_io._read_parameters_from_he_sides(template) == {}

    def test_unreadable_file_returns_empty_not_raises(self, tmp_path):
        from write_results.Pipeline.Results_Extraction import excel_io

        broken = tmp_path / "broken.xlsx"
        broken.write_text("not really a workbook")
        assert excel_io._read_parameters_from_operatingpoints(broken) == {}
        assert excel_io._read_parameters_from_he_sides(broken) == {}
        assert excel_io._read_template_parameters_legacy(broken) == {}


# ======================================================================
# Integration with call_variable_mapping()
# ======================================================================

class TestCallVariableMappingIntegration:

    def test_mapping_values_are_unchanged(self, ccc, make_ctx):
        ctx = make_ctx("SV", [("Opening Time", 2.0, "s"),
                              ("Closing Time", 4.0, "s")])
        attributes, _ = ccc.call_variable_mapping(
            ctx, ["ValveOpeningTime", "ValveClosingTime"]
        )
        assert attributes == {"INPUT1": [2.0], "INPUT2": [4.0]}

    def test_nan_short_name_quirk_is_preserved(self, ccc, make_ctx):
        """
        The blank 'Short Name in GT' still arrives as float('nan') and still
        keys under 'nan'. The cache must not quietly normalise this — code
        elsewhere was misdiagnosed once already because of it.
        """
        ctx = make_ctx("SV", [("Normally Open/Close", "NC", None)])
        attributes, _ = ccc.call_variable_mapping(ctx, ["NormallyOpenClose"])
        assert "nan" in attributes

    def test_repeated_calls_read_the_mapping_once(self, ccc, make_ctx, counted_reads):
        ctx = make_ctx("SV", [("Opening Time", 2.0, "s")])
        for _ in range(5):
            ccc.call_variable_mapping(ctx, ["ValveOpeningTime"])
        mapping_reads = [c for c in counted_reads if "MappingValve" in str(c)]
        assert len(mapping_reads) == 1
