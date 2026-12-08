"""Standalone launcher: python -m model_viewer [file.dat|file.glx] [--cache-dir DIR] [--no-keep]"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Ensure the toolbox root is importable regardless of cwd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m model_viewer",
                                description="View a GT model map and its stored results.")
    p.add_argument("path", nargs="?", help="a .dat or .glx file (asked for when omitted)")
    p.add_argument("--cache-dir", help="folder for the extracted results database")
    p.add_argument("--no-keep", action="store_true",
                   help="delete the extracted database when the viewer closes")
    return p


def main(argv=None) -> int:
    args = _parser().parse_args(argv)

    import tkinter as tk
    from tkinter import filedialog, messagebox

    from toolbox.config_loader import load_settings
    from gui.tabs.model_viewer_tab import resolve_pair

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log = logging.getLogger("model_viewer")
    settings = load_settings()

    root = tk.Tk()
    root.withdraw()
    try:
        path = args.path
        if not path:
            path = filedialog.askopenfilename(
                title="Open GT model or results",
                filetypes=[("GT model / results", "*.dat *.glx"),
                           ("GT model", "*.dat"), ("GT results", "*.glx")])
            if not path:
                return 0
        try:
            dat, glx = resolve_pair(path)
        except (FileNotFoundError, ValueError) as exc:
            log.error("%s", exc)
            messagebox.showerror("Model Viewer", str(exc))
            return 1

        cache_dir = args.cache_dir or settings.glx_cache_dir or None
        keep = False if args.no_keep else settings.glx_cache_keep

        from model_viewer.gui.viewer_window import open_viewer
        win = open_viewer(root, dat, glx, cache_dir=cache_dir, keep=keep)

        def on_destroy(event) -> None:
            if event.widget is win:
                root.after(0, root.destroy)

        win.bind("<Destroy>", on_destroy, add="+")
        root.mainloop()
        return 0
    except Exception as exc:
        log.exception("viewer failed")
        try:
            messagebox.showerror("Model Viewer", f"Cannot start the viewer: {exc}")
        except tk.TclError:
            pass
        return 1
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    sys.exit(main())
