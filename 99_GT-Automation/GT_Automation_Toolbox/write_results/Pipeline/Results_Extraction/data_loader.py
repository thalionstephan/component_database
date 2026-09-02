import logging
from pathlib import Path

from write_results.Pipeline.config import TYPE_MAP
from write_results.Pipeline.Results_Extraction.excel_io import read_components_from_excel, attach_templates

logger = logging.getLogger(__name__)


def load_components_and_templates(pid_excel: Path, template_dir: Path):
    logger.info("Loading components from %s", pid_excel)

    components = read_components_from_excel(
        pid_excel,
        sheet_name=0,
        col_unit=1,
        col_fname=2,
        col_comp=3,
        col_fail=6,
        col_fluid_code=5,
    )

    logger.info("Attaching templates from %s", template_dir)
    attach_templates(components, template_dir, TYPE_MAP, recursive=True)

    return components
