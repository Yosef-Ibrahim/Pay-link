from collections.abc import Mapping

from paylink.modules.biller_integration.contracts import BillerAdapter
from paylink.modules.biller_integration.errors import AdapterNotConfigured


class BillerAdapterFactory:
    def __init__(self, adapters: Mapping[str, BillerAdapter]) -> None:
        self._adapters = dict(adapters)

    def create(self, adapter_key: str) -> BillerAdapter:
        try:
            return self._adapters[adapter_key]
        except KeyError as exc:
            raise AdapterNotConfigured(
                f"No biller adapter is configured for '{adapter_key}'"
            ) from exc
