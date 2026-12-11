"""The standalone .gtm is pointed at the generated compound before it is saved (GT-SUITE 2027 rejects dangling references)."""
from conftest import FakeDoc, FakePart

from component_creation.core.component_creation_core import (
    point_subassemblies_to, sbasfile_value,
)


def test_sbasfile_value_uses_forward_slashes_in_angle_brackets():
    assert (sbasfile_value(r"D:\db\04_Valves\4_CheckValve\Gestra\2256\02_ExternalSubassembly\CV_2256.gtc")
            == "<D:/db/04_Valves/4_CheckValve/Gestra/2256/02_ExternalSubassembly/CV_2256.gtc>")


def test_only_subassembly_parts_are_repointed():
    sub = FakePart("CV_Template-GTC", "SubAssemblyExternal",
                   {"SBASFILE": ("<CV_Template-GTC.gtc>", None)})
    inlet = FakePart("Inlet", "BoundaryPressure")
    doc = FakeDoc(parts=[sub, inlet])

    count = point_subassemblies_to(doc, r"D:\db\Gestra\2256\02_ExternalSubassembly\CV_2256.gtc")

    assert count == 1
    assert sub.attribute_values.written["SBASFILE"][0] == \
        "<D:/db/Gestra/2256/02_ExternalSubassembly/CV_2256.gtc>"
    assert "SBASFILE" not in inlet.attribute_values.written


def test_document_without_subassembly_is_left_alone():
    doc = FakeDoc(parts=[FakePart("Inlet", "BoundaryPressure")])
    assert point_subassemblies_to(doc, r"D:\x.gtc") == 0
