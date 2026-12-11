import sys
import os
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gui.app import App


def use_utf8_output(streams=None):
    """
    Switch stdout/stderr to UTF-8 (unencodable characters replaced).

    The pipelines print characters such as "→" and "Δ". When the GUI's output
    is redirected (a pipe or a log file), Windows gives Python the cp1252 code
    page, and the first such print raised UnicodeEncodeError and aborted the
    whole generation run.
    """
    for stream in streams if streams is not None else (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    use_utf8_output()
    root = tk.Tk()
    App(root)
    root.mainloop()
