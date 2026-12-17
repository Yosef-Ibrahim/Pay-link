"""Helpers the tests share: moving money the way the API now requires.

A wallet is only credited from a funding source, so every test that needs a
funded wallet adds a mock card first and names it on the top-up.
"""

from __future__ import annotations

from typing import Any

ADMIN = {"X-Admin-Token": "test-admin-token"}


def add_funding_source(
    client: Any,
    *,
    owner_type: str,
    owner_id: Any,
    headers: dict[str, str] | None = None,
    kind: str = "card",
    last4: str = "4242",
) -> dict[str, Any]:
    """Add a mock card (or bank account) for a customer or an agent."""
    response = client.post(
        "/funding-sources",
        headers=dict(headers or ADMIN),
        json={
            "owner_type": owner_type,
            "owner_id": str(owner_id),
            "kind": kind,
            "last4": last4,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def fund_wallet(
    client: Any,
    wallet: dict[str, Any],
    amount: str,
    *,
    headers: dict[str, str] | None = None,
    last4: str = "4242",
    idempotency_key: str | None = None,
) -> Any:
    """Top up ``wallet`` from a fresh funding source and return the response."""
    header_values = dict(headers or ADMIN)
    source = add_funding_source(
        client,
        owner_type=wallet["owner_type"],
        owner_id=wallet["owner_id"],
        headers=header_values,
        last4=last4,
    )
    if idempotency_key is not None:
        header_values["Idempotency-Key"] = idempotency_key
    return client.post(
        f"/wallets/{wallet['id']}/top-ups",
        headers=header_values,
        json={"amount": amount, "funding_source_id": source["id"]},
    )


def fund_wallet_id(
    client: Any,
    wallet_id: Any,
    amount: str,
    *,
    headers: dict[str, str] | None = None,
    last4: str = "4242",
) -> Any:
    """Same as ``fund_wallet`` when only the wallet id is at hand."""
    header_values = dict(headers or ADMIN)
    wallet = client.get(f"/wallets/{wallet_id}", headers=header_values).json()
    return fund_wallet(client, wallet, amount, headers=header_values, last4=last4)
