"""Keep ``config/billers.yaml`` in step with the catalog.

The runtime builds one adapter per entry in ``billers.yaml`` and routes a
payment by its ``biller_key``. A company added from the console therefore has
to reach that file too, or the first payment to it fails with "no biller
adapter is configured". These helpers write the same entry an administrator
would write by hand, so a company added from the screen behaves exactly like
one defined in the configuration.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from paylink.config import ConfigError, get_config, update_yaml_section
from paylink.modules.biller_integration.registry import ADAPTER_BUILDERS

BILLERS_FILE = "billers.yaml"
ADAPTER_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]*$")


def adapter_kinds() -> list[str]:
    """The protocol adapters an entry can name."""
    return sorted(ADAPTER_BUILDERS)


def configured_billers() -> dict[str, Any]:
    """The billers section of the configuration, as plain values."""
    try:
        section = get_config().section("billers")
    except ConfigError:
        return {}
    return {str(key): value for key, value in section.items()}


def configured_keys() -> list[str]:
    return sorted(configured_billers())


def base_url_env(adapter_key: str) -> str:
    """The environment variable a new entry reads its endpoint from."""
    return f"{adapter_key.upper().replace('-', '_')}_BASE_URL"


def _write(section: dict[str, Any]) -> None:
    try:
        update_yaml_section(BILLERS_FILE, "billers", section)
    except ConfigError as error:
        raise ConfigError(f"billers.yaml could not be written: {error}") from error


def register_biller(*, adapter_key: str, name: str, adapter_kind: str) -> bool:
    """Add the company to billers.yaml. False when the entry is already there."""
    if adapter_kind not in ADAPTER_BUILDERS:
        raise ConfigError(
            f"No adapter class is registered for '{adapter_kind}'. "
            f"Use one of: {', '.join(adapter_kinds())}."
        )
    if not ADAPTER_KEY_PATTERN.match(adapter_key):
        raise ConfigError(f"'{adapter_key}' is not a valid adapter key")

    section = configured_billers()
    if adapter_key in section:
        return False
    section[adapter_key] = {
        "name": name,
        "adapter": adapter_kind,
        "base_url_env": base_url_env(adapter_key),
    }
    _write(section)
    return True


def rename_biller(*, adapter_key: str, name: str) -> bool:
    """Keep the display name in the file equal to the one in the database."""
    section = configured_billers()
    spec = section.get(adapter_key)
    if not isinstance(spec, Mapping):
        return False
    if str(spec.get("name") or "") == name:
        return False
    updated = dict(spec)
    updated["name"] = name
    section[adapter_key] = updated
    _write(section)
    return True


def remove_biller(adapter_key: str) -> bool:
    """Drop the entry, so a deleted company stops being routable."""
    section = configured_billers()
    if adapter_key not in section:
        return False
    section.pop(adapter_key)
    _write(section)
    return True
