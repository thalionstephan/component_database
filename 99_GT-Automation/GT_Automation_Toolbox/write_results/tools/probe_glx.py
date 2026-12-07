# -*- coding: utf-8 -*-
"""Read-only probe of a GLX (write_results/tools/probe_glx.py).

WARNING: as of 2026-11-02 the GT-POST session it starts is NOT ended by `close(force=True)`
(register I-27). The script records the PIDs it launched and whether they are still alive after
the close; whoever runs it has to stop a surviving process (identify it by executable path,
start time and the listening port first). Port 25335 must be free.
 Every finding is appended to a JSONL file as soon as it is known,
so a later failure loses nothing. It never needs the production extractor to succeed.

usage: python probe_glx_v3.py <glx path> <out jsonl>
"""
import json
import os
import re
import subprocess
import sys
import time
import traceback

GLX, OUT = sys.argv[1], sys.argv[2]
PORT = 25335
sys.stdout.reconfigure(encoding='utf-8')


def rec(kind, **data):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'t': time.strftime('%H:%M:%S'), 'kind': kind, **data}, default=str) + '\n')
    print(time.strftime('%H:%M:%S'), kind, str(data)[:200], flush=True)


def listener_pid(port):
    """PIDs listening on `port`; independent of the Windows display language (the state
    word is localised, the foreign address `0.0.0.0:0` is not)."""
    out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == 'TCP' and parts[1].endswith(f':{port}') and parts[2].endswith(':0'):
            pids.add(int(parts[-1]))
    return sorted(pids)


def alive(pid):
    out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True).stdout
    return str(pid) in out


before = listener_pid(PORT)
rec('port_before', listeners=before)
if before:
    rec('abort', reason=f'port {PORT} is not free: {before}')
    sys.exit(2)

jar = os.path.join(os.environ['GTIHOME'], 'v2026', 'GTsuite', 'ext', 'gtsuite.jar')
sys.path.append(jar)
from gtisoft.core.application import Application                       # noqa: E402

def java_pids():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq java.exe', '/NH', '/FO', 'CSV'], capture_output=True, text=True).stdout
    return sorted(int(l.split(',')[1].strip('"')) for l in out.splitlines() if l.startswith('"java.exe"'))


java_before = java_pids()
rec('java_before', pids=java_before)
app = None
launched = []
try:
    app = Application.get_instance(application_type='gtpost', port=PORT)
    launched = sorted(set(java_pids()) - set(java_before))
    rec('session_started', listener_pids=listener_pid(PORT), launched_java=launched)
    rec('app_dir', attrs=[a for a in dir(app) if not a.startswith('_')])
    try:
        app.set_visible(False)
    except Exception as exc:
        rec('set_visible_failed', error=repr(exc))

    rec('opening', glx=GLX)
    doc = app.documents.open_document(GLX)
    rec('opened')

    # ---- cases: names first, then whatever the entity exposes
    cases = list(doc.cases)
    rec('case_names', names=[getattr(c, 'entity_name', None) for c in cases])
    first = cases[0] if cases else None
    if first is not None:
        rec('case_attrs', attrs=sorted(a for a in dir(first) if not a.startswith('_'))[:80])
        for a in ('case_id', 'id', 'number', 'case_number', 'description', 'entity_id', 'index'):
            try:
                rec('case_attr_value', attr=a, values=[getattr(c, a, '<none>') for c in cases])
            except Exception as exc:
                rec('case_attr_error', attr=a, error=repr(exc))

    rec('case_labels', labels=[(getattr(c, 'case_number', None), getattr(c, 'entity_name', None),
                                getattr(c, 'case_label', None)) for c in cases])
    for c in cases[:3]:
        for a in ('get', 'children'):
            pass
    # anything else a case exposes that could define it (parameters, description)
    try:
        c0 = cases[0]
        rec('case_dir', attrs=[a for a in dir(c0) if not a.startswith('_')])
    except Exception as exc:
        rec('case_dir_error', error=repr(exc))

    rlt = next(e for e in doc.get_case_rlts() if getattr(e, 'entity_name', '') == 'RLTCreator')
    index = {p.entity_name: p for p in rlt.get_all_parts()}
    WANT = {'Res-MX_PU_501': None, 'Res-AX_P_201': None, 'Res-RX_CR_601': None, 'Res-MX_HE_501': None,
            'Res-RX_HT_501': None, 'Res-AX_FT_201': None, 'Res-AX_PV_201': None}
    for part in WANT:
        try:
            node = index[part]
            for f in node.get_all_folders():
                if f.entity_name.lower() != 'main':
                    continue
                rows = {}
                for ds in f.get_all_datasets():
                    plot = getattr(getattr(ds, 'parent', None), 'entity_name', None)
                    rows[plot] = {'x': list(ds.data.X), 'y': [float(v) for v in ds.data.Y]}
                rec('values', part=part, series=rows)
        except Exception as exc:
            rec('values_error', part=part, error=repr(exc))
except Exception:
    rec('probe_error', trace=traceback.format_exc())
finally:
    # ---- shutdown, exactly the calls production uses, with the evidence
    if app is not None:
        for name in list(app.documents.keys()):
            try:
                app.documents[name].close()
                rec('document_close', name=name, outcome='returned')
            except Exception as exc:
                rec('document_close', name=name, outcome='raised', error=repr(exc))
        try:
            result = app.close(force=True)
            rec('app_close', outcome='returned', value=repr(result))
        except Exception as exc:
            rec('app_close', outcome='raised', error=repr(exc))
    for wait in (2, 5, 10, 20, 40):
        time.sleep({2: 2, 5: 3, 10: 5, 20: 10, 40: 20}[wait])
        rec('after_close', waited_s=wait, listeners=listener_pid(PORT),
            launched_alive={pid: alive(pid) for pid in launched}, java_now=java_pids())
