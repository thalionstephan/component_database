"""
The "General" radio group — what gets built, and what gets overwritten.

Added 2026-09. The group used to be two options backed by a `BooleanVar`
("Overwrite ALL" / "Only missing"); it is now three, backed by a `StringVar`:

  yes : build every data sheet, overwriting whatever exists
  no  : build every data sheet, but skip components that already exist
  new : build only NEW PDM numbers, overwriting them

"New" means a PDM number without the dotted structure. The database carries
two generations of them — the dotted `003.020.0024` form and the plain `2297`
form — so `new` is the switch for "only build the current-generation
components and leave the legacy ones alone".

The mode therefore drives two independent questions, and they are separate
functions so neither can be confused for the other:

  * `in_overwrite_scope()` — is this sheet built at all? Only `new` narrows it.
  * `overwrites_existing()` — does an existing file get replaced? `yes` and
    `new` do; `no` does not.

The GUI's label/value table is a class attribute so the modes it offers can be
checked against the modes the core understands, without a Tk root.
"""
import pytest


# Real sheet names from the database, in both PDM generations.
DOTTED = ["003.020.0024", "003.037.0013", "007.001.0156", "006.002.0002",
          "003.020.0124", "009.003.0233"]
PLAIN = ["1990", "2065", "2255", "2283", "2297", "3032", "1254898"]

# Real non-numeric sheet names that are built today (they match no exception
# keyword). Whether they count as "new" follows from the dot rule alone.
ODD_NAMES = {
    "DN25Intermediate": True,
    "TestRigExhFlap": True,
    "CheckValveFromAirSupplyModule": True,
    "List": True,
    "Archive-003.037.0002": False,          # carries a dotted PDM
    "Valve_block-006.000.0281": False,      # ditto
}


class TestIsNewPdm:

    @pytest.mark.parametrize("sheet", PLAIN)
    def test_plain_numbers_are_new(self, ccc, sheet):
        assert ccc.is_new_pdm(sheet) is True

    @pytest.mark.parametrize("sheet", DOTTED)
    def test_dotted_numbers_are_not_new(self, ccc, sheet):
        assert ccc.is_new_pdm(sheet) is False

    @pytest.mark.parametrize("sheet, expected", sorted(ODD_NAMES.items()))
    def test_non_numeric_names_follow_the_dot_rule(self, ccc, sheet, expected):
        """
        Documented consequence: the rule is only about the dot, so a sheet
        named after something other than a PDM counts as new unless it happens
        to contain a dotted number. `Archive-003.037.0002` is excluded for
        that reason, which is the useful outcome; `List` is included, which is
        not — but that is the sheet-exception list's job, not this switch's.
        """
        assert ccc.is_new_pdm(sheet) is expected

    def test_a_dot_anywhere_counts(self, ccc):
        assert ccc.is_new_pdm("2297.1") is False
        assert ccc.is_new_pdm(".2297") is False

    def test_non_string_names_do_not_raise(self, ccc):
        """`pd.ExcelFile().sheet_names` yields strings, but be safe."""
        assert ccc.is_new_pdm(2297) is True


class TestOverwritesExisting:

    @pytest.mark.parametrize("mode, expected", [
        ("yes", True),
        ("new", True),
        ("no", False),
    ])
    def test_which_modes_replace_an_existing_component(self, ccc, mode, expected):
        assert ccc.overwrites_existing(mode) is expected

    def test_only_missing_is_the_one_that_preserves(self, ccc):
        """
        The distinction the three save sites depend on: `new` builds a subset
        of components but still overwrites the ones it builds, so it must not
        be lumped in with "only missing".
        """
        preserving = [m for m in ccc.OVERWRITE_MODES
                      if not ccc.overwrites_existing(m)]
        assert preserving == ["no"]

    def test_an_unknown_mode_falls_back_to_preserving(self, ccc):
        """
        The save sites read `overwrites_existing()` then fall through to an
        `elif not os.path.exists(...)` — so an unrecognised mode behaves like
        "only missing" rather than silently writing nothing, which is what the
        old `if 'yes' / elif 'no'` pair did.
        """
        assert ccc.overwrites_existing("something else") is False


