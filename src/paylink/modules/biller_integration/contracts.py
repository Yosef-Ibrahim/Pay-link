from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol


class PaymentOutcome(StrEnum):
    ACCEPTED = "accepted"
    COMPLETED = "completed"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class InquiryRequest:
    service_key: str
    customer_inputs: dict[str, str]


@dataclass(frozen=True)
class InquiryResult:
    amount: Decimal
    biller_reference: str


@dataclass(frozen=True)
class PaymentRequest:
    payment_reference: str
    service_key: str
    amount: Decimal
    customer_inputs: dict[str, str]


@dataclass(frozen=True)
class PaymentResult:
    outcome: PaymentOutcome
    biller_reference: str | None
    reason: str | None = None


class BillerAdapter(Protocol):
    async def inquire(self, request: InquiryRequest) -> InquiryResult: ...

    async def pay(self, request: PaymentRequest) -> PaymentResult: ...

    async def query(self, biller_reference: str) -> PaymentResult: ...
