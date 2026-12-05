"""Read array data straight from a .gtc/.gtm (plain XML, Latin-1) without the GT API.

Only what the reference extraction needs: the numeric CDATA arrays of a named object,
keyed by attribute id. The attribute ids were checked against GT v2026.2 (template db
``resrc/gtise2026_db.gtt``) and against the API values of 2032.gtc.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

# FanMap (t_id 116)
FANMAP_RPM = "1445"        # corrected speed [rpm]
FANMAP_EFF = "1448"        # isentropic efficiency [-]
FANMAP_MFR = "973610"      # corrected mass flow [kg/s]
FANMAP_PR = "973613"       # pressure ratio [-]
# XYZPoints (t_id 330)
XYZ_X, XYZ_Y, XYZ_Z = "3211", "3212", "3213"
# MultiDScatterData (t_id 854): VARIND1, VARIND2, VARDEP
SCATTER_IND1, SCATTER_IND2, SCATTER_DEP = "812499", "812500", "812504"

_VA = re.compile(r'<va a_id="(\d+)"[^>]*?><!\[CDATA\[(.*?)\]\]>', re.S)


class GtcText:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.text = self.path.read_text(encoding="latin-1")

    def object_body(self, name: str) -> Optional[str]:
        m = re.search(r'<object id="o\d+" name="%s" t_id="\d+">(.*?)</object>' % re.escape(name),
                      self.text, re.S)
        return m.group(1) if m else None

    def arrays(self, name: str) -> Optional[Dict[str, List[float]]]:
        body = self.object_body(name)
        if body is None:
            return None
        out = {}
        for a_id, cdata in _VA.findall(body):
            vals = []
            for v in cdata.split("|"):
                try:
                    vals.append(float(v))
                except ValueError:
                    pass
            out[a_id] = vals
        return out
