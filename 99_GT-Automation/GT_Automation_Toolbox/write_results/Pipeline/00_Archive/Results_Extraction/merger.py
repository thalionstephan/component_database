"""
merger.py
----------
Merges two GLX indexes (dict of component_key -> {meta, cases}).
"""

from typing import Dict, Any


def merge_glx_results(d1: Dict[str, Any], d2: Dict[str, Any]) -> Dict[str, Any]:
    """
    Merge GLX results preserving structure:
    - meta dict shallow merged
    - cases dict deep merged
    """
    merged = {}
    all_keys = set(d1.keys()) | set(d2.keys())

    for key in all_keys:
        if key not in d1:
            merged[key] = d2[key]
            continue
        if key not in d2:
            merged[key] = d1[key]
            continue

        meta1 = d1[key].get("meta", {})
        meta2 = d2[key].get("meta", {})
        cases1 = d1[key].get("cases", {})
        cases2 = d2[key].get("cases", {})

        merged[key] = {
            "meta": {**meta1, **meta2},
            "cases": {**cases1, **cases2},
        }

    return merged