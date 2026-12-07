"""
A fake GT-POST result tree for the Write Results extractor.

Only the calls `extract_res_results()` makes are implemented:

    doc.cases                         -> entities with .entity_name
    doc.get_case_rlts()               -> iterable of entities
    <entity named "RLTCreator">       -> .get_all_parts(), .get_all_groups()
    part                              -> .entity_name, .get_all_folders()
    folder named "Main"               -> .entity_name, .get_all_datasets()
    dataset                           -> .name, .parent.entity_name, .data.X/.Y,
                                         .y_unit.unit_name

This is a stand-in for a real GLX file. Whether the real tree matches it was
checked by reading the extractor, not by opening a GLX (that needs a GT-POST
session), so a test built on it proves the code's behaviour for this shape and
nothing about GT itself.
"""
from types import SimpleNamespace


def dataset(label, x, y, unit="bar", name=None):
    """One result series: `label` is the plot (parent) name the extractor keys on."""
    return SimpleNamespace(
        name=name or label,
        parent=SimpleNamespace(entity_name=label),
        data=SimpleNamespace(X=list(x), Y=list(y)),
        y_unit=SimpleNamespace(unit_name=unit),
    )


class FakeFolder:
    def __init__(self, datasets, entity_name="Main"):
        self.entity_name = entity_name
        self._datasets = list(datasets)

    def get_all_datasets(self):
        return list(self._datasets)


class FakePart:
    def __init__(self, entity_name, datasets):
        self.entity_name = entity_name
        self._folders = [FakeFolder(datasets)]

    def get_all_folders(self):
        return list(self._folders)


class FakeRltCreator:
    entity_name = "RLTCreator"

    def __init__(self, parts):
        self._parts = list(parts)

    def get_all_parts(self):
        return list(self._parts)

    def get_all_groups(self):
        return []

    def get_group(self, name):
        raise KeyError(name)


class FakeGlxDoc:
    def __init__(self, case_names, parts):
        self.cases = [SimpleNamespace(entity_name=n) for n in case_names]
        self._rlt = FakeRltCreator(parts)

    def get_case_rlts(self):
        return [self._rlt]
