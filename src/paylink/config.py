"""Load every tunable number from the /config folder.

No fee, limit, timeout, retry count or threshold is written in code.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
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

    def sequence(self, path: str) -> list[Any]:
        value = self.value(path)
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise ConfigError(f"Configuration '{path}' must be a list")
        return list(value)


def config_directory(directory: str | Path | None = None) -> Path:
    """Return the active configuration folder."""
    if directory is not None:
        return Path(directory)
    return Path(os.getenv("PAYLINK_CONFIG_DIR") or DEFAULT_CONFIG_DIR)


def load_config(directory: str | Path | None = None) -> Config:
    """Merge every ``*.yaml`` file in the configuration folder into one mapping."""
    root = config_directory(directory)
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


_CONFIG_CACHE: dict[str, tuple[tuple[tuple[str, int, int], ...], Config]] = {}
_CONFIG_LOCK = threading.RLock()


def _fingerprint(root: Path) -> tuple[tuple[str, int, int], ...]:
    entries: list[tuple[str, int, int]] = []
    for path in sorted(root.glob("*.yaml")):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        entries.append((path.name, stat.st_mtime_ns, stat.st_size))
    return tuple(entries)


def get_config() -> Config:
    """Return the configuration, reloading when a YAML file changes."""
    root = config_directory()
    with _CONFIG_LOCK:
        fingerprint = _fingerprint(root)
        cached = _CONFIG_CACHE.get(str(root))
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
        loaded = load_config(root)
        _CONFIG_CACHE[str(root)] = (fingerprint, loaded)
        return loaded


def clear_config_cache() -> None:
    with _CONFIG_LOCK:
        _CONFIG_CACHE.clear()


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def update_yaml_section(file_name: str, section_key: str, section_value: Any) -> None:
    """Atomically replace one top-level section in a YAML file in the config folder."""
    if Path(file_name).name != file_name or not file_name.endswith(".yaml"):
        raise ConfigError(f"Invalid configuration file name '{file_name}'")
    path = config_directory() / file_name
    if not path.is_file():
        raise ConfigError(f"Configuration file '{file_name}' does not exist")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Configuration file '{file_name}' is not valid YAML") from exc
    if not isinstance(data, Mapping):
        raise ConfigError(f"Configuration file '{file_name}' must contain a mapping")
    updated = dict(data)
    updated[section_key] = _plain(section_value)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        yaml.safe_dump(updated, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    temporary.replace(path)
    with _CONFIG_LOCK:
        _CONFIG_CACHE.pop(str(path.parent), None)
