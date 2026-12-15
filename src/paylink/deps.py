"""FastAPI dependencies shared by the routers."""

from __future__ import annotations

from functools import lru_cache

from paylink.runtime import Runtime, build_runtime


@lru_cache(maxsize=1)
def get_runtime() -> Runtime:
    return build_runtime()
