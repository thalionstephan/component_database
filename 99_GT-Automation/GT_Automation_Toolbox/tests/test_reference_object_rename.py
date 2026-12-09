"""
Giving each component's pressure-loss object a PDM-unique name (added
2026-09-10).

Both Kv templates — `H_Template-GTC.gtc` and `FT_KV_Template-GTC.gtc` — name
their `FlowPDropSimple` object `CD-Simple`, so every generated hand valve and
KV filter would otherwise carry an object under that one name.
`rename_reference_object()` renames it to `CD-Simple_<PDM>` once the value is
written.

Verified against a live GT session and in the saved XML: renaming an object
through `Object.object_name` makes GT re-point every reference to it — the
part's `PLOSSREF` follows.

    before: PLOSSREF='CD-Simple'
    after : PLOSSREF='CD-Simple_2412'

(That was established on the `Cd-Table` pair this file used to cover, where
the FlowCoefficient's own `FLOWCOEF` pointer followed to the XYTable as well.
Both templates dropped the pair for `FlowPDropSimple` on the same day.)

Also verified: external sub-assemblies keep their own object namespace, so two
components' objects cannot collide in a parent model — importing `H_2412.gtc`
and `H_2429.gtc` into one GTM left the parent's object library at 10 entries,
with the sub-assemblies appearing as templates `H_2412` / `H_2429` and none of
their internals merged in. And `CD-Simple_003.020.0263` is a valid object
name, so dotted PDMs go in verbatim.

Ordering is the one real constraint: the value write looks the object up by
its template name, so the rename has to come last.
"""
from types import SimpleNamespace

import pandas as pd
import pytest

from component_creation.core.run_context import RunContext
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
    from component_creation.core.run_context import RunContext

    def _make(short_name="H", kv=True, **kwargs):
        df = build_kv_sheet(**kwargs) if kv else build_dp_sheet()
        return ProcessingContext(df=df, mapping_path=mapping_xlsx,
                                 short_name=short_name, units=UNITS,
                                 run=RunContext(units=UNITS))

    return _make


def run_pressure_loss(ccc, ctx, sheet_name=PDM):
    """
    Drive process_pressure_loss_conn() over a template offering both object
    routes, and hand back the document so the object library can be inspected.
    """
    part = FakePart("Template", "PressureLossConn", {"PLOSSREF": ("Cd-Table", None)})
    objects = [FakeObject("XYTable", "Cd-Table_values"),
               FakeObject("FlowCoefficient", "Cd-Table"),
               FakeObject("FlowPDropSimple", "CD-Simple"),
               FakeObject("FlowPDropTableRef", "dp_Table")]

    ctx.run.units = UNITS
    ctx.run.doc_gtc = FakeDoc([part], objects)

    result = ccc.process_pressure_loss_conn("Template", "PressureLossConn",
                                            sheet_name, ctx)

    names = {key["object_name"] for key in ctx.run.doc_gtc.objects.keys()}
    return SimpleNamespace(result=result, part=part, doc=ctx.run.doc_gtc,
                           names=names, objects=objects)


# ======================================================================
# rename_reference_object() on its own
# ======================================================================

