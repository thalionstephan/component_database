"""
Which workbook sheets are component data — `is_data_sheet()`.

The rule is "use what is in the workbook": every sheet in a supplier workbook
is one component's data unless its name matches a known exception in
`NON_DATA_SHEET_KEYWORDS`.

Fixed 2026-09. Three entries — `DataExstracted`, `Data`, `Uebersicht` — sat in
the list with no commas between them, so Python concatenated the literals into
a single `'DataExstractedDataUebersicht'`; and being capitalised while the
sheet name is lower-cased, they could not have matched even with the commas.
Two independent mistakes hiding each other, and the effect was silent: the
sheets they exist to exclude were built as components, one per supplier, on
every run. `DATA`, `Uebersicht` (×2) and `DataExstracted_RITAG` all had real
`.gtc`/`.gtm` files and NOT VERIFIED rows in the QA sheet by the time it was
noticed.

The list was also inline in `creating_model_sequence()`, which needs GT-SUITE
to reach — so nothing could test it. It is module level now, which is why
these tests exist at all.

Sheet names here are real ones, taken from the workbooks under 04_Valves,
05_Filter and 12_WaterDrainer.
"""
import pytest


# Real non-data sheet names in the database, with the keyword each relies on.
KNOWN_EXCEPTIONS = [
    ("ChangeLog", "log"),
    ("Change-Log", "change"),
    ("Template", "template"),
    ("Template_PDMNr", "template"),
    ("GeneralConsiderations", "general"),
    ("OverviewMeOH500", "overview"),
    ("OverviewLNG500", "overview"),
    ("dp-table", "table"),
    ("Sheet1", "sheet"),
    ("DATA", "data"),
    ("Uebersicht", "uebersicht"),
    ("DataExstracted_RITAG", "data"),
]

# Real PDM sheet names — both spellings the database uses.
REAL_PDM_SHEETS = [
    "003.020.0024", "003.037.0013", "007.001.0156",
    "1990", "2065", "2255", "2283", "2297", "1254898",
]


class TestKnownExceptionsAreSkipped:

    @pytest.mark.parametrize("sheet, keyword", KNOWN_EXCEPTIONS)
    def test_exception_sheet_is_not_data(self, ccc, sheet, keyword):
        assert ccc.is_data_sheet(sheet) is False
        assert keyword in ccc.NON_DATA_SHEET_KEYWORDS

    @pytest.mark.parametrize("sheet", ["DATA", " DATA ", "data", "Data", "dAtA"])
    def test_matching_ignores_case_and_surrounding_space(self, ccc, sheet):
        """
        The comparison lower-cases the sheet name, so every keyword must be
        lower-case to be reachable — the second half of the 2026-09 bug.
        """
        assert ccc.is_data_sheet(sheet) is False

    def test_every_keyword_is_lower_case(self, ccc):
        """
        Guard for that half directly: a capitalised entry is dead code, since
        it is compared against an already-lower-cased name.
        """
        assert [k for k in ccc.NON_DATA_SHEET_KEYWORDS if k != k.lower()] == []

    @pytest.mark.parametrize("sheet", ["DataExstracted_RITAG", "Uebersicht", "DATA"])
    def test_the_three_that_were_silently_concatenated(self, ccc, sheet):
        """
        The regression this file exists for. With the commas missing these
        three became one unmatchable string and every one of these sheets was
        built as a component.
        """
        assert ccc.is_data_sheet(sheet) is False

    def test_no_keyword_looks_like_a_concatenation(self, ccc):
        """
        A missing comma silently produces one long entry rather than an error.
        Nothing in this list is a run-together of other entries, and no entry
        is longer than the longest real keyword.
        """
        assert all(len(k) <= len("considerations") for k in ccc.NON_DATA_SHEET_KEYWORDS)


class TestComponentSheetsAreKept:

    @pytest.mark.parametrize("sheet", REAL_PDM_SHEETS)
    def test_pdm_sheets_are_data(self, ccc, sheet):
        assert ccc.is_data_sheet(sheet) is True

    @pytest.mark.parametrize("sheet", [
        "TestRigExhFlap",              # 10_BallValve/Schubert&Salzer
        "DN25Intermediate",            # 4_CheckValve/Nieruf
        "CheckValveFromAirSupplyModule",
        "Valve_block-006.000.0281",    # 1_ProportionalValves/Gemue
        "Archive-003.037.0002",        # 05_Filter/Schwer
        "List",                        # 3_PressureControlValve/*
    ])
    def test_non_numeric_names_are_still_data(self, ccc, sheet):
        """
        Documented, and deliberate: a sheet is data unless it matches a known
        exception, so a component whose name is not a PDM number is still
        built. These six are real sheet names that are built today. If any of
        them should not be, the fix is a new exception keyword — not a rule
        about what a name has to look like.
        """
        assert ccc.is_data_sheet(sheet) is True

    def test_the_fix_did_not_widen_the_exceptions(self, ccc):
        """
        The 2026-09 fix changed the status of exactly four sheets in the
        database (DATA, Uebersicht ×2, DataExstracted_RITAG). Anything that
        was built before and is a genuine component must still be built —
        these are the names most at risk from the broad "data" keyword.
        """
        for sheet in REAL_PDM_SHEETS:
            assert ccc.is_data_sheet(sheet) is True


class TestSubstringMatching:
    """
    Exceptions match as substrings, not whole names. That is what makes
    `OverviewMeOH500` and `Template_PDMNr` work — and it cuts both ways.
    """

    @pytest.mark.parametrize("sheet", ["MyTemplate", "Templates", "003.020.0024_data"])
    def test_a_name_containing_a_keyword_is_skipped(self, ccc, sheet):
        """
        Pinned as a known consequence: `"data"` is a short, broad keyword, so
        a PDM sheet named `..._data` would be skipped silently. No sheet in
        the database is named that way today; if one ever is, this test says
        the behaviour was chosen rather than overlooked.
        """
        assert ccc.is_data_sheet(sheet) is False

    @pytest.mark.parametrize("raw", [None, "", "   "])
    def test_degenerate_names_are_not_filtered(self, ccc, raw):
        """
        Documented gap, not a claim that it is right: a blank name (or `None`)
        matches no keyword, so it counts as data. Nothing upstream can produce
        one — `pd.ExcelFile().sheet_names` always yields real names — so it is
        pinned rather than guarded against. `None` must at least not raise.
        """
        assert ccc.is_data_sheet(raw) is True
