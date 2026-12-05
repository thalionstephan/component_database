"""Dump the structure of the 2032 blower test model (GTM) and its compound (GTC).

Writes every part, object, attribute (short and long name, value, unit), link
and Case Setup parameter to a plain-text file, so the model can be reviewed
without GT-ISE. The documents are opened read-only through the GT-SUITE Python
API and are never saved.

Run with the Python that ships with the GT-SUITE version you target, because
py4j must match that version's gateway jar:

    "C:\\Program Files\\GTI\\v2026\\GTsuite\\python\\3_12_12\\win64\\python.exe" inspect_model.py --gt 2026
    "C:\\Program Files\\GTI\\v2027\\GTsuite\\python\\3_12_13\\win64\\python.exe" inspect_model.py --gt 2027
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))   # 03_Python: blower2032 + scripts
from blower2032.gt_session import gt_application  # noqa: E402
from blower2032.paths import MODEL_DIR, REFERENCE_DIR  # noqa: E402


def _fmt_attr(av) -> str:
    try:
        rows, cols = av.number_rows, av.number_columns
    except Exception:  # noqa: BLE001 - vendor wrapper, report and move on
        return "<unreadable>"
    if rows == 0 or cols == 0:
        val = ""
    elif rows * cols == 1:
        val = repr(av.get_value(0, 0))
    else:
        cells = []
        for r in range(min(rows, 40)):
            cells.append([av.get_value(r, c) for c in range(cols)])
        val = f"[{rows}x{cols}] " + "; ".join(",".join(str(x) for x in row) for row in cells)
        if rows > 40:
            val += " ..."
    try:
        unit = av.unit
        unit = getattr(unit, "unit_name", None) or str(unit)
        if unit == "No Unit":
            unit = ""
    except Exception:  # noqa: BLE001
        unit = ""
    flags = []
    try:
        if av.is_checkbox_on:
            flags.append("checkbox")
    except Exception:  # noqa: BLE001
        pass
    try:
        if av.is_radio_on:
            flags.append("radio")
    except Exception:  # noqa: BLE001
        pass
    return f"{val}" + (f" [{unit}]" if unit else "") + (f" ({','.join(flags)})" if flags else "")


def _dump_attrs(attrs, out, indent="    ", skip_empty=False):
    try:
        names = list(attrs.keys())
    except Exception as exc:  # noqa: BLE001
        out.write(f"{indent}<attributes unreadable: {exc}>\n")
        return
    for name in names:
        try:
            av = attrs[name]
            if skip_empty and (av.number_rows == 0 or av.get_value(0, 0) in ("", None)):
                continue
            out.write(f"{indent}{name:<14} {av.long_name:<45} = {_fmt_attr(av)}\n")
        except Exception as exc:  # noqa: BLE001
            out.write(f"{indent}{name:<14} <error {exc}>\n")


def dump_document(doc, out, with_cases: bool):
    out.write(f"\n##### DOCUMENT {doc.name}  (version {doc.version})\n")
    out.write("\n=== PARTS ===\n")
    for pname, part in doc.parts.items():
        out.write(f"\n--- PART {pname}  template={part.template_name}  object={part.object_name}"
                  f"  assembly={part.assembly_name}\n")
        try:
            ov = part.attribute_override_values
            names = [n for n in ov.keys()]
            if names:
                out.write("  overrides:\n")
                _dump_attrs(ov, out, "    ", skip_empty=True)
        except Exception:  # noqa: BLE001
            pass
    out.write("\n=== OBJECTS ===\n")
    for key, obj in doc.objects.items():
        out.write(f"\n--- OBJECT {obj.object_name}  template={obj.template_name}\n")
        _dump_attrs(obj.attribute_values, out)
    out.write("\n=== LINKS ===\n")
    try:
        for key in doc.links.keys():
            out.write(f"  {key}\n")
    except Exception as exc:  # noqa: BLE001
        out.write(f"  <links unreadable: {exc}>\n")
    for label, getter in (("RUN SETUP", "run_setup"), ("OUTPUT SETUP", "output_setup"),
                          ("ADVANCED SETUP", "advanced_setup")):
        try:
            o = getattr(doc, getter)
            if o is not None:
                out.write(f"\n=== {label} ({o.object_name}) ===\n")
                _dump_attrs(o.attribute_values, out)
        except Exception as exc:  # noqa: BLE001
            out.write(f"\n=== {label}: <error {exc}>\n")
    if with_cases:
        cs = doc.case_setup
        cases = list(cs.run_cases)
        out.write(f"\n=== CASE SETUP ({len(cases)} cases) ===\n")
        out.write("param".ljust(28) + "".join(f"{('C'+str(c.case_index)+(' on' if c.is_on else ' off')):>22}" for c in cases) + "\n")
        out.write("label".ljust(28) + "".join(f"{c.label[:21]:>22}" for c in cases) + "\n")
        for pname, p in cs.parameters.items():
            try:
                unit = getattr(p.unit, "unit_name", str(p.unit))
            except Exception:  # noqa: BLE001
                unit = ""
            vals = []
            for c in cases:
                try:
                    vals.append(str(p.get_value(c)))
                except Exception:  # noqa: BLE001
                    vals.append("?")
            out.write(f"{(pname + ' [' + unit + ']')[:27]:<28}" + "".join(f"{v[:21]:>22}" for v in vals) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", default="2026", choices=["2026", "2027"], help="GT-SUITE version")
    ap.add_argument("--gtm", default=str(MODEL_DIR / "01_StandAlone" / "2032.gtm"))
    ap.add_argument("--gtc", default=None, help="compound to dump (default: by version)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    gtc = a.gtc or str(MODEL_DIR / "02_ExternalSubassembly" /
                       ("2032.gtc" if a.gt == "2026" else "2032-V2027.gtc"))
    out_path = Path(a.out or REFERENCE_DIR / f"model_dump_v{a.gt}.txt")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with gt_application(a.gt) as app, open(out_path, "w", encoding="utf-8") as out:
        for path, cases in ((gtc, False), (a.gtm, True)):
            doc = app.documents.open_document(path)
            try:
                dump_document(doc, out, with_cases=cases)
            finally:
                doc.close()
    print(f"written {out_path}")


if __name__ == "__main__":
    sys.exit(main())
