"""
Pipeline orchestrator — coordinates all Write Results steps.
"""
import logging
import os
import sys
from time import time
from pathlib import Path
import traceback

from write_results.Pipeline.config import (
    PROJECT, PID_REVISION, PID_NUMBER,
    PID_EXCEL, TEMPLATE_DIR, OUTPUT_DIR,
    GLX_FILE_BoL, GLX_FILE_EoL, SUMMARY_JSON, FAILED_XLSX, DIAG_TXT,
    TYPE_MAP, FLUID_CODE_MAP, OUTPUT_PIPES_DIR, PIPING_EXCEL,
    OUTPUT_TIME_SERIES, DEFAULT_PORT_POST,
)

from toolbox import excel_cache
from write_results.Pipeline.Results_Extraction.data_loader import load_components_and_templates
from write_results.Pipeline.Results_Extraction.glx_runner import run_extraction
from write_results.Pipeline.Results_Creation.summary_writer import SummaryWriter
from write_results.Pipeline.Population.template_populator import populate_templates_from_memory
from write_results.Pipeline.Results_Extraction.excel_io import read_piping_from_excel
from write_results.Pipeline.Results_Creation.write_pipe_table import write_pipe_table
from write_results.Pipeline.Results_Extraction.glx_sensor_timeseries_extractor import extract_sensor_timeseries
from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import write_sensor_timeseries_csvs
from write_results.Pipeline.Population.sensor_populator import sensor_prefix, SENSOR_RESULTS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def merge_glx_data(*sources):
    """Merge GLX result dicts from multiple documents (BoL + EoL)."""
    merged = {}
    for src in sources:
        for res_key, block in (src or {}).items():
            if res_key not in merged:
                merged[res_key] = {"cases": {}}
            for case, data in (block.get("cases") or {}).items():
                merged[res_key]["cases"][case] = data
    return merged


def _detect_sensors(components):
    """Return component names whose type token is a known sensor type."""
    sensor_list = []
    for c in components:
        name = (getattr(c, "name", "") or "").strip()
        if not name:
            continue
        parts = name.split("_")
        if len(parts) < 3:
            continue
        if parts[2].upper() in SENSOR_RESULTS:
            sensor_list.append(name)
    return sensor_list


def _close_gt_post_session(post_app) -> None:
    """
    Close every open document and terminate the GT POST session.

    Called from a `finally` block so a headless GT POST process is never
    left running — whether the pipeline finished cleanly or raised partway
    through. `Documents` has no bulk-close method, so documents are closed
    one by one before the application itself is force-closed (headless
    instances ignore a plain `close()` unless `force=True`).
    """
    try:
        for name in list(post_app.documents.keys()):
            try:
                post_app.documents[name].close()
            except Exception:
                logger.warning("Could not close GT POST document: %s", name)
    except Exception:
        logger.warning("Could not enumerate open GT POST documents.")

    try:
        post_app.close(force=True)
        logger.info("GT POST session closed.")
    except Exception:
        logger.warning("Could not close GT POST application session.")


# ---------------------------------------------------------------------------
# Pipeline phases
#
# Each of these is a pure extraction from run_pipeline()'s previous single
# body — same statements, same order, same GT-SUITE API calls, unchanged.
# Splitting them out does not alter behavior; it only gives each phase a
# name and a place documentation/tests can refer to.
# ---------------------------------------------------------------------------

