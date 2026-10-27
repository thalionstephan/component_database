"""
Headless wrapper around PipingAutomation for GUI integration.

PipingAutomation.__init__ calls initialize_gt_environment() which hardcodes
port 25125, and load_libraries_and_documents() which hardcodes three file paths.

HeadlessPipingAutomation overrides both methods to accept configuration via
constructor arguments and stored instance attributes, while preserving every
GT-SUITE API call exactly as written in the original class.
"""
from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


class HeadlessPipingAutomation:
    """
    PipingAutomation subclass for non-interactive (GUI-driven) use.

    All dialogs are eliminated:
    - GT port comes from the constructor.
    - Library/document paths come from run_headless().
    - Prefix, fluid state, and output path come from run_headless().
    """

    def __init__(self, port: int):
        self._port = port
        # Replicate PipingAutomation.__init__ without calling it directly,
        # so our overridden initialize_gt_environment() is used.
        try:
            self.initialize_gt_environment()
            self.initialize_variable()
        except BaseException:
            # The caller never receives this object, so it cannot close it:
            # release a session acquired before the failure here.
            self.close()
            raise

    # ------------------------------------------------------------------
    # Overridden GT environment initialisation (port is configurable)
    # ------------------------------------------------------------------

    def initialize_gt_environment(self) -> None:
        """Identical to PipingAutomation.initialize_gt_environment but uses self._port."""
        gtihome = os.environ["GTIHOME"]
        desiredVersionPath = os.path.abspath(
            gtihome + "/v2026/GTsuite/ext/gtsuite.jar"
        )
        sys.path.append(desiredVersionPath)
        from gtisoft.core.application import Application  # noqa: PLC0415

        logger.info("Connecting to GT-SUITE on port %d...", self._port)
        self.app = Application.get_instance(self._port)
        self.UNITS          = self.app.gtt.units
        self.UNIT_CATEGORIES = self.app.gtt.unit_categories
        logger.info("GT-SUITE connected.")

    # ------------------------------------------------------------------
    # Delegate variable initialisation to the original class
    # ------------------------------------------------------------------

    def initialize_variable(self) -> None:
        """Reuse PipingAutomation.initialize_variable without duplicating it."""
        import re

        from piping_creation.core.PipingAutomation import PipingAutomation  # noqa: PLC0415

        # Call the original method on self — all it does is set self.* attributes
        PipingAutomation.initialize_variable(self)

    # ------------------------------------------------------------------
    # Overridden document loader (paths are configurable)
    # ------------------------------------------------------------------

    def load_libraries_and_documents(self) -> None:
        """
        Identical to PipingAutomation.load_libraries_and_documents but reads
        paths from self._template_gtsub / self._component_lib / self._fluid_lib
        set by run_headless() before this is called.
        """
        logger.info("Opening template: %s", self._template_gtsub)
        self.doc      = self.app.documents.open_document(self._template_gtsub)
        logger.info("Opening component library: %s", self._component_lib)
        self.CompLib  = self.app.documents.open_document(self._component_lib)
        logger.info("Opening fluid library: %s", self._fluid_lib)
        self.FluidLib = self.app.documents.open_document(self._fluid_lib)

    # ------------------------------------------------------------------
    # Delegate all processing methods to PipingAutomation
    # ------------------------------------------------------------------

    def _delegate(self, method_name: str, *args, **kwargs):
        from piping_creation.core.PipingAutomation import PipingAutomation  # noqa: PLC0415

        return getattr(PipingAutomation, method_name)(self, *args, **kwargs)

    def __getattr__(self, name: str):
        # Fall back to PipingAutomation for any method not explicitly defined here.
        from piping_creation.core.PipingAutomation import PipingAutomation  # noqa: PLC0415

        attr = getattr(PipingAutomation, name, None)
        if attr is None:
            raise AttributeError(name)
        import functools
        return functools.partial(attr, self)

    # ------------------------------------------------------------------
    # Session teardown
    # ------------------------------------------------------------------

    def close(self) -> None:
        """
        Close the three open documents and terminate the GT-SUITE session.

        Neither this class nor the original `PipingAutomation` had any
        teardown at all, so every Automation-only / Combined run leaked a
        GT-SUITE session holding a license seat plus three open documents
        (template GTSUB, component library, fluid library). Call from a
        `finally` so the session ends whether the run succeeded, raised, or
        was cancelled.

        Attributes are read straight out of `self.__dict__` rather than via
        `getattr()`: the documents are only assigned by
        `load_libraries_and_documents()`, so on a run that died earlier they
        don't exist — and this class's `__getattr__` fallback imports
        `PipingAutomation` on every miss, which can raise ModuleNotFoundError
        (e.g. missing pyyaml) rather than the AttributeError that
        `getattr(..., default)` would swallow. Teardown must never be the
        thing that raises, so bypass the descriptor protocol entirely.
        """
        for label in ("doc", "CompLib", "FluidLib"):
            document = self.__dict__.get(label)
            if document is None:
                continue
            try:
                document.close()
            except Exception:
                logger.warning("Could not close %s document.", label)

        gt_app = self.__dict__.get("app")
        if gt_app is None:
            return

        try:
            gt_app.close(force=True)
            logger.info("GT-SUITE session closed.")
        except Exception:
            logger.warning("Could not close GT-SUITE application session.")

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run_headless(
        self,
        yaml_path:      str,
        prefix:         str,
        fluid_state:    str,
        template_gtsub: str,
        component_lib:  str,
        fluid_lib:      str,
        output_path:    str,
    ) -> None:
        """
        Run the full piping automation pipeline without any dialogs.

        Args:
            yaml_path:      Path to the YAML blueprint produced by the Build step.
            prefix:         System abbreviation prepended to all part names (e.g. "BO").
            fluid_state:    One of the InitOptionLib entries (e.g. "Init_N2").
            template_gtsub: Path to the PipingAutomation.gtsub template.
            component_lib:  Path to PipingComponentLibrary.gto.
            fluid_lib:      Path to FluidProperties.gto.
            output_path:    Absolute path for the saved output .gtsub file.
        """
        import yaml

        self._template_gtsub = template_gtsub
        self._component_lib  = component_lib
        self._fluid_lib      = fluid_lib

        logger.info("Loading YAML blueprint: %s", yaml_path)
        with open(yaml_path, "r") as fh:
            yaml_data = yaml.safe_load(fh)

        self.prefix      = prefix
        self.init_choice = fluid_state
        logger.info("Fluid state: %s | Prefix: %s", fluid_state, prefix)

        self.load_libraries_and_documents()

        from piping_creation.core.PipingAutomation import PipingAutomation  # noqa: PLC0415

        logger.info("Processing %d YAML entries...", len(yaml_data))
        PipingAutomation.process_yaml_data(self, yaml_data)

        logger.info("Renaming parts with prefix '%s'...", prefix)
        PipingAutomation.RenamePart(self)

        logger.info("Saving GTSUB to: %s", output_path)
        self.doc.save_as(output_path)
        logger.info("GTSUB saved successfully.")
