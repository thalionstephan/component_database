"""
Combining the BoL and EoL result sets (register D-WR-1, group A).

The owner's rule (2026-11-02, verbatim in the register): with ONE file selected use
everything in it; with a BoL file AND an EoL file use from each only the cases that
match its definition and neglect the rest. The review added that the neglected cases
are reported, so a wrongly chosen file shows up instead of vanishing. This module is
that rule and nothing else, so it can be tested without a GT-SUITE session.

    one file         every case, names exactly as extracted.
    two files        the BoL file contributes cases labelled BoL, the EoL file cases
                     labelled EoL. A case labelled for the other lifecycle is excluded
                     and REPORTED (file, case). A case with no lifecycle label (the
                     state-of-charge cases extracted as `SoC-HP` / `SoC-LP`) keeps the
                     lifecycle of its file: `BoL_SoC-HP`, `EoL_SoC-HP`. Without that the
                     two files' SoC cases would share a name and one would overwrite
                     the other.

A case name is never overwritten silently. After the filter two files cannot share a
case name; if two sources ever do, the first is kept and the clash is reported.

Block metadata (`meta`) is merged by what a difference between two sources MEANS:

    provenance   created, source_file, source_path, resolved_via. They differ between
                 two files by design; the first is kept, the file names and paths are
                 collected, and a difference is never a conflict.
    sets         plot_labels (ordered union: the first source's order, labels only the
                 later source has appended in its order) and positions (sorted union).
                 A different relative order of the common labels is noted, not an error;
                 the populators take their columns from the template, not from this order.
    properties   everything else (the valve geometry, the fail position, ...). These
                 describe the component, so two sources that give different non-empty
                 values mean the two files do not describe the same component. The
                 value is then WITHHELD (not guessed), the key is listed in
                 `meta_conflicts`, and the run reports it. Recording a conflict would not
                 make a picked value correct. A value missing in one source is not a
                 disagreement: the other source's value is taken.
"""
import copy
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

BOL = "BoL"
EOL = "EoL"

PROVENANCE_KEYS = ("created", "source_file", "source_path", "resolved_via")


def case_lifecycle(case) -> Optional[str]:
    """`BoL` or `EoL` when the case name starts with that label (`BoL_100`, `eol_50`),
    otherwise None: `SoC-HP` and anything else carries no lifecycle of its own."""
    prefix = str(case).split("_", 1)[0].strip().lower() if "_" in str(case) else ""
    return {"bol": BOL, "eol": EOL}.get(prefix)


def _empty(value) -> bool:
    return value is None or value == "" or value == {} or value == []


def merge_meta(target: dict, incoming: dict) -> List[str]:
    """Fold one source's block meta into `target`; returns notes (not errors).

    Properties on which two sources disagree are removed from `target` and listed in
    `target["meta_conflicts"]` (absent when there is none).
    """
    notes: List[str] = []
    conflicts = target.setdefault("meta_conflicts", [])

    for key, value in incoming.items():
        if key == "meta_conflicts":
            for withheld in value:
                if withheld not in conflicts:
                    conflicts.append(withheld)
                    target.pop(withheld, None)
            continue
        if key in conflicts:                      # withheld once, stays withheld
            continue

        if key == "source_file":
            files = target.setdefault("source_files", [])
            if value not in files:
                files.append(value)
            target.setdefault("source_file", value)
        elif key == "source_path":
            paths = target.setdefault("source_paths", [])
            if value not in paths:
                paths.append(value)
            target.setdefault("source_path", value)
        elif key in PROVENANCE_KEYS:
            target.setdefault(key, value)
        elif key == "plot_labels":
            merged = target.setdefault("plot_labels", [])
            common_before = [label for label in merged if label in value]
            common_incoming = [label for label in value if label in merged]
            if common_before != common_incoming:
                notes.append("the plot labels common to both sources are in a different order; "
                             "the first source's order is kept (the template decides the columns)")
            merged.extend(label for label in value if label not in merged)
        elif key == "unit_issues":
            merged = target.setdefault("unit_issues", [])
            merged.extend(v for v in value if v not in merged)
        elif key == "positions":
            target["positions"] = sorted(set(target.get("positions", [])) | set(value))
        elif key not in target or _empty(target[key]):
            if not _empty(value) or key not in target:
                target[key] = copy.deepcopy(value)
        elif not _empty(value) and target[key] != value:
            conflicts.append(key)
            target.pop(key)

    if not conflicts:
        target.pop("meta_conflicts", None)
    return notes


