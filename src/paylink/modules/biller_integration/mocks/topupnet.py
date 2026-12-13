from decimal import Decimal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="TopUpNet Mock", version="1.0")
topups: dict[str, dict[str, str]] = {}


class InquiryRequest(BaseModel):
    service: str = Field(min_length=1)
    customer: dict[str, str]


class TopUpRequest(InquiryRequest):
    payment_reference: str = Field(min_length=1)
    amount: Decimal = Field(gt=0)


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
    return result


@app.get("/topups/{biller_reference}")
def query(biller_reference: str) -> dict[str, str]:
    result = topups.get(biller_reference)
    if result is None:
        raise HTTPException(status_code=404, detail="Top-up not found")
    if result["status"] == "accepted":
        result["status"] = "completed"
        result["message"] = "Top-up completed"
    return result
