import sys
import os
import logging

# ----------------------------------------------------------
# GT API BOOTSTRAP
# ----------------------------------------------------------
GTIHOME = os.environ.get("GTIHOME")

if not GTIHOME:
    raise EnvironmentError("GTIHOME must be set.")

JAR_PATH = os.path.join(GTIHOME, "v2026", "GTsuite", "ext", "gtsuite.jar")

if JAR_PATH not in sys.path:
    sys.path.append(JAR_PATH)

from gtisoft.core.application import Application

logger = logging.getLogger(__name__)


# ==========================================================
# HELPERS
# ==========================================================
def _get_last_value(ds):
    try:
        return ds.data.Y[-1]
    except:
        try:
            data = ds.get_data()
            return data[-1] if isinstance(data, (list, tuple)) else data
        except:
            return None


def map_dn(d_mm):
    if d_mm is None:
        return None

    dn_table = {
        15: 17.3, 20: 26.9, 25: 33.7, 32: 42.4,
        40: 48.3, 50: 60.3, 65: 76.1, 80: 82.5,
        100: 114.3, 125:131.7,  150: 168.3, 200: 219.1,
    }

    return min(dn_table.keys(), key=lambda dn: abs(dn_table[dn] - d_mm))


# ==========================================================
# TEMPLATE MAP
# ==========================================================
def build_template_part_map(case_rlts):

    part_map = {}

    for template in case_rlts:
        for part in template.get_all_parts():
            name = getattr(part, "entity_name", "")
            if name:
                part_map[name.lower()] = part

    logger.debug(f"[DEBUG] Template parts indexed: {len(part_map)}")

    return part_map


# ==========================================================
# DIAMETER (ONLY FROM INIT)
# ==========================================================
def get_pipe_diameter(part):

    for folder in part.get_all_folders():

        fname = (getattr(folder, "entity_name", "") or "").lower()
        if "init" not in fname:
            continue

        for ds in folder.get_all_datasets():

            parent = getattr(ds, "parent", None)
            label = (getattr(parent, "entity_name", "") or "").lower().strip()
            val = _get_last_value(ds)

            logger.debug(f"    [INIT DATASET] label={label} value={val}")

            if val is None:
                continue

            # NEVER allow these
            if "length" in label or "volume" in label:
                logger.debug(f"    REJECTED: {label}")
                continue

            # ONLY VALID DIAMETER
            if "pipe" in label and "diameter" in label:
                logger.debug(f"    USING DIAMETER: {val}")
                return val

    logger.debug("    NO VALID DIAMETER FOUND")
    return None



# ==========================================================
# FIND TEMPLATE PART
# ==========================================================
def find_template_part(template_map, pipe):

    pipe_lower = pipe.lower()

    if pipe_lower in template_map:
        return template_map[pipe_lower]

    for key in template_map:
        if key.endswith(pipe_lower):
            return template_map[key]

    return None


# ==========================================================
# MAIN EXTRACTION
# ==========================================================
def extract_pipe_results(*,doc, pipes,):

        if doc is None:
            raise RuntimeError(f"Failed to open GLX")

        logger.debug("GLX opened in shared POST session")

        case_rlts = doc.get_case_rlts()

        # ==========================================================
        # RLTCreator
        # ==========================================================
        rlt_creator = next(
            (e for e in case_rlts if getattr(e, "entity_name", "") == "RLTCreator"),
            None
        )

        if not rlt_creator:
            raise RuntimeError("RLTCreator not found in GLX")

        res_parts = {
            getattr(p, "entity_name", "").replace("Res-", ""): p
            for p in rlt_creator.get_all_parts()
        }

        logger.debug(f"RES PARTS AVAILABLE: {len(res_parts)}")

        template_map = build_template_part_map(case_rlts)

        pipe_results = {}

        # ==========================================================
        # LOOP PIPES
        # ==========================================================
        for pipe in pipes:

            logger.debug(f"\n[PIPE] {pipe}")

            store = {
                "Temperature BoL": None,
                "Pressure BoL": None,
                "Massflow BoL": None,
                "Max Temperature": None,
                "Max Pressure": None,
                "Max Massflow": None,
                "Diameter": None,
                "DN": None,
            }

            # ----------------------------------------
            # FIND RES PART
            # ----------------------------------------
            res = None
            for k, v in res_parts.items():
                if k.lower() == pipe.lower():
                    res = v
                    break

            if not res:
                logger.debug(f"NO RES PART FOUND for {pipe}")
            else:
                logger.debug(f"RES PART FOUND â†’ {pipe}")

                folders = res.get_all_folders()

                main = next(
                    (f for f in folders
                     if getattr(f, "entity_name", "").lower() == "main"),
                    None
                )

                if not main:
                    logger.debug("MAIN not found")
                else:
                    datasets = main.get_all_datasets()

                    for ds in datasets:

                        parent = getattr(ds, "parent", None)
                        label = (getattr(parent, "entity_name", "") or "").lower().strip()
                        val = _get_last_value(ds)

                        logger.debug(f"   â†’ {label} = {val}")

                        if val is None:
                            continue

                        if label == "temperature_c":
                            store["Temperature BoL"] = val

                        elif label == "pressure_bar":
                            store["Pressure BoL"] = val

                        elif label == "massflow_kgh":
                            store["Massflow BoL"] = val

                        elif label == "maxtemperature_c":
                            store["Max Temperature"] = val

                        elif label == "maxpressure_bar":
                            store["Max Pressure"] = val

                        elif label == "maxmassflow_kgh":
                            store["Max Massflow"] = val

            # ----------------------------------------
            # DIAMETER
            # ----------------------------------------
            part = find_template_part(template_map, pipe)

            if part:
                logger.debug(f"  [TEMPLATE] FOUND â†’ {getattr(part,'entity_name','')}")
                d_mm = get_pipe_diameter(part)
            else:
                logger.debug("  [TEMPLATE] NOT FOUND")
                d_mm = None

            store["Diameter"] = d_mm
            store["DN"] = map_dn(d_mm)

            logger.debug("STORE:", store)

            pipe_results[pipe] = store

        # RETURN OLD STRUCTURE
        return {
            "pipes": pipe_results
        }


