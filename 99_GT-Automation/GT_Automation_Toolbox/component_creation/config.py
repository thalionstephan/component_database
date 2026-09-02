# ==========================================================
# DEFAULTS — sourced from settings.toml (project root).
# Edit settings.toml to change paths for your machine.
# ==========================================================
import sys as _sys
from pathlib import Path as _Path
_PROJECT_ROOT = _Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_PROJECT_ROOT))

from toolbox.config_loader import load_settings as _load_settings

_s = _load_settings()

DEFAULT_ROOT     = _s.root_dir
DEFAULT_MAPPING  = _s.mapping
DEFAULT_PORT_ISE = _s.port_ise
DEFAULT_PORT_POST = _s.port_post
