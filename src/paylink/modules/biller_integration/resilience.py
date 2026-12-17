"""Retry with exponential backoff and a circuit breaker around biller calls.

Which failures are retried, and why
-----------------------------------
* **The connection could not be opened** (``BillerUnavailableError``: refused,
  DNS, connect timeout). The request never reached the biller, so nothing can
  have moved. Retried for every operation, including a payment.
* **The answer never came after the request was sent** (a read timeout, or a
  connection dropped mid-answer) and **HTTP 429 / 5xx answers**. The biller may
  have processed the request. These are retried for read-only calls (inquiry,
  re-query) and for a payment only when the biller contract says the payment
  call is idempotent by ``payment_reference`` — ``payment_retry_safe: true`` in
  ``config/billers.yaml``. A biller that cannot de-duplicate a repeated payment
  call is never retried, because the customer could be charged twice.
* **A 4xx protocol answer** (400, 401, 404, 422). Deterministic: retrying
  repeats exactly the same failure.
* **A payment whose outcome is Unknown.** Never retried here. The funds stay
  held, the payment stays ``Unknown`` and the re-query worker asks the biller
  again after the configured offsets.

Every number lives in ``config/resilience.yaml``.

The circuit breaker is one per biller key. After ``failure_threshold``
consecutive failed calls it opens: calls fail fast with ``CircuitOpenError``
instead of waiting for the biller. After ``open_seconds`` it half-opens and lets
``half_open_max_calls`` probe through; a success closes it again, a failure
re-opens it for another cool-down. Breaker state lives in the process memory,
so each API worker keeps its own counters.
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from paylink.config import Config
from paylink.modules.biller_integration.contracts import (
    InquiryResult,
    PaymentOutcome,
    PaymentResult,
)
from paylink.modules.biller_integration.errors import (
    BillerIntegrationError,
    BillerProtocolError,
    BillerTransportError,
    BillerUnavailableError,
)

logger = logging.getLogger(__name__)

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"

Result = TypeVar("Result", InquiryResult, PaymentResult)


class CircuitOpenError(BillerIntegrationError):
    """The biller is failing fast: the breaker is open, the call was not sent."""


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with jitter, from ``resilience.retry``."""

    max_attempts: int
    base_delay_ms: int
    max_delay_ms: int
    jitter_ratio: float
    retryable_statuses: frozenset[int]

    @classmethod
    def from_config(cls, config: Config) -> RetryPolicy:
        return cls(
            max_attempts=max(1, config.integer("resilience.retry.max_attempts")),
            base_delay_ms=max(0, config.integer("resilience.retry.base_delay_ms")),
            max_delay_ms=max(0, config.integer("resilience.retry.max_delay_ms")),
            jitter_ratio=float(config.decimal("resilience.retry.jitter_ratio")),
            retryable_statuses=frozenset(
                int(code) for code in config.sequence("resilience.retry.retryable_statuses")
            ),
        )

    def delay_seconds(
        self, attempt: int, random_source: Callable[[], float] = random.random
    ) -> float:
        """Seconds to wait after ``attempt`` failed: base * 2^(n-1), jittered, capped."""
        step = max(1, attempt)
        raw = min(self.base_delay_ms * (2 ** (step - 1)), self.max_delay_ms)
        low = raw * (1.0 - self.jitter_ratio)
        high = min(raw * (1.0 + self.jitter_ratio), self.max_delay_ms)
        chosen = low + (high - low) * random_source()
        return max(0.0, chosen) / 1000.0


@dataclass
class _BreakerState:
    failures: int = 0
    opened_at: float | None = None
    probes: int = 0
    successes: int = 0


