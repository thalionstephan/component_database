"""
errors.py
---------
Central error classes for the pipeline.
This module does not enforce raising them—
it simply offers structured types should you use them later.
"""


class PipelineError(Exception):
    """Generic pipeline error."""


class TemplateMissingError(PipelineError):
    """Template file for a component was not found."""


class GLXExtractionError(PipelineError):
    """GLX extraction failed or returned empty data."""


class PopulationError(PipelineError):
    """Population of a component failed."""


class ConfigError(PipelineError):
    """Configuration or environment variable missing."""
