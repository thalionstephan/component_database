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
from toolbox.progress import OperationCancelled
from write_results.Pipeline.run_result import (
    CANCELLED, FAILED, SUCCESSFUL, Counts, RunResult, classify, reconciliation_errors,
)
from write_results.Pipeline.lifecycle_merge import merge_glx_data, merge_lifecycles  # noqa: F401
from write_results.Pipeline.Results_Extraction.data_loader import load_components_and_templates
from write_results.Pipeline.Results_Extraction.glx_runner import run_extraction
from write_results.Pipeline.Results_Creation.summary_writer import SummaryWriter
from write_results.Pipeline.Population.template_populator import populate_templates_from_memory
from write_results.Pipeline.Results_Extraction.excel_io import read_piping_from_excel
from write_results.Pipeline.Results_Creation.write_pipe_table import (
    confirm_filled_rows, filled_path, write_pipe_table,
)
from write_results.Pipeline.Results_Extraction.glx_sensor_timeseries_extractor import extract_sensor_timeseries
from write_results.Pipeline.Results_Creation.sensor_timeseries_csv_writer import write_sensor_timeseries_csvs
from write_results.Pipeline.Population.sensor_populator import sensor_prefix, SENSOR_RESULTS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _with_identity(block, component, short, long_name):
    """The block with the component's identity taken from the component list.

    The component list is the authority for what a component is: its type decides
    which populator runs (a name substring can misfire), and the long and short
    names are what the filled workbook is named and labelled by.
    """
    meta = dict(block.get("meta") or {})
    meta.update({
        "name_short": short,
        "component_long": long_name,
        "component_type": component.component_type,
        "raw_type": component.extra.get("raw_type", ""),
        "pid": component.extra.get("pid", ""),
    })
    return {**block, "meta": meta}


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
    summary, prog_step, counts=None, glx_bol=None, errors=None,
):
    """Extract GLX results for every component and write populated templates.

    Fills `counts` as it goes, not at the end, so a run that is cancelled or
    fails halfway still reports the workbooks it had already saved; whatever it
    never reached is closed out as unprocessed by the caller. Every component is
    either written or failed (nothing is skipped by design yet; that policy is
    still pending). Cases excluded by the lifecycle rule and metadata the two
    files disagree on are appended to `errors`, so a run that dropped something
    cannot read as successful. Returns `counts`.
    """
    counts = counts if counts is not None else Counts()
    counts.requested = len(components)
    failed_before = len(summary.failed_rows)

    def sync_failed():
        counts.failed = len(summary.failed_rows) - failed_before

    prog_step("GLX extraction (BoL)")
    logger.info("Running GLX extraction (BoL)...")
    glx_bol_data = run_extraction(doc=doc_bol, components=components, source_file=glx_bol)
    logger.info("GLX BoL extraction done — %d blocks.", len(glx_bol_data))

    prog_step("GLX extraction (EoL)")
    if glx_eol and doc_eol is not None:
        logger.info("Running GLX extraction (EoL)...")
        glx_eol_data = run_extraction(doc=doc_eol, components=components, source_file=glx_eol)
        logger.info("GLX EoL extraction done — %d blocks.", len(glx_eol_data))
    else:
        glx_eol_data = {}

    two_files = bool(glx_eol and doc_eol is not None)
    merged_glx, lifecycle = merge_lifecycles(
        glx_bol_data, glx_eol_data, two_files=two_files, bol_file=glx_bol, eol_file=glx_eol)
    logger.info("Merged GLX blocks: %d (%s)", len(merged_glx),
                "BoL and EoL file" if two_files else "one file, every case used")
    if errors is not None:
        errors.extend(lifecycle.errors())

    fluid_name_map = {
        cc.name: FLUID_CODE_MAP.get((cc.extra.get("fluid_code") or "").strip(), "-")
        for cc in components
    }

    # Unit problems: a dataset whose unit does not fit its plot name (found at extraction)
    # and a template header whose unit does not fit its signal (found at population). In
    # both cases the value is not written; the run reports it.
    unit_issues = [(key, "unit|" + problem)
                   for key, block in merged_glx.items()
                   for problem in (block.get("meta") or {}).get("unit_issues", [])]

    for c in components:
        long_name = c.name.strip()
        short     = (c.extra.get("name_short") or c.extra.get("pid") or "").strip()
        comp_key  = f"Res-{short}" if short else None

        # Report per component rather than once for the whole loop: this is by
        # far the longest phase, and progress_callback is what raises on
        # cancellation — with a single "Writing components" call, Cancel stayed
        # unresponsive for the entire loop. Placed before the `continue` guards
        # below so the bar advances for every component, skipped or not.
        sync_failed()          # the previous component's outcome, before a cancel can fire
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

        block = _with_identity(merged_glx[comp_key], c, short, long_name)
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
                issues=unit_issues,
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

        counts.written += 1

    if errors is not None:
        errors.extend(population_issue_messages(unit_issues))
    sync_failed()
    return counts


ISSUE_KINDS = {
    "unit": "unit mismatch, no value written",
    "soc": "state-of-charge rows held back",
    "unresolved": "left unresolved",
    "collision": "signal collision, no value written",
}


