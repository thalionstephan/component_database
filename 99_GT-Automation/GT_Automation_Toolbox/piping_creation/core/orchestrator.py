"""
Piping creation orchestrator.

Provides a single class that the GUI tab calls for all three workflow modes:
  - Build only  (SolidWorks → YAML)
  - Automation only  (YAML → GTSUB)
  - Combined  (Build then Automation in one go)
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class PipingOrchestrator:
    """
    Thin coordinator between the GUI thread and the piping backend modules.

    Args:
        ask_string_cb:
            callable(prompt: str) -> str
            Used during Build to collect port descriptions from the user
            (replaces the original script's input() calls).
        wait_for_selection_cb:
            callable(message: str) -> None
            Used during Build to pause execution while the user selects
            components in SolidWorks, then clicks OK.
        select_file_cb:
            callable(title: str) -> str, optional
            Used during Automation for a blueprint entry without 'file_path';
            must be safe to call from the worker thread (the GUI runs the dialog
            on the main thread). None: such an entry stops the run with an error.
    """

    def __init__(self, ask_string_cb, wait_for_selection_cb, select_file_cb=None) -> None:
        self._ask = ask_string_cb
        self._wait = wait_for_selection_cb
        self._select_file = select_file_cb

    # ------------------------------------------------------------------
    # Build step
    # ------------------------------------------------------------------

    def run_build(self, output_dir: str, sw_exe: str | None = None) -> str:
        """
        Run the SolidWorks extraction and return the YAML file path.

        Args:
            output_dir: Directory where the YAML blueprint will be saved.
            sw_exe: SolidWorks executable, launched only if none is running.

        Returns:
            Absolute path of the generated YAML file.
        """
        logger.info("[Orchestrator] Starting Build step...")
        from piping_creation.core.build_core import run_build  # noqa: PLC0415

        yaml_path = run_build(output_dir, self._ask, self._wait, sw_exe)
        logger.info("[Orchestrator] Build step complete: %s", yaml_path)
        return yaml_path

    # ------------------------------------------------------------------
    # Automation step
    # ------------------------------------------------------------------

    def run_automation(
        self,
        port:           int,
        yaml_path:      str,
        prefix:         str,
        fluid_state:    str,
        template_gtsub: str,
        component_lib:  str,
        fluid_lib:      str,
        output_path:    str,
    ) -> None:
        """
        Run the GT-SUITE automation from an existing YAML blueprint.

        Args:
            port:           GT-SUITE port (default 25125).
            yaml_path:      Path to the YAML file produced by the Build step.
            prefix:         System prefix prepended to part names (e.g. "BO").
            fluid_state:    Fluid initialisation state name.
            template_gtsub: Path to the PipingAutomation.gtsub template.
            component_lib:  Path to PipingComponentLibrary.gto.
            fluid_lib:      Path to FluidProperties.gto.
            output_path:    Absolute path for the saved .gtsub output file.
        """
        logger.info("[Orchestrator] Starting Automation step (port %d)...", port)
        from piping_creation.core.automation_core import HeadlessPipingAutomation  # noqa: PLC0415

        automation = HeadlessPipingAutomation(port, select_file=self._select_file)
        # try/finally: the GT-SUITE session and its three open documents must be
        # released even if the run fails partway through, otherwise every failed
        # Automation run strands a session holding a license seat.
        try:
            automation.run_headless(
                yaml_path      = yaml_path,
                prefix         = prefix,
                fluid_state    = fluid_state,
                template_gtsub = template_gtsub,
                component_lib  = component_lib,
                fluid_lib      = fluid_lib,
                output_path    = output_path,
            )
        finally:
            automation.close()
        logger.info("[Orchestrator] Automation step complete.")

    # ------------------------------------------------------------------
    # Combined workflow
    # ------------------------------------------------------------------

    def run_full(
        self,
        output_dir:     str,
        port:           int,
        prefix:         str,
        fluid_state:    str,
        template_gtsub: str,
        component_lib:  str,
        fluid_lib:      str,
        output_path:    str,
        sw_exe:         str | None = None,
    ) -> str:
        """
        Run Build followed immediately by Automation.

        Returns:
            Path of the generated YAML blueprint (for display in the GUI).
        """
        logger.info("[Orchestrator] Starting combined workflow...")
        yaml_path = self.run_build(output_dir, sw_exe)
        self.run_automation(
            port           = port,
            yaml_path      = yaml_path,
            prefix         = prefix,
            fluid_state    = fluid_state,
            template_gtsub = template_gtsub,
            component_lib  = component_lib,
            fluid_lib      = fluid_lib,
            output_path    = output_path,
        )
        logger.info("[Orchestrator] Combined workflow complete.")
        return yaml_path
