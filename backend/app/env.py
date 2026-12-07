"""Read optional API keys so edits to backend/.env apply without a restart.

load_dotenv() only runs at startup, so a key added to .env later was ignored
until the backend restarted. env_value() re-reads .env when the file changes.
"""

from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Dict, Optional, Tuple

from dotenv import dotenv_values

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_lock = threading.Lock()
_cache: Tuple[float, Dict[str, Optional[str]]] = (-1.0, {})


def _file_values() -> Dict[str, Optional[str]]:
    global _cache
    try:
        mtime = _ENV_PATH.stat().st_mtime
    except OSError:
        return {}
    with _lock:
        if mtime != _cache[0]:
            _cache = (mtime, dict(dotenv_values(_ENV_PATH)))
        return _cache[1]


def env_value(name: str, default: str = "") -> str:
    """The .env file's current value if set there, else the process environment."""
    from_file = (_file_values().get(name) or "").strip()
    if from_file:
        return from_file
    return os.getenv(name, default).strip()
