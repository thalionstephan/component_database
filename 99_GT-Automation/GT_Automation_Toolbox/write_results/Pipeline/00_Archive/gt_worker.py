# -*- coding: utf-8 -*-
# gt_worker.py — single‑processing worker

from __future__ import annotations
import os
from pathlib import Path
from typing import Dict, Any, List

from gt_results import GTComponentAnalyzer


def _zeros_from_triplets(triplets: List[Dict[str, str]]) -> Dict[str, float]:
    return {f"{(t.get('position') or '').strip()}.{(t.get('parameter') or '').strip()}".strip('.'): 0.0 for t in triplets}


def run_single_component(component_name: str,
                         required_params: List[Dict[str, str]],
                         glx_path: Path | str,
                         results_dir: Path,
                         case_name: str,
                         structure_available_map: Dict[str, Dict[str, Any]]):

    # Absolute GLX path for clarity
    full_glx = os.path.abspath(str(glx_path))
    print(f"[WORKER] Using GLX path: {full_glx}")

    analyzer = GTComponentAnalyzer(
        glx_path=full_glx,
        results_dir=results_dir,
        structure_available_map=structure_available_map,  # pass the GTM map
    )

    # Resolve case
    if not analyzer.set_active_case(case_name):
        # Unknown case → return zeros for all requested triplets
        return component_name, case_name, _zeros_from_triplets(required_params)

    # Read parameters
    vals = analyzer.get_component_parameters(
        component_name,
        required_params,
        require_all_params=False,
    )

    if not vals:
        vals = _zeros_from_triplets(required_params)

    return component_name, case_name, vals