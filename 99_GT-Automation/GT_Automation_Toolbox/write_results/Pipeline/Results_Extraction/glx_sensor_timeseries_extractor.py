import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)



def _case_matches_filter(
    case_name: str,
    case_mode: str,
) -> bool:

    case_mode = str(case_mode).lower()

    if case_mode == "all":
        return True

    if case_mode == "eol":
        return case_name.startswith("EoL")

    if case_mode == "bol":
        return case_name.startswith("BoL")

    if case_mode == "bol100":
        return case_name == "BoL_100"

    if case_mode == "eol100":
        return case_name == "EoL_100"

    # fallback
    return True


def extract_sensor_timeseries(
    doc,
    *,
    sensor_names: List[str],
    case_mode: str = "all",
) -> Dict[str, Any]:

    result: Dict[str, Any] = {}

    logger.debug("\n========================================")
    logger.debug("[TS] TIME SERIES EXTRACTION")
    logger.debug("========================================")

    logger.debug(
        f"[TS] Case filter mode: {case_mode}"
    )

    total_matched = 0
    total_missing = 0
    processed_cases = 0

    # --------------------------------------------------
    # SHOW AVAILABLE CASES
    # --------------------------------------------------

    logger.debug("\n[TS] Available cases:")

    for idx, case in enumerate(doc.cases):

        case_name = getattr(
            case,
            "entity_name",
            f"Case_{idx}"
        )

        logger.debug(
            f"   {case_name}"
        )

    # --------------------------------------------------
    # MAIN LOOP
    # --------------------------------------------------

    for case_idx, case in enumerate(doc.cases):

        gt_case_no = case_idx + 1

        case_name = getattr(
            case,
            "entity_name",
            f"Case_{case_idx}"
        )

        # ------------------------------------------
        # CASE FILTER
        # ------------------------------------------

        if not _case_matches_filter(
            case_name,
            case_mode,
        ):
            continue

        processed_cases += 1

        logger.debug(
            f"\n[TS] Processing case: "
            f"{case_name}"
        )

        try:

            time_rlts = doc.get_time_rlts(
                gt_case_no
            )

        except Exception as e:

            logger.debug(
                f"[TS] Failed to load "
                f"time results for "
                f"{case_name}: {e}"
            )

            continue

        # ------------------------------------------
        # Locate RLTCreator
        # ------------------------------------------

        rlt_creator = None

        for grp in time_rlts:

            if getattr(
                grp,
                "entity_name",
                ""
            ) == "RLTCreator":

                rlt_creator = grp
                break

        if rlt_creator is None:

            logger.debug(
                f"[TS] RLTCreator not found "
                f"for {case_name}"
            )

            continue

        parts = list(
            rlt_creator.get_all_parts()
        )

        part_lookup = {
            getattr(
                p,
                "entity_name",
                ""
            ): p
            for p in parts
        }

        logger.debug(
            f"[TS] RLTCreator parts: "
            f"{len(part_lookup)}"
        )

        case_result = {}

        matched = 0
        missing = 0

        # ------------------------------------------
        # SENSOR LOOP
        # ------------------------------------------

        for sensor in sensor_names:

            try:

                short_name = sensor.split(
                    "_",
                    1
                )[1]

            except Exception:

                continue

            #
            # STRICT PATTERN A ONLY
            #
            # AS_AX_FT_201
            # -> AX_FT_201
            # -> Res-AX_FT_201
            #

            part_name = (
                f"Res-{short_name}"
            )

            part = part_lookup.get(
                part_name
            )

            if part is None:

                missing += 1

                continue

            sensor_data = {}

            try:

                folders = list(
                    part.get_all_folders()
                )

            except Exception:

                continue

            for folder in folders:

                datasets = list(
                    folder.get_all_datasets()
                )

                for dataset in datasets:

                    signal_name = getattr(
                        getattr(
                            dataset,
                            "parent",
                            None
                        ),
                        "entity_name",
                        "Signal"
                    )

                    try:

                        x_vals = list(
                            dataset.data.X
                        )

                        y_vals = list(
                            dataset.data.Y
                        )

                    except Exception:

                        continue

                    sensor_data[
                        signal_name
                    ] = {
                        "x": x_vals,
                        "y": y_vals,
                        "x_unit": getattr(
                            dataset,
                            "x_unit",
                            None
                        ),
                        "y_unit": getattr(
                            dataset,
                            "y_unit",
                            None
                        ),
                    }

            if sensor_data:

                matched += 1

                case_result[
                    sensor
                ] = sensor_data

                logger.debug(
                    f"[TS] OK: "
                    f"{sensor} "
                    f"({len(sensor_data)} signals)"
                )

        result[
            case_name
        ] = case_result

        total_matched += matched
        total_missing += missing

        logger.debug(
            f"[TS] Case '{case_name}' "
            f"=> matched={matched} "
            f"missing={missing}"
        )

    logger.debug("\n========================================")
    logger.debug("[TS] EXTRACTION COMPLETE")
    logger.debug("========================================")

    logger.debug(
        f"[TS] Processed cases: "
        f"{processed_cases}"
    )

    logger.debug(
        f"[TS] Total matched: "
        f"{total_matched}"
    )

    logger.debug(
        f"[TS] Total missing: "
        f"{total_missing}"
    )

    return result

