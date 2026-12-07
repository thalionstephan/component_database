# -*- coding: utf-8 -*-
"""
Read-only probe of several GLX files in ONE GT-POST session, then a test of `close_all`.

usage:  python probe_glx_batch.py <jsonl out> <glx path> [<glx path> ...]

Every finding is appended to the JSONL as soon as it is known, so a failure loses nothing:
per file its provenance (size, modification time, the companion .out/.dat dates and the head
of the .out), the case names, the part names, and the datasets (label, unit, n, X) of the
parts that matter. It needs no production extraction.

Session handling (register I-27): `close(force=True)` was found NOT to end the GT-POST process
it closes. This script records the java PIDs it launched, persists everything, inspects
`Application.close_all` (static; closes the Application instances CONNECTED BY THIS PYTHON
PROCESS only, per the API source), checks that only this probe's application is registered,
calls it, and records whether the process exited and the port was released. It never kills a
process. Port 25335 must be free; a surviving process has to be identified (executable path,
start time, listening port) and stopped by hand.
"""
import datetime
import inspect
import json
import os
import re
import subprocess
import sys
import time
import traceback

OUT = sys.argv[1]
FILES = sys.argv[2:]
PORT = 25335
sys.stdout.reconfigure(encoding='utf-8')


def rec(_kind, **data):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'t': time.strftime('%H:%M:%S'), 'kind': _kind, **data}, default=str) + '\n')
    print(time.strftime('%H:%M:%S'), _kind, str(data)[:160], flush=True)


def listener_pids(port):
    out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == 'TCP' and parts[1].endswith(f':{port}') and parts[2].endswith(':0'):
            pids.add(int(parts[-1]))
    return sorted(pids)


def java_pids():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq java.exe', '/NH', '/FO', 'CSV'],
                         capture_output=True, text=True).stdout
    return sorted(int(l.split(',')[1].strip('"')) for l in out.splitlines() if l.startswith('"java.exe"'))


def provenance(path):
    st = os.stat(path)
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    info = {'path': path, 'size_mb': round(st.st_size / 1e6, 1),
            'glx_mtime': datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),
            'companions': {}}
    for ext in ('.out', '.dat', '.gtm', '.wrn', '.err'):
        p = os.path.join(folder, stem + ext)
        if os.path.exists(p):
            info['companions'][ext] = datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime('%Y-%m-%d %H:%M')
    out = os.path.join(folder, stem + '.out')
    if os.path.exists(out):
        try:
            with open(out, 'r', encoding='utf-8', errors='replace') as f:
                info['out_head'] = [next(f).rstrip()[:120] for _ in range(14)]
        except StopIteration:
            pass
        except Exception as exc:
            info['out_head_error'] = repr(exc)
    return info


before_port = listener_pids(PORT)
rec('port_before', listeners=before_port)
if before_port:
    rec('abort', reason=f'port {PORT} is not free: {before_port}')
    sys.exit(2)
java_before = java_pids()
rec('java_before', pids=java_before)

jar = os.path.join(os.environ['GTIHOME'], 'v2026', 'GTsuite', 'ext', 'gtsuite.jar')
sys.path.append(jar)
from gtisoft.core.application import Application                      # noqa: E402

FAMILY = re.compile(r'_(HT|CO|HE|CR|PU)_\d+')
app = None
launched = []
try:
    app = Application.get_instance(application_type='gtpost', port=PORT)
    launched = sorted(set(java_pids()) - set(java_before))
    rec('session_started', launched_java=launched, listeners=listener_pids(PORT))

    for path in FILES:
        rec('file_provenance', **provenance(path))
        try:
            started = time.time()
            doc = app.documents.open_document(path)
            rec('file_opened', path=path, seconds=round(time.time() - started, 1))
            cases = list(doc.cases)
            rec('file_cases', path=path, cases=[(getattr(c, 'case_number', None), getattr(c, 'entity_name', None),
                                                  getattr(c, 'case_label', None)) for c in cases])
            rlts = list(doc.get_case_rlts())
            rec('file_rlt_entities', path=path, names=[getattr(e, 'entity_name', None) for e in rlts][:40])
            creator = next((e for e in rlts if getattr(e, 'entity_name', '') == 'RLTCreator'), None)
            if creator is None:
                rec('file_no_rltcreator', path=path)
                continue
            index = {}
            for p in creator.get_all_parts():
                index[p.entity_name] = p
            for g in creator.get_all_groups():
                try:
                    for p in (creator.get_group(g.entity_name).get_all_parts() or []):
                        index[p.entity_name] = p
                except Exception as exc:
                    rec('group_error', path=path, group=getattr(g, 'entity_name', None), error=repr(exc))
            rec('file_parts', path=path, n=len(index), names=sorted(index))
            family = [n for n in sorted(index) if FAMILY.search(n)]
            chosen = family[:12] if family else sorted(index)[:6]
            for part in chosen:
                try:
                    entries = []
                    for folder in index[part].get_all_folders():
                        if folder.entity_name.lower() != 'main':
                            continue
                        for ds in folder.get_all_datasets():
                            x = list(ds.data.X)
                            try:
                                unit = ds.y_unit.unit_name
                            except Exception:
                                unit = None
                            entries.append({'plot': getattr(getattr(ds, 'parent', None), 'entity_name', None),
                                            'unit': unit, 'n': len(x), 'x': x[:14]})
                    rec('file_datasets', path=path, part=part, entries=entries)
                except Exception as exc:
                    rec('file_datasets_error', path=path, part=part, error=repr(exc))
        except Exception:
            rec('file_error', path=path, trace=traceback.format_exc()[-600:])
        finally:
            try:
                for name in list(app.documents.keys()):
                    app.documents[name].close()
                rec('file_closed', path=path)
            except Exception as exc:
                rec('file_close_error', path=path, error=repr(exc))
except Exception:
    rec('probe_error', trace=traceback.format_exc()[-1500:])

# ---- everything above is already on disk. Now the close_all test.
try:
    rec('close_all_api', signature=str(inspect.signature(Application.close_all)),
        doc=(inspect.getdoc(Application.close_all) or '')[:600],
        descriptor=type(inspect.getattr_static(Application, 'close_all')).__name__)
    registered = getattr(Application, '_Application__instances', None)
    rec('close_all_scope', registered_ports=sorted(registered) if registered is not None else None,
        n_registered=len(registered) if registered is not None else None,
        this_app_registered=bool(registered and app in registered.values()),
        launched=launched, v2027_sessions_are_other_processes=True)
    if registered is not None and len(registered) == 1 and app in registered.values():
        Application.close_all(True)
        rec('close_all_called', outcome='returned', force=True)
    else:
        rec('close_all_skipped', reason='more than this probe application registered, or unknown')
except Exception as exc:
    rec('close_all_called', outcome='raised', error=repr(exc))

for waited, sleep in ((2, 2), (5, 3), (10, 5), (20, 10), (40, 20), (60, 20)):
    time.sleep(sleep)
    rec('after_close_all', waited_s=waited, listeners=listener_pids(PORT),
        launched_alive={pid: pid in java_pids() for pid in launched}, java_now=java_pids())
