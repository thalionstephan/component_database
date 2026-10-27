"""
Port-size parsing: DN sizes, OD tube sizes, and G threads.

Supplier sheets used to name the port size only as "DNxx". They now also use
G threads ("G1/2", 'G 3/4"', "G 1 1/2"). convert_dn_to_mm() maps a G size onto
its DN equivalent per ISO 228 and resolves it through DN_TO_MM, so the two
spellings of one port can never disagree.

OD sizes name the tube's OUTER diameter, so they resolve to the bore instead
("OD6" = tube 6 x 1.5 -> 3.0 mm). The whole definition table is transcribed
below and every row is checked twice: that bore = OD - 2 x wall, and that the
parser returns that bore.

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
        ("DN2.4", 2.4), ("DN6.5", 6.5),
    ])
    def test_fractional_dn_is_not_truncated_to_a_table_entry(self, ccc, raw,
                                                             expected):
        # int() used to map DN2.4 onto DN2 (and DN6.5 onto DN6) in the table.
        assert ccc.convert_dn_to_mm(raw) == expected

    @pytest.mark.parametrize("raw", ["OD6.5", "OD3.5"])
    def test_fractional_od_stays_unresolved(self, ccc, raw):
        # Must not resolve through the truncated OD6 / OD3 entry.
        assert ccc.convert_dn_to_mm(raw) is None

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


# ----------------------------------------------------------------------
# The port-size definition, transcribed: designation, tube OD, wall, bore.
# ----------------------------------------------------------------------
# Threaded connections are named by the tube OD, flanged ones by DN, and both
# halves follow bore = OD - 2 x wall. Transcribed as the tube spec rather than
# as the bore alone, so a wrong bore cannot be copied in unnoticed.
OD_DEFINITION = [
    ("OD6",   6.0,  1.5,   3.0),
    ("OD8",   8.0,  1.5,   5.0),
    ("OD10", 10.0,  2.0,   6.0),
    ("OD12", 12.0,  2.0,   8.0),
    ("OD15", 15.0,  2.0,  11.0),
    ("OD18", 18.0,  2.0,  14.0),
    ("OD22", 22.0,  2.0,  18.0),
    ("OD28", 28.0,  2.5,  23.0),
]

# Struck through in the definition. Kept resolvable on purpose - see
# OD_WITHDRAWN in the core.
OD_DEFINITION_WITHDRAWN = [
    ("OD32", 32.0,  2.0,  28.0),
    ("OD42", 42.0,  2.0,  38.0),
]

# The flanged half of the same definition. DN2/DN6/DN10/DN15/DN175 are absent
# from it - they predate it and carry the G-thread mapping - so only the sizes
# the definition actually names are checked here.
DN_DEFINITION = [
    ("DN20",   26.9, 2.30,  22.3),
    ("DN25",   33.7, 2.60,  28.5),
    ("DN32",   42.4, 2.60,  37.2),
    ("DN40",   48.3, 2.60,  43.1),
    ("DN50",   60.3, 2.90,  54.5),
    ("DN65",   76.1, 2.90,  70.3),
    ("DN80",   88.9, 3.20,  82.5),
    ("DN100", 114.3, 3.60, 107.1),
    ("DN125", 139.7, 4.00, 131.7),
    ("DN150", 168.3, 4.50, 159.3),
    ("DN200", 219.1, 6.30, 206.5),
    ("DN250", 273.0, 6.30, 260.4),
    ("DN300", 323.9, 7.10, 309.7),
]


class TestDefinitionIsSelfConsistent:
    """bore = OD - 2 x wall, for every row of the definition."""

    @pytest.mark.parametrize(
        "designation,tube_od,wall,bore",
        OD_DEFINITION + OD_DEFINITION_WITHDRAWN + DN_DEFINITION,
    )
    def test_bore_follows_from_the_tube_spec(self, designation, tube_od,
                                            wall, bore):
        assert tube_od - 2 * wall == pytest.approx(bore)


class TestODResolvesToTheBore:
    """
    An OD designation names the outer diameter; a flow model needs the bore.
    Reading "OD6" as 6.0 mm would overstate the flow area by 4x.
    """

    @pytest.mark.parametrize("designation,tube_od,wall,bore", OD_DEFINITION)
    def test_od_gives_the_bore(self, ccc, designation, tube_od, wall, bore):
        assert ccc.convert_dn_to_mm(designation) == bore

    @pytest.mark.parametrize("designation,tube_od,wall,bore", OD_DEFINITION)
    def test_od_is_not_read_as_its_outer_diameter(self, ccc, designation,
                                                  tube_od, wall, bore):
        assert ccc.convert_dn_to_mm(designation) != tube_od

    @pytest.mark.parametrize("designation,tube_od,wall,bore", DN_DEFINITION)
    def test_dn_half_of_the_definition_is_unchanged(self, ccc, designation,
                                                    tube_od, wall, bore):
        # The definition's DN column and DN_TO_MM must not drift apart.
        assert ccc.convert_dn_to_mm(designation) == bore

    @pytest.mark.parametrize("raw,expected", [
        ("od6",     3.0),   # lower case
        ("OD 12",   8.0),   # embedded space
        ("OD-22",  18.0),   # hyphen
        ("OD12.0",  8.0),   # float-ish, as pandas yields it
        ("OD12,0",  8.0),   # German decimal comma
        (" OD6 ",   3.0),   # surrounding space
    ])
    def test_normalisation(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected

    def test_od_and_dn_of_the_same_number_are_different_ports(self, ccc):
        # OD12 is a 12 mm tube (8 mm bore); a bare DN12 has no table entry and
        # falls back to its nominal 12 mm. They must not collide.
        assert ccc.convert_dn_to_mm("OD12") == 8.0
        assert ccc.convert_dn_to_mm("DN12") == 12.0


class TestWithdrawnODSizes:
    """
    OD32/OD42 are struck from the definition but stay resolvable: a withdrawn
    size in a sheet is a data problem, and None would leave the model with no
    diameter at all. The warning is what flags it.
    """

    @pytest.mark.parametrize("designation,tube_od,wall,bore",
                             OD_DEFINITION_WITHDRAWN)
    def test_withdrawn_size_still_resolves(self, ccc, designation, tube_od,
                                           wall, bore):
        assert ccc.convert_dn_to_mm(designation) == bore

    @pytest.mark.parametrize("designation,tube_od,wall,bore",
                             OD_DEFINITION_WITHDRAWN)
    def test_withdrawn_size_warns(self, ccc, capsys, designation, tube_od,
                                  wall, bore):
        ccc.convert_dn_to_mm(designation)
        assert "struck from the port-size definition" in capsys.readouterr().out

    @pytest.mark.parametrize("designation,tube_od,wall,bore", OD_DEFINITION)
    def test_current_size_does_not_warn(self, ccc, capsys, designation,
                                        tube_od, wall, bore):
        ccc.convert_dn_to_mm(designation)
        assert "struck" not in capsys.readouterr().out


class TestUnknownODSizes:
    """
    DN falls back to reading the nominal size as millimetres. OD must NOT:
    that fallback would hand the model an outer diameter as a bore, which is
    the mistake OD_TO_MM exists to prevent.
    """

    @pytest.mark.parametrize("raw", ["OD5", "OD35", "OD9", "OD100"])
    def test_unlisted_od_returns_none_rather_than_the_nominal(self, ccc, raw):
        assert ccc.convert_dn_to_mm(raw) is None

    def test_unlisted_od_says_so(self, ccc, capsys):
        ccc.convert_dn_to_mm("OD35")
        assert "No bore listed" in capsys.readouterr().out

    @pytest.mark.parametrize("raw", [
        "Rod 12",          # 'od' inside a word, then a number
        "Rod diameter",
        "Modell 22",
    ])
    def test_od_inside_a_word_is_not_a_designation(self, ccc, raw):
        # The word boundary in _DESIGNATION_RE is what stops "Rod 12" from
        # being read as OD12.
        assert ccc.convert_dn_to_mm(raw) is None
        assert ccc.is_size_designation(raw) is False


class TestODTwoValueCells:

    def test_duplicate_of_the_same_size_resolves(self, ccc):
        assert ccc.convert_dn_to_mm("OD6 OD6") == 3.0

    @pytest.mark.parametrize("raw", ["OD6 OD12", "OD12/OD22", "OD6 DN20"])
    def test_two_different_sizes_stay_unresolved(self, ccc, raw):
        assert ccc.convert_dn_to_mm(raw) is None


class TestODIsSizeDesignation:
    """An OD cell carries no unit either, so unit handling must recognise it."""

    @pytest.mark.parametrize("raw", [
        "OD6", "OD 12", "od22", "OD-18", "OD12.0",
    ])
    def test_designations_are_recognised(self, ccc, raw):
        assert ccc.is_size_designation(raw) is True

    @pytest.mark.parametrize("raw", ["OD", "ODx", "Rod 12", "mm"])
    def test_non_designations_are_rejected(self, ccc, raw):
        assert ccc.is_size_designation(raw) is False


class TestODSpellingsFoundInSupplierData:
    """
    Exact strings present in the workbooks today: the Hylok check valves name
    their port size this way in the 'Nennweite' row.
    """

    @pytest.mark.parametrize("raw,expected", [
        ("OD6",  3.0),    # CV_Hylok sheets 2248, 2093
        ("OD12", 8.0),    # CV_Hylok sheets 2247, 2249
        ("OD22", 18.0),
    ])
    def test_hylok_check_valve_ports(self, ccc, raw, expected):
        assert ccc.convert_dn_to_mm(raw) == expected


class TestPipeOutletDocument:

    def test_outlet_is_written_through_the_stage_document(self, ccc, make_ctx,
                                                          monkeypatch):
        # doc_gtm can be the previous component's GTM while the GTC stage
        # runs; the outlet must be looked up in ctx.doc, never in the global.
        class Part:
            def __init__(self):
                self.attribute_values = self
                self.written = None

            def copy_values(self, attributes, units):
                self.written = attributes

        class Doc:
            def __init__(self, part):
                self.part = part
                self.parts = self

            def get_part(self, name):
                return self.part

        class StaleDoc:
            @property
            def parts(self):
                raise AssertionError("module-level doc_gtm was queried")

        part = Part()
        monkeypatch.setattr(ccc, "doc_gtm", StaleDoc())
        ctx = make_ctx("FT", [("Reference Diameter", "DN25", None)])
        ctx.doc = Doc(part)

        ccc.process_pipe_outlet("Outlet_Pipe", "PipeRound", "sheet", ctx)

        assert part.written == {"D1": [ccc.convert_dn_to_mm("DN25")]}
