"""
Logging infrastructure for GT Automation Toolbox.

Call setup_logging() once at application startup.  All modules then use:

    import logging
    logger = logging.getLogger(__name__)
    logger.info("...")

If a Tkinter ScrolledText widget is passed, log records are also appended
there in real time (colour-coded by level) via TkLogHandler.
"""
from __future__ import annotations

import logging
import logging.handlers
from typing import Optional


# ---------------------------------------------------------------------------
# Level → colour tag mapping (used by the TkLogHandler)
# ---------------------------------------------------------------------------
_LEVEL_TAG: dict[int, str] = {
    logging.DEBUG:    "debug",
    logging.INFO:     "info",
    logging.WARNING:  "warning",
    logging.ERROR:    "error",
    logging.CRITICAL: "critical",
}

# Tag configurations applied to the ScrolledText widget once
TAG_CONFIG: dict[str, dict] = {
    # For the light log panel of the GUI colour scheme (gui/style.py: PANEL_BG white,
    # TEXT_FG, HINT_FG, DANGER_BG); ratios on white, all >= 4.5:1.
    "debug":    {"foreground": "#5F6368"},           # grey (HINT_FG), 6.0:1
    "info":     {"foreground": "#212121"},           # body text (TEXT_FG), 16.1:1
    "warning":  {"foreground": "#8A5300"},           # dark amber, 6.3:1
    "error":    {"foreground": "#C62828"},           # red (DANGER_BG), 5.6:1
    "critical": {"foreground": "#C62828", "font": ("Consolas", 10, "bold")},
}

LOG_FORMAT = "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s"
LOG_DATE_FORMAT = "%H:%M:%S"


class TkLogHandler(logging.Handler):
    """
    Logging handler that appends records to a tkinter ScrolledText widget.

    Safe to call from worker threads. With a `ui_queue` (toolbox.progress.UiQueue)
    the record is only put on a queue that the main thread drains, so a worker that
    logs makes no Tk call at all. Without one, the append is scheduled with
    `widget.after(0, ...)`, which IS a Tk call from the logging thread; that is kept
    only as the fallback for callers that have no queue.
    """

    def __init__(self, widget, ui_queue=None) -> None:
        super().__init__()
        self._widget = widget
        self._ui_queue = ui_queue
        self.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record) + "\n"
            tag = _LEVEL_TAG.get(record.levelno, "info")
            if self._ui_queue is not None:
                self._ui_queue.post(lambda: self._append(msg, tag))
            else:
                # Schedule on the main thread to avoid Tkinter thread-safety issues
                self._widget.after(0, self._append, msg, tag)
        except Exception:
            self.handleError(record)

    def _append(self, msg: str, tag: str) -> None:
        widget = self._widget
        try:
            widget.configure(state="normal")
            widget.insert("end", msg, tag)
            widget.configure(state="disabled")
            widget.see("end")
        except Exception:
            pass


def _configure_widget_tags(widget) -> None:
    """Apply colour/font tags to the ScrolledText widget once at setup."""
    for tag_name, opts in TAG_CONFIG.items():
        widget.tag_configure(tag_name, **opts)


def setup_logging(
    log_widget=None,
    log_level: int = logging.DEBUG,
    logger_name: Optional[str] = None,
    ui_queue=None,
) -> logging.Logger:
    """
    Configure the root logger (or a named logger) for the toolbox.

    Parameters
    ----------
    log_widget:
        A tkinter.scrolledtext.ScrolledText instance.  When provided, a
        TkLogHandler is attached so log output appears in the GUI panel.
    log_level:
        Minimum level forwarded to all handlers.
    logger_name:
        Logger to configure.  Defaults to the root logger (None).
    ui_queue:
        A UiQueue. When given, log lines reach the widget through it, so worker
        threads never call Tk to log.

    Returns
    -------
    The configured logger.
    """
    logger = logging.getLogger(logger_name)
    logger.setLevel(log_level)

    # Avoid adding duplicate handlers if called more than once
    if logger.handlers:
        logger.handlers.clear()

    fmt = logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT)

    # Console handler
    console = logging.StreamHandler()
    console.setLevel(log_level)
    console.setFormatter(fmt)
    logger.addHandler(console)

    # Tkinter widget handler
    if log_widget is not None:
        _configure_widget_tags(log_widget)
        tk_handler = TkLogHandler(log_widget, ui_queue=ui_queue)
        tk_handler.setLevel(log_level)
        logger.addHandler(tk_handler)

    # Suppress noisy third-party loggers that produce hundreds of debug lines
    # per GT-SUITE API call (py4j Java gateway communication)
    for _noisy in ("py4j", "py4j.java_gateway", "py4j.clientserver"):
        logging.getLogger(_noisy).setLevel(logging.WARNING)

    return logger
