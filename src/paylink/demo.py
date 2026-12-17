"""The live demonstrations for the project discussion.

    python -m paylink.cli demo auth
    python -m paylink.cli demo idempotency
    docker compose stop mock-electroco
    python -m paylink.cli demo breaker
    docker compose start mock-electroco
    python -m paylink.cli demo recover
    python -m paylink.cli demo funding

Every line prints what it asked the API and what came back, so the evidence is
the API's own answer, not a claim in a slide.
"""

from __future__ import annotations

import time
from typing import Any
from uuid import uuid4

import httpx

OK = "ok"
BAD = "MISMATCH"


def _check(label: str, expected: Any, actual: Any) -> bool:
    good = expected == actual
    print(f"  [{OK if good else BAD}] {label}: expected {expected}, got {actual}")
    return good


def _register(client: httpx.Client, password: str) -> dict[str, Any]:
    response = client.post("/customers", json={"password": password})
    response.raise_for_status()
    return response.json()


def _open_wallet(client: httpx.Client, admin: str, customer_id: str) -> str:
    response = client.post(
        "/wallets",
        headers={"X-Admin-Token": admin},
        json={"owner_type": "customer", "owner_id": customer_id},
    )
    response.raise_for_status()
    return response.json()["id"]


def _funding_source(
    client: httpx.Client, admin: str, customer_id: str, last4: str, kind: str = "card"
) -> dict[str, Any]:
    """Add a mock card or bank account: a top-up has to come from somewhere."""
    response = client.post(
        "/funding-sources",
        headers={"X-Admin-Token": admin},
        json={
            "owner_type": "customer",
            "owner_id": customer_id,
            "kind": kind,
            "last4": last4,
        },
    )
    response.raise_for_status()
    return response.json()


def _top_up(
    client: httpx.Client,
    admin: str,
    wallet_id: str,
    amount: str,
    source_id: str | None,
    key: str,
) -> httpx.Response:
    """Credit the wallet from a funding source, the way a real client does."""
    body: dict[str, Any] = {"amount": amount}
    if source_id is not None:
        body["funding_source_id"] = source_id
    return client.post(
        f"/wallets/{wallet_id}/top-ups",
        headers={"X-Admin-Token": admin, "Idempotency-Key": key},
        json=body,
    )


def _wallet_total(client: httpx.Client, admin: str, wallet_id: str) -> str:
    response = client.get(f"/wallets/{wallet_id}", headers={"X-Admin-Token": admin})
    response.raise_for_status()
    return str(response.json()["total"])


def _funded_customer(client: httpx.Client, admin: str, name: str) -> tuple[dict, str]:
    """A customer with a wallet, a mock card and 500.00 in that wallet."""
    customer = _register(client, f"{name}-password-1")
    wallet_id = _open_wallet(client, admin, customer["id"])
    card = _funding_source(client, admin, customer["id"], "4242")
    _top_up(client, admin, wallet_id, "500.00", card["id"], f"{name}-top-up").raise_for_status()
    return customer, wallet_id


def _service_id(client: httpx.Client, biller_key: str = "electroco") -> str:
    response = client.get(f"/billers/{biller_key}")
    response.raise_for_status()
    services = response.json()["services"]
    if not services:
        raise RuntimeError(f"Biller '{biller_key}' has no service in the catalog")
    return services[0]["id"]


def _pay(
    client: httpx.Client,
    token: str,
    customer_id: str,
    service_id: str,
    amount: str,
    key: str,
) -> httpx.Response:
    return client.post(
        "/payments",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key},
        json={
            "customer_id": customer_id,
            "service_id": service_id,
            "amount": amount,
            "customer_inputs": {"meter_number": "12345"},
        },
    )