def _run_component_phase(
    doc_bol, doc_eol, glx_eol, components,
    project, pid_revision, pid_number,
    summary, prog_step,
):
    """Extract GLX results for every component and write populated templates."""

    prog_step("GLX extraction (BoL)")
    logger.info("Running GLX extraction (BoL)...")
    glx_bol_data = run_extraction(doc=doc_bol, components=components)
    logger.info("GLX BoL extraction done — %d blocks.", len(glx_bol_data))

    prog_step("GLX extraction (EoL)")
    if glx_eol and doc_eol is not None:
        logger.info("Running GLX extraction (EoL)...")
        glx_eol_data = run_extraction(doc=doc_eol, components=components)
        logger.info("GLX EoL extraction done — %d blocks.", len(glx_eol_data))
    else:
        glx_eol_data = {}

    merged_glx = merge_glx_data(glx_bol_data, glx_eol_data)
    logger.info("Merged GLX blocks: %d", len(merged_glx))

    fluid_name_map = {
        cc.name: FLUID_CODE_MAP.get((cc.extra.get("fluid_code") or "").strip(), "-")
        for cc in components
    }

    for c in components:
        long_name = c.name.strip()
        short     = (c.extra.get("name_short") or c.extra.get("pid") or "").strip()
        comp_key  = f"Res-{short}" if short else None

        # Report per component rather than once for the whole loop: this is by
        # far the longest phase, and progress_callback is what raises on
        # cancellation — with a single "Writing components" call, Cancel stayed
        # unresponsive for the entire loop. Placed before the `continue` guards
        # below so the bar advances for every component, skipped or not.
        prog_step(f"Writing {short or long_name}")

        logger.debug("Component: %s  |  short: %s  |  key: %s", long_name, short, comp_key)

        if not short:
            summary.add_failed(
                comp_name_long=long_name,
                comp_name_short="",
                pid=c.extra.get("pid", ""),
                reason="missing_short_name",
                details="Column C empty",
                template_path=str(getattr(c.template, "source_file", None)),
            )
            continue

        if comp_key not in merged_glx:
            logger.warning("No GLX entry for %s — skipping.", comp_key)
            summary.add_failed(
                comp_name_long=long_name,
                comp_name_short=short,
                pid=c.extra.get("pid", ""),
                reason="no_glx_data",
                details=f"No GLX entry {comp_key}",
            )
            continue

        block = merged_glx[comp_key]
        cases = block.get("cases", {}) or {}

        if not any(isinstance(v, dict) and v for v in cases.values()):
            summary.add_empty_part(comp_key)

        template_file = c.template.source_file if c.template else None

        if not template_file or not Path(template_file).exists():
            logger.warning("Template missing for %s: %s", short, template_file)
            summary.add_failed(
                comp_name_long=long_name,
                comp_name_short=short,
                pid=c.extra.get("pid", ""),
                reason="missing_template",
                details=str(template_file),
                template_path=str(template_file),
            )
            continue

        try:
            populate_templates_from_memory(
                data_map={comp_key: block},
                template_xlsx=str(template_file),
                out_dir=str(OUTPUT_DIR),
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                fail_positions_map={},
                fluid_name_map=fluid_name_map,
                designation_map={},
                fluid_info_by_component_and_case={},
                fluid_code_map_override=FLUID_CODE_MAP,
                type_map_override=TYPE_MAP,
                diag=True,
            )
        except Exception as exc:
            # A single component's population must not abort the whole run —
            # every other failure path in this loop (missing_short_name,
            # no_glx_data, missing_template) already degrades gracefully via
            # summary.add_failed(); an exception here (e.g. a bad populator
            # dispatch) must too, so pipes/time-series and the summary itself
            # still get written.
            logger.error("Population failed for %s:\n%s", comp_key, traceback.format_exc())
            summary.add_failed(
                comp_name_long=long_name,
                comp_name_short=short,
                pid=c.extra.get("pid", ""),
                reason="population_error",
                details=str(exc),
                template_path=str(template_file),
            )
            continue


