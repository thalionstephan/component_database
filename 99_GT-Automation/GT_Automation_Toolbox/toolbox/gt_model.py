# -*- coding: utf-8 -*-
"""
gt_model.py
-----------
Reads the model as it was run, from the `.gtm` entry GT-SUITE stores inside a result GLX
(a zip; XML, ISO-8859-1). Pure stdlib, no GT, no Tk.

Only one question is asked of it: does the state list read from the `.dat` also appear in
the part's object of the `.gtm`? (`confirm_state_lists`). The names themselves are NOT
taken from the `.gtm`: for an EventManager its first list is the conditions, not the states.

In the `.gtm` a part is `<part ... name="<part>" o_id="<N>" .../>` and its object is
`<object id="o<N>" ...>...</object>` holding values `<va ..><![CDATA[a|b|c]]></va>` or
`<va ... text="..."/>`. The entry is read as bytes and searched with regular expressions
(33 MB for a large model, well under two seconds); nothing else of the zip is read.
"""
from __future__ import annotations

import re
import zipfile
from html import unescape
from typing import Dict, List, Optional, Sequence, Set

_ENC = "iso-8859-1"
_PART_RE = re.compile(rb"<part\b[^>]*>")
_NAME_RE = re.compile(rb'\bname="([^"]*)"')
_OID_RE = re.compile(rb'\bo_id="([^"]*)"')
_OBJECT_RE = re.compile(rb'<object\s+id="o(\d+)"')
_VALUE_RE = re.compile(rb'<!\[CDATA\[(.*?)\]\]>|\btext="([^"]*)"', re.S)


def read_gtm(glx_path) -> Optional[bytes]:
    """The bytes of the `.gtm` entry of a GLX, or None (not a zip, unreadable, no entry)."""
    try:
        if not zipfile.is_zipfile(glx_path):
            return None
        with zipfile.ZipFile(glx_path) as z:
            for info in z.infolist():
                if info.filename.lower().endswith(".gtm"):
                    return z.read(info)
    except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError):
        return None
    return None


def _object_values(gtm: bytes, wanted: Set[str]) -> Dict[str, List[List[str]]]:
    """Object number -> the `|`-split lists of all values, for the wanted object numbers."""
    out: Dict[str, List[List[str]]] = {}
    for m in _OBJECT_RE.finditer(gtm):
        num = m.group(1).decode("ascii")
        if num not in wanted or num in out:
            continue
        end = gtm.find(b"</object>", m.end())
        body = gtm[m.end(): end if end >= 0 else len(gtm)]
        lists = []
        for v in _VALUE_RE.finditer(body):
            raw = v.group(1) if v.group(1) is not None else v.group(2)
            text = raw.decode(_ENC)
            if v.group(1) is None:
                text = unescape(text)
            lists.append(text.split("|"))
        out[num] = lists
    return out


def confirm_state_lists(glx_path, lists: Dict[str, Sequence[str]]) -> Dict[str, Optional[bool]]:
    """Part name -> True if some value of the part's `.gtm` object, split on `|`, equals the
    `.dat` list exactly; False if the object is found but no value matches; None (unknown)
    when the GLX has no `.gtm` or the part or its object is not found."""
    result: Dict[str, Optional[bool]] = {p: None for p in lists}
    if not lists:
        return result
    gtm = read_gtm(glx_path)
    if gtm is None:
        return result
    names = set(lists)
    part_obj: Dict[str, str] = {}
    for m in _PART_RE.finditer(gtm):
        tag = m.group(0)
        nm, oid = _NAME_RE.search(tag), _OID_RE.search(tag)
        if nm is None or oid is None:
            continue
        name = unescape(nm.group(1).decode(_ENC))
        if name in names and name not in part_obj:
            part_obj[name] = oid.group(1).decode("ascii")
    values = _object_values(gtm, set(part_obj.values()))
    for part, num in part_obj.items():
        found = values.get(num)
        if found is None:
            continue
        want = list(lists[part])
        result[part] = any(v == want for v in found)
    return result
