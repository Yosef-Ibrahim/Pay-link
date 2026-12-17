"""FastAPI dependencies shared by the routers."""

from __future__ import annotations

import threading

from paylink.config import Config, get_config
from paylink.runtime import Runtime, build_runtime

_RUNTIME_LOCK = threading.RLock()
_RUNTIME: Runtime | None = None
_RUNTIME_CONFIG: Config | None = None


def get_runtime() -> Runtime:
    """Return the runtime, rebuilding it when the configuration changes."""
    global _RUNTIME, _RUNTIME_CONFIG
    config = get_config()
    if _RUNTIME is None or _RUNTIME_CONFIG is not config:
        with _RUNTIME_LOCK:
            config = get_config()
            if _RUNTIME is None or _RUNTIME_CONFIG is not config:
                _RUNTIME = build_runtime(config)
                _RUNTIME_CONFIG = config
    return _RUNTIME


def reset_runtime() -> None:
    """Drop the cached runtime (used by tests and configuration reloads)."""
    global _RUNTIME, _RUNTIME_CONFIG
    with _RUNTIME_LOCK:
        _RUNTIME = None
        _RUNTIME_CONFIG = None