def _run_pipe_phase(doc_bol, prog_step):
    """Extract pipe results and write the pipe table.

    Returns (pipes, pipes_extracted, written_pipes, pipe_table_path).
    """

    logger.info("=" * 40)
    logger.info("PIPE EXTRACTION")
    logger.info("=" * 40)

    prog_step("Loading pipes")
    pipes = read_piping_from_excel(PIPING_EXCEL)
    logger.info("Loaded %d pipes.", len(pipes))

    pipes_extracted = {}
    if GLX_FILE_BoL:
        # Imported here: needs GTIHOME at import time (see glx_runner).
        from write_results.Pipeline.Results_Extraction.glx_res_pipe_extractor import extract_pipe_results
        pipe_result = extract_pipe_results(doc=doc_bol, pipes=list(pipes.keys()))
        pipes_extracted = pipe_result.get("pipes", {})
        logger.info("Extracted pipe results: %d", len(pipes_extracted))
    else:
        logger.warning("No BoL GLX configured — skipping pipe extraction.")

    prog_step("Writing pipe tables")
    pipe_table_path = write_pipe_table(
        pipes=pipes_extracted,
        out_dir=OUTPUT_PIPES_DIR,
        source_excel=PIPING_EXCEL,
    )

    written_pipes = [
        name for name, pdata in pipes_extracted.items()
        if any(v not in ("", None) for v in pdata.values())
    ]

    return pipes, pipes_extracted, written_pipes, pipe_table_path