@dataclass
class MergeReport:
    """What the combination did that the user has to be told about."""
    two_files: bool = False
    excluded: List[Tuple[str, str, str, str]] = field(default_factory=list)   # file, slot, case, block
    relabelled: List[Tuple[str, str, str]] = field(default_factory=list)      # file, case, new name
    clashes: List[Tuple[str, str]] = field(default_factory=list)              # block, case
    meta_conflicts: Dict[str, List[str]] = field(default_factory=dict)        # block -> keys
    notes: List[str] = field(default_factory=list)

    def errors(self) -> List[str]:
        """The reportable problems, one message per kind and file, short enough to read."""
        messages: List[str] = []

        by_file: Dict[Tuple[str, str], Dict[str, set]] = {}
        for file, slot, case, block in self.excluded:
            entry = by_file.setdefault((file, slot), {"cases": set(), "blocks": set()})
            entry["cases"].add(case)
            entry["blocks"].add(block)
        for (file, slot), entry in by_file.items():
            cases = sorted(entry["cases"])
            messages.append(
                f"{slot} file {file or '(unnamed)'}: {len(cases)} case(s) not labelled {slot} were "
                f"excluded because a BoL and an EoL file are both selected ({_few(cases)}; "
                f"{len(entry['blocks'])} component(s)); check that the right file is chosen for each lifecycle")

        for block, case in self.clashes:
            messages.append(f"case {case} of {block} came from more than one source; the first was "
                            f"kept and the other discarded")

        by_key: Dict[str, List[str]] = {}
        for block, keys in self.meta_conflicts.items():
            for key in keys:
                by_key.setdefault(key, []).append(block)
        for key, blocks in sorted(by_key.items()):
            messages.append(
                f"the BoL and EoL files disagree on '{key}' for {len(blocks)} component(s) "
                f"({_few(sorted(blocks))}); no value is written for it")
        return messages


def _few(items, limit=5) -> str:
    shown = ", ".join(str(i) for i in items[:limit])
    return shown + (f", ... and {len(items) - limit} more" if len(items) > limit else "")


def merge_glx_data(*sources, report: Optional[MergeReport] = None) -> dict:
    """Merge result dicts of several documents: block meta by `merge_meta`, cases by name.

    A case name present in more than one source is never overwritten: the first source
    is kept and, with a `report`, the clash is recorded; without one it raises, because
    dropping data and saying nothing is the one outcome that must not happen.
    """
    merged: dict = {}
    for source in sources:
        for res_key, block in (source or {}).items():
            target = merged.setdefault(res_key, {"cases": {}, "meta": {}})
            for note in merge_meta(target["meta"], block.get("meta") or {}):
                if report is not None:
                    report.notes.append(f"{res_key}: {note}")
            for case, data in (block.get("cases") or {}).items():
                if case in target["cases"]:
                    if report is None:
                        raise ValueError(f"case {case!r} of {res_key} is present in more than one source")
                    report.clashes.append((res_key, case))
                    continue
                target["cases"][case] = data

    if report is not None:
        for res_key, block in merged.items():
            if block["meta"].get("meta_conflicts"):
                report.meta_conflicts[res_key] = list(block["meta"]["meta_conflicts"])
    return merged


def _only(data, slot: str, file: str, report: MergeReport) -> dict:
    """The blocks of `data` reduced to the cases that belong to `slot` (BoL or EoL)."""
    kept = {}
    for res_key, block in (data or {}).items():
        cases = {}
        original = block.get("cases") or {}
        for name, value in original.items():
            label = case_lifecycle(name)
            if label == slot:
                cases[name] = value
            elif label is None:
                renamed = f"{slot}_{name}"
                if renamed in original or renamed in cases:
                    report.clashes.append((res_key, renamed))
                    continue
                cases[renamed] = value
                report.relabelled.append((file, name, renamed))
            else:
                report.excluded.append((file, slot, name, res_key))
        kept[res_key] = {**block, "cases": cases}
    return kept


def merge_lifecycles(bol_data, eol_data, *, two_files: bool,
                     bol_file: str = "", eol_file: str = "") -> Tuple[dict, MergeReport]:
    """The merged result of the selected files, and the report of what was excluded.

    `two_files` is whether an EoL file was selected, not whether it produced data: with
    two files selected the BoL file is still reduced to BoL cases when the EoL file
    yields nothing.
    """
    report = MergeReport(two_files=two_files)
    if not two_files:
        return merge_glx_data(bol_data, report=report), report

    bol = _only(bol_data, BOL, Path(str(bol_file)).name if bol_file else "", report)
    eol = _only(eol_data, EOL, Path(str(eol_file)).name if eol_file else "", report)
    merged = merge_glx_data(bol, eol, report=report)

    for message in report.notes:
        logger.warning("Lifecycle merge: %s", message)
    for file, case, renamed in report.relabelled[:1]:
        logger.info("Lifecycle merge: cases without a lifecycle label keep their file's lifecycle "
                    "(for example %s of %s became %s).", case, file, renamed)
    return merged, report
