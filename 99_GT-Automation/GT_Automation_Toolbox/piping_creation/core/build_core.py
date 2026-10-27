"""
Wrapper around BuildGTModelFromSolidWorks that makes it callable from the GUI.

The original script lives entirely in __main__ and uses:
  - input() for user selections (inlets / outlets / sensors)
  - input() inside createYAMLFromComponentList for port descriptions
  - A hardcoded output directory for the YAML file

This module:
  1. Reproduces the __main__ logic as a regular function (run_build).
  2. Monkey-patches builtins.input with ask_string_cb for port descriptions.
  3. Intercepts the file-open call to redirect the YAML save to output_dir.
  4. Returns the absolute path of the generated YAML file.

The four SolidWorks selection prompts are handled by wait_for_selection_cb,
which should show a modal dialog and block until the user clicks OK (by which
point the user has made the desired selection inside SolidWorks).
"""
from __future__ import annotations

import builtins
import os
import re
import time
import logging

logger = logging.getLogger(__name__)


def run_build(output_dir: str, ask_string_cb, wait_for_selection_cb,
              sw_exe: str | None = None) -> str:
    """
    Execute the SolidWorks piping blueprint extraction.

    Runs inside its own COM apartment: every Build starts a fresh worker
    thread, and COM is only initialised automatically on the importing thread.
    """
    import pythoncom  # noqa: PLC0415

    pythoncom.CoInitialize()
    try:
        # The SolidWorks proxies live in _run_build's frame, so they are
        # released before CoUninitialize below.
        return _run_build(output_dir, ask_string_cb, wait_for_selection_cb, sw_exe)
    finally:
        pythoncom.CoUninitialize()


