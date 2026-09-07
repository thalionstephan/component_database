"""
Port-size parsing: DN sizes and (new) G threads.

Supplier sheets used to name the port size only as "DNxx". They now also use
G threads ("G1/2", 'G 3/4"', "G 1 1/2"). convert_dn_to_mm() maps a G size onto
its DN equivalent per ISO 228 and resolves it through DN_TO_MM, so the two
spellings of one port can never disagree.

The spellings pinned here were taken from the actual workbooks under
04_Valves, 05_Filter and 15_Sensor, not invented - including the two-value
cells ("G 3/4 G3/4", "DN20/DN25") that occur there.
"""
import pytest


# G size -> equivalent DN size (ISO 228). Kept as the pairs the mapping
# asserts, so the test states the equivalence rather than a magic number.
G_TO_DN_PAIRS = [
    ('G 1/8"',   "DN6"),
    ('G 1/4"',   "DN8"),
    ('G 3/8"',   "DN10"),
    ('G 1/2"',   "DN15"),
    ('G 3/4"',   "DN20"),
    ('G 1"',     "DN25"),
    ('G 1 1/4"', "DN32"),
    ('G 1 1/2"', "DN40"),
    ('G 2"',     "DN50"),
    ('G 2 1/2"', "DN65"),
    ('G 3"',     "DN80"),
    ('G 4"',     "DN100"),
]


class TestGThreadMatchesItsDNEquivalent:
    """A G size and its DN size must produce the identical diameter."""

    @pytest.mark.parametrize("g_size,dn_size", G_TO_DN_PAIRS)
    def test_g_size_equals_dn_size(self, ccc, g_size, dn_size):
        assert ccc.convert_dn_to_mm(g_size) == ccc.convert_dn_to_mm(dn_size)

    @pytest.mark.parametrize("g_size,dn_size", G_TO_DN_PAIRS)
    def test_g_size_resolves_to_a_number(self, ccc, g_size, dn_size):
        assert isinstance(ccc.convert_dn_to_mm(g_size), (int, float))


class TestSpellingsFoundInSupplierData:
    """Exact strings present in the workbooks today."""

    @pytest.mark.parametrize("raw,expected", [
        ("G1/2",  17.3),   # DN15
        ("G3/8",  13.6),   # DN10
        ('G3/8"', 13.6),   # trailing inch mark
        ("G1/8",  6),      # DN6
        ("G3/4",  22.3),   # DN20
        ("G1",    28.5),   # DN25
    ])
    def test_single_g_value(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    @pytest.mark.parametrize("raw", ["g1/2", "G 1/2", "G1/2 ", " G1/2"])
    def test_case_and_surrounding_space_are_ignored(self, ccc, raw):
        assert ccc.convert_dn_to_mm(raw) == 17.3

    @pytest.mark.parametrize("raw,expected", [
        ("G½",      17.3),   # G1/2
        ("G1½",     43.1),   # G 1 1/2 -> DN40
        ('G 1½"',   43.1),
        ("G2½",     70.3),   # G 2 1/2 -> DN65
        ("G1 1/2",       43.1),
        ("G1-1/2",       43.1),
    ])
    def test_vulgar_fractions_and_mixed_numbers(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected


class TestTwoValueCells:
    """
    "/" is both a fraction bar and a value separator, so a cell cannot simply
    be split. Two designations resolve only when they agree.
    """

    @pytest.mark.parametrize("raw,expected", [
        ("G 3/4 G3/4", 22.3),
        ("DN15 DN15",  17.3),
    ])
    def test_duplicate_of_the_same_size_resolves(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    @pytest.mark.parametrize("raw", [
        "G3/8 G1/2",    # two different threads
        "DN20/DN25",
        "DN10 DN15",
        "DN25/DN40",
    ])
    def test_two_different_sizes_stay_unresolved(self, ccc, raw):
        assert ccc.convert_dn_to_mm(raw) is None


class TestDNBehaviourUnchanged:
    """Regression guard: adding G support must not move any DN result."""

    @pytest.mark.parametrize("raw,expected", [
        ("DN2", 2), ("DN6", 6), ("DN10", 13.6), ("DN15", 17.3),
        ("DN20", 22.3), ("DN25", 28.5), ("DN32", 37.2), ("DN40", 43.1),
        ("DN50", 54.5), ("DN65", 70.3), ("DN80", 82.5), ("DN100", 107.1),
        ("DN125", 131.7), ("DN150", 159.3), ("DN175", 182.9),
        ("DN200", 206.5), ("DN250", 260.4), ("DN300", 309.7),
    ])
    def test_table_entries(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    @pytest.mark.parametrize("raw,expected", [
        ("DN 10",   13.6),   # embedded space
        ("DN-15",   17.3),   # hyphen
        ("dn15",    17.3),   # lower case
        ("DN20.0",  22.3),   # float-ish, as pandas yields it
        ("DN20,0",  22.3),   # German decimal comma
    ])
    def test_normalisation(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    def test_dn8_is_absent_from_the_table_and_falls_back_to_nominal(self, ccc):
        # DN8 occurs in supplier data but has no DIN 2448 entry; the nominal
        # size is used. Pinned so adding a table entry is a conscious change.
        assert "DN8" not in ccc.DN_TO_MM
        assert ccc.convert_dn_to_mm("DN8") == 8.0

    @pytest.mark.parametrize("raw,expected", [
        (25, 25.0), ("25", 25.0), ("22,3", 22.3), (17.3, 17.3),
    ])
    def test_plain_numbers_pass_through_as_mm(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    @pytest.mark.parametrize("raw", [None, "", "   ", "Guss", "n/a"])
    def test_unresolvable_input_returns_none(self, ccc, raw):
        assert ccc.convert_dn_to_mm(raw) is None


class TestUnknownThreadSizes:

    @pytest.mark.parametrize("raw", ['G 5"', 'G 6"', "G7/16", 'G 1 3/8"'])
    def test_g_size_with_no_dn_equivalent_returns_none(self, ccc, raw):
        # Better to fail loudly than to interpolate a diameter nobody chose.
        assert ccc.convert_dn_to_mm(raw) is None


class TestIsSizeDesignation:
    """
    Drives unit handling: a size designation carries no unit of its own, so
    call_variable_mapping() must tag it 'No Unit' instead of reading a unit.
    """

    @pytest.mark.parametrize("raw", [
        "DN15", "DN 20", "G1/2", "G 3/4", 'G 1 1/2"', "G½", "dn15",
    ])
    def test_designations_are_recognised(self, ccc, raw):
        assert ccc.is_size_designation(raw) is True

    @pytest.mark.parametrize("raw", [
        25, 17.3, None, "", "Guss", "G", "DN", "bar", "mm",
    ])
    def test_non_designations_are_rejected(self, ccc, raw):
        assert ccc.is_size_designation(raw) is False
