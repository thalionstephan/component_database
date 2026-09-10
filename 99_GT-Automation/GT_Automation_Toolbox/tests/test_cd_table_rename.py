"""
Giving each component's Cd table a PDM-unique name (added 2026-09-10).

Both Cd-driven templates — `H_Template-GTC.gtc` and `FT_KV_Template-GTC.gtc` —
name their objects `Cd-Table` (a `FlowCoefficient`) and `Cd-Table_values` (an
`XYTable`), so every generated component would carry identically named
objects. `rename_cd_table_object()` renames the FlowCoefficient to
`Cd-Table_<PDM>` once the values are written.

Only that one object is renamed, and that is deliberate. Verified against a
live GT session and in the saved XML: renaming an object through
`Object.object_name` makes GT re-point every reference to it — the part's
`PLOSSREF` and the FlowCoefficient's own `FLOWCOEF` pointer both follow:

    before: PLOSSREF='Cd-Table'          FLOWCOEF='Cd-Table_values'
    after : PLOSSREF='Cd-Table_2412'     FLOWCOEF='Cd-Table_values_2412'

(the second line is from a probe that renamed both; renaming only the
FlowCoefficient leaves `FLOWCOEF` pointing at `Cd-Table_values`, which is
still correct because that object keeps its name.)

Also verified: external sub-assemblies keep their own object namespace, so two
components' `Cd-Table_values` cannot collide in a parent model — importing
`H_2412.gtc` and `H_2429.gtc` into one GTM left the parent's object library at
10 entries, with the sub-assemblies appearing as templates `H_2412` / `H_2429`
and none of their internals merged in. And `Cd-Table_003.020.0263` is a valid
object name, so dotted PDMs go in verbatim.

Ordering is the one real constraint: the value writes look the objects up by
their template names, so the rename has to come last.
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from conftest import FakeDoc, FakeObject, FakePart


PDM = "2412"
KVS = 35.0

UNITS = {"No Unit": "<nounit>", "mm": "<mm>", "s": "<s>",
         "m^3/h": "<m3h>", "bar": "<bar>", "mbar": "<mbar>"}


def build_kv_sheet(kv_header="Kv", kv=KVS, pdm=PDM):
    """A lift/Kv sheet — the shape both hand valves and KV filters use."""
    return pd.DataFrame([
        ["General", None, None],
        ["PDM", pdm, None],
        ["Geometric data", None, None],
        ["Nennweite", "DN25", None],
        ["Reference Diameter", 25, "mm"],
        [None, None, None],
        ["Calculation reference data", None, None],
        ["Valve lift in fraction", kv_header, None],
        ["-", "m^3/h", None],
        [0.0, 0.0, None],
        [1.0, kv, None],
    ])


def build_dp_sheet():
    """A Δp/flow sheet — the route that must not be renamed."""
    return pd.DataFrame([
        ["General", None, None],
        ["PDM", "003.037.0013", None],
        ["Geometric data", None, None],
        ["Nennweite", "DN40", None],
        ["Reference Diameter", 40, "mm"],
        [None, None, None],
        ["Calculation reference data", None, None],
        ["Volume Flow", "Pressure Drop", None],
        ["m^3/h", "mbar", None],
        [3.645971, 10.0, None],
        [16.640021, 200.7, None],
    ])


@pytest.fixture
def make_ctx_for(mapping_xlsx):
    from component_creation.core.component_creation_core import ProcessingContext

    def _make(short_name="H", kv=True, **kwargs):
        df = build_kv_sheet(**kwargs) if kv else build_dp_sheet()
        return ProcessingContext(df=df, mapping_path=mapping_xlsx,
                                 short_name=short_name, units=UNITS)

    return _make


def run_pressure_loss(ccc, ctx, sheet_name=PDM):
    """
    Drive process_pressure_loss_conn() over a template offering both object
    routes, and hand back the document so the object library can be inspected.
    """
    part = FakePart("Template", "PressureLossConn", {"PLOSSREF": ("Cd-Table", None)})
    objects = [FakeObject("XYTable", "Cd-Table_values"),
               FakeObject("FlowCoefficient", "Cd-Table"),
               FakeObject("FlowPDropTableRef", "dp_Table")]

    ccc.UNITS = UNITS
    ccc.doc_gtc = FakeDoc([part], objects)

    result = ccc.process_pressure_loss_conn("Template", "PressureLossConn",
                                            sheet_name, ctx)

    names = {key["object_name"] for key in ccc.doc_gtc.objects.keys()}
    return SimpleNamespace(result=result, part=part, doc=ccc.doc_gtc,
                           names=names, objects=objects)


# ======================================================================
# rename_cd_table_object() on its own
# ======================================================================

class TestRenameCdTableObject:

    def _doc(self, ccc, objects=None):
        if objects is None:
            objects = [FakeObject("FlowCoefficient", "Cd-Table"),
                       FakeObject("XYTable", "Cd-Table_values")]
        ccc.doc_gtc = FakeDoc([], objects)
        return ccc.doc_gtc

    def test_the_flow_coefficient_is_renamed(self, ccc):
        doc = self._doc(ccc)
        assert ccc.rename_cd_table_object(PDM) is True

        names = {k["object_name"] for k in doc.objects.keys()}
        assert "Cd-Table_2412" in names
        assert "Cd-Table" not in names

    def test_the_values_table_keeps_its_name(self, ccc):
        """
        Deliberate: GT re-points `FLOWCOEF` at whatever the table is called, and
        external sub-assemblies keep their own namespace, so two components'
        `Cd-Table_values` never meet.
        """
        doc = self._doc(ccc)
        ccc.rename_cd_table_object(PDM)

        names = {k["object_name"] for k in doc.objects.keys()}
        assert "Cd-Table_values" in names

    def test_lookup_follows_the_new_name(self, ccc):
        """A rename moves the object for lookups, as it does in GT."""
        doc = self._doc(ccc)
        ccc.rename_cd_table_object(PDM)

        assert doc.objects.get_object("FlowCoefficient", "Cd-Table_2412") is not None
        assert doc.objects.get_object("FlowCoefficient", "Cd-Table") is None

    @pytest.mark.parametrize("sheet_name, expected", [
        ("2412", "Cd-Table_2412"),
        ("003.020.0263", "Cd-Table_003.020.0263"),   # dots are valid in GT
        ("1990", "Cd-Table_1990"),
    ])
    def test_the_pdm_goes_in_verbatim(self, ccc, sheet_name, expected):
        doc = self._doc(ccc)
        ccc.rename_cd_table_object(sheet_name)

        assert expected in {k["object_name"] for k in doc.objects.keys()}

    def test_a_missing_object_is_reported_not_raised(self, ccc, capsys):
        """
        Defensive: each component starts from a pristine template, so the
        original name is always there. A second pass must not explode.
        """
        self._doc(ccc, objects=[FakeObject("XYTable", "Cd-Table_values")])

        assert ccc.rename_cd_table_object(PDM) is False
        assert "not found" in capsys.readouterr().out

    def test_a_rejected_name_is_reported_not_raised(self, ccc, capsys):
        """GT raises InvalidObjectNameError for a name it will not accept."""
        class Rejecting:
            """Stands in for an object GT refuses to rename."""

            object_type = "FlowCoefficient"

            @property
            def object_name(self):
                return "Cd-Table"

            @object_name.setter
            def object_name(self, value):
                raise ValueError("invalid object name")

        ccc.doc_gtc = FakeDoc([], [Rejecting()])

        assert ccc.rename_cd_table_object(PDM) is False
        assert "Could not rename" in capsys.readouterr().out


# ======================================================================
# Wired into the write path
# ======================================================================

class TestRenameInThePressureLossPath:

    def test_a_hand_valve_gets_a_unique_table(self, ccc, make_ctx_for):
        run = run_pressure_loss(ccc, make_ctx_for("H"))

        assert "Cd-Table_2412" in run.names
        assert "Cd-Table" not in run.names

    def test_a_kv_filter_gets_one_too(self, ccc, make_ctx_for):
        """Both Cd templates carry the same objects and the same clash."""
        run = run_pressure_loss(ccc, make_ctx_for("FT"), sheet_name="1990")

        assert "Cd-Table_1990" in run.names
        assert "Cd-Table" not in run.names

    def test_the_values_still_land(self, ccc, make_ctx_for):
        """
        The ordering constraint: the writes resolve the objects by their
        template names, so renaming first would break them.
        """
        run = run_pressure_loss(ccc, make_ctx_for("H"))
        xytable, flowcoeff = run.objects[0], run.objects[1]

        assert xytable.attribute_values.written["USER1"][0] == [0.0, 1.0]
        assert xytable.attribute_values.written["USER2"][0] == [0.0, pytest.approx(KVS)]
        assert flowcoeff.attribute_values.written["VREFDIA"][0] == [25]

    def test_ploss_data_is_still_returned(self, ccc, make_ctx_for):
        run = run_pressure_loss(ccc, make_ctx_for("H"))
        assert run.result["USER2"] == [0.0, pytest.approx(KVS)]

    def test_a_classic_filter_is_not_renamed(self, ccc, make_ctx_for):
        """
        The Δp/flow route writes a `FlowPDropTableRef` and has no Cd objects to
        make unique — its `dp_Table` is referenced through PLOSSREF per
        component in the same way, but nothing here touches it.
        """
        run = run_pressure_loss(ccc, make_ctx_for("FT", kv=False),
                                sheet_name="003.037.0013")

        assert "dp_Table" in run.names
        assert "Cd-Table" in run.names            # untouched, not renamed
        assert "Cd-Table_003.037.0013" not in run.names

    def test_a_failed_value_write_skips_the_rename(self, ccc, make_ctx_for):
        """
        A half-written component should not also be renamed — the rename is
        the last step and an aborted write returns before it.
        """
        ctx = make_ctx_for("H", kv_header="Kvs")   # the Kv column will not resolve
        run = run_pressure_loss(ccc, ctx)

        assert run.result is None
        assert "Cd-Table" in run.names
        assert "Cd-Table_2412" not in run.names
