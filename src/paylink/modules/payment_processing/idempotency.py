"""Idempotency: one key, one charge.

The key is scoped to the customer that sends it (``<customer id>:<key>``), so
two customers can never collide. The request payload is stored as a SHA-256
hash and the response the first request produced is stored next to it.

* same key + same hash: the stored response is replayed, no second payment and
  no second debit;
* same key + different hash: a conflict (HTTP 409), nothing is charged;
* no key: the request is processed normally (the client has given up its
  protection against a double submit).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.modules.payment_processing.models import IdempotencyRecord

__all__ = ["IdempotencyConflict", "IdempotencyRecord", "IdempotencyStore", "request_hash"]


class IdempotencyConflict(Exception):
    """The key was already used with a different request payload."""


def request_hash(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyStore:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def scoped_key(account_id: UUID, key: str) -> str:
        return f"{account_id}:{key}"

    def find(self, account_id: UUID, key: str) -> IdempotencyRecord | None:
        return self._session.scalar(
            select(IdempotencyRecord)
            .where(IdempotencyRecord.key == self.scoped_key(account_id, key))
            .execution_options(populate_existing=True)
        )

    def remember(
        self,
        account_id: UUID,
        key: str,
        payload_hash: str,
        payment_id: UUID,
    ) -> IdempotencyRecord:
        record = IdempotencyRecord(
            key=self.scoped_key(account_id, key),
            request_hash=payload_hash,
            payment_id=payment_id,
        )
        self._session.add(record)
        self._session.flush()
        return record