def population_issue_messages(issues, limit=5):
    """One message per distinct reason, naming a few of the components it applies to. A reason
    starts with its kind (`unit|`, `soc|`, `unresolved|`, `collision|`)."""
    by_reason = {}
    for component, reason in issues:
        by_reason.setdefault(reason, []).append(component)
    messages = []
    for reason, components in by_reason.items():
        kind, _, text = reason.partition("|")
        if kind not in ISSUE_KINDS:
            kind, text = "", reason
        names = sorted(set(components))
        prefix = f"{ISSUE_KINDS[kind]}: " if kind else ""
        messages.append(f"{prefix}{text} ({len(names)} component(s): {', '.join(names[:3])}"
                        f"{', ...' if len(names) > 3 else ''})")
    return _summarise(messages, limit)


def _pipe_counts(pipes, confirmed_pipes):
    """A requested pipe is written only if the saved pipe list holds a populated
    row for it (see `confirm_filled_rows`); every other requested pipe failed."""
    written = len(set(confirmed_pipes) & set(pipes))
    return Counts(requested=len(pipes), written=written, skipped=0,
                  failed=len(pipes) - written)


def _series_in(ts_data):
    """Every (case, sensor, signal) series the extraction returned."""
    return [(case, sensor, signal)
            for case, sensors in (ts_data or {}).items()
            for sensor, signals in sensors.items()
            for signal in signals]


def _sensors_with_data(ts_data):
    names = set()
    for sensors in (ts_data or {}).values():
        for sensor, signals in sensors.items():
            if any(d.get("x") and d.get("y") for d in signals.values()):
                names.add(sensor)
    return names


def _summarise(messages, limit=5):
    """The first few messages, then a count of the rest."""
    shown = list(messages[:limit])
    if len(messages) > limit:
        shown.append(f"... and {len(messages) - limit} more")
    return shown


def _run_pipe_phase(doc_bol, prog_step, counts=None):
    """Extract pipe results and write the pipe table.

    Returns (pipes, pipes_extracted, written_pipes, pipe_table_path), where
    `written_pipes` are the pipes with a populated row in the SAVED pipe list.
    `counts.requested` is set as soon as the pipe list has been read.
    """

    logger.info("=" * 40)
    logger.info("PIPE EXTRACTION")
    logger.info("=" * 40)

    prog_step("Loading pipes")
    pipes = read_piping_from_excel(PIPING_EXCEL)
    logger.info("Loaded %d pipes.", len(pipes))
    if counts is not None:
        counts.requested = len(pipes)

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

    # Confirmed from the file on disk, not from what was extracted.
    written_pipes = sorted(confirm_filled_rows(
        filled_path(OUTPUT_PIPES_DIR, PIPING_EXCEL), pipes_extracted.keys()))

    return pipes, pipes_extracted, written_pipes, pipe_table_path


