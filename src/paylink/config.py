"""Load every tunable number from the /config folder.

No fee, limit, timeout, retry count or threshold is written in code.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


class ConfigError(Exception):
    """The configuration folder is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Config:
    """Read-only view over the merged YAML configuration."""

    values: Mapping[str, Any]

    def value(self, path: str) -> Any:
        current: Any = self.values
        for part in path.split("."):
            if not isinstance(current, Mapping) or part not in current:
                raise ConfigError(f"Configuration value '{path}' is missing")
            current = current[part]
        return current

    def section(self, path: str) -> Mapping[str, Any]:
        value = self.value(path)
        if not isinstance(value, Mapping):
            raise ConfigError(f"Configuration '{path}' must be a mapping")
        return value

    def decimal(self, path: str) -> Decimal:
        value = self.value(path)
        try:
            return Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ConfigError(f"Configuration '{path}' must be a decimal number") from exc

    def integer(self, path: str) -> int:
        value = self.value(path)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"Configuration '{path}' must be an integer")
        return value

    def text(self, path: str) -> str:
        value = self.value(path)
        if not isinstance(value, str):
            raise ConfigError(f"Configuration '{path}' must be text")
        return value

    def sequence(self, path: str) -> list[Any]:
        value = self.value(path)
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise ConfigError(f"Configuration '{path}' must be a list")
        return list(value)


def load_config(directory: str | Path | None = None) -> Config:
    """Merge every ``*.yaml`` file in the configuration folder into one mapping."""
    root = Path(directory or os.getenv("PAYLINK_CONFIG_DIR") or DEFAULT_CONFIG_DIR)
    if not root.is_dir():
        raise ConfigError(f"Configuration folder '{root}' does not exist")
    merged: dict[str, Any] = {}
    for path in sorted(root.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"Configuration file '{path.name}' is not valid YAML") from exc
        if not isinstance(data, Mapping):
            raise ConfigError(f"Configuration file '{path.name}' must contain a mapping")
        for key, value in data.items():
            if key in merged:
                raise ConfigError(f"Configuration section '{key}' is defined twice")
            merged[key] = value
    if not merged:
        raise ConfigError(f"Configuration folder '{root}' contains no YAML files")
    return Config(merged)


@lru_cache(maxsize=1)
def get_config() -> Config:
    """Return the process-wide configuration."""
    return load_config()
