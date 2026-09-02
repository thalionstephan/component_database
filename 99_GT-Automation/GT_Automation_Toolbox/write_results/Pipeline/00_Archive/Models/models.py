from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(slots=True)
class ComponentTemplate:
    """
    Template parameters (name -> unit) for one component kind.
    `sections` keeps parameter grouping (e.g., OperatingPointsHotSide).
    """
    component_kind: str
    parameters: Dict[str, str] = field(default_factory=dict)
    sections: Dict[str, Dict[str, str]] = field(default_factory=dict)
    source_file: Optional[str] = None


@dataclass(slots=True)
class Component:
    """
    One component from the P&ID list, with Option B: template attached.
    """
    name: str                  # "<FunctionNumber>_<ComponentNumber>"
    functional_unit: str       # from column A
    function_number: str       # from column B
    component_number: str      # from column C
    component_type: str        # parsed from Component Number (2nd block)
    template: Optional[ComponentTemplate] = None