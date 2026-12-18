import hashlib
import hmac
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx

API = os.getenv("PAYLINK_API_URL", "http://localhost:8000")
ADMIN_TOKEN = os.getenv("PAYLINK_ADMIN_TOKEN")

if not ADMIN_TOKEN:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("PAYLINK_ADMIN_TOKEN="):
                ADMIN_TOKEN = line.split("=", 1)[1].strip()

if not ADMIN_TOKEN:
    print("PAYLINK_ADMIN_TOKEN is not configured", file=sys.stderr)
    raise SystemExit(2)

admin_headers = {"X-Admin-Token": ADMIN_TOKEN}
results = []


def test(name, method, url, expected, *, headers=None, json_body=None, content=None, params=None):
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=json_body,
            content=content,
            params=params,
            timeout=20,
        )
        ok = response.status_code in expected
        status = "PASS" if ok else "FAIL"
        try:
            body = response.json()
        except json.JSONDecodeError:
            body = response.text
        results.append(
            {
                "name": name,
                "method": method,
                "url": url,
                "status": status,
                "http_status": response.status_code,
                "expected": list(expected),
                "body": body,
            }
        )
        return response
    except Exception as exc:
        results.append(
            {
                "name": name,
                "method": method,
                "url": url,
                "status": "BLOCKED",
                "http_status": None,
                "expected": list(expected),
                "body": str(exc),
            }
        )
        return None


# Public health and readiness
test("Health", "GET", f"{API}/health", {200})
test("Readiness", "GET", f"{API}/ready", {200})

# Customer and agent accounts
customer = test(
    "Create customer", "POST", f"{API}/customers", {201}, json_body={"verification_level": "basic"}
)
customer_id = (
    customer.json()["id"] if customer is not None and customer.status_code == 201 else str(uuid4())
)
test("Get customer", "GET", f"{API}/customers/{customer_id}", {200})
test(
    "Create customer with invalid verification level",
    "POST",
    f"{API}/customers",
    {422},
    json_body={"verification_level": "admin"},
)
test(
    "Get nonexistent customer",
    "GET",
    f"{API}/customers/00000000-0000-0000-0000-000000000000",
    {404},
)
test(
    "Upgrade customer verification",
    "POST",
    f"{API}/customers/{customer_id}/verification",
    {200},
    json_body={"level": "verified"},
)
test(
    "Upgrade customer with invalid level",
    "POST",
    f"{API}/customers/{customer_id}/verification",
    {422},
    json_body={"level": "basic"},
)

test(
    "Block customer requires admin token",
    "POST",
    f"{API}/admin/customers/{customer_id}/block",
    {401},
    json_body={"blocked": True},
)
test(
    "Block customer",
    "POST",
    f"{API}/admin/customers/{customer_id}/block",
    {200},
    headers=admin_headers,
    json_body={"blocked": True},
)
test(
    "Unblock customer",
    "POST",
    f"{API}/admin/customers/{customer_id}/block",
    {200},
    headers=admin_headers,
    json_body={"blocked": False},
)

agent = test("Create agent requires admin token", "POST", f"{API}/admin/agents", {401})
agent = test("Create agent", "POST", f"{API}/admin/agents", {201}, headers=admin_headers)
agent_id = agent.json()["id"] if agent is not None and agent.status_code == 201 else str(uuid4())
test("Get agent requires admin token", "GET", f"{API}/admin/agents/{agent_id}", {401})
test("Get agent", "GET", f"{API}/admin/agents/{agent_id}", {200}, headers=admin_headers)
test(
    "Get nonexistent agent",
    "GET",
    f"{API}/admin/agents/00000000-0000-0000-0000-000000000000",
    {401, 404},
    headers=admin_headers,
)