def _run_timeseries_phase(doc_bol, components, ts_case_mode):
    """Extract and write sensor time series.

    Returns (counts, errors). The unit is the CSV file: `requested` is every
    series the extraction returned, `written` the files that were fully written,
    `skipped` the series with no data, `failed` the files that could not be
    written. Per-file failures and sensors with no data at all are returned as
    errors, so a run with missing exports cannot read as successful. An
    exception in this phase is caught here, as before, so it never aborts the
    rest of the run; the number of files is then unknown and is not guessed.
    """

    logger.info("Sensor time series extraction enabled.")
    sensor_list = []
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
            outcome = write_sensor_timeseries_csvs(ts_data, base_dir=OUTPUT_TIME_SERIES)
            logger.info("Sensor time series export finished.")
            written = getattr(outcome, "written", 0)
            skipped = getattr(outcome, "skipped", 0)
            file_failures = list(getattr(outcome, "failed", []) or [])
            counts = Counts(requested=len(_series_in(ts_data)), written=written,
                            skipped=skipped, failed=len(file_failures))
            errors = [f"time series file not written: {m}" for m in _summarise(file_failures)]
            missing = sorted(set(sensor_list) - _sensors_with_data(ts_data))
            errors += [f"no time series data for sensor {name}" for name in _summarise(missing)]
            return counts, errors

    except OperationCancelled:
        raise

    except Exception as exc:
        logger.error("Time series extraction failed:\n%s", traceback.format_exc())
        return Counts(), [f"time series extraction failed: {type(exc).__name__}: {exc}"]

    return Counts(), []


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

    counts = {"components": Counts(), "pipes": Counts(), "time_series": Counts()}
    errors = []
    outcome = FAILED          # until the run reaches its end
    fatal = None
    raised = None
    post_app = None
    final_status = FAILED
    final_errors = []
    produced = {}

    # Start cold: the PID list / templates / pipe list may have been edited
    # since the last run in this long-lived GUI session.
    excel_cache.clear()

    def prog(step, total, msg):
        if progress_callback:
            progress_callback(step, total, msg)

    logger.info("=" * 60)
    logger.info("PIPELINE START")
    logger.info("=" * 60)

    # Everything from the GT POST session start to the last phase sits inside one
    # try. A failure before any document is opened (missing GTIHOME, session
    # start) is a failed run too and has to reach the summary, and the summary
    # and the GT cleanup must run on every path, success, error and cancel.
    try:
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
                counts=counts["components"],
                errors=errors,
                glx_bol=glx_bol,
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
                counts=counts["pipes"],
            )
            counts["pipes"] = _pipe_counts(pipes, written_pipes)

        # --------------------------------------------------------------
        # Sensor time-series (optional)
        # --------------------------------------------------------------
        if extract_time_series:
            counts["time_series"], ts_errors = _run_timeseries_phase(
                doc_bol=doc_bol,
                components=components,
                ts_case_mode=ts_case_mode,
            )
            errors.extend(ts_errors)
        else:
            logger.debug("Sensor time series extraction skipped (disabled).")

        errors.extend(reconciliation_errors(counts))
        outcome = classify(counts, errors)

    except OperationCancelled as exc:
        outcome = CANCELLED
        fatal = "cancelled by user"
        raised = exc
        raise

    except Exception as exc:
        outcome = FAILED
        fatal = f"{type(exc).__name__}: {exc}"
        raised = exc
        raise

    finally:
        # ----------------------------------------------------------------
        # Always runs, on success, error and cancel. Neither step may raise:
        # a reporting problem is recorded as a secondary error and must not
        # replace the original exception or stop the GT cleanup.
        # ----------------------------------------------------------------
        if outcome in (FAILED, CANCELLED):
            for c in counts.values():
                c.close_out()           # what the run never got to is unprocessed

        final_status, final_errors, produced = _finalize_summary(
            summary, outcome=outcome, fatal=fatal, counts=counts, errors=errors,
            elapsed=time() - t0, components=components, pipes=pipes,
            written_pipes=written_pipes, pipe_table_path=pipe_table_path)

        if raised is not None:
            # The original exception stays as it is; the full result rides along
            # so the caller can show counts and secondary reporting errors too.
            try:
                raised.run_result = _build_result(final_status, counts, final_errors, produced)
            except Exception:
                logger.warning("Could not attach the run result to the exception.")

        if post_app is not None:
            _close_gt_post_session(post_app)

    # Reached only when nothing was raised: the run got to its end.
    result = _build_result(final_status, counts, final_errors, produced)

    logger.info("=" * 60)
    logger.info("PIPELINE %s", result.status.upper())
    logger.info("  Components : %s", counts["components"].as_dict())
    logger.info("  Pipes      : %s", counts["pipes"].as_dict())
    logger.info("  Time series: %s", counts["time_series"].as_dict())
    logger.info("  Output directory : %s", OUTPUT_DIR)
    for message in final_errors:
        logger.warning("  %s", message)
    logger.info("=" * 60)

    return result


def _build_result(status, counts, errors, produced):
    """`produced` are the files this run wrote successfully (from the summary
    writer), never a path that merely exists: a previous run's file does too."""
    return RunResult(
        status=status, components=counts["components"], pipes=counts["pipes"],
        time_series=counts["time_series"], errors=list(errors),
        summary_json=produced.get("summary_json"), failed_xlsx=produced.get("failed_xlsx"),
    )


def _finalize_summary(summary, *, outcome, fatal, counts, errors, elapsed,
                      components, pipes, written_pipes, pipe_table_path):
    """Write the summary files with the run's result. Never raises.

    Returns (status, errors, produced), `produced` being the files this run wrote
    successfully. The status and the error list are settled BEFORE
    the summary file is written, so the file and the returned result say the same
    thing: a failed failure report or diagnostics file makes a successful run
    partial in both. Only an error writing the summary file itself cannot be in
    that file; it is added to the returned errors.
    """
    all_errors = list(errors)
    try:
        report_errors = summary.write_reports()
        all_errors += report_errors
        if fatal:
            all_errors.append(fatal)

        status = classify(counts, all_errors) if outcome == SUCCESSFUL else outcome

        summary.add_summary_field("duration_sec", round(elapsed, 2))
        summary.add_summary_field("components_total", len(components))
        summary.add_summary_field("pipes_total", len(pipes))
        summary.add_summary_field("pipes_written", len(written_pipes))
        summary.add_summary_field("pipe_table_path", str(pipe_table_path))
        summary.add_summary_field("status", status)
        summary.add_summary_field("counts", {n: c.as_dict() for n, c in counts.items()})
        summary.add_summary_field("errors", list(all_errors))
        if report_errors:
            summary.add_summary_field("write_errors", list(report_errors))

        summary_error = summary.write_summary()
        if summary_error:
            all_errors.append(summary_error)
            if status == SUCCESSFUL:
                status = classify(counts, all_errors)
        return status, all_errors, dict(summary.produced)
    except Exception as exc:
        logger.error("Writing the run summary failed:\n%s", traceback.format_exc())
        all_errors.append(f"summary could not be written: {type(exc).__name__}: {exc}")
        produced = dict(getattr(summary, "produced", None) or {})
        return ((classify(counts, all_errors) if outcome == SUCCESSFUL else outcome),
                all_errors, produced)
