"""
Loads GT_Automation_Toolbox/settings.toml and exposes a Settings dataclass.

Usage:
    from toolbox.config_loader import load_settings
    s = load_settings()
    print(s.root_dir, s.port_ise)

Falls back gracefully to hardcoded defaults when settings.toml is absent or
tomllib/tomli are unavailable, so the app always starts even on a fresh clone.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


# ---------------------------------------------------------------------------
# Defaults — used when settings.toml is missing or a key is absent
# ---------------------------------------------------------------------------
_ROOT_DIR    = r"D:/component-database"
_MAPPING     = ""
_WRITE_BASE  = ""
_GLX_BOL     = ""
_GLX_EOL     = ""
_PORT_ISE    = 25333
_PORT_POST   = 25335
_PROJECT     = "MyProject"
_PID_REV     = "V00"
_PID_NUM     = "00"

_PIPING_SW_EXE = r"C:/Program Files/SOLIDWORKS Corp/SOLIDWORKS/SLDWORKS.exe"
_PIPING_PORT   = 25125
_GT_VERSION    = "v2026"


@dataclass
class Settings:
    root_dir:              str = _ROOT_DIR
    mapping:               str = _MAPPING
    write_base:            str = _WRITE_BASE
    glx_bol:               str = _GLX_BOL
    glx_eol:               str = _GLX_EOL
    port_ise:              int = _PORT_ISE
    port_post:             int = _PORT_POST
    # GT-SUITE install sub-folder under GTIHOME that holds GTsuite/ext/gtsuite.jar
    gt_version:            str = _GT_VERSION
    project_name:          str = _PROJECT
    pid_revision:          str = _PID_REV
    pid_number:            str = _PID_NUM
    piping_sw_exe:         str = _PIPING_SW_EXE
    piping_output_dir:     str = ""
    piping_template_gtsub: str = ""
    piping_component_lib:  str = ""
    piping_fluid_lib:      str = ""
    piping_port:           int = _PIPING_PORT
    # write_results: where a GLX's unpacked result database is cached (WP-9). Empty means
    # %LOCALAPPDATA%/GT_Automation_Toolbox/glx_cache, resolved when it is used.
    glx_cache_dir:         str = ""
    glx_cache_keep:        bool = True
    # write_results: "sqlite" (read the GLX database, no GT licence) or "gtpost" (GT-POST session)
    extraction_backend:    str = "sqlite"
    # write_results pipe table "Max ..." columns (owner rule D-WR-5): samples before
    # pipe_max_ignore_first_s are ignored, a maximum must be held for pipe_max_min_hold_s.
    pipe_max_min_hold_s:     float = 0.2
    pipe_max_ignore_first_s: float = 1.0


def _find_toml() -> Path | None:
    # toolbox/ lives one level below the project root
    candidate = Path(__file__).resolve().parent.parent / "settings.toml"
    return candidate if candidate.exists() else None


def _load_toml(path: Path) -> dict:
    """Return raw TOML dict using stdlib tomllib (3.11+) or tomli fallback."""
    if sys.version_info >= (3, 11):
        import tomllib
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    try:
        import tomli
        with open(path, "rb") as fh:
            return tomli.load(fh)
    except ImportError:
        return {}


def _seconds(value, default: float) -> float:
    """A non-negative number of seconds; anything else (text, negative, NaN) -> default."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return default
    return x if x >= 0.0 and x == x and x != float("inf") else default


def load_settings(path: Path | str | None = None) -> Settings:
    """
    Load settings from *path* (defaults to settings.toml next to this package).
    Returns a Settings instance with defaults for any missing keys.
    """
    resolved = Path(path) if path else _find_toml()
    if resolved is None or not resolved.exists():
        return Settings()

    try:
        data = _load_toml(resolved)
    except Exception:
        return Settings()

    p  = data.get("paths",    {})
    gt = data.get("gt_suite", {})
    pr = data.get("project",  {})
    pp = data.get("piping",   {})
    wr = data.get("write_results", {})

    return Settings(
        root_dir              = p.get("root_dir",    _ROOT_DIR),
        mapping               = p.get("mapping",     _MAPPING),
        write_base            = p.get("write_base",  _WRITE_BASE),
        glx_bol               = p.get("glx_bol",     _GLX_BOL),
        glx_eol               = p.get("glx_eol",     _GLX_EOL),
        port_ise              = int(gt.get("port_ise",  _PORT_ISE)),
        port_post             = int(gt.get("port_post", _PORT_POST)),
        gt_version            = str(gt.get("gt_version", _GT_VERSION)).strip() or _GT_VERSION,
        project_name          = pr.get("name",         _PROJECT),
        pid_revision          = pr.get("pid_revision", _PID_REV),
        pid_number            = pr.get("pid_number",   _PID_NUM),
        piping_sw_exe         = pp.get("sw_exe",         _PIPING_SW_EXE),
        piping_output_dir     = pp.get("output_dir",     ""),
        piping_template_gtsub = pp.get("template_gtsub", ""),
        piping_component_lib  = pp.get("component_lib",  ""),
        piping_fluid_lib      = pp.get("fluid_lib",      ""),
        piping_port           = int(pp.get("port_piping", _PIPING_PORT)),
        glx_cache_dir         = str(wr.get("glx_cache_dir", "")),
        glx_cache_keep        = bool(wr.get("glx_cache_keep", True)),
        extraction_backend    = str(wr.get("extraction_backend", "sqlite")).strip().lower(),
        pipe_max_min_hold_s     = _seconds(wr.get("pipe_max_min_hold_s", 0.2), 0.2),
        pipe_max_ignore_first_s = _seconds(wr.get("pipe_max_ignore_first_s", 1.0), 1.0),
    )
