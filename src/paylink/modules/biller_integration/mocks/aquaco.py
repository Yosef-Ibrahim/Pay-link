import asyncio
import os
from decimal import Decimal, InvalidOperation
from uuid import uuid4
from xml.etree import ElementTree

from fastapi import FastAPI, HTTPException, Request, Response

app = FastAPI(title="AquaCo Mock", version="1.0")
payments: dict[str, tuple[str, str]] = {}
BILL_AMOUNT = Decimal("100.00")


def _delay_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("AQUACO_RESPONSE_DELAY_SECONDS", "0")))
    except ValueError:
        return 0.0


def _force_refusal() -> bool:
    return os.getenv("AQUACO_FORCE_REFUSAL", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/soap")
async def soap(request: Request) -> Response:
    delay = _delay_seconds()
    if delay:
        await asyncio.sleep(delay)
    try:
        root = ElementTree.fromstring(await request.body())
        operation = root.tag
        if operation == "Inquiry":
            result = _inquiry(root)
        elif operation == "Payment":
            result = _payment(root)
        elif operation == "Query":
            result = _query(root)
        else:
            raise HTTPException(status_code=400, detail="Unsupported SOAP operation")
    except ElementTree.ParseError as exc:
        raise HTTPException(status_code=400, detail="Malformed XML request") from exc
    return Response(
        content=ElementTree.tostring(result, encoding="unicode"),
        media_type="application/soap+xml",
    )


def _inquiry(request: ElementTree.Element) -> ElementTree.Element:
    service = request.findtext("Service")
    account = request.find("CustomerInputs/Input")
    if not service or account is None or not account.text:
        raise HTTPException(status_code=422, detail="Service and account input are required")
    return _response("success", BILL_AMOUNT, f"aqua-{account.text}")


def _payment(request: ElementTree.Element) -> ElementTree.Element:
    payment_reference = request.findtext("PaymentReference")
    amount_text = request.findtext("Amount")
    if not payment_reference or amount_text is None:
        raise HTTPException(status_code=422, detail="Payment reference and amount are required")
    try:
        amount = Decimal(amount_text)
    except InvalidOperation as exc:
        raise HTTPException(status_code=422, detail="Amount must be numeric") from exc
    if not amount.is_finite() or amount <= 0:
        raise HTTPException(status_code=422, detail="Amount must be positive")
    reference = f"aqua-{uuid4().hex}"
    if _force_refusal():
        status = "failed"
        message = "Simulated biller refusal"
    elif amount > BILL_AMOUNT:
        status = "failed"
        message = "Payment exceeds bill amount"
    else:
        status = "paid"
        message = "Payment completed"
    payments[reference] = (status, reference)
    return _response(status, reference=reference, message=message)


def _query(request: ElementTree.Element) -> ElementTree.Element:
    payment_reference = request.findtext("Reference")
    if not payment_reference:
        raise HTTPException(status_code=422, detail="Reference is required")
    result = payments.get(payment_reference)
    if result is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    status, reference = result
    return _response(status, reference=reference)


def _response(
    status: str,
    amount: Decimal | None = None,
    reference: str | None = None,
    message: str | None = None,
) -> ElementTree.Element:
    response = ElementTree.Element("Response")
    ElementTree.SubElement(response, "Status").text = status
    if amount is not None:
        ElementTree.SubElement(response, "Amount").text = str(amount)
    if reference is not None:
        ElementTree.SubElement(response, "Reference").text = reference
    if message is not None:
        ElementTree.SubElement(response, "Message").text = message
    return response
