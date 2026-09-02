# -*- coding: utf-8 -*-
"""
gt_results.py — GT‑POST RLT Extractor (STRICT MODE, structure‑aware)

Uses ONLY these snake_case GT‑POST calls (or your working document-open path):
    app = Application.get_instance(application_type="gtpost", port=25334, version='-v2026')
    results = app.documents.open_document(glx_full)
    results.get_case_count(), results.get_case_label(idx)
    results.get_case_rlt_info_for_part(part_name, case_index)
    results.get_case_rlt_values(part_name, short_name, case_index)
    results.get_all_part_names_with_case_rlts(case_index)
    results.get_case_rlt_folder().get_components()
"""

from __future__ import annotations
import os
import sys
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

# --- GOLDEN RULE (do not change) ---
gtihome = os.environ['GTIHOME']
desiredVersionPath = os.path.abspath(gtihome + '/v2026/GTsuite/ext/gtsuite.jar')
sys.path.append(desiredVersionPath)

from gtisoft.core.application import Application
app = Application.get_instance(application_type="gtpost", port=25334, version='-v2026')

# --- Logging ---
logger = logging.getLogger("gt")
if not logger.handlers:
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s | %(levelname)-8s | %(processName)s | %(name)s: %(message)s",
    )
logger.setLevel(logging.DEBUG)

# --- Helpers ---
ASCII_MAP = {
    "°C": "C", "℃": "C", "°F": "F", "℉": "F",
    "°": "",
    "µ": "u", "μ": "u",
    "Ω": "Ohm", "Ω": "Ohm",
    "²": "^2", "³": "^3",
    "×": "x", "·": "*",
}

def sanitize_ascii(text: str) -> str:
    if text is None:
        return ""
    s = str(text)
    for k, v in ASCII_MAP.items():
        s = s.replace(k, v)
    import unicodedata
    s = unicodedata.normalize("NFKC", s)
    s = s.encode("ascii", errors="ignore").decode("ascii")
    return " ".join(s.split())

def convert_unit(value: float, from_unit: str, to_unit: str) -> float:
    if value is None or not from_unit or not to_unit or from_unit == to_unit:
        return value
    conv = {
        ("K", "C"): lambda x: x - 273.15,
        ("C", "K"): lambda x: x + 273.15,
        ("F", "C"): lambda x: (x - 32) * 5/9,
        ("C", "F"): lambda x: x * 9/5 + 32,
    }
    if (from_unit, to_unit) in conv:
        out = conv[(from_unit, to_unit)](value)
        logger.debug("[unit] %s → %s: %.6g → %.6g", from_unit, to_unit, value, out)
        return out
    return value

