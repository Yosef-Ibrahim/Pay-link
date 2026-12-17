import hashlib
import hmac
import logging
import os
import threading
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="TopUpNet Mock", version="1.0")
topups: dict[str, dict[str, str]] = {}
logger = logging.getLogger(__name__)


class InquiryRequest(BaseModel):
    service: str = Field(min_length=1)
    customer: dict[str, str]


class TopUpRequest(InquiryRequest):
    payment_reference: str = Field(min_length=1)
    amount: Decimal = Field(gt=0)


def _force_failure() -> bool:
    return os.getenv("TOPUPNET_FORCE_FAILURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _signature(payload: dict[str, str]) -> str | None:
    """Sign a callback with TOPUPNET_CALLBACK_SIGNING_SECRET, when it is set."""
    secret = os.getenv("TOPUPNET_CALLBACK_SIGNING_SECRET", "").strip()
    if not secret:
        return None
    canonical = "\n".join(
        ["topupnet", payload["reference"], payload["status"], payload.get("message", "")]
    ).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def _deliver_callback(reference: str) -> None:
    topup = topups.get(reference)
    if topup is None:
        return
    failed = _force_failure()
    topup["status"] = "failed" if failed else "completed"
    topup["message"] = "Top-up failed" if failed else "Top-up completed"
    callback_url = os.getenv("TOPUPNET_CALLBACK_URL", "").strip()
    if not callback_url:
        return
    payload = {
        "reference": reference,
        "status": "failed" if failed else "success",
        "message": topup["message"],
    }
    options: dict[str, object] = {"json": payload, "timeout": 5.0}
    signature = _signature(payload)
    if signature is not None:
        options["headers"] = {"X-Signature": signature}
    try:
        response = httpx.post(callback_url, **options)
        response.raise_for_status()
    except Exception:
        logger.exception("TopUpNet callback to %s failed for %s", callback_url, reference)


def _schedule_callback(reference: str) -> None:
    if not os.getenv("TOPUPNET_CALLBACK_URL", "").strip():
        return
    try:
        delay = max(0.0, float(os.getenv("TOPUPNET_CALLBACK_DELAY_SECONDS", "5")))
    except ValueError:
        delay = 5.0
    timer = threading.Timer(delay, _deliver_callback, args=(reference,))
    timer.daemon = True
    timer.start()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/inquiries")
def inquire(request: InquiryRequest) -> dict[str, str]:
    phone = request.customer.get("phone")
    if not phone:
        raise HTTPException(status_code=422, detail="phone is required")
    return {"amount": "25.00", "reference": f"topup-{phone}"}


@app.post("/topups", status_code=202)
def topup(request: TopUpRequest) -> dict[str, str]:
    reference = f"topup-{uuid4().hex}"
    result = {
        "status": "accepted",
        "reference": reference,
        "message": "Top-up accepted for asynchronous processing",
    }
    topups[reference] = result
    _schedule_callback(reference)
    return result


@app.get("/topups/{biller_reference}")
def query(biller_reference: str) -> dict[str, str]:
    result = topups.get(biller_reference)
    if result is None:
        raise HTTPException(status_code=404, detail="Top-up not found")
    if result["status"] == "accepted":
        result["status"] = "failed" if _force_failure() else "completed"
        result["message"] = "Top-up failed" if _force_failure() else "Top-up completed"
    return result
