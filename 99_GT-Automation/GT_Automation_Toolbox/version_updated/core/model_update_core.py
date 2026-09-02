import os
import sys
import glob
import re
from pathlib import Path


def _close_gt_session(gt_app) -> None:
    """
    Close every open document and terminate the GT-SUITE session.

    Called from a `finally` block so a Version Update run never leaves
    GT-SUITE occupying a license seat after it finishes — whether it
    succeeded, raised partway through, or was cancelled. Previously this
    function opened a session and never closed it at all, so every run
    leaked a license seat; worse, this tool defaults to the same port
    (25333) that Component Creation uses, so the next Component Creation
    run would attach to the stale, already-populated session instead of a
    clean one.
    """
    if gt_app is None:
        return

    try:
        for name in list(gt_app.documents.keys()):
            try:
                gt_app.documents[name].close()
            except Exception:
                print(f"[WARNING] Could not close document: {name}")
    except Exception:
        print("[WARNING] Could not enumerate open documents.")

    try:
        gt_app.close(force=True)
        print("[INFO] GT-SUITE session closed.")
    except Exception:
        print("[WARNING] Could not close GT-SUITE application session.")


# =============================
# MAIN FUNCTION (GUI CALLS THIS)
# =============================
def run_model_update(
    folder_path_str,
    port,
    process_gtc=True,
    process_gtsub=True,
    process_gtm=False,
    progress_callback=None
):

    results = []

    folder_path = Path(folder_path_str)

    if not folder_path.exists():
        raise Exception("Invalid folder path")

    # -----------------------------
    # Collect files
    # -----------------------------
    file_patterns = []
    if process_gtc:
        file_patterns.append("*.gtc")
    if process_gtsub:
        file_patterns.append("*.gtsub")
    if process_gtm:
        file_patterns.append("*.gtm")

    if not file_patterns:
        raise Exception("No file type selected")

    all_files = []
    for pattern in file_patterns:
        all_files.extend(
            glob.glob(os.path.join(folder_path, "**", pattern), recursive=True)
        )

    if not all_files:
        return []

    # -----------------------------
    # GT-SUITE connection
    # -----------------------------
    # Validated BEFORE the delete step below: deletion of old-version files is
    # irreversible, so a missing GTIHOME or a broken gtisoft import must fail
    # here rather than after files have already been removed with no way to
    # regenerate them.
    gtihome = os.environ.get('GTIHOME')
    if not gtihome:
        raise Exception("GTIHOME environment variable is not set")

    desiredVersionPath = os.path.abspath(
        gtihome + '/v2026/GTsuite/ext/gtsuite.jar'
    )

    if desiredVersionPath not in sys.path:
        sys.path.append(desiredVersionPath)

    from gtisoft.core.application import Application

    app = Application.get_instance(port)

    # ------------------------------------------------------------------
    # Everything below must run inside try/finally: any exception raised
    # while deleting, re-saving, or reporting progress (including the
    # user cancelling) must still terminate the GT-SUITE session — else
    # it keeps a license seat occupied for every subsequent run.
    # ------------------------------------------------------------------
    try:
        # -----------------------------
        # Delete old version files (UNCHANGED)
        # -----------------------------
        version_pattern = re.compile(r"-V(202[4-6]|2[4-6])", re.IGNORECASE)

        cleaned_files = []
        deleted_count = 0

        for file in all_files:
            filename = os.path.basename(file)

            if version_pattern.search(filename):
                try:
                    os.remove(file)
                    deleted_count += 1
                except Exception as e:
                    # Was previously swallowed silently — a failed deletion must
                    # still show up in the results so it doesn't look like the
                    # cleanup succeeded when it didn't.
                    results.append({
                        "file": file,
                        "status": "delete_failed",
                        "error": str(e)
                    })
            else:
                cleaned_files.append(file)

        all_files = cleaned_files
        total_files = len(all_files)

        if total_files == 0:
            return results

        # -----------------------------
        # Process files (UNCHANGED)
        # -----------------------------
        success = 0
        errors = 0

        for i, file in enumerate(all_files, start=1):

            doc = None

            try:
                doc = app.documents.open_document(str(file), 'rec', True)

                # overwrite same file
                doc.save_as(file)

                success += 1
                results.append({
                    "file": file,
                    "status": "updated"
                })

            except Exception as e:
                errors += 1
                results.append({
                    "file": file,
                    "status": "error",
                    "error": str(e)
                })

            finally:
                # Close in a finally: save_as() failing is a realistic outcome
                # here (that's the whole point of re-saving old-version files),
                # and previously that skipped doc.close() entirely, so every
                # failed file left another document open in the session.
                if doc is not None:
                    try:
                        doc.close()
                    except Exception:
                        print(f"[WARNING] Could not close document: {file}")

            # ✅ progress callback to GUI
            if progress_callback:
                progress_callback(i, total_files, file)

        # -----------------------------
        # FINAL SUMMARY ENTRY
        # -----------------------------
        results.append({
            "summary": True,
            "processed": total_files,
            "success": success,
            "errors": errors,
            "deleted_old_versions": deleted_count
        })

        return results

    finally:
        _close_gt_session(app)