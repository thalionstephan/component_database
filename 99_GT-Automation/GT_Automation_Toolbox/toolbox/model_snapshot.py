"""
Compare generated GT-SUITE models and results against a stored baseline.

Guards the incremental refactor of component creation: generate a component
before and after a change, then compare what the model *means* rather than its
bytes. GT-SUITE .gtc/.gtm files are XML; what differs run to run is noise:

  - the leading debug comment (time stamp, host, licence server) - dropped by
    the XML parser,
  - embedded images (`compound_icons`, `image_section`) - dropped,
  - `comment` dates, and any ISO date-time value - masked,
  - the machine-specific head of an absolute path (C:/Users/x/capture/04_Valves/...
    becomes <ROOT>/04_Valves/...; the anchor is the first `NN_Name` folder),
    plus any `--mask` regex you add,
  - (not noise, compared in full) the copy of a GTC embedded in a GTM
    (`on_the_fly_gtc` `value`, base64): it is decoded and diffed with these same
    rules, matched to its counterpart by its `file` attribute,
  - UUID values - renamed by order of first appearance, so a regenerated id
    still compares equal while a changed *reference structure* does not.

Numbers are compared with a relative tolerance. Children are matched by tag and
key (`name`, `a_id`, `id`, `t_id`); siblings without a distinguishing key are
matched by content. So a reordering is not a difference, but a missing, extra
or changed element is.

CLI (run on the GT-SUITE machine that produced the files):

    python -m toolbox.model_snapshot manifest OUT.json --gt-version 2026 FILE...
    python -m toolbox.model_snapshot compare BASELINE_DIR NEW_DIR [--rel-tol 1e-9] [--mask REGEX ...]

`compare` checks every .gtc/.gtm under BASELINE_DIR against the same relative
path under NEW_DIR, and `results.json` (a flat {name: number} mapping of the
selected simulation results) and `manifest.json`. A file present on one side
only, an extra generated model, a missing directory or a baseline without models
is never a MATCH. Exit status: 0 match, 1 differences, 2 cannot compare.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from toolbox.gt_files import find_files

DROPPED_TAGS = frozenset({"compound_icons", "image_section"})
MASKED_ATTRS = frozenset({("comment", "date")})
EMBEDDED_MODEL = ("on_the_fly_gtc", "value")
KEY_ATTRS = ("name", "a_id", "id", "t_id", "file")

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_ISO_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
# Absolute path head, up to the database layout anchor (04_Valves, 16_Pipes, ...).
_PATH_HEAD = re.compile(r"[A-Za-z]:[\\/].*?(?=\d{2}_[A-Za-z])")


class _Canonical:
    """Value normaliser for one document: masks dates, renames UUIDs by first use."""

    def __init__(self, masks=(), number_uuids=True):
        self._uuids: dict[str, str] = {}
        self._number_uuids = number_uuids
        self._masks = [re.compile(m) if isinstance(m, str) else m for m in masks]
        self.masks = self._masks

    def value(self, tag: str, attr: str | None, text: str) -> str:
        if attr is not None and (tag, attr) in MASKED_ATTRS:
            return "<masked>"
        text = _PATH_HEAD.sub("<ROOT>/", text)
        for mask in self._masks:
            text = mask.sub("<masked>", text)
        text = _ISO_DATETIME.sub("<datetime>", text)
        return _UUID.sub(self._rename, text)

    def _rename(self, match: re.Match) -> str:
        if not self._number_uuids:
            return "<uuid>"
        return self._uuids.setdefault(match.group(0).lower(), f"<uuid{len(self._uuids) + 1}>")


def _same_number(a: str, b: str, rel_tol: float) -> bool:
    # GT-SUITE stores tables as '|'-separated lists: compare them element-wise.
    if "|" in a or "|" in b:
        parts_a, parts_b = a.split("|"), b.split("|")
        return len(parts_a) == len(parts_b) and all(
            x == y or _same_number(x, y, rel_tol) for x, y in zip(parts_a, parts_b))
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    return math.isclose(x, y, rel_tol=rel_tol, abs_tol=0.0) or x == y


def _equal(a: str, b: str, rel_tol: float) -> bool:
    return a == b or _same_number(a, b, rel_tol)


def _key(element: ET.Element) -> str:
    for attr in KEY_ATTRS:
        if attr in element.attrib:
            return f"{attr}={element.attrib[attr]}"
    return ""


def _children(element: ET.Element) -> dict[tuple[str, str], list[ET.Element]]:
    groups: dict[tuple[str, str], list[ET.Element]] = defaultdict(list)
    for child in element:
        if child.tag not in DROPPED_TAGS:
            groups[(child.tag, _key(child))].append(child)
    return groups


def _signature(element: ET.Element, masks) -> str:
    """Content fingerprint of a subtree, independent of sibling order."""
    canon = _Canonical(masks, number_uuids=False)
    attrs = sorted((k, canon.value(element.tag, k, v)) for k, v in element.attrib.items()
                   if (element.tag, k) != EMBEDDED_MODEL)
    text = canon.value(element.tag, None, (element.text or "").strip())
    kids = sorted(_signature(c, masks) for c in element if c.tag not in DROPPED_TAGS)
    return repr((element.tag, attrs, text, kids))


def _pair(la, lb, masks):
    """
    Pair siblings for diffing: by identical content first, the rest in order.

    Content only chooses partners. Every pair is still diffed afterwards, so
    UUID numbering stays consistent across the document.
    """
    if len(la) == 1 and len(lb) == 1:
        return [(la[0], lb[0])]
    sig_b: dict[str, list[ET.Element]] = defaultdict(list)
    for e in lb:
        sig_b[_signature(e, masks)].append(e)
    pairs, rest_a = [], []
    for e in la:
        matches = sig_b.get(_signature(e, masks))
        if matches:
            pairs.append((e, matches.pop(0)))
        else:
            rest_a.append(e)
    rest_b = [e for matches in sig_b.values() for e in matches]
    return pairs + list(zip(rest_a, rest_b))


def _decode_embedded(text: str) -> ET.Element | None:
    """The GTC inside an `on_the_fly_gtc` value, or None if it is not base64 XML."""
    try:
        return ET.fromstring(base64.b64decode(text, validate=True))
    except (binascii.Error, ValueError, ET.ParseError):
        return None


def _diff_embedded(text_a, text_b, here, masks, rel_tol, out) -> None:
    """Diff two embedded GTCs as models; fall back to the raw text if undecodable."""
    root_a, root_b = _decode_embedded(text_a), _decode_embedded(text_b)
    if root_a is None or root_b is None:
        if text_a != text_b:
            out.append(f"{here}: embedded model differs (not decodable as XML)")
        return
    if root_a.tag != root_b.tag:
        out.append(f"{here}<embedded>: root element {root_a.tag!r} -> {root_b.tag!r}")
        return
    # The root's `id` is a session number GT-SUITE assigns to the embedded copy
    # (differs between two generations of identical inputs, nothing else in the
    # copy does). Only this attribute of this element is masked.
    for root in (root_a, root_b):
        if "id" in root.attrib:
            root.set("id", "<embedded-id>")
    inner: list[str] = []
    _diff_element(root_a, root_b, f"{here}<embedded>", _Canonical(masks), _Canonical(masks),
                  rel_tol, inner)
    out.extend(inner)


def _diff_element(a, b, path, canon_a, canon_b, rel_tol, out) -> None:
    here = f"{path}/{a.tag}"
    key = _key(a)
    if key:
        here += f"[{key}]"

    for attr in sorted(set(a.attrib) | set(b.attrib)):
        if attr not in a.attrib or attr not in b.attrib:
            out.append(f"{here}: attribute '{attr}' only in "
                       f"{'baseline' if attr in a.attrib else 'new'}")
            continue
        if (a.tag, attr) == EMBEDDED_MODEL:
            _diff_embedded(a.attrib[attr], b.attrib[attr], here, canon_a.masks, rel_tol, out)
            continue
        va = canon_a.value(a.tag, attr, a.attrib[attr])
        vb = canon_b.value(b.tag, attr, b.attrib[attr])
        if not _equal(va, vb, rel_tol):
            out.append(f"{here}: '{attr}' {va!r} -> {vb!r}")

    ta = canon_a.value(a.tag, None, (a.text or "").strip())
    tb = canon_b.value(b.tag, None, (b.text or "").strip())
    if not _equal(ta, tb, rel_tol):
        out.append(f"{here}: text {ta[:60]!r} -> {tb[:60]!r}")

    ga, gb = _children(a), _children(b)
    for group in sorted(set(ga) | set(gb)):
        la, lb = ga.get(group, []), gb.get(group, [])
        label = f"{here}/{group[0]}" + (f"[{group[1]}]" if group[1] else "")
        if len(la) != len(lb):
            out.append(f"{label}: {len(la)} in baseline, {len(lb)} in new")
        for ca, cb in _pair(la, lb, canon_a.masks):
            _diff_element(ca, cb, here, canon_a, canon_b, rel_tol, out)


def diff_models(baseline: str | Path, new: str | Path, rel_tol: float = 1e-9, masks=()) -> list[str]:
    """Semantic differences between two GT-SUITE XML models; empty when equal."""
    root_a = ET.parse(baseline).getroot()
    root_b = ET.parse(new).getroot()
    out: list[str] = []
    if root_a.tag != root_b.tag:
        return [f"root element {root_a.tag!r} -> {root_b.tag!r}"]
    _diff_element(root_a, root_b, "", _Canonical(masks), _Canonical(masks), rel_tol, out)
    return out


def diff_results(baseline: dict, new: dict, rel_tol: float = 1e-9) -> list[str]:
    """Differences between two flat {name: number} result mappings."""
    out = []
    for name in sorted(set(baseline) | set(new)):
        if name not in new:
            out.append(f"result '{name}' missing from new")
        elif name not in baseline:
            out.append(f"result '{name}' not in baseline")
        elif not _equal(str(baseline[name]), str(new[name]), rel_tol):
            out.append(f"result '{name}': {baseline[name]} -> {new[name]}")
    return out


def build_manifest(files: list[str | Path], gt_version: str) -> dict:
    """Fingerprint the inputs of a capture, so a later difference can be explained."""
    return {
        "gt_version": gt_version,
        "files": {
            Path(f).name: {"bytes": Path(f).stat().st_size,
                           "sha256": hashlib.sha256(Path(f).read_bytes()).hexdigest()}
            for f in files
        },
    }


class CaptureError(Exception):
    """The capture to compare is unusable (not a MATCH, not a difference: no verdict)."""


MODEL_SUFFIXES = (".gtc", ".gtm")
# Copies of the templates sit in a sandbox root next to the generated models;
# they are inputs (fingerprinted in the manifest), not generated output.
TEMPLATE_PATTERNS = ("*_Template-GTC.gtc", "*_StandAlone.gtm")


def _models(directory: Path) -> list[Path]:
    return sorted(Path(p) for p in find_files(directory, MODEL_SUFFIXES))


def _is_template(path: Path) -> bool:
    return any(path.match(pattern) for pattern in TEMPLATE_PATTERNS)


def compare_dirs(baseline_dir: str | Path, new_dir: str | Path, rel_tol: float = 1e-9,
                 masks=()) -> dict[str, list[str]]:
    """
    {relative path: differences} for every file that differs; {} means MATCH.

    Raises CaptureError when no verdict is possible: a missing directory or a
    baseline with no models. Anything incomplete is a difference, never a match:
    a model missing from the new capture, a generated model the baseline does not
    have, and a results.json or manifest.json present on only one side.
    """
    baseline_dir, new_dir = Path(baseline_dir), Path(new_dir)
    for label, directory in (("baseline", baseline_dir), ("new", new_dir)):
        if not directory.is_dir():
            raise CaptureError(f"{label} directory not found: {directory}")

    baseline_models = _models(baseline_dir)
    if not baseline_models:
        raise CaptureError(f"baseline has no .gtc/.gtm models: {baseline_dir}")

    report: dict[str, list[str]] = {}

    for base in baseline_models:
        rel = base.relative_to(baseline_dir)
        other = new_dir / rel
        if not other.is_file():
            report[str(rel)] = ["missing from new"]
            continue
        found = diff_models(base, other, rel_tol, masks)
        if found:
            report[str(rel)] = found

    expected = {p.relative_to(baseline_dir) for p in baseline_models}
    for extra in _models(new_dir):
        rel = extra.relative_to(new_dir)
        if rel not in expected and not _is_template(extra):
            report[str(rel)] = ["generated model not in baseline"]

    for name, compare in (("results.json", _compare_results_files),
                          ("manifest.json", _compare_manifest_files)):
        base_file, new_file = baseline_dir / name, new_dir / name
        if base_file.is_file() and not new_file.is_file():
            report[name] = [f"{name} missing from new"]
        elif new_file.is_file() and not base_file.is_file():
            report[name] = [f"{name} not in baseline"]
        elif base_file.is_file():
            found = compare(base_file, new_file, rel_tol)
            if found:
                report[name] = found
    return report


def _compare_results_files(base_file: Path, new_file: Path, rel_tol: float) -> list[str]:
    return diff_results(json.loads(base_file.read_text(encoding="utf-8")),
                        json.loads(new_file.read_text(encoding="utf-8")), rel_tol)


def _compare_manifest_files(base_file: Path, new_file: Path, rel_tol: float) -> list[str]:
    a = json.loads(base_file.read_text(encoding="utf-8"))
    b = json.loads(new_file.read_text(encoding="utf-8"))
    if a == b:
        return []
    return ["inputs or GT-SUITE version differ - a model difference may be explained by this"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m toolbox.model_snapshot", description=__doc__.split("\n")[1])
    sub = parser.add_subparsers(dest="command", required=True)

    manifest = sub.add_parser("manifest", help="write a manifest of input files")
    manifest.add_argument("out")
    manifest.add_argument("files", nargs="+")
    manifest.add_argument("--gt-version", required=True)

    compare = sub.add_parser("compare", help="compare a new capture with a baseline")
    compare.add_argument("baseline_dir")
    compare.add_argument("new_dir")
    compare.add_argument("--rel-tol", type=float, default=1e-9)
    compare.add_argument("--mask", action="append", default=[], metavar="REGEX",
                         help="mask text matching REGEX before comparing (repeatable)")

    args = parser.parse_args(argv)

    if args.command == "manifest":
        Path(args.out).write_text(
            json.dumps(build_manifest(args.files, args.gt_version), indent=2), encoding="utf-8")
        return 0

    try:
        report = compare_dirs(args.baseline_dir, args.new_dir, args.rel_tol, args.mask)
    except CaptureError as exc:
        print(f"CANNOT COMPARE: {exc}", file=sys.stderr)
        return 2
    for name, found in report.items():
        print(f"{name}:")
        for line in found:
            print(f"  {line}")
    print("MATCH" if not report else f"{len(report)} file(s) differ")
    return 1 if report else 0


if __name__ == "__main__":
    sys.exit(main())