def _run_build(output_dir: str, ask_string_cb, wait_for_selection_cb,
               sw_exe: str | None) -> str:
    """
    Body of run_build().

    Args:
        output_dir: Directory where the generated YAML file will be saved.
        ask_string_cb: callable(prompt: str) -> str
            Called when the script needs a text answer (inlet/outlet port descriptions).
        wait_for_selection_cb: callable(message: str) -> None
            Called when the user must select components in SolidWorks before continuing.
        sw_exe: SolidWorks executable, launched only when no instance is running.

    Returns:
        Absolute path to the generated YAML file.
    """
    from piping_creation.core.BuildGTModelFromSolidWorks import (
        connectToSW,
        checkPDM,
        branchBuildingLoop,
        refineFlowBranches,
        createYAMLFromComponentList,
    )
    import piping_creation.core.BuildGTModelFromSolidWorks as _bm

    os.makedirs(output_dir, exist_ok=True)

    saved_yaml_path: list[str | None] = [None]
    _orig_input = builtins.input
    _orig_open  = builtins.open

    def _patched_open(path, mode="r", *args, **kwargs):
        p = str(path)
        if "flowBranches_" in p and "w" in mode:
            redirected = os.path.join(output_dir, os.path.basename(p))
            saved_yaml_path[0] = redirected
            logger.info("Saving YAML blueprint to: %s", redirected)
            return _orig_open(redirected, mode, *args, **kwargs)
        return _orig_open(path, mode, *args, **kwargs)

    builtins.input = ask_string_cb
    builtins.open  = _patched_open

    try:
        logger.info("Connecting to SolidWorks...")
        swApp  = connectToSW(sw_exe)
        swModel       = swApp.ActiveDoc
        if swModel is None:
            raise RuntimeError(
                "SolidWorks has no active document - open the assembly, then run again."
            )
        swModelDocExt = swModel.Extension
        swSelMgr      = swModel.SelectionManager
        swSelData     = swSelMgr.CreateSelectData
        swMeasure     = swModelDocExt.CreateMeasure

        assemblyComponents = swModel.GetComponents(False)
        assembly_top_level = swModel.GetComponents(True)

        # Inject module-level globals accessed by branchBuildingLoop and
        # createYAMLFromComponentList (both reference swSelData / sensors as globals)
        _bm.swSelData = swSelData

        # ------------------------------------------------------------------
        # Step 1 — Inlets
        # ------------------------------------------------------------------
        wait_for_selection_cb(
            "Select all INLETS in SolidWorks, then click OK.\n\n"
            "Only select parts that are actually part of the flow path.\n"
            "The first selected component is used as the algorithm start point."
        )
        n = swSelMgr.GetSelectedObjectCount2(-1)
        swBaseComponents: list = []
        for i in range(1, n + 1):
            c = swSelMgr.GetSelectedObjectsComponent4(i, -1)
            if c not in swBaseComponents:
                swBaseComponents.append(c)
        logger.info("Inlets selected: %d", len(swBaseComponents))

        # ------------------------------------------------------------------
        # Step 2 — Outlets
        # ------------------------------------------------------------------
        wait_for_selection_cb(
            "Select all OUTLETS in SolidWorks, then click OK.\n\n"
            "All components where flow ends (including tanks) count as outlets."
        )
        outlets: list = []
        n = swSelMgr.GetSelectedObjectCount2(-1)
        for i in range(1, n + 1):
            c = swSelMgr.GetSelectedObjectsComponent4(i, -1)
            if c not in outlets:
                outlets.append(c)
        logger.info("Outlets selected: %d", len(outlets))

        # ------------------------------------------------------------------
        # Step 3 — Sensors
        # ------------------------------------------------------------------
        wait_for_selection_cb(
            "Select sensors at the END of a flow branch, then click OK.\n\n"
            "Sensors in the middle of the flow path are detected automatically."
        )
        sensors: list = []
        n = swSelMgr.GetSelectedObjectCount2(-1)
        for i in range(1, n + 1):
            c = swSelMgr.GetSelectedObjectsComponent4(i, -1)
            if c not in sensors:
                sensors.append(c)
        logger.info("Branch-end sensors selected: %d", len(sensors))
        _bm.sensors = sensors  # branchBuildingLoop reads this as a module global

        # ------------------------------------------------------------------
        # Step 4 — Special parts
        # ------------------------------------------------------------------
        wait_for_selection_cb(
            "Select any components with special names / PID numbers, then click OK.\n\n"
            "If there are none, just click OK."
        )
        special_parts: list = []
        n = swSelMgr.GetSelectedObjectCount2(-1)
        for i in range(1, n + 1):
            c = swSelMgr.GetSelectedObjectsComponent4(i, -1)
            if c not in special_parts:
                special_parts.append(c)
        logger.info("Special parts selected: %d", len(special_parts))

        # ------------------------------------------------------------------
        # Build component and PDM lists (mirrors __main__ logic)
        # ------------------------------------------------------------------
        components:   list = []
        PDMs:         list = []
        inlets:       list = []
        inlet_PDMs:   list = []

        ordered_elevations  = [[0]]
        ordered_components  = [[swBaseComponents[0]]]
        ordered_PDMs        = [[swBaseComponents[0].Name2.split("/")[-1]]]
        del swBaseComponents[0]

        for component in assembly_top_level:
            component.SetVisibility(0, 1)

        logger.info("Loading assembly components...")
        start_time = time.time()
        for component in assemblyComponents:
            m = re.search(r"\d{3}\D\d{3}\D\d{4}", component.Name2.split("/")[-1])
            pdm = m.group(0) if m else ""
            if checkPDM(component):
                if component in swBaseComponents:
                    inlets.append(component)
                    inlet_PDMs.append(pdm)
                    components.append(component)
                    PDMs.append(pdm)
                elif component != ordered_components[0][0]:
                    components.append(component)
                    PDMs.append(pdm)
        for component in special_parts:
            components.append(component)
            PDMs.append("000.000.000")
        logger.info(
            "Assembly loaded in %.1f s — %d flow-relevant components",
            time.time() - start_time,
            len(components),
        )

        ordered_components[0][0].SetVisibility(1, 1)

        # ------------------------------------------------------------------
        # Branch-building algorithm
        # ------------------------------------------------------------------
        logger.info("Running branch-building algorithm...")
        t0 = time.time()
        branchBuildingLoop(
            components, PDMs,
            ordered_components, ordered_PDMs, ordered_elevations,
            inlets, inlet_PDMs, outlets,
            0.002, 0.002, 0.01,
            swMeasure,
        )
        logger.info("Branch building done in %.1f s", time.time() - t0)

        # ------------------------------------------------------------------
        # Refine flow branches
        # ------------------------------------------------------------------
        logger.info("Refining flow branches...")
        (refined_comps, refined_PDMs, refined_elevs,
         flow_splits, sensors_comps, sensors_attached, merge_comps) = refineFlowBranches(
            ordered_components, ordered_PDMs, ordered_elevations,
            inlets, inlet_PDMs, outlets, sensors,
        )

        # ------------------------------------------------------------------
        # Create YAML — input() calls inside this function are routed to
        # ask_string_cb via the monkey-patch above
        # ------------------------------------------------------------------
        logger.info("Generating YAML blueprint...")
        createYAMLFromComponentList(
            refined_comps, refined_PDMs, merge_comps, refined_elevs,
            flow_splits, inlets, outlets, sensors_comps, sensors_attached,
        )

        if saved_yaml_path[0] is None:
            raise RuntimeError("YAML file was not saved — check output_dir.")

        logger.info("Blueprint saved: %s", saved_yaml_path[0])
        return saved_yaml_path[0]

    finally:
        builtins.input = _orig_input
        builtins.open  = _orig_open
