"""Explicit run state of one Component Creation run."""

from dataclasses import dataclass, field
from typing import Any, List, Optional


@dataclass
class RunContext:
    """
    Everything one run_model_generation call knows while it works.

    A fresh instance is created per call and handed explicitly (first positional
    parameter ``run``) to every function that reads or writes run state, so two
    runs never share results or model state.

    Per run (set once, before any component):
        root_dir, overwrite, selected_input, ise_app, post_app, app, units,
        unit_categories, results.
    Per supplier / component (rewritten while walking the folder tree):
        root, component_number, component_type_folder, short_name,
        component_type, supplier_folder_path, supplier_name.
    Per model (rewritten for every PDM sheet):
        model_name, doc_gtc, doc_gtm, gtc_model, gtm_model, df, units_post,
        unit_categories_post.
    """

    # per run
    root_dir: Optional[str] = None
    overwrite: Any = None
    selected_input: str = "all"
    ise_app: Any = None
    post_app: Any = None
    app: Any = None  # alias of ise_app, kept for the existing code
    units: Any = None
    unit_categories: Any = None
    results: List[dict] = field(default_factory=list)
    # (handler name, part name, repr(error)) of every part handler that raised
    # while the current model was built; reset per component.
    part_errors: List[tuple] = field(default_factory=list)

    # per supplier / component
    root: Optional[str] = None
    component_number: Any = None
    component_type_folder: Optional[str] = None
    short_name: Optional[str] = None
    component_type: Optional[str] = None
    supplier_folder_path: Optional[str] = None
    supplier_name: Optional[str] = None

    # per model
    model_name: Optional[str] = None
    doc_gtc: Any = None
    doc_gtm: Any = None
    gtc_model: Optional[str] = None
    gtm_model: Optional[str] = None
    df: Any = None
    units_post: Any = None
    unit_categories_post: Any = None