# --- Analyzer (structure-aware) ---
@dataclass
class GTComponentAnalyzer:
    glx_path: Path | str
    results_dir: Optional[Path] = None
    structure_available_map: Optional[Dict[str, Dict[str, Any]]] = None  # name → meta

    results_obj: Any = None
    case_map: Dict[str, int] = None
    active_case_name: Optional[str] = None
    active_case_index: Optional[int] = None

    def __post_init__(self):
        full_glx = os.path.abspath(str(self.glx_path))
        logger.debug("[GT-POST] Opening results via document.open_document(): %s", full_glx)
        t0 = time.perf_counter()
        try:
            self.results_obj = app.documents.open_document(full_glx)
        except Exception as e:
            logger.exception("[GT-POST] open_document FAILED: %s", e)
            raise
        logger.debug("[GT-POST] Results opened in %.3fs", time.perf_counter() - t0)

        self._build_case_map()

    def _build_case_map(self):
        logger.debug("[GT-POST] Building case map…")
        self.case_map = {}
        try:
            self.results_obj.get_case_rlts()
            cases = self.results_obj.cases
            count = len(cases)
            logger.debug("[GT-POST] Case count = %s", count)
        except Exception as e:
            logger.exception("[GT-POST] case discovery FAILED: %s", e)
            raise

        for idx in range(1, count + 1):
            try:
                label = sanitize_ascii(self.results_obj.get_case_label(idx))
                self.case_map[label] = idx
                logger.debug("[GT-POST] Case[%d]=%s", idx, label)
            except Exception as e:
                logger.exception("[GT-POST] get_case_label FAILED for %d: %s", idx, e)

        if self.case_map:
            self.active_case_name = list(self.case_map.keys())[0]
            self.active_case_index = self.case_map[self.active_case_name]
            logger.debug("[GT-POST] Active case default: %s (idx=%s)", self.active_case_name, self.active_case_index)

    def set_active_case(self, case: str | int) -> bool:
        """Set by name or index; returns True if set, False otherwise."""
        if isinstance(case, int):
            if case >= 1 and case in set(self.case_map.values()):
                self.active_case_index = case
                # back resolve name
                for k, v in self.case_map.items():
                    if v == case:
                        self.active_case_name = k
                        break
                logger.debug("[GT-POST] Active case set by INDEX → %s (idx=%s)", self.active_case_name, case)
                return True
            logger.warning("[GT-POST] Invalid case index: %s", case)
            return False

        key = sanitize_ascii(str(case))
        for label, idx in self.case_map.items():
            if sanitize_ascii(label) == key:
                self.active_case_name = label
                self.active_case_index = idx
                logger.debug("[GT-POST] Active case set by NAME → %s (idx=%s)", label, idx)
                return True

        logger.warning("[GT-POST] Case '%s' not found; available: %s", case, list(self.case_map.keys()))
        return False

    # ---------- RLT helpers ----------
    def _rlt_info(self, part_name: str) -> List[Dict[str, str]]:
        try:
            info = self.results_obj.get_case_rlt_info_for_part(part_name, self.active_case_index)
        except Exception:
            return []
        out = []
        for rec in info:
            try:
                short, longn, unit = rec
                out.append({"short": sanitize_ascii(short), "long": sanitize_ascii(longn), "unit": sanitize_ascii(unit)})
            except Exception:
                continue
        return out

    def _match_param(self, part_name: str, parameter: str) -> Optional[Dict[str, str]]:
        parameter = sanitize_ascii(parameter)
        for r in self._rlt_info(part_name):
            if r["short"].lower() == parameter.lower() or r["long"].lower() == parameter.lower():
                return r
        return None

    def _rlt_value(self, part_name: str, short: str, unit: str) -> Optional[float]:
        try:
            vals = self.results_obj.get_case_rlt_values(part_name, short, self.active_case_index)
        except Exception:
            return None
        try:
            val = float(vals[0])
        except Exception:
            return None
        # convert using RLT unit if available
        info = self._match_param(part_name, short) or {"unit": ""}
        return convert_unit(val, (info.get("unit") or ""), unit)

    # ---------- Structure-aware inlet/outlet resolution (Option A, rule A‑1) ----------
    def _pick_part_for_position(self, comp_name: str, position: str) -> Optional[str]:
        """
        Map template position ('Inlet', 'Outlet', 'Hot-Inlet', 'Cold-Outlet', etc.)
        to the concrete PART NAME to query in GT-POST, using the GTM structure.
        A‑1 rule: if multiple exist, take the first.
        """
        meta = (self.structure_available_map or {}).get(comp_name, {})
        lower_type = (meta.get("type") or "").lower()
        pos_clean = sanitize_ascii(position or "")

        # HE sides like 'Hot-Inlet', 'Cold-Outlet'
        if "-" in pos_clean:
            side, pos = pos_clean.split("-", 1)
            side = side.lower()
            pos = pos.lower()
            he = meta.get("he", {})
            side_map = he.get("hot" if side == "hot" else "cold", {})
            if not side_map:
                return None
            if pos == "inlet":
                return side_map.get("inlet")
            if pos == "outlet":
                return side_map.get("outlet")
            return None

        # Orifice: upstream→Inlet, downstream→Outlet
        if "orifice" in lower_type and meta.get("orifice"):
            if pos_clean.lower() == "inlet":
                return meta["orifice"].get("upstream")
            if pos_clean.lower() == "outlet":
                return meta["orifice"].get("downstream")

        # Sensor: read on the coupled fluid component for both positions
        if "sensor" in lower_type and meta.get("sensor"):
            coupled = meta["sensor"].get("coupled_fluid_part")
            return coupled

        # Generic: use GTM inlet/outlet neighbor lists (A‑1: first only)
        if pos_clean.lower() == "inlet":
            lst = meta.get("inlet") or []
            return lst[0] if lst else None

        if pos_clean.lower() == "outlet":
            lst = meta.get("outlet") or []
            return lst[0] if lst else None

        # If no mapping — return None (caller will treat as missing)
        return None

    # ---------- Public ----------
    def get_component_parameters(
        self,
        comp_name: str,
        req_params: Sequence[Dict[str, str]],
        require_all_params: bool = False
    ):
        if not req_params:
            return {}

        out: Dict[str, Any] = {}
        for req in req_params:
            pos = sanitize_ascii(req.get("position", ""))
            par = sanitize_ascii(req.get("parameter", ""))
            unit = sanitize_ascii(req.get("unit", ""))

            key = f"{pos}.{par}".strip(".")
            part_to_read = self._pick_part_for_position(comp_name, pos) or comp_name  # fall back to self

            r = self._match_param(part_to_read, par)
            val = self._rlt_value(part_to_read, r["short"], unit) if r else None

            out[key] = val
            logger.debug("[RLT] %s (%s) → %s", key, part_to_read, val)

        if require_all_params and any(v is None for v in out.values()):
            return None
        return out