"""Adapter registry: one builder per biller protocol kind.

Adding a biller is one new adapter class, one registry entry and one entry in
/config/billers.yaml. No other module changes (hard case 8).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from paylink.modules.biller_integration.adapters import (
    AquaCoAdapter,
    ElectroCoAdapter,
    TopUpNetAdapter,
)
from paylink.modules.biller_integration.contracts import BillerAdapter

AdapterBuilder = Callable[[str, Mapping[str, Any], httpx.AsyncClient], BillerAdapter]


def _electroco(base_url: str, spec: Mapping[str, Any], client: httpx.AsyncClient) -> BillerAdapter:
    secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET", "")
    version = "v2" if str(spec.get("api_version", "v1")) == "v2" else "v1"
    return ElectroCoAdapter(
        base_url,
        client,
        api_version=version,
        signing_secret=secret.encode() if secret else None,
    )


def _aquaco(base_url: str, spec: Mapping[str, Any], client: httpx.AsyncClient) -> BillerAdapter:
    return AquaCoAdapter(base_url, client)


def _topupnet(base_url: str, spec: Mapping[str, Any], client: httpx.AsyncClient) -> BillerAdapter:
    return TopUpNetAdapter(base_url, client)


ADAPTER_BUILDERS: dict[str, AdapterBuilder] = {
    "electroco": _electroco,
    "aquaco": _aquaco,
    "topupnet": _topupnet,
}