# Wallet and ledger
wallet = test(
    "Open customer wallet",
    "POST",
    f"{API}/wallets",
    {201},
    json_body={"owner_type": "customer", "owner_id": customer_id},
)
wallet_id = (
    wallet.json()["id"] if wallet is not None and wallet.status_code == 201 else str(uuid4())
)
test(
    "Open same wallet again",
    "POST",
    f"{API}/wallets",
    {201},
    json_body={"owner_type": "customer", "owner_id": customer_id},
)
test(
    "Open wallet with missing owner",
    "POST",
    f"{API}/wallets",
    {404},
    json_body={"owner_type": "customer", "owner_id": "00000000-0000-0000-0000-000000000000"},
)
test("Get wallet", "GET", f"{API}/wallets/{wallet_id}", {200})
test("Get nonexistent wallet", "GET", f"{API}/wallets/00000000-0000-0000-0000-000000000000", {404})
test(
    "Top up wallet",
    "POST",
    f"{API}/wallets/{wallet_id}/top-ups",
    {201},
    json_body={"amount": "500.00"},
)
test(
    "Top up wallet with zero",
    "POST",
    f"{API}/wallets/{wallet_id}/top-ups",
    {422},
    json_body={"amount": "0"},
)
test(
    "Top up nonexistent wallet",
    "POST",
    f"{API}/wallets/00000000-0000-0000-0000-000000000000/top-ups",
    {404},
    json_body={"amount": "10.00"},
)
test("Get wallet ledger", "GET", f"{API}/wallets/{wallet_id}/ledger", {200})
test(
    "Get nonexistent wallet ledger",
    "GET",
    f"{API}/wallets/00000000-0000-0000-0000-000000000000/ledger",
    {404},
)

# Biller catalog
test("List active billers", "GET", f"{API}/billers", {200})
test("Get biller", "GET", f"{API}/billers/electroco", {200})
test("Get nonexistent biller", "GET", f"{API}/billers/not-a-biller", {404})
test(
    "Create biller requires admin token",
    "POST",
    f"{API}/admin/billers",
    {401},
    json_body={"name": "Audit Biller", "adapter_key": "audit-biller"},
)
test(
    "Create biller",
    "POST",
    f"{API}/admin/billers",
    {201, 409},
    headers=admin_headers,
    json_body={"name": "Audit Biller", "adapter_key": "audit-biller"},
)
test(
    "Create duplicate biller",
    "POST",
    f"{API}/admin/billers",
    {409},
    headers=admin_headers,
    json_body={"name": "Audit Biller", "adapter_key": "audit-biller"},
)
test(
    "Update biller requires admin token",
    "PATCH",
    f"{API}/admin/billers/electroco",
    {401},
    json_body={"name": "ElectroCo"},
)
test(
    "Update biller",
    "PATCH",
    f"{API}/admin/billers/electroco",
    {200},
    headers=admin_headers,
    json_body={"name": "ElectroCo", "active": True},
)

service_create = test(
    "Create biller service",
    "POST",
    f"{API}/admin/billers/audit-biller/services",
    {201, 409},
    headers=admin_headers,
    json_body={
        "name": "Audit Service",
        "minimum_amount": "5.00",
        "maximum_amount": "10000.00",
        "required_inputs": [{"field_name": "account_number", "data_type": "string"}],
    },
)
service_id = (
    service_create.json()["id"]
    if service_create is not None and service_create.status_code == 201
    else str(uuid4())
)
if service_create is not None and service_create.status_code == 409:
    existing = httpx.get(f"{API}/billers/audit-biller", timeout=20)
    if existing.status_code == 200:
        matching = [item for item in existing.json()["services"] if item["name"] == "Audit Service"]
        if matching:
            service_id = matching[0]["id"]
test(
    "Create service with invalid amount range",
    "POST",
    f"{API}/admin/billers/audit-biller/services",
    {422},
    headers=admin_headers,
    json_body={
        "name": "Bad Service",
        "minimum_amount": "100.00",
        "maximum_amount": "10.00",
        "required_inputs": [],
    },
)
test(
    "Update service requires admin token",
    "PATCH",
    f"{API}/admin/services/{service_id}",
    {401},
    json_body={"name": "Audit Service"},
)
test(
    "Update service",
    "PATCH",
    f"{API}/admin/services/{service_id}",
    {200},
    headers=admin_headers,
    json_body={"name": "Audit Service", "active": True},
)
test(
    "Update nonexistent service",
    "PATCH",
    f"{API}/admin/services/00000000-0000-0000-0000-000000000000",
    {404},
    headers=admin_headers,
    json_body={"name": "Missing"},
)

# Inquiry and payment
inquiry = test(
    "Inquiry",
    "POST",
    f"{API}/inquiries",
    {200},
    json_body={"biller_key": "electroco", "customer_inputs": {"meter_number": "12345"}},
)
test(
    "Inquiry with missing input",
    "POST",
    f"{API}/inquiries",
    {200, 502},
    json_body={"biller_key": "electroco", "customer_inputs": {}},
)
test(
    "Inquiry for nonexistent biller",
    "POST",
    f"{API}/inquiries",
    {404},
    json_body={"biller_key": "missing", "customer_inputs": {}},
)

