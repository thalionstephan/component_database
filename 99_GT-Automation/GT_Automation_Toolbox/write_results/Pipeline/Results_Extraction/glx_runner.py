def _collect_parts(components):
    parts = []
    valve_long = []
    res_to_long = {}

    for c in components:
        short = (c.extra.get("name_short") or c.extra.get("pid") or "").strip()
        long = c.name.strip()
        if short:
            part_name = f"Res-{short}"
            parts.append(part_name)
            # short and long always come from the same Component, so this
            # mapping is exact — no name-matching needed to build it.
            if long:
                res_to_long[part_name] = long
        if long:
            valve_long.append(long)

    return list(dict.fromkeys(parts)), list(dict.fromkeys(valve_long)), res_to_long


def run_extraction(doc, components, source_file=None):

    # Imported here: the extractor needs GTIHOME at import time, and the GUI must
    # start without GT-SUITE.
    from write_results.Pipeline.Results_Extraction.glx_res_extractor import extract_res_results

    parts, valve_long, res_to_long = _collect_parts(components)

    result = extract_res_results(
        doc=doc,
        parts=parts,
        valve_parts_long=valve_long,
        res_to_long=res_to_long,
        source_file=source_file,
    )

    return result.get("data", {})