class TestRenameReferenceObject:

    def _doc(self, ccc, objects=None):
        if objects is None:
            objects = [FakeObject("FlowPDropSimple", "CD-Simple")]
        self.run = RunContext(doc_gtc=FakeDoc([], objects))
        return self.run.doc_gtc

    def _rename(self, ccc, sheet_name=PDM):
        return ccc.rename_reference_object(self.run, sheet_name, *ccc.FLOW_PDROP_SIMPLE_OBJECT)

    def test_the_object_is_renamed(self, ccc):
        doc = self._doc(ccc)
        assert self._rename(ccc) is True

        names = {k["object_name"] for k in doc.objects.keys()}
        assert "CD-Simple_2412" in names
        assert "CD-Simple" not in names

    def test_lookup_follows_the_new_name(self, ccc):
        """A rename moves the object for lookups, as it does in GT."""
        doc = self._doc(ccc)
        self._rename(ccc)

        assert doc.objects.get_object("FlowPDropSimple", "CD-Simple_2412") is not None
        assert doc.objects.get_object("FlowPDropSimple", "CD-Simple") is None

    def test_the_template_name_is_part_of_the_lookup(self, ccc):
        """
        `get_object()` keys on both halves, and the object name alone is not
        unique across a library — an object of another template under the same
        name must not be swept up.
        """
        doc = self._doc(ccc, objects=[FakeObject("XYTable", "CD-Simple"),
                                      FakeObject("FlowPDropSimple", "CD-Simple")])
        self._rename(ccc)

        assert doc.objects.get_object("XYTable", "CD-Simple") is not None

    @pytest.mark.parametrize("sheet_name, expected", [
        ("2412", "CD-Simple_2412"),
        ("003.020.0263", "CD-Simple_003.020.0263"),   # dots are valid in GT
        ("1990", "CD-Simple_1990"),
    ])
    def test_the_pdm_goes_in_verbatim(self, ccc, sheet_name, expected):
        doc = self._doc(ccc)
        self._rename(ccc, sheet_name)

        assert expected in {k["object_name"] for k in doc.objects.keys()}

    def test_a_missing_object_is_reported_not_raised(self, ccc, capsys):
        """
        Defensive: each component starts from a pristine template, so the
        original name is always there. A second pass must not explode.
        """
        self._doc(ccc, objects=[])

        assert self._rename(ccc) is False
        assert "not found" in capsys.readouterr().out

    def test_a_rejected_name_is_reported_not_raised(self, ccc, capsys):
        """GT raises InvalidObjectNameError for a name it will not accept."""
        class Rejecting:
            """Stands in for an object GT refuses to rename."""

            object_type = "FlowPDropSimple"

            @property
            def object_name(self):
                return "CD-Simple"

            @object_name.setter
            def object_name(self, value):
                raise ValueError("invalid object name")

        self.run = RunContext(doc_gtc=FakeDoc([], [Rejecting()]))

        assert self._rename(ccc) is False
        assert "Could not rename" in capsys.readouterr().out


# ======================================================================
# Wired into the write path
# ======================================================================

class TestRenameInThePressureLossPath:

    @pytest.mark.parametrize("short_name, sheet_name", [
        ("H", PDM),
        ("FT", "1990"),
    ])
    def test_both_kv_components_rename_their_object(
            self, ccc, make_ctx_for, short_name, sheet_name):
        """
        Same object, same clash: both Kv templates name it `CD-Simple`, so
        every generated hand valve and filter would carry that one name.
        """
        run = run_pressure_loss(ccc, make_ctx_for(short_name),
                                sheet_name=sheet_name)

        assert f"CD-Simple_{sheet_name}" in run.names
        assert "CD-Simple" not in run.names

    @pytest.mark.parametrize("short_name, sheet_name", [
        ("H", PDM),
        ("FT", "1990"),
    ])
    def test_the_cd_pair_is_left_alone(self, ccc, make_ctx_for,
                                       short_name, sheet_name):
        """
        Guard for the test above: the stand-in template still offers the Cd
        pair, so a component that reached the old hand-valve path would rename
        those instead and the assertion above could not tell the difference.
        """
        run = run_pressure_loss(ccc, make_ctx_for(short_name),
                                sheet_name=sheet_name)

        assert "Cd-Table" in run.names
        assert "Cd-Table_values" in run.names
        assert f"Cd-Table_{sheet_name}" not in run.names

    def test_the_value_still_lands(self, ccc, make_ctx_for):
        """
        The ordering constraint: the write resolves the object by its template
        name, so renaming first would break it.
        """
        run = run_pressure_loss(ccc, make_ctx_for("H"))
        simple = next(o for o in run.objects
                      if o.object_type == "FlowPDropSimple")

        assert simple.attribute_values.written["VOLREF"][0] == [pytest.approx(KVS)]

    def test_ploss_data_is_still_returned(self, ccc, make_ctx_for):
        run = run_pressure_loss(ccc, make_ctx_for("H"))
        assert run.result == {"VOLREF": [pytest.approx(KVS)]}

    def test_a_classic_filter_is_not_renamed(self, ccc, make_ctx_for):
        """
        The Δp/flow route writes a `FlowPDropTableRef` and has no object to
        make unique — its `dp_Table` is referenced through PLOSSREF per
        component in the same way, but nothing here touches it.
        """
        run = run_pressure_loss(ccc, make_ctx_for("FT", kv=False),
                                sheet_name="003.037.0013")

        assert "dp_Table" in run.names
        assert "CD-Simple" in run.names           # untouched, not renamed
        assert "CD-Simple_003.037.0013" not in run.names

    def test_a_failed_value_write_skips_the_rename(self, ccc, make_ctx_for):
        """
        A half-written component should not also be renamed — the rename is
        the last step and an aborted write returns before it.
        """
        ctx = make_ctx_for("H", kv_header="Kvs")   # the Kv column will not resolve
        run = run_pressure_loss(ccc, ctx)

        assert run.result is None
        assert "CD-Simple" in run.names
        assert f"CD-Simple_{PDM}" not in run.names