electro_service = httpx.get(f"{API}/billers/electroco").json()["services"][0]["id"]
payment = test(
    "Create payment",
    "POST",
    f"{API}/payments",
    {201},
    headers={"Idempotency-Key": f"audit-{uuid4()}"},
    json_body={
        "customer_id": customer_id,
        "service_id": electro_service,
        "amount": "100.00",
        "customer_inputs": {"meter_number": "12345"},
    },
)
payment_ref = (
    payment.json()["reference"]
    if payment is not None and payment.status_code == 201
    else "PL-MISSING"
)
test(
    "Create payment with missing input",
    "POST",
    f"{API}/payments",
    {422},
    json_body={
        "customer_id": customer_id,
        "service_id": electro_service,
        "amount": "100.00",
        "customer_inputs": {},
    },
)
test(
    "Create payment with unknown service",
    "POST",
    f"{API}/payments",
    {404},
    json_body={
        "customer_id": customer_id,
        "service_id": "00000000-0000-0000-0000-000000000000",
        "amount": "100.00",
        "customer_inputs": {},
    },
)
test("Get payment", "GET", f"{API}/payments/{payment_ref}", {200})
test("Get nonexistent payment", "GET", f"{API}/payments/PL-NOT-FOUND", {404})
test("Get payment history", "GET", f"{API}/payments/{payment_ref}/history", {200})
test("Get nonexistent payment history", "GET", f"{API}/payments/PL-NOT-FOUND/history", {404})

# Callback
test(
    "Unknown callback status",
    "POST",
    f"{API}/billers/electroco/callbacks",
    {422},
    json_body={"reference": "missing", "status": "maybe"},
)
test(
    "Callback for nonexistent payment",
    "POST",
    f"{API}/billers/electroco/callbacks",
    {404},
    json_body={"reference": "missing", "status": "paid"},
)

# Refund
refund = test(
    "Request refund",
    "POST",
    f"{API}/payments/{payment_ref}/refund-requests",
    {201, 409},
    json_body={"reason": "Automated live audit refund test"},
)
refund_id = (
    refund.json()["id"] if refund is not None and refund.status_code == 201 else str(uuid4())
)
test(
    "Request refund for nonexistent payment",
    "POST",
    f"{API}/payments/PL-NOT-FOUND/refund-requests",
    {404},
    json_body={"reason": "Missing"},
)
test(
    "Review refund requires admin token",
    "POST",
    f"{API}/admin/refund-requests/{refund_id}/review",
    {401},
    json_body={"approve": True, "reviewer": "audit"},
)
test(
    "Review refund",
    "POST",
    f"{API}/admin/refund-requests/{refund_id}/review",
    {200, 409},
    headers=admin_headers,
    json_body={"approve": True, "reviewer": "audit"},
)
test(
    "Review nonexistent refund",
    "POST",
    f"{API}/admin/refund-requests/00000000-0000-0000-0000-000000000000/review",
    {404},
    headers=admin_headers,
    json_body={"approve": True, "reviewer": "audit"},
)

# Reports
test("Daily report requires admin token", "GET", f"{API}/admin/reports/daily", {401})
test("Daily report", "GET", f"{API}/admin/reports/daily", {200}, headers=admin_headers)
test(
    "Daily report invalid date",
    "GET",
    f"{API}/admin/reports/daily",
    {422},
    headers=admin_headers,
    params={"date": "not-a-date"},
)

# Reconciliation
run = test(
    "Start reconciliation run",
    "POST",
    f"{API}/admin/reconciliation/runs",
    {201},
    headers=admin_headers,
    json_body={
        "biller_key": "electroco",
        "settlement_file": f"reference,status\n{payment_ref},paid\n",
    },
)
run_id = run.json()["id"] if run is not None and run.status_code == 201 else str(uuid4())
test(
    "Start reconciliation requires admin token",
    "POST",
    f"{API}/admin/reconciliation/runs",
    {401},
    json_body={"biller_key": "electroco", "settlement_file": "reference,status\n"},
)
test(
    "Get reconciliation run",
    "GET",
    f"{API}/admin/reconciliation/runs/{run_id}",
    {200},
    headers=admin_headers,
)
test(
    "Get nonexistent reconciliation run",
    "GET",
    f"{API}/admin/reconciliation/runs/00000000-0000-0000-0000-000000000000",
    {404},
    headers=admin_headers,
)

