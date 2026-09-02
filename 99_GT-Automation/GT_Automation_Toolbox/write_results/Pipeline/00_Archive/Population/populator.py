"""
populator.py
------------
Unified interface used by orchestrator to populate a single component
based on its attached template.

This module does NOT implement population itself.
It forwards to template_populator.populate_templates_from_memory(),
but adds:
- debug logging
- consistent parameter passing
- post-population hooks (JSON dump will later go here)
"""

import logging
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)


def run_single_component_population(
    *,
    comp_name: str,
    comp_key: str,
    comp_obj: Dict[str, Any],
    template_xlsx: str,
    output_dir: str,
    project: str,
    pid_revision: str,
    pid_number: str,
    fail_positions_map: Dict[str, str],
    fluid_name_map: Dict[str, str],
    designation_map: Dict[str, str],
    fluid_info_by_component_and_case: Dict[str, Dict[str, Any]],
    var_to_label_override: Dict[str, str],
    fluid_code_map_override: Dict[str, str],
    type_map_override: Dict[str, str],
    diag: bool,
    populate_func,  # injected: template_populator.populate_templates_from_memory
):
    """
    Wrapper around the template_populator call.
    Keeps logging and summary mechanisms cleanly separated.
    """

    logger.debug("Component: %s", comp_name)
    logger.debug("Template:  %s", template_xlsx)
    logger.debug("Output:    %s", output_dir)

    Path(output_dir).mkdir(parents=True, exist_ok=True)

    data_map = {comp_key: comp_obj}

    # --- perform population ---
    out_paths = populate_func(
        data_map=data_map,
        template_xlsx=template_xlsx,
        out_dir=output_dir,
        project=project,
        pid_revision=pid_revision,
        pid_number=pid_number,
        fail_positions_map=fail_positions_map,
        fluid_name_map=fluid_name_map,
        designation_map=designation_map,
        fluid_info_by_component_and_case=fluid_info_by_component_and_case,
        fluid_code_map_override=fluid_code_map_override,
        type_map_override=type_map_override,
        diag=diag,
    )

    logger.info("Wrote: %s", out_paths.get(comp_key))

    return out_paths
