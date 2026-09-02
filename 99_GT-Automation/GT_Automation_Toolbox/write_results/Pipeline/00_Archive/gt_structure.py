# -*- coding: utf-8 -*-
# gt_structure.py — Build structure from GTM using GT‑ISE (drives inlet/outlet resolution)

from __future__ import annotations
import os
import sys
import logging
from pathlib import Path
from typing import Dict, Any, List

logger = logging.getLogger("gt.structure")
if not logger.handlers:
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s | %(levelname)-8s | %(name)s: %(message)s",
    )
logger.setLevel(logging.DEBUG)

# --- Golden rule init for GT‑ISE ---
gtihome = os.environ['GTIHOME']
sys.path.append(os.path.abspath(gtihome + '/v2026/GTsuite/ext/gtsuite.jar'))  # adjust version if needed

from gtisoft.core.application import Application
app = Application.get_instance(application_type='gtise')


def _to_gtm_path(glx_path: str | Path) -> str:
    p = Path(glx_path)
    return str(p.with_suffix(".gtm").absolute())


def _safe_first(seq):
    try:
        return seq[0]
    except Exception:
        return None


def _find_links(doc, *, start: str | None = None, end: str | None = None):
    try:
        if start and end:
            return doc.links.find_links(start_part=start, end_part=end)
        if start:
            return doc.links.find_links(start_part=start)
        if end:
            return doc.links.find_links(end_part=end)
        return []
    except Exception:
        return []


def _get_part(doc, name: str):
    try:
        return doc.parts[name]
    except Exception:
        return None


def build_structure_from_glx(glx_path: str | Path, requested_names: List[str]) -> Dict[str, Any]:
    """
    Build a structure describing available model parts and their metadata.
    requested_names: list of full component names from Excel.
    Returns:
      {
        'available': {
            '<part_name>': {
                'category': ...,
                'type': ...,
                'inlet':  [<name>],     # A‑1: first only
                'outlet': [<name>],
                'orifice': {
                    'upstream': '<name>',
                    'downstream': '<name>',
                    'upstream_diac': <float|None>,
                    'downstream_diac': <float|None>,
                },
                'sensor': {
                    'coupled_fluid_part': '<name>' | None
                },
                'he': {
                    'hot':   {'pipe': <name>|None, 'inlet': <name>|None, 'outlet': <name>|None},
                    'cold':  {'pipe': <name>|None, 'inlet': <name>|None, 'outlet': <name>|None},
                }
            }, ...
        },
        'missing': [ '<requested-but-not-found>', ... ]
      }
    """
    modelname = _to_gtm_path(glx_path)
    logger.debug("[GT-ISE] Opening model: %s", modelname)

    doc = app.documents.open_document(modelname)

    # Collect all parts
    parts = {}
    try:
        for part in doc.parts.values():
            pname = part.part_name
            try:
                cat = part.gtt.template_category
            except Exception:
                cat = ""
            try:
                ptype = part.gtt.template_type
            except Exception:
                ptype = ""

            # Generic inlet/outlet neighbors (A‑1: keep first only)
            inlet_links = _find_links(doc, end=pname)
            outlet_links = _find_links(doc, start=pname)
            inlet_neighbor = getattr(_safe_first(inlet_links), "part_name", None)
            outlet_neighbor = getattr(_safe_first(outlet_links), "part_name", None)

            parts[pname] = {
                "category": cat,
                "type": ptype,
                "inlet":  [inlet_neighbor] if inlet_neighbor else [],
                "outlet": [outlet_neighbor] if outlet_neighbor else [],
            }
    except Exception as e:
        logger.exception("[GT-ISE] Failed iterating parts: %s", e)
        return {"available": {}, "missing": requested_names[:]}

    # Enrich for special cases
    for pname, meta in parts.items():
        lower_type = (meta.get("type") or "").lower()

        # --- Orifice: upstream/downstream + DIAC from the upstream/downstream parts
        if "orifice" in lower_type:
            try:
                dn_links = _find_links(doc, start=pname)
                up_links = _find_links(doc, end=pname)
                dn_name = getattr(_safe_first(dn_links), "part_name", None)
                up_name = getattr(_safe_first(up_links), "part_name", None)

                # Nominal diameters from the neighbor parts (if available)
                dn_part = _get_part(doc, dn_name) if dn_name else None
                up_part = _get_part(doc, up_name) if up_name else None

                def _get_diac(p):
                    try:
                        return _safe_first(p.attribute_values.get('DIAC', []))
                    except Exception:
                        return None

                meta["orifice"] = {
                    "upstream": up_name,
                    "downstream": dn_name,
                    "upstream_diac": _get_diac(up_part) if up_part else None,
                    "downstream_diac": _get_diac(dn_part) if dn_part else None,
                }
                # Also expose as inlet/outlet for generic access
                if up_name:
                    meta["inlet"] = [up_name]
                if dn_name:
                    meta["outlet"] = [dn_name]
            except Exception as e:
                logger.debug("[GT-ISE] Orifice enrichment failed for %s: %s", pname, e)

        # --- Sensor: coupled fluid part via link end
        if "sensor" in lower_type:
            try:
                links = _find_links(doc, end=pname)
                coupled = getattr(_safe_first(links), "part_name", None)
                meta["sensor"] = {"coupled_fluid_part": coupled}
                if coupled:
                    # use as both inlet/outlet for reading
                    meta["inlet"] = [coupled]
                    meta["outlet"] = [coupled]
            except Exception as e:
                logger.debug("[GT-ISE] Sensor enrichment failed for %s: %s", pname, e)

        # --- ThermalPrimitive: identify HeatTransfer and pipes; map hot/cold sides
        if "thermalprimitive" in lower_type or lower_type == "thermalprimitive":
            he = {"hot": {"pipe": None, "inlet": None, "outlet": None},
                  "cold": {"pipe": None, "inlet": None, "outlet": None}}
            try:
                ht_links = _find_links(doc, end=pname)
                ht_names = [getattr(l, "part_name", None) for l in ht_links if getattr(l, "part_name", None)]
                for hname in ht_names:
                    side = "hot" if "hot" in hname.lower() else ("cold" if "cold" in hname.lower() else None)
                    if side is None:
                        # can't categorize; skip to keep strict behavior
                        continue
                    # Pipes attached to this HT
                    pipes_dn = _find_links(doc, start=hname)
                    pipes_up = _find_links(doc, end=hname)
                    pipe_name = getattr(_safe_first(pipes_dn or pipes_up), "part_name", None)
                    if not pipe_name:
                        continue

                    # For the chosen pipe, derive upstream (into pipe) and downstream (from pipe)
                    up_links = _find_links(doc, end=pipe_name)
                    dn_links = _find_links(doc, start=pipe_name)
                    up_neighbor = getattr(_safe_first(up_links), "part_name", None)
                    dn_neighbor = getattr(_safe_first(dn_links), "part_name", None)

                    he[side]["pipe"] = pipe_name
                    he[side]["inlet"] = up_neighbor
                    he[side]["outlet"] = dn_neighbor
            except Exception as e:
                logger.debug("[GT-ISE] ThermalPrimitive enrichment failed for %s: %s", pname, e)

            meta["he"] = he

    # Availability slice
    req_set = set(requested_names or [])
    available = {k: v for k, v in parts.items() if k in req_set}
    missing = sorted(list(req_set - set(available.keys())))
    logger.debug("[GT-ISE] Available requested parts: %d; missing: %d", len(available), len(missing))
    return {"available": available, "missing": missing}