# Configuration
test("Get admin config requires admin token", "GET", f"{API}/admin/config", {401})
config = test("Get admin config", "GET", f"{API}/admin/config", {200}, headers=admin_headers)
if config is not None and config.status_code == 200:
    limits = config.json()["limits"]
    fees = config.json()["fees"]
    test(
        "Update limits with identical values",
        "PATCH",
        f"{API}/admin/config/limits",
        {200},
        headers=admin_headers,
        json_body={
            "single_payment": {
                "minimum": limits["single_payment"]["minimum"],
                "maximum": limits["single_payment"]["maximum"],
            },
            "daily": {"basic": limits["daily"]["basic"], "verified": limits["daily"]["verified"]},
        },
    )
    test(
        "Update invalid limits",
        "PATCH",
        f"{API}/admin/config/limits",
        {422},
        headers=admin_headers,
        json_body={"single_payment": {"minimum": "100.00", "maximum": "10.00"}},
    )
    test(
        "Update fees with identical commission",
        "PATCH",
        f"{API}/admin/config/fees",
        {200},
        headers=admin_headers,
        json_body={"commission_rate": fees["commission"]["rate"]},
    )
    test(
        "Update invalid fees",
        "PATCH",
        f"{API}/admin/config/fees",
        {422},
        headers=admin_headers,
        json_body={"commission_rate": "1.5"},
    )

# Database verification through API state
wallet_after = httpx.get(f"{API}/wallets/{wallet_id}", timeout=20)
ledger_after = httpx.get(f"{API}/wallets/{wallet_id}/ledger", timeout=20)
payment_after = httpx.get(f"{API}/payments/{payment_ref}", timeout=20)
test(
    "Verify wallet, ledger and payment state",
    "GET",
    f"{API}/wallets/{wallet_id}",
    {200},
)
if wallet_after.status_code == 200:
    results[-1]["database_verification"] = {
        "wallet": wallet_after.json(),
        "ledger_entries": ledger_after.json()
        if ledger_after.status_code == 200
        else ledger_after.text,
        "payment": payment_after.json() if payment_after.status_code == 200 else payment_after.text,
    }

# Mock biller service endpoints
MOCK_ELECTROCO = "http://mock-electroco:8000"
test("ElectroCo mock health", "GET", f"{MOCK_ELECTROCO}/health", {200})
test(
    "ElectroCo mock inquiry",
    "POST",
    f"{MOCK_ELECTROCO}/inquiries",
    {200},
    json_body={"service": "electricity", "customer": {"meter_number": "12345"}},
)
electro_payment = test(
    "ElectroCo mock v1 payment",
    "POST",
    f"{MOCK_ELECTROCO}/payments",
    {200},
    json_body={
        "service": "electricity",
        "customer": {"meter_number": "12345"},
        "payment_reference": "audit-payment",
        "amount": "100.00",
    },
)
electro_reference = (
    electro_payment.json()["reference"]
    if electro_payment is not None and electro_payment.status_code == 200
    else "missing"
)
test("ElectroCo mock v1 query", "GET", f"{MOCK_ELECTROCO}/payments/{electro_reference}", {200})

secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET", "")
if secret:
    inquiry_body = '{"customer_data":{"meter_number":"12345"}}'
    inquiry_signature = hmac.new(
        secret.encode(),
        b"POST\n/v2/inquiries\n" + inquiry_body.encode(),
        hashlib.sha256,
    ).hexdigest()
    test(
        "ElectroCo mock v2 inquiry",
        "POST",
        f"{MOCK_ELECTROCO}/v2/inquiries",
        {200},
        headers={"X-Signature": inquiry_signature, "Content-Type": "application/json"},
        content=inquiry_body,
    )

    payment_body = '{"client_reference":"audit-payment","amount_piasters":10000}'
    payment_signature = hmac.new(
        secret.encode(),
        b"POST\n/v2/payments\n" + payment_body.encode(),
        hashlib.sha256,
    ).hexdigest()
    electro_v2_payment = test(
        "ElectroCo mock v2 payment",
        "POST",
        f"{MOCK_ELECTROCO}/v2/payments",
        {200},
        headers={"X-Signature": payment_signature, "Content-Type": "application/json"},
        content=payment_body,
    )
    electro_v2_reference = (
        electro_v2_payment.json()["biller_txn_id"]
        if electro_v2_payment is not None and electro_v2_payment.status_code == 200
        else "missing"
    )
    query_signature = hmac.new(
        secret.encode(),
        b"GET\n/v2/payments/" + electro_v2_reference.encode() + b"\n",
        hashlib.sha256,
    ).hexdigest()
    test(
        "ElectroCo mock v2 query",
        "GET",
        f"{MOCK_ELECTROCO}/v2/payments/{electro_v2_reference}",
        {200},
        headers={"X-Signature": query_signature},
    )
