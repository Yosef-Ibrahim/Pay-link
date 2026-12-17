import asyncio
import hashlib
import hmac
import json
import os
from decimal import Decimal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

app = FastAPI(title="ElectroCo Mock", version="1.0")
payments: dict[str, dict[str, str]] = {}
v2_payments: dict[str, dict[str, str | int]] = {}


class InquiryRequest(BaseModel):
    service: str = Field(min_length=1)
    customer: dict[str, str]


class PaymentRequest(InquiryRequest):
    payment_reference: str = Field(min_length=1)
    amount: Decimal = Field(gt=0)


def _delay_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("ELECTROCO_RESPONSE_DELAY_SECONDS", "0")))
    except ValueError:
        return 0.0


async def _maybe_delay() -> None:
    delay = _delay_seconds()
    if delay:
        await asyncio.sleep(delay)


def _simulate_failure() -> bool:
    return os.getenv("ELECTROCO_SIMULATE_FAILURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/inquiries")
async def inquire(request: InquiryRequest) -> dict[str, str]:
    await _maybe_delay()
    meter_number = request.customer.get("meter_number")
    if not meter_number:
        raise HTTPException(status_code=422, detail="meter_number is required")
    return {"amount": "350.00", "reference": f"electro-{meter_number}"}


@app.post("/payments")
async def pay(request: PaymentRequest) -> dict[str, str]:
    await _maybe_delay()
    reference = f"electro-{uuid4().hex}"
    if _simulate_failure():
        result = {
            "status": "failed",
            "reference": reference,
            "message": "Simulated biller refusal",
        }
    else:
        result = {
            "status": "paid",
            "reference": reference,
            "message": "Payment completed",
        }
    payments[reference] = result
    return result


@app.get("/payments/{payment_reference}")
async def query(payment_reference: str) -> dict[str, str]:
    await _maybe_delay()
    result = payments.get(payment_reference)
    if result is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return result


@app.post("/v2/inquiries")
async def inquire_v2(request: Request) -> JSONResponse:
    await _maybe_delay()
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    customer_data = payload.get("customer_data")
    if not isinstance(customer_data, dict):
        raise HTTPException(status_code=422, detail="customer_data is required")
    meter_number = customer_data.get("meter_number")
    if not isinstance(meter_number, str) or not meter_number:
        raise HTTPException(status_code=422, detail="meter_number is required")
    return JSONResponse(
        {
            "due_piasters": 35000,
            "biller_txn_id": f"electro-v2-{meter_number}",
            "currency": "EGP",
        }
    )


@app.post("/v2/payments")
async def pay_v2(request: Request) -> JSONResponse:
    await _maybe_delay()
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    client_reference = payload.get("client_reference")
    amount_piasters = payload.get("amount_piasters")
    if (
        not isinstance(client_reference, str)
        or isinstance(amount_piasters, bool)
        or not isinstance(amount_piasters, int)
        or amount_piasters <= 0
    ):
        raise HTTPException(status_code=422, detail="Invalid payment request")
    biller_reference = f"electro-v2-{uuid4().hex}"
    result: dict[str, str | int] = {
        "result": "failed" if _simulate_failure() else "paid",
        "biller_txn_id": biller_reference,
        "message": (
            "Simulated biller refusal"
            if _simulate_failure()
            else f"Payment {client_reference} completed"
        ),
    }
    v2_payments[biller_reference] = result
    return JSONResponse(result)


@app.get("/v2/payments/{biller_reference}")
async def query_v2(biller_reference: str, request: Request) -> JSONResponse:
    await _maybe_delay()
    payload = await _verified_payload(request)
    if isinstance(payload, JSONResponse):
        return payload
    result = v2_payments.get(biller_reference)
    if result is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return JSONResponse(result)


async def _verified_payload(request: Request) -> dict[str, object] | JSONResponse:
    secret = os.getenv("ELECTROCO_V2_SIGNING_SECRET")
    if not secret:
        return JSONResponse(
            status_code=503, content={"detail": "ElectroCo v2 signing is not configured"}
        )
    body = await request.body()
    canonical_request = f"{request.method}\n{request.url.path}\n".encode() + body
    expected_signature = hmac.new(secret.encode(), canonical_request, hashlib.sha256).hexdigest()
    supplied_signature = request.headers.get("X-Signature", "")
    if not hmac.compare_digest(supplied_signature, expected_signature):
        return JSONResponse(status_code=401, content={"detail": "Invalid request signature"})
    try:
        payload = json.loads(body) if body else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Malformed JSON request") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Request body must be a JSON object")
    return payload