class TestScope:

    @pytest.mark.parametrize("mode", ["yes", "no"])
    @pytest.mark.parametrize("sheet", DOTTED[:3] + PLAIN[:3])
    def test_the_other_two_modes_build_everything(self, ccc, mode, sheet):
        assert ccc.in_overwrite_scope(sheet, mode) is True

    @pytest.mark.parametrize("sheet", PLAIN)
    def test_new_mode_builds_plain_numbers(self, ccc, sheet):
        assert ccc.in_overwrite_scope(sheet, "new") is True

    @pytest.mark.parametrize("sheet", DOTTED)
    def test_new_mode_skips_dotted_numbers(self, ccc, sheet):
        assert ccc.in_overwrite_scope(sheet, "new") is False

    def test_scope_and_overwrite_are_independent_questions(self, ccc):
        """
        A dotted sheet under `new` is not built at all — which is a different
        thing from being built without overwriting. Keeping the two functions
        apart is what stops that conflation.
        """
        assert ccc.in_overwrite_scope("003.020.0024", "new") is False
        assert ccc.overwrites_existing("new") is True


class TestGuiAgreesWithTheCore:

    def test_the_tab_offers_exactly_the_modes_the_core_knows(self, ccc):
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import ComponentTab

        offered = [mode for _, mode in ComponentTab._OVERWRITE_MODES]
        assert offered == list(ccc.OVERWRITE_MODES)

    def test_every_mode_has_a_label(self, ccc):
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import ComponentTab

        assert all(label.strip() for label, _ in ComponentTab._OVERWRITE_MODES)
        assert len({label for label, _ in ComponentTab._OVERWRITE_MODES}) == 3

    def test_the_default_is_still_overwrite_all(self, ccc):
        """
        The group gained an option; it must not have gained a new default —
        a run started without touching the radios has to behave as before.
        """
        pytest.importorskip("tkinter")
        from gui.tabs.component_tab import ComponentTab

        assert ComponentTab._DEFAULT_OVERWRITE == "yes"
        assert ComponentTab._OVERWRITE_MODES[0][1] == "yes"

    def test_the_mode_reaches_the_backend_verbatim(self, ccc):
        """
        `_start()` passes `self._var_overwrite.get()` straight through as
        `run_model_generation(..., overwrite=...)`, which becomes the
        `overwrite_yes_no` global these helpers read. No translation step, so
        the GUI values and the core values have to be the same strings — which
        is what the first test in this class pins.
        """
        pytest.importorskip("tkinter")
        import inspect
        from gui.tabs import component_tab

        source = inspect.getsource(component_tab.ComponentTab._start)
        assert "overwrite_mode = self._var_overwrite.get()" in source


class TestSheetsToBuild:
    """
    Both filters together, as `creating_model_sequence()` applies them. This
    is the call site the hermetic suite could not reach before it was
    extracted — the reason the non-data keyword list stayed broken.
    """

    WORKBOOK = ["ChangeLog", "Template", "003.020.0024", "2297",
                "OverviewMeOH500", "1990", "DATA", "003.037.0013"]

    def test_default_mode_builds_every_data_sheet(self, ccc):
        built = list(ccc.sheets_to_build(self.WORKBOOK, "yes"))
        assert built == ["003.020.0024", "2297", "1990", "003.037.0013"]

    def test_only_missing_builds_the_same_set(self, ccc):
        """`no` differs in what it writes, not in what it considers."""
        assert list(ccc.sheets_to_build(self.WORKBOOK, "no")) ==                list(ccc.sheets_to_build(self.WORKBOOK, "yes"))

    def test_new_mode_drops_the_dotted_pdms(self, ccc):
        assert list(ccc.sheets_to_build(self.WORKBOOK, "new")) == ["2297", "1990"]

    def test_non_data_sheets_are_dropped_in_every_mode(self, ccc):
        for mode in ccc.OVERWRITE_MODES:
            built = list(ccc.sheets_to_build(self.WORKBOOK, mode))
            assert not {"ChangeLog", "Template", "OverviewMeOH500", "DATA"} & set(built)

    def test_workbook_order_is_preserved(self, ccc):
        built = list(ccc.sheets_to_build(self.WORKBOOK, "yes"))
        assert built == [s for s in self.WORKBOOK if s in built]

    def test_each_skip_says_why(self, ccc, capsys):
        list(ccc.sheets_to_build(self.WORKBOOK, "new"))
        out = capsys.readouterr().out

        assert "Ignoring non-data sheet: DATA" in out
        assert "Not a new PDM number: 003.020.0024" in out
        assert "Not a new PDM number: 2297" not in out
