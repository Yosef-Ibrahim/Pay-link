"""Build the runtime pieces from /config: biller adapters and notification senders."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from paylink.config import Config, ConfigError, get_config
from paylink.modules.biller_integration.adapters import (
    AquaCoAdapter,
    ElectroCoAdapter,
    TopUpNetAdapter,
)
from paylink.modules.biller_integration.contracts import BillerAdapter
from paylink.modules.biller_integration.factory import BillerAdapterFactory
from paylink.modules.notifications.senders import LoggingSender
from paylink.modules.notifications.service import NotificationSender


@dataclass
class Runtime:
    config: Config
    adapters: BillerAdapterFactory
    senders: dict[str, NotificationSender]


def build_adapter(adapter_key: str, spec: object, client: httpx.AsyncClient) -> BillerAdapter:
    if not isinstance(spec, dict):
        raise ConfigError(f"Bill configuration for '{adapter_key}' must be a mapping")
    kind = str(spec.get("adapter", adapter_key))
    base_url = os.getenv(str(spec["base_url_env"]), f"http://mock-{adapter_key}:8000")
    if kind == "electroco":
        secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET", "")
        api_version = str(spec.get("api_version", "v1"))
        return ElectroCoAdapter(
            base_url,
            client,
            api_version="v2" if api_version == "v2" else "v1",
            signing_secret=secret.encode() if secret else None,
        )
    if kind == "aquaco":
        return AquaCoAdapter(base_url, client)
    if kind == "topupnet":
        return TopUpNetAdapter(base_url, client)
    raise ConfigError(f"No adapter class is registered for '{kind}'")


def build_adapters(config: Config, client: httpx.AsyncClient) -> BillerAdapterFactory:
    """One adapter per configured biller. A new biller is an adapter class + config."""
    billers = config.section("billers")
    return BillerAdapterFactory(
        {str(key): build_adapter(str(key), spec, client) for key, spec in billers.items()}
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
