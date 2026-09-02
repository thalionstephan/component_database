"""
component.py
------------
Data wrapper class for a pipeline component.
This does NOT replace the excel_io component objects,
but adds a uniform API layer and optional convenience helpers.
"""

from __future__ import annotations
from typing import Any, Dict, Optional


class Component:
    """
    Unified view of a component loaded from excel_io.

    Attributes:
        raw          - original excel_io object
        name         - long component name
        short_name   - Column C PID or name_short value
        template     - attached template object from excel_io
        metadata     - additional contextual metadata
    """

    def __init__(self, raw_obj: Any):
        self.raw = raw_obj
        self.name: str = getattr(raw_obj, "name", "").strip()

        # short name from excel_io.extra
        self.short_name: str = (
            raw_obj.extra.get("name_short")
            or raw_obj.extra.get("pid")
            or ""
        ).strip()

        self.template = getattr(raw_obj, "template", None)

        # additional metadata can be extended here
        self.metadata: Dict[str, Any] = raw_obj.extra or {}

    def has_template(self) -> bool:
        return bool(self.template and getattr(self.template, "source_file", None))

    def get_template_path(self) -> Optional[str]:
        if not self.has_template():
            return None
        return self.template.source_file

    def __repr__(self):
        return f"Component(name='{self.name}', short='{self.short_name}')"