def demo_auth(client: httpx.Client, admin: str) -> int:
    """Two customers, two tokens, and one customer refused at another's door."""
    print("1. two customers register with their own password")
    alice = _register(client, "alice-password-1")
    bob = _register(client, "bob-password-1")
    print(f"   alice {alice['id']}   bob {bob['id']}")
    print(f"   alice token {alice['access_token'][:28]}...  (expires in {alice['expires_in']} s)")

    alice_headers = {"Authorization": f"Bearer {alice['access_token']}"}
    admin_headers = {"X-Admin-Token": admin}
    print("2. the administrator opens a wallet for each of them")
    alice_wallet = _open_wallet(client, admin, alice["id"])
    bob_wallet = _open_wallet(client, admin, bob["id"])

    print("3. what the API answers")
    results = [
        _check(
            "alice reads her own record",
            200,
            client.get(f"/customers/{alice['id']}", headers=alice_headers).status_code,
        ),
        _check(
            "alice reads bob's record",
            403,
            client.get(f"/customers/{bob['id']}", headers=alice_headers).status_code,
        ),
        _check(
            "alice reads bob's wallet",
            403,
            client.get(f"/wallets/{bob_wallet}", headers=alice_headers).status_code,
        ),
        _check(
            "alice tops up bob's wallet",
            403,
            client.post(
                f"/wallets/{bob_wallet}/top-ups",
                headers=alice_headers,
                json={"amount": "10.00"},
            ).status_code,
        ),
        _check(
            "nobody at all reads bob's wallet",
            401,
            client.get(f"/wallets/{bob_wallet}").status_code,
        ),
        _check(
            "the admin token still reads bob's wallet",
            200,
            client.get(f"/wallets/{bob_wallet}", headers=admin_headers).status_code,
        ),
        _check(
            "login with the wrong password",
            401,
            client.post(
                "/auth/login",
                json={"customer_id": alice["id"], "password": "not-my-password"},
            ).status_code,
        ),
        _check(
            "alice reads her own wallet",
            200,
            client.get(f"/wallets/{alice_wallet}", headers=alice_headers).status_code,
        ),
    ]
    return 0 if all(results) else 1


def demo_idempotency(client: httpx.Client, admin: str) -> int:
    """The same payment posted twice with one key: one payment, one debit."""
    customer, wallet_id = _funded_customer(client, admin, "idem")
    token = customer["access_token"]
    service_id = _service_id(client)

    print("1. the client sends the payment once")
    first = _pay(client, token, customer["id"], service_id, "100.00", "demo-retry-1")
    print(f"   HTTP {first.status_code} {first.json()}")
    print("2. the network drops, the client sends the very same request again")
    second = _pay(client, token, customer["id"], service_id, "100.00", "demo-retry-1")
    print(f"   HTTP {second.status_code} {second.json()}")

    print("3. what the API answered")
    results = [
        _check("the second answer is the first answer", first.json(), second.json()),
        _check(
            "the same payment reference",
            True,
            first.json()["reference"] == second.json()["reference"],
        ),
    ]

    print("4. the same key with a different amount")
    changed = _pay(client, token, customer["id"], service_id, "150.00", "demo-retry-1")
    print(f"   HTTP {changed.status_code} {changed.json()}")
    results.append(_check("a changed body is refused", 409, changed.status_code))

    print("5. the wallet ledger (one hold, one capture: charged once)")
    ledger = client.get(f"/wallets/{wallet_id}/ledger", headers={"X-Admin-Token": admin}).json()
    for entry in ledger:
        print(f"   {entry['entry_type']:<10} {entry['amount']:>8}  {entry['description']}")
    results.append(_check("holds", 1, sum(1 for e in ledger if e["entry_type"] == "hold")))
    results.append(_check("captures", 1, sum(1 for e in ledger if e["entry_type"] == "capture")))
    return 0 if all(results) else 1


