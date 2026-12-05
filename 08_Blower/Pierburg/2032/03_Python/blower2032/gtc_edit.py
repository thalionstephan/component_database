"""Exact, checked text edits of GT XML (.gtc/.gtm).

Each edit must match exactly once, otherwise it raises; nothing is changed silently.
Rules learned from GT loading failures ("Subassembly File ... is blank"):
  * no square brackets in attribute text (GT reads them as parameters);
  * advance next_obj / next_part / next_misc in <map_info> past every new id;
  * keep on="true" on radio-button attributes (set_va does this).
"""
from __future__ import annotations

import re


def sub1(txt: str, old: str, new: str, what: str) -> str:
    """Replace old by new; old must occur exactly once."""
    n = txt.count(old)
    if n != 1:
        raise RuntimeError(f"{what}: expected 1 match, found {n}: {old[:120]}")
    return txt.replace(old, new)


def obj_block(txt: str, oid: str) -> str:
    """The complete <object id="o<oid>"> ... </object> block."""
    m = re.search(r'<object id="o%s" name="[^"]*" t_id="\d+">.*?</object>' % oid, txt, re.S)
    if not m:
        raise RuntimeError(f"object o{oid} not found")
    return m.group(0)


def set_va(block: str, a_id: str, text: str | None = None, cdata: str | None = None,
           unit: str | None = None) -> str:
    """Replace the value of attribute a_id inside one object block (text= or CDATA form)."""
    pat = re.compile(r'<va a_id="%s"([^>]*?)(/>|>(<!\[CDATA\[.*?\]\]>)</va>)' % a_id, re.S)
    m = pat.search(block)
    if not m:
        raise RuntimeError(f"attribute {a_id} not found")
    u = unit if unit is not None else re.search(r'unitID="(\d+)"', m.group(0)).group(1)
    on = ' on="true"' if 'on="true"' in m.group(1) else ""   # radio-button selection must stay
    if cdata is not None:
        new = f'<va a_id="{a_id}"{on} unitID="{u}"><![CDATA[{cdata}]]></va>'
    else:
        new = f'<va a_id="{a_id}"{on} text="{text}" unitID="{u}"/>'
    return block[:m.start()] + new + block[m.end():]


def edit_object(txt: str, oid: str, edits: list, what: str) -> str:
    """Apply several set_va edits (dicts of set_va keyword arguments) to one object."""
    blk = obj_block(txt, oid)
    new = blk
    for e in edits:
        new = set_va(new, **e)
    return sub1(txt, blk, new, what)


def max_id(txt: str, prefix: str) -> int:
    """Largest numeric id with the given prefix (o, p, l, ...) in the document."""
    return max(int(x) for x in re.findall(r'id="%s(\d+)"' % prefix, txt))
