"""Helpers for running GT-SUITE from the command line: licences, speed gain, compound patch."""
from __future__ import annotations

import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .gt_session import gtihome
from .paths import RUNS_DIR


def licence_status(feature: str):
    """(issued, in_use) for a FlexLM feature, or None if lmstat is unavailable."""
    exe = gtihome() / "bin" / "gtlmutil.bat"
    try:
        out = subprocess.run([str(exe), "lmstat", "-a", "-f", feature], capture_output=True,
                             text=True, timeout=60).stdout
    except Exception:  # noqa: BLE001
        return None
    m = re.search(rf"Users of {feature}:\s*\(Total of (\d+) licenses? issued;\s*Total of (\d+) licenses? in use", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def wait_for_licence(feature: str, wait_min: float, log) -> bool:
    """Block until a seat of feature is free; False after wait_min minutes."""
    t0 = time.time()
    while True:
        st = licence_status(feature)
        if st is None or st[1] < st[0]:
            return True
        if (time.time() - t0) / 60 >= wait_min:
            log(f"licence {feature}: {st[1]} of {st[0]} in use, gave up after {wait_min:.0f} min")
            return False
        log(f"licence {feature}: all {st[0]} in use, waiting ...")
        time.sleep(120)


def speed_scale_from_gtc(gtc: Path) -> float:
    """Gain between the compound input 'SpeedTarget' and the imposed speed (object Gain-2)."""
    root = ET.parse(gtc).getroot()
    for o in root.iter("object"):
        if o.get("name") == "Gain-2":
            for va in o.iter("va"):
                txt = (va.get("text") or va.text or "").strip()
                expr = txt.lstrip("=")
                if expr and re.fullmatch(r"[0-9.+\-*/ ()eE]+", expr):
                    return float(eval(expr, {"__builtins__": {}}))  # noqa: S307 - digits only
    return 1.0


def patched_compound(gtc: Path, gt: str, log) -> Path:
    """Copy of the original compound with link l70061 (deltaP-Blower -> Lookup-BlowerElectricPower
    input 3) declared in Pa. In the source the link carries unit 285 (mbar), so the Pa value
    of the MathEquation is read as mbar and the lookup gets 100x the real pressure rise.
    Only for runs of the original model (--model orig --fix-dp-unit); R1/R2 fix it in the compound."""
    txt = gtc.read_text(encoding="latin-1")
    m = re.search(r'<link [^>]*id="l70061"[^>]*>', txt)
    if not m or 'unitEnd="285"' not in m.group(0):
        raise RuntimeError("link l70061 with unitEnd=285 not found; check the compound by hand")
    fixed = m.group(0).replace('unitEnd="285"', 'unitEnd="23"')
    out = RUNS_DIR / f"compound_dp_fix_v{gt}" / gtc.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(txt.replace(m.group(0), fixed, 1), encoding="latin-1")
    log(f"patched compound copy -> {out} (l70061 unitEnd 285 -> 23)")
    return out
