"""Funding sources: the money in a wallet has to come from somewhere.

Every test names the failure it prevents: a wallet credited from nowhere, a
decline that still moves money, a retry that pulls the same money twice, or a
ledger whose two sides stop matching.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from support import add_funding_source

from paylink.modules.accounts_wallet.funding import FundingService
from paylink.modules.accounts_wallet.models import (
    FundingSourceRecord,
    FundingTransactionRecord,
    LedgerEntryRecord,
)
from paylink.modules.accounts_wallet.service import WalletService

ADMIN = {"X-Admin-Token": "test-admin-token"}


@pytest.fixture
def api(console_api: SimpleNamespace) -> SimpleNamespace:
    """The app with a private copy of config/ and an in-memory database."""
    return console_api


def _customer_with_wallet(api: SimpleNamespace) -> tuple[dict, dict]:
    customer = api.client.post("/customers", json={"password": "test-password-1"}).json()
    wallet = api.client.post(
        "/wallets", headers=ADMIN, json={"owner_type": "customer", "owner_id": customer["id"]}
    ).json()
    return customer, wallet


def _top_up(api: SimpleNamespace, wallet_id: str, amount: str, source_id: str | None, key: str):
    body: dict[str, str] = {"amount": amount}
    if source_id is not None:
        body["funding_source_id"] = source_id
    return api.client.post(
        f"/wallets/{wallet_id}/top-ups",
        headers={**ADMIN, "Idempotency-Key": key},
        json=body,
    )


def _wallet_total(api: SimpleNamespace, wallet_id: str) -> Decimal:
    return Decimal(api.client.get(f"/wallets/{wallet_id}", headers=ADMIN).json()["total"])


def _source(api: SimpleNamespace, customer_id: str, last4: str = "4242") -> dict:
    return add_funding_source(
        api.client, owner_type="customer", owner_id=customer_id, headers=ADMIN, last4=last4
    )


# --------------------------------------------------------------------------- #
# a top-up needs a funding source
# --------------------------------------------------------------------------- #


def test_a_top_up_without_a_funding_source_is_refused(api: SimpleNamespace) -> None:
    _, wallet = _customer_with_wallet(api)

    refused = _top_up(api, wallet["id"], "100.00", None, "no-source-1")

    assert refused.status_code == 400
    assert "funding source" in refused.json()["detail"].lower()
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")
    with api.factory() as session:
        assert list(session.scalars(select(LedgerEntryRecord))) == []
        assert list(session.scalars(select(FundingTransactionRecord))) == []


def test_an_unknown_funding_source_is_a_404(api: SimpleNamespace) -> None:
    _, wallet = _customer_with_wallet(api)

    answer = _top_up(api, wallet["id"], "100.00", str(uuid4()), "unknown-source-1")

    assert answer.status_code == 404
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")


def test_a_funding_source_of_another_customer_is_refused(api: SimpleNamespace) -> None:
    _, wallet = _customer_with_wallet(api)
    other_customer, _ = _customer_with_wallet(api)
    foreign = _source(api, other_customer["id"])

    answer = _top_up(api, wallet["id"], "100.00", foreign["id"], "foreign-source-1")

    assert answer.status_code == 403
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")


def test_a_removed_funding_source_cannot_fund_anything(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    source = _source(api, customer["id"])

    assert api.client.delete(f"/funding-sources/{source['id']}", headers=ADMIN).status_code == 204
    answer = _top_up(api, wallet["id"], "100.00", source["id"], "removed-source-1")

    assert answer.status_code == 409
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")


def test_the_top_up_limits_come_from_config(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    source = _source(api, customer["id"])

    below = _top_up(api, wallet["id"], "9.99", source["id"], "limit-low-1")
    above = _top_up(api, wallet["id"], "20000.01", source["id"], "limit-high-1")

    assert below.status_code == 422
    assert above.status_code == 422
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")


# --------------------------------------------------------------------------- #
# the three outcomes of the mock provider
# --------------------------------------------------------------------------- #


def test_a_declined_top_up_writes_nothing_to_the_wallet(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    declining = _source(api, customer["id"], last4="0002")

    answer = _top_up(api, wallet["id"], "100.00", declining["id"], "decline-1")

    assert answer.status_code == 402
    assert "declined" in answer.json()["detail"].lower()
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")
    with api.factory() as session:
        transaction = session.scalar(select(FundingTransactionRecord))
        assert transaction is not None
        assert transaction.status == "declined"
        assert transaction.wallet_entry_id is None
        assert transaction.source_entry_id is None
        assert "declined" in str(transaction.failure_reason).lower()
        assert session.scalars(select(LedgerEntryRecord)).all() == []
        # Nothing was spent on the source either.
        assert FundingService(session).available(
            session.get(FundingSourceRecord, UUID(declining["id"]))
        ) == Decimal("5000.00")


def test_a_top_up_above_the_source_balance_declines_for_insufficient_funds(
    api: SimpleNamespace,
) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])

    answer = _top_up(api, wallet["id"], "9000.00", card["id"], "insufficient-1")

    assert answer.status_code == 402
    assert "insufficient funds" in answer.json()["detail"].lower()
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")


def test_a_provider_failure_is_reported_and_credits_nothing(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    failing = _source(api, customer["id"], last4="0003")

    answer = _top_up(api, wallet["id"], "100.00", failing["id"], "failure-1")

    assert answer.status_code == 502
    assert "provider" in answer.json()["detail"].lower()
    assert _wallet_total(api, wallet["id"]) == Decimal("0.00")
    with api.factory() as session:
        transaction = session.scalar(select(FundingTransactionRecord))
        assert transaction is not None
        assert transaction.status == "failed"
        assert session.scalars(select(LedgerEntryRecord)).all() == []


# --------------------------------------------------------------------------- #
# a successful top-up writes both sides
# --------------------------------------------------------------------------- #


def test_a_successful_top_up_writes_both_ledger_sides(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])

    answer = _top_up(api, wallet["id"], "250.00", card["id"], "success-1")

    assert answer.status_code == 201
    body = answer.json()
    assert body["status"] == "succeeded"
    assert body["total"] == "250.00"
    assert body["provider_reference"].startswith("MOCK-")
    with api.factory() as session:
        transaction = session.get(FundingTransactionRecord, UUID(body["transaction_id"]))
        assert transaction is not None
        assert transaction.status == "succeeded"
        credit = session.get(LedgerEntryRecord, transaction.wallet_entry_id)
        debit = session.get(LedgerEntryRecord, transaction.source_entry_id)
        assert credit is not None and debit is not None
        assert credit.entry_type == "top_up"
        assert credit.wallet_id == UUID(wallet["id"])
        assert credit.funding_source_id is None
        assert debit.entry_type == "funding_debit"
        assert debit.funding_source_id == UUID(card["id"])
        assert debit.wallet_id is None
        assert Decimal(credit.amount) == Decimal(debit.amount) == Decimal("250.00")
        # The source paid 250 of its 5000, and the wallet holds exactly that.
        source = session.get(FundingSourceRecord, UUID(card["id"]))
        assert FundingService(session).available(source) == Decimal("4750.00")
        assert WalletService(session).balance(UUID(wallet["id"])).total == Decimal("250.00")


def test_the_two_ledgers_show_their_own_side(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])
    assert _top_up(api, wallet["id"], "120.00", card["id"], "sides-1").status_code == 201

    wallet_ledger = api.client.get(f"/wallets/{wallet['id']}/ledger", headers=ADMIN).json()
    source_ledger = api.client.get(f"/funding-sources/{card['id']}/ledger", headers=ADMIN).json()

    assert [entry["entry_type"] for entry in wallet_ledger] == ["top_up"]
    assert [entry["entry_type"] for entry in source_ledger] == ["funding_debit"]
    assert wallet_ledger[0]["amount"] == source_ledger[0]["amount"] == "120.00"


def test_a_retried_top_up_with_the_same_key_pulls_the_money_once(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])

    first = _top_up(api, wallet["id"], "250.00", card["id"], "retry-1")
    second = _top_up(api, wallet["id"], "250.00", card["id"], "retry-1")

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["replayed"] is True
    assert second.json()["transaction_id"] == first.json()["transaction_id"]
    assert second.json()["entry_id"] == first.json()["entry_id"]
    assert _wallet_total(api, wallet["id"]) == Decimal("250.00")
    with api.factory() as session:
        assert len(session.scalars(select(FundingTransactionRecord)).all()) == 1
        assert len(session.scalars(select(LedgerEntryRecord)).all()) == 2
        source = session.get(FundingSourceRecord, UUID(card["id"]))
        assert FundingService(session).available(source) == Decimal("4750.00")


def test_the_same_key_with_a_different_amount_is_a_conflict(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])
    assert _top_up(api, wallet["id"], "250.00", card["id"], "conflict-1").status_code == 201

    changed = _top_up(api, wallet["id"], "300.00", card["id"], "conflict-1")

    assert changed.status_code == 409
    assert _wallet_total(api, wallet["id"]) == Decimal("250.00")


def test_a_decline_is_replayed_too(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    declining = _source(api, customer["id"], last4="0002")

    first = _top_up(api, wallet["id"], "100.00", declining["id"], "decline-retry-1")
    second = _top_up(api, wallet["id"], "100.00", declining["id"], "decline-retry-1")

    assert first.status_code == 402
    assert second.status_code == 402
    with api.factory() as session:
        assert len(session.scalars(select(FundingTransactionRecord)).all()) == 1


# --------------------------------------------------------------------------- #
# who may add and read a funding source
# --------------------------------------------------------------------------- #


def test_a_customer_adds_and_reads_only_its_own_funding_sources(api: SimpleNamespace) -> None:
    registered = api.client.post("/customers", json={"password": "test-password-1"}).json()
    headers = {"Authorization": f"Bearer {registered['access_token']}"}
    wallet = api.client.post(
        "/wallets",
        headers=headers,
        json={"owner_type": "customer", "owner_id": registered["id"]},
    ).json()

    added = api.client.post(
        "/funding-sources",
        headers=headers,
        json={
            "owner_type": "customer",
            "owner_id": registered["id"],
            "kind": "bank_account",
            "last4": "9876",
        },
    )
    listed = api.client.get(f"/wallets/{wallet['id']}/funding-sources", headers=headers)

    assert added.status_code == 201
    assert added.json()["kind"] == "bank_account"
    assert added.json()["reference"].endswith("9876")
    assert added.json()["available"] == "50000.00"
    assert [source["id"] for source in listed.json()] == [added.json()["id"]]

    stranger = api.client.post("/customers", json={"password": "test-password-2"}).json()
    stranger_headers = {"Authorization": f"Bearer {stranger['access_token']}"}
    assert (
        api.client.get(
            f"/funding-sources/{added.json()['id']}", headers=stranger_headers
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            "/funding-sources",
            headers=stranger_headers,
            json={
                "owner_type": "customer",
                "owner_id": registered["id"],
                "kind": "card",
            },
        ).status_code
        == 403
    )


def test_an_anonymous_caller_cannot_add_a_funding_source(api: SimpleNamespace) -> None:
    registered = api.client.post("/customers", json={"password": "test-password-1"}).json()

    answer = api.client.post(
        "/funding-sources",
        json={"owner_type": "customer", "owner_id": registered["id"], "kind": "card"},
    )

    assert answer.status_code == 401


# --------------------------------------------------------------------------- #
# the console screen and the two sides, added up
# --------------------------------------------------------------------------- #


def test_the_console_lists_funding_sources_with_their_two_balances(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])
    assert _top_up(api, wallet["id"], "400.00", card["id"], "console-1").status_code == 201

    page = api.client.get("/admin/funding-sources", headers=ADMIN).json()

    assert page["total"] == 1
    row = page["items"][0]
    assert row["reference"].endswith("4242")
    assert row["opening_balance"] == "5000.00"
    assert row["funded_total"] == "400.00"
    assert row["available"] == "4600.00"
    assert row["wallet_id"] == wallet["id"]
    assert page["succeeded"] == 1
    assert page["reconciliation"]["ok"] is True
    assert page["reconciliation"]["debits"] == page["reconciliation"]["credits"] == "400.00"


def test_the_reconciliation_notices_a_missing_side(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    card = _source(api, customer["id"])
    body = _top_up(api, wallet["id"], "250.00", card["id"], "reconcile-1").json()

    with api.factory() as session:
        assert FundingService(session).reconcile().ok is True
        debit = session.get(LedgerEntryRecord, UUID(body["source_entry_id"]))
        session.delete(debit)
        session.commit()

    with api.factory() as session:
        summary = FundingService(session).reconcile()
    assert summary.ok is False
    assert summary.unmatched == 1
    assert summary.credits == Decimal("0.00")


def test_a_credit_with_no_funding_transaction_is_reported(api: SimpleNamespace) -> None:
    customer, wallet = _customer_with_wallet(api)
    with api.factory() as session:
        WalletService(session).top_up(UUID(wallet["id"]), Decimal("50.00"))
        session.commit()

    with api.factory() as session:
        summary = FundingService(session).reconcile()

    assert summary.unfunded_credits == 1
