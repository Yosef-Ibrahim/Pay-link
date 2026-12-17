"""Build the runtime pieces from /config: biller adapters, call guard, notification senders."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

import httpx

from paylink.config import Config, ConfigError, get_config
from paylink.modules.biller_integration.contracts import BillerAdapter
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.biller_integration.registry import ADAPTER_BUILDERS, AdapterBuilder
from paylink.modules.biller_integration.resilience import BillerCallGuard
from paylink.modules.notifications.senders import LoggingSender
from paylink.modules.notifications.service import NotificationSender


@dataclass
class Runtime:
    config: Config
    adapters: BillerAdapterFactory
    senders: dict[str, NotificationSender]
    # Retry, backoff and the circuit breaker in front of every biller call.
    # Built from the configuration when a caller does not pass one in.
    biller_calls: BillerCallGuard | None = None

    def __post_init__(self) -> None:
        if self.biller_calls is None:
            self.biller_calls = BillerCallGuard.from_config(self.config)


def build_adapter(
    adapter_key: str,
    spec: object,
    client: httpx.AsyncClient,
    builders: Mapping[str, AdapterBuilder] = ADAPTER_BUILDERS,
) -> BillerAdapter:
    if not isinstance(spec, Mapping):
        raise ConfigError(f"Bill configuration for '{adapter_key}' must be a mapping")
    kind = str(spec.get("adapter", adapter_key))
    builder = builders.get(kind)
    if builder is None:
        raise ConfigError(f"No adapter class is registered for '{kind}'")
    base_url = os.getenv(str(spec["base_url_env"]), f"http://mock-{adapter_key}:8000")
    return builder(base_url, spec, client)


def build_adapters(
    config: Config,
    client: httpx.AsyncClient,
    builders: Mapping[str, AdapterBuilder] = ADAPTER_BUILDERS,
) -> BillerAdapterFactory:
    """One adapter per configured biller. A new biller is an adapter class + config."""
    billers = config.section("billers")
    return BillerAdapterFactory(
        {str(key): build_adapter(str(key), spec, client, builders) for key, spec in billers.items()}
    )


def build_runtime(config: Config | None = None) -> Runtime:
    loaded = config or get_config()
    timeout = float(loaded.integer("biller.live_timeout_seconds"))
    client = httpx.AsyncClient(timeout=timeout)
    channels = [str(channel) for channel in loaded.sequence("notifications.channels")]
    senders: dict[str, NotificationSender] = {
        channel: LoggingSender(channel) for channel in channels
    }
    return Runtime(
        config=loaded,
        adapters=build_adapters(loaded, client),
        senders=senders,
    )