def _run_timeseries_phase(doc_bol, components, ts_case_mode):
    """Extract and write sensor time series.

    Exceptions are caught and logged here exactly as before, so a failure
    in this phase never aborts the rest of the pipeline.
    """

    logger.info("Sensor time series extraction enabled.")
    try:
        sensor_list = _detect_sensors(components)
        logger.info("Sensors detected: %d", len(sensor_list))
        for s in sensor_list[:20]:
            logger.debug("  Sensor: %s", s)

        if not sensor_list:
            logger.warning("No sensors found — skipping time series extraction.")
        else:
            ts_data = extract_sensor_timeseries(
                doc=doc_bol,
                sensor_names=sensor_list,
                case_mode=ts_case_mode,
            )
            OUTPUT_TIME_SERIES.mkdir(parents=True, exist_ok=True)
            write_sensor_timeseries_csvs(ts_data, base_dir=OUTPUT_TIME_SERIES)
            logger.info("Sensor time series export finished.")

    except Exception:
        logger.error("Time series extraction failed:\n%s", traceback.format_exc())


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_pipeline(
    project=None,
    pid_revision=None,
    pid_number=None,
    glx_bol=None,
    glx_eol=None,
    do_components=True,
    do_pipes=True,
    extract_time_series=False,
    ts_case_mode="all",
    progress_callback=None,
    port_post=None,
):
    components = []
    pipes = {}
    pipes_extracted = {}
    written_pipes = []
    pipe_table_path = ""

    summary = SummaryWriter(SUMMARY_JSON, FAILED_XLSX, DIAG_TXT)
    t0 = time()

    # Start cold: the PID list / templates / pipe list may have been edited
    # since the last run in this long-lived GUI session.
    excel_cache.clear()

    def prog(step, total, msg):
        if progress_callback:
            progress_callback(step, total, msg)

    logger.info("=" * 60)
    logger.info("PIPELINE START")
    logger.info("=" * 60)

    # ------------------------------------------------------------------
    # GT POST session
    # ------------------------------------------------------------------
    port_post = port_post or DEFAULT_PORT_POST
    logger.info("Initializing GT POST session on port %s...", port_post)
    # The extractor modules used to put gtsuite.jar on sys.path as an import
    # side effect; they are imported lazily now, so do it before the first
    # vendor import.
    gtihome = os.environ.get("GTIHOME")
    if not gtihome:
        raise EnvironmentError("GTIHOME must be set for GT-POST API access.")
    jar_path = os.path.join(gtihome, "v2026", "GTsuite", "ext", "gtsuite.jar")
    if jar_path not in sys.path:
        sys.path.append(jar_path)
    from gtisoft.core.application import Application
    post_app = Application.get_instance(application_type="gtpost", port=port_post)
    try:
        post_app.set_visible(False)
    except Exception:
        pass

    # ------------------------------------------------------------------
    # Everything below must run inside try/finally: any exception raised
    # while loading, extracting, or writing must still close the GT POST
    # documents and terminate the session — otherwise the headless GT POST
    # process is orphaned and keeps the port occupied.
    # ------------------------------------------------------------------
    try:
        # --------------------------------------------------------------
        # Config resolution
        # --------------------------------------------------------------
        project      = project      or PROJECT
        pid_revision = pid_revision or PID_REVISION
        pid_number   = pid_number   or PID_NUMBER

        if not glx_bol:
            raise RuntimeError("GLX BoL path is required but was not provided.")

        logger.info("Opening GLX BoL: %s", glx_bol)
        logger.debug("GLX BoL exists: %s", Path(glx_bol).exists())
        doc_bol = post_app.documents.open_document(str(glx_bol))
        logger.info("GLX BoL opened.")

        if glx_eol:
            logger.info("Opening GLX EoL: %s", glx_eol)
            doc_eol = post_app.documents.open_document(str(glx_eol))
            logger.info("GLX EoL opened.")
        else:
            doc_eol = None
            logger.debug("No EoL GLX file provided — EoL extraction skipped.")

        logger.debug("CONFIG: PID_EXCEL=%s", PID_EXCEL)
        logger.debug("CONFIG: TEMPLATE_DIR=%s", TEMPLATE_DIR)
        logger.debug("CONFIG: OUTPUT_DIR=%s", OUTPUT_DIR)

        # --------------------------------------------------------------
        # Dynamic progress steps
        # --------------------------------------------------------------
        step = 0
        total_steps = 1
        if do_components:
            total_steps += 3
        if do_pipes:
            total_steps += 2

        def prog_step(msg):
            nonlocal step
            step += 1
            prog(step, total_steps, msg)

        # --------------------------------------------------------------
        # Load components
        # --------------------------------------------------------------
        logger.debug("Loading components & templates from %s", PID_EXCEL)
        prog_step("Loading components")
        components = load_components_and_templates(PID_EXCEL, TEMPLATE_DIR)
        logger.info("Loaded %d components.", len(components))

        # The component-writing phase now reports once per component instead of
        # once in total, so widen the step budget accordingly (it was counted as
        # a single step above, before the component count was known).
        if do_components:
            total_steps += max(len(components) - 1, 0)

        # --------------------------------------------------------------
        # Component pipeline
        # --------------------------------------------------------------
        if do_components:
            _run_component_phase(
                doc_bol=doc_bol,
                doc_eol=doc_eol,
                glx_eol=glx_eol,
                components=components,
                project=project,
                pid_revision=pid_revision,
                pid_number=pid_number,
                summary=summary,
                prog_step=prog_step,
            )

        # --------------------------------------------------------------
        # Pipe pipeline
        # --------------------------------------------------------------
        if do_pipes:
            pipes, pipes_extracted, written_pipes, pipe_table_path = _run_pipe_phase(
                doc_bol=doc_bol,
                prog_step=prog_step,
            )

        # --------------------------------------------------------------
        # Sensor time-series (optional)
        # --------------------------------------------------------------
        if extract_time_series:
            _run_timeseries_phase(
                doc_bol=doc_bol,
                components=components,
                ts_case_mode=ts_case_mode,
            )
        else:
            logger.debug("Sensor time series extraction skipped (disabled).")

        # --------------------------------------------------------------
        # Summary
        # --------------------------------------------------------------
        summary.add_summary_field("duration_sec", round(time() - t0, 2))
        summary.add_summary_field("components_total", len(components))
        summary.add_summary_field("pipes_total", len(pipes))
        summary.add_summary_field("pipes_written", len(written_pipes))
        summary.add_summary_field("pipe_table_path", str(pipe_table_path))
        summary.finalize()

        logger.info("=" * 60)
        logger.info("PIPELINE COMPLETE")
        logger.info("  Components total : %d", len(components))
        logger.info("  Pipes total      : %d", len(pipes))
        logger.info("  Pipes written    : %d", len(written_pipes))
        logger.info("  Output directory : %s", OUTPUT_DIR)
        logger.info("=" * 60)

    finally:
        # ----------------------------------------------------------------
        # Cleanup — always runs, on success AND on error, so the GT POST
        # session never lingers as an orphaned headless process.
        # ----------------------------------------------------------------
        _close_gt_post_session(post_app)