def demo_breaker(client: httpx.Client, admin: str) -> int:
    """With the biller down: retries, then the breaker opens and fails fast."""
    inquiry = client.post(
        "/inquiries",
        json={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
    )
    if inquiry.status_code == 200:
        print("The biller still answers. Stop it first:  docker compose stop mock-electroco")
        return 1
    print(f"1. the biller is down (the inquiry answers {inquiry.status_code} after its retries)")
    print("   note: that failed call is failure 1 of 3, so the breaker opens at the third payment")

    customer, wallet_id = _funded_customer(client, admin, "breaker")
    token = customer["access_token"]
    service_id = _service_id(client)
    print("2. four payments while the biller is down")
    for number in range(1, 5):
        started = time.monotonic()
        answer = _pay(client, token, customer["id"], service_id, "10.00", f"breaker-{number}")
        elapsed = (time.monotonic() - started) * 1000
        body = answer.json()
        fast = "circuit" in str(body["reason"])
        print(
            f"   payment {number}: {elapsed:6.0f} ms  state={body['state']:<8}"
            f" {'fail fast' if fast else 'retried'}  {body['reason']}"
        )

    wallet = client.get(f"/wallets/{wallet_id}", headers={"X-Admin-Token": admin}).json()
    print(
        f"3. the wallet: total {wallet['total']} held {wallet['held']}"
        f" available {wallet['available']}"
    )
    print("   every Unknown payment keeps its hold until the re-query worker hears back")
    print("4. now start the biller and run:  python -m paylink.cli demo recover")
    return 0


def demo_recover(client: httpx.Client, admin: str, wait_seconds: int = 21) -> int:
    """Wait out the cool-down, then one probe closes the breaker again."""
    customer, _ = _funded_customer(client, admin, "recovered")
    token = customer["access_token"]
    service_id = _service_id(client)
    print(f"1. waiting {wait_seconds} s for the breaker cool-down (open_seconds)")
    time.sleep(wait_seconds)
    started = time.monotonic()
    answer = _pay(client, token, customer["id"], service_id, "10.00", f"recover-{uuid4().hex[:8]}")
    elapsed = (time.monotonic() - started) * 1000
    body = answer.json()
    print(f"2. one payment: {elapsed:.0f} ms  state={body['state']}  reference={body['reference']}")
    return 0 if body["state"] == "completed" else 1


def demo_funding(client: httpx.Client, admin: str) -> int:
    """Where the money comes from: refused, declined, failed, then one real top-up."""
    admin_headers = {"X-Admin-Token": admin}
    customer = _register(client, "funding-password-1")
    wallet_id = _open_wallet(client, admin, customer["id"])
    print("1. a customer with a wallet and no funding source yet")
    print(f"   customer {customer['id']}  wallet {wallet_id}")

    print("2. a top-up with no funding source: refused, nothing is credited")
    refused = _top_up(client, admin, wallet_id, "250.00", None, "funding-no-source")
    print(f"   HTTP {refused.status_code}  {refused.json()['detail']}")
    print(f"   wallet total {_wallet_total(client, admin, wallet_id)} EGP")

    print("3. the sandbox card that always declines (last4 0002)")
    declining = _funding_source(client, admin, customer["id"], "0002")
    declined = _top_up(client, admin, wallet_id, "250.00", declining["id"], "funding-decline")
    print(f"   HTTP {declined.status_code}  {declined.json()['detail']}")
    print(f"   wallet total {_wallet_total(client, admin, wallet_id)} EGP")

    print("4. the sandbox card the provider cannot reach (last4 0003)")
    failing = _funding_source(client, admin, customer["id"], "0003")
    failed = _top_up(client, admin, wallet_id, "250.00", failing["id"], "funding-failure")
    print(f"   HTTP {failed.status_code}  {failed.json()['detail']}")
    print(f"   wallet total {_wallet_total(client, admin, wallet_id)} EGP")

    print("5. a card that works, asked for more than it holds")
    card = _funding_source(client, admin, customer["id"], "4242")
    print(f"   card {card['reference']}  provider balance {card['available']} EGP")
    too_much = _top_up(client, admin, wallet_id, "9000.00", card["id"], "funding-too-much")
    print(f"   HTTP {too_much.status_code}  {too_much.json()['detail']}")

    print("6. the same card, a top-up it can fund: both sides of the ledger")
    approved = _top_up(client, admin, wallet_id, "250.00", card["id"], "funding-success")
    body = approved.json()
    print(
        f"   HTTP {approved.status_code}  status {body['status']}"
        f"  provider {body['provider_reference']}"
    )
    print(
        f"   wallet credit {body['entry_id']}  source debit {body['source_entry_id']}"
        f"  available {body['available']} EGP"
    )
    source_ledger = client.get(
        f"/funding-sources/{card['id']}/ledger", headers=admin_headers
    ).json()
    wallet_ledger = client.get(f"/wallets/{wallet_id}/ledger", headers=admin_headers).json()
    for entry in source_ledger:
        print(f"   source {card['reference']:<22} {entry['entry_type']:<13} {entry['amount']}")
    for entry in wallet_ledger:
        print(f"   wallet {wallet_id:<22} {entry['entry_type']:<13} {entry['amount']}")

    print("7. the client retries the very same request with the same Idempotency-Key")
    retried = _top_up(client, admin, wallet_id, "250.00", card["id"], "funding-success")
    body = retried.json()
    results = [
        _check("the retry is the first transaction", True, body["replayed"]),
        _check(
            "the same transaction id", approved.json()["transaction_id"], body["transaction_id"]
        ),
        _check("the wallet still holds 250.00", "250.00", _wallet_total(client, admin, wallet_id)),
        _check(
            "one debit on the card",
            1,
            len(client.get(f"/funding-sources/{card['id']}/ledger", headers=admin_headers).json()),
        ),
    ]

    print("8. the two sides, added up")
    summary = client.get("/admin/funding/reconciliation", headers=admin_headers).json()
    print(
        f"   debits {summary['debits']} = credits {summary['credits']}"
        f"  difference {summary['difference']}  unmatched {summary['unmatched']}"
        f"  unfunded credits {summary['unfunded_credits']}"
    )
    results.append(_check("the ledger reconciles", True, summary["ok"]))
    counts = client.get("/admin/funding-sources", headers=admin_headers).json()
    print(
        f"   funding transactions: {counts['succeeded']} succeeded,"
        f" {counts['declined']} declined, {counts['failed']} failed"
    )
    results.append(
        _check(
            "every outcome was exercised at least once",
            True,
            counts["succeeded"] >= 1 and counts["declined"] >= 1 and counts["failed"] >= 1,
        )
    )
    return 0 if all(results) else 1