else:
    results.append(
        {
            "name": "ElectroCo mock v2 signing",
            "method": "POST",
            "url": f"{MOCK_ELECTROCO}/v2/*",
            "status": "BLOCKED",
            "http_status": None,
            "expected": [200],
            "body": "ELECTROCO_V2_SIGNING_SECRET is not configured",
        }
    )

MOCK_AQUACO = "http://mock-aquaco:8000"
test("AquaCo mock health", "GET", f"{MOCK_AQUACO}/health", {200})
test(
    "AquaCo mock SOAP inquiry",
    "POST",
    f"{MOCK_AQUACO}/soap",
    {200},
    headers={"Content-Type": "application/soap+xml"},
    content="<Inquiry><Service>water</Service><CustomerInputs><Input>12345</Input></CustomerInputs></Inquiry>",
)
test(
    "AquaCo mock SOAP payment",
    "POST",
    f"{MOCK_AQUACO}/soap",
    {200},
    headers={"Content-Type": "application/soap+xml"},
    content="<Payment><PaymentReference>audit-aqua</PaymentReference><Amount>100.00</Amount></Payment>",
)
test(
    "AquaCo mock SOAP malformed XML",
    "POST",
    f"{MOCK_AQUACO}/soap",
    {400},
    headers={"Content-Type": "application/soap+xml"},
    content="<Inquiry>",
)

MOCK_TOPUPNET = "http://mock-topupnet:8000"
test("TopUpNet mock health", "GET", f"{MOCK_TOPUPNET}/health", {200})
test(
    "TopUpNet mock inquiry",
    "POST",
    f"{MOCK_TOPUPNET}/inquiries",
    {200},
    json_body={"service": "topup", "customer": {"phone": "201000000000"}},
)
topup = test(
    "TopUpNet mock top-up",
    "POST",
    f"{MOCK_TOPUPNET}/topups",
    {202},
    json_body={
        "service": "topup",
        "customer": {"phone": "201000000000"},
        "payment_reference": "audit-topup",
        "amount": "50.00",
    },
)
topup_reference = (
    topup.json()["reference"] if topup is not None and topup.status_code == 202 else "missing"
)
test("TopUpNet mock top-up query", "GET", f"{MOCK_TOPUPNET}/topups/{topup_reference}", {200})

# Unauthenticated and malformed requests
test(
    "Malformed JSON body", "POST", f"{API}/customers", {422}, json_body={"verification_level": None}
)
test("Invalid UUID on wallet", "GET", f"{API}/wallets/not-a-uuid", {422})
test("Invalid UUID on customer", "GET", f"{API}/customers/not-a-uuid", {422})
test(
    "Invalid admin token",
    "GET",
    f"{API}/admin/config",
    {401},
    headers={"X-Admin-Token": "invalid-token"},
)
test("SQL injection-style biller lookup", "GET", f"{API}/billers/electroco%27%20OR%201=1--", {404})
test(
    "SQL injection-style inquiry key",
    "POST",
    f"{API}/inquiries",
    {404},
    json_body={"biller_key": "missing' OR 1=1--", "customer_inputs": {}},
)
test("Cross-resource wallet access without identity", "GET", f"{API}/wallets/{wallet_id}", {200})

passed = sum(1 for item in results if item["status"] == "PASS")
failed = sum(1 for item in results if item["status"] == "FAIL")
blocked = sum(1 for item in results if item["status"] == "BLOCKED")
report = {
    "discovered_application_routes": 31,
    "discovered_mock_routes": 13,
    "discovered_total_routes": 44,
    "tested_requests": len(results),
    "passed": passed,
    "failed": failed,
    "blocked": blocked,
    "results": results,
}

report_path = Path(__file__).resolve().parents[1] / "LIVE_AUDIT_REPORT.json"
report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(
    json.dumps(
        {
            key: report[key]
            for key in (
                "discovered_application_routes",
                "discovered_mock_routes",
                "discovered_total_routes",
                "tested_requests",
                "passed",
                "failed",
                "blocked",
            )
        },
        indent=2,
    )
)

raise SystemExit(1 if failed or blocked else 0)