class CircuitBreaker:
    """One breaker per biller key: closed -> open -> half open -> closed."""

    def __init__(
        self,
        *,
        failure_threshold: int,
        open_seconds: float,
        half_open_max_calls: int,
        half_open_successes: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._failure_threshold = max(1, failure_threshold)
        self._open_seconds = max(0.0, float(open_seconds))
        self._half_open_max_calls = max(1, half_open_max_calls)
        self._half_open_successes = max(1, half_open_successes)
        self._clock = clock
        self._states: dict[str, _BreakerState] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_config(cls, config: Config, **kwargs: Any) -> CircuitBreaker:
        return cls(
            failure_threshold=config.integer("resilience.circuit_breaker.failure_threshold"),
            open_seconds=float(config.decimal("resilience.circuit_breaker.open_seconds")),
            half_open_max_calls=config.integer("resilience.circuit_breaker.half_open_max_calls"),
            half_open_successes=config.integer("resilience.circuit_breaker.half_open_successes"),
            **kwargs,
        )

    def state(self, biller_key: str) -> str:
        with self._lock:
            state = self._states.get(biller_key)
            if state is None or state.opened_at is None:
                return CLOSED
            if self._clock() - state.opened_at < self._open_seconds:
                return OPEN
            return HALF_OPEN

    def allow(self, biller_key: str) -> bool:
        """True when the call may go out, counting a half-open probe."""
        with self._lock:
            state = self._states.setdefault(biller_key, _BreakerState())
            if state.opened_at is None:
                return True
            if self._clock() - state.opened_at < self._open_seconds:
                return False
            if state.probes >= self._half_open_max_calls:
                return False
            state.probes += 1
            return True

    def record_success(self, biller_key: str) -> None:
        with self._lock:
            state = self._states.setdefault(biller_key, _BreakerState())
            if state.opened_at is None:
                state.failures = 0
                return
            state.successes += 1
            if state.successes >= self._half_open_successes:
                self._states[biller_key] = _BreakerState()

    def record_failure(self, biller_key: str) -> None:
        with self._lock:
            state = self._states.setdefault(biller_key, _BreakerState())
            if state.opened_at is not None:
                # A failed probe re-opens the breaker for another cool-down.
                self._states[biller_key] = _BreakerState(opened_at=self._clock())
                return
            state.failures += 1
            if state.failures >= self._failure_threshold:
                logger.warning("Circuit opened for biller '%s'", biller_key)
                self._states[biller_key] = _BreakerState(opened_at=self._clock())

    def snapshot(self) -> dict[str, str]:
        return {key: self.state(key) for key in list(self._states)}


def is_retryable(error: BaseException, policy: RetryPolicy) -> bool:
    """Whether this failure is worth another attempt at all (see the module docstring)."""
    if isinstance(error, BillerUnavailableError):
        return True
    if isinstance(error, BillerProtocolError):
        return error.status_code in policy.retryable_statuses
    return isinstance(error, BillerTransportError)


class BillerCallGuard:
    """The only way the application calls a biller: retried, then breaker-checked."""

    def __init__(
        self,
        *,
        retry: RetryPolicy,
        breaker: CircuitBreaker,
        payment_retry_safe: Mapping[str, bool],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        random_source: Callable[[], float] = random.random,
    ) -> None:
        self._retry = retry
        self._breaker = breaker
        self._payment_retry_safe = dict(payment_retry_safe)
        self._sleep = sleep
        self._random = random_source

    @classmethod
    def from_config(cls, config: Config, **kwargs: Any) -> BillerCallGuard:
        billers = config.section("billers")
        safe = {
            str(key): bool(spec.get("payment_retry_safe", False))
            for key, spec in billers.items()
            if isinstance(spec, Mapping)
        }
        return cls(
            retry=RetryPolicy.from_config(config),
            breaker=CircuitBreaker.from_config(config),
            payment_retry_safe=safe,
            **kwargs,
        )

    @property
    def breaker(self) -> CircuitBreaker:
        return self._breaker

    def payment_retry_safe(self, biller_key: str) -> bool:
        """Whether this biller's payment contract is idempotent by reference."""
        return self._payment_retry_safe.get(biller_key, False)

    def breaker_state(self, biller_key: str) -> str:
        return self._breaker.state(biller_key)

    async def pay(
        self, biller_key: str, call: Callable[[], Awaitable[PaymentResult]]
    ) -> PaymentResult:
        return await self._run(
            biller_key, call, operation="payment", safe_to_retry=self.payment_retry_safe(biller_key)
        )

    async def inquire(
        self, biller_key: str, call: Callable[[], Awaitable[InquiryResult]]
    ) -> InquiryResult:
        return await self._run(biller_key, call, operation="inquiry", safe_to_retry=True)

    async def query(
        self, biller_key: str, call: Callable[[], Awaitable[PaymentResult]]
    ) -> PaymentResult:
        return await self._run(biller_key, call, operation="re-query", safe_to_retry=True)

    async def _run(
        self,
        biller_key: str,
        call: Callable[[], Awaitable[Result]],
        *,
        operation: str,
        safe_to_retry: bool,
    ) -> Result:
        if not self._breaker.allow(biller_key):
            raise CircuitOpenError(
                f"The circuit for biller '{biller_key}' is open: the biller is failing fast"
            )
        attempt = 1
        while True:
            try:
                result = await call()
            except BillerIntegrationError as error:
                retryable = is_retryable(error, self._retry) and (
                    safe_to_retry or isinstance(error, BillerUnavailableError)
                )
                if retryable and attempt < self._retry.max_attempts:
                    delay = self._retry.delay_seconds(attempt, self._random)
                    logger.warning(
                        "Retrying %s to '%s' in %.3fs after attempt %d/%d: %s",
                        operation,
                        biller_key,
                        delay,
                        attempt,
                        self._retry.max_attempts,
                        error,
                    )
                    await self._sleep(delay)
                    attempt += 1
                    continue
                self._breaker.record_failure(biller_key)
                raise
            if isinstance(result, PaymentResult) and result.outcome is PaymentOutcome.UNKNOWN:
                # The biller never answered. Never retried: the money may have
                # moved, so the payment stays Unknown and is re-queried later.
                self._breaker.record_failure(biller_key)
                return result
            self._breaker.record_success(biller_key)
            return result
