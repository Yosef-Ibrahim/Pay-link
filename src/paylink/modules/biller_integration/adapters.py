import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import quote
from xml.etree import ElementTree

import httpx

from paylink.modules.biller_integration.contracts import (
    InquiryRequest,
    InquiryResult,
    PaymentOutcome,
    PaymentRequest,
    PaymentResult,
)
from paylink.modules.biller_integration.errors import (
    BillerProtocolError,
    BillerTransportError,
    BillerUnavailableError,
)


class _HttpBillerAdapter:
    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    async def _request(self, method: str, path: str, **kwargs: object) -> httpx.Response | None:
        try:
            response = await self._client.request(method, f"{self._base_url}{path}", **kwargs)
            response.raise_for_status()
            return response
        except httpx.TimeoutException:
            # The request was sent and the answer never came: it may have been
            # processed, so the caller must not retry a payment.
            return None
        except httpx.HTTPStatusError as exc:
            raise BillerProtocolError(
                f"Biller returned HTTP {exc.response.status_code}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.ConnectError as exc:
            # The connection was never opened, so the request cannot have moved
            # money: this one is always safe to retry.
            raise BillerUnavailableError("Biller could not be reached") from exc
        except httpx.RequestError as exc:
            raise BillerTransportError("Biller request could not be completed") from exc


def _decimal_amount(value: object) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise BillerProtocolError("Biller response contains an invalid amount") from exc
    if not amount.is_finite() or amount < 0:
        raise BillerProtocolError("Biller response contains an invalid amount")
    return amount


_OUTCOME_ALIASES = {
    "paid": PaymentOutcome.COMPLETED,
    "success": PaymentOutcome.COMPLETED,
    "succeeded": PaymentOutcome.COMPLETED,
    "refused": PaymentOutcome.FAILED,
    "rejected": PaymentOutcome.FAILED,
    "processing": PaymentOutcome.UNKNOWN,
}


def _outcome(value: object) -> PaymentOutcome:
    normalized = str(value).lower()
    if normalized in _OUTCOME_ALIASES:
        return _OUTCOME_ALIASES[normalized]
    try:
        return PaymentOutcome(normalized)
    except ValueError as exc:
        raise BillerProtocolError("Biller response contains an unknown payment status") from exc


def _payment_result(payload: dict[str, object]) -> PaymentResult:
    outcome = _outcome(payload.get("status"))
    reference = payload.get("reference")
    reason = payload.get("message")
    if reference is not None and not isinstance(reference, str):
        raise BillerProtocolError("Biller response contains an invalid reference")
    if reason is not None and not isinstance(reason, str):
        raise BillerProtocolError("Biller response contains an invalid message")
    return PaymentResult(outcome, reference, reason)


def _json_payload(response: httpx.Response) -> dict[str, object]:
    payload = response.json()
    if not isinstance(payload, dict):
        raise BillerProtocolError("Biller response must be a JSON object")
    return payload


def _electroco_v2_result(payload: dict[str, object]) -> PaymentResult:
    """Map ElectroCo v2 field names to the common payment result."""
    return _payment_result(
        {
            "status": payload.get("result"),
            "reference": payload.get("biller_txn_id"),
            "message": payload.get("message"),
        }
    )


class ElectroCoAdapter(_HttpBillerAdapter):
    def __init__(
        self,
        base_url: str,
        client: httpx.AsyncClient,
        *,
        api_version: Literal["v1", "v2"] = "v1",
        signing_secret: bytes | None = None,
    ) -> None:
        super().__init__(base_url, client)
        if api_version == "v2" and not signing_secret:
            raise ValueError("ElectroCo v2 requires a request-signing secret")
        self._api_version = api_version
        self._signing_secret = signing_secret

    async def _electroco_request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
    ) -> httpx.Response | None:
        if self._api_version == "v1":
            if payload is None:
                return await self._request(method, path)
            return await self._request(method, path, json=payload)

        versioned_path = f"/v2{path}"
        body = (
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
            if payload is not None
            else b""
        )
        canonical_request = f"{method.upper()}\n{versioned_path}\n".encode() + body
        signature = hmac.new(self._signing_secret, canonical_request, hashlib.sha256).hexdigest()
        return await self._request(
            method,
            versioned_path,
            content=body,
            headers={"Content-Type": "application/json", "X-Signature": signature},
        )

    async def inquire(self, request: InquiryRequest) -> InquiryResult:
        if self._api_version == "v1":
            request_payload: dict[str, object] = {
                "service": request.service_key,
                "customer": request.customer_inputs,
            }
        else:
            request_payload = {
                "service_code": request.service_key,
                "customer_data": request.customer_inputs,
            }
        response = await self._electroco_request("POST", "/inquiries", request_payload)
        if response is None:
            raise BillerTransportError("ElectroCo inquiry timed out")
        try:
            payload = _json_payload(response)
            if self._api_version == "v1":
                amount = _decimal_amount(payload["amount"])
                reference = payload["reference"]
            else:
                piasters = payload["due_piasters"]
                if isinstance(piasters, bool) or not isinstance(piasters, int):
                    raise BillerProtocolError("ElectroCo v2 amount must be integer piasters")
                amount = Decimal(piasters) / Decimal(100)
                reference = payload["biller_txn_id"]
            if not isinstance(reference, str) or not reference:
                raise BillerProtocolError("ElectroCo response contains an invalid reference")
            return InquiryResult(amount, reference)
        except (KeyError, TypeError, ValueError) as exc:
            raise BillerProtocolError("ElectroCo inquiry response is invalid") from exc

    async def pay(self, request: PaymentRequest) -> PaymentResult:
        if self._api_version == "v1":
            request_payload: dict[str, object] = {
                "payment_reference": request.payment_reference,
                "service": request.service_key,
                "amount": str(request.amount),
                "customer": request.customer_inputs,
            }
        else:
            piasters = request.amount * 100
            if (
                not request.amount.is_finite()
                or request.amount.as_tuple().exponent < -2
                or piasters != piasters.to_integral_value()
            ):
                raise ValueError("ElectroCo v2 amount must be exact to 2 decimal places")
            request_payload = {
                "client_reference": request.payment_reference,
                "service_code": request.service_key,
                "amount_piasters": int(piasters),
                "customer_data": request.customer_inputs,
            }
        response = await self._electroco_request("POST", "/payments", request_payload)
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, None)
        try:
            payload = _json_payload(response)
            if self._api_version == "v1":
                return _payment_result(payload)
            return _electroco_v2_result(payload)
        except (TypeError, ValueError) as exc:
            raise BillerProtocolError("ElectroCo payment response is invalid") from exc

    async def query(self, biller_reference: str) -> PaymentResult:
        response = await self._electroco_request(
            "GET", f"/payments/{quote(biller_reference, safe='')}"
        )
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, biller_reference)
        try:
            payload = _json_payload(response)
            if self._api_version == "v1":
                return _payment_result(payload)
            return _electroco_v2_result(payload)
        except (TypeError, ValueError) as exc:
            raise BillerProtocolError("ElectroCo status response is invalid") from exc


class AquaCoAdapter(_HttpBillerAdapter):
    async def inquire(self, request: InquiryRequest) -> InquiryResult:
        response = await self._request("POST", "/soap", content=_soap_request("Inquiry", request))
        if response is None:
            raise BillerTransportError("AquaCo inquiry timed out")
        root = _parse_xml(response.text)
        if _xml_text(root, "Status") != "success":
            raise BillerProtocolError(_xml_text(root, "Message") or "AquaCo inquiry failed")
        return InquiryResult(
            _decimal_amount(_xml_text(root, "Amount")),
            _required_xml_text(root, "Reference"),
        )

    async def pay(self, request: PaymentRequest) -> PaymentResult:
        response = await self._request("POST", "/soap", content=_soap_request("Payment", request))
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, None)
        return _soap_payment_result(_parse_xml(response.text))

    async def query(self, biller_reference: str) -> PaymentResult:
        response = await self._request("POST", "/soap", content=_soap_query(biller_reference))
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, biller_reference)
        return _soap_payment_result(_parse_xml(response.text))


class TopUpNetAdapter(_HttpBillerAdapter):
    async def inquire(self, request: InquiryRequest) -> InquiryResult:
        response = await self._request(
            "POST",
            "/inquiries",
            json={"service": request.service_key, "customer": request.customer_inputs},
        )
        if response is None:
            raise BillerTransportError("TopUpNet inquiry timed out")
        try:
            payload = _json_payload(response)
            amount = _decimal_amount(payload["amount"])
            reference = payload["reference"]
            if not isinstance(reference, str) or not reference:
                raise BillerProtocolError("TopUpNet response contains an invalid reference")
            return InquiryResult(amount, reference)
        except (KeyError, TypeError, ValueError) as exc:
            raise BillerProtocolError("TopUpNet inquiry response is invalid") from exc

    async def pay(self, request: PaymentRequest) -> PaymentResult:
        response = await self._request(
            "POST",
            "/topups",
            json={
                "payment_reference": request.payment_reference,
                "service": request.service_key,
                "amount": str(request.amount),
                "customer": request.customer_inputs,
            },
        )
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, None)
        try:
            result = _payment_result(_json_payload(response))
        except (TypeError, ValueError) as exc:
            raise BillerProtocolError("TopUpNet response is invalid") from exc
        if result.outcome not in {PaymentOutcome.ACCEPTED, PaymentOutcome.UNKNOWN}:
            raise BillerProtocolError("TopUpNet must return an asynchronous acceptance")
        return result

    async def query(self, biller_reference: str) -> PaymentResult:
        response = await self._request("GET", f"/topups/{quote(biller_reference, safe='')}")
        if response is None:
            return PaymentResult(PaymentOutcome.UNKNOWN, biller_reference)
        try:
            return _payment_result(_json_payload(response))
        except (TypeError, ValueError) as exc:
            raise BillerProtocolError("TopUpNet status response is invalid") from exc


def _soap_request(operation: str, request: InquiryRequest | PaymentRequest) -> str:
    root = ElementTree.Element(operation)
    ElementTree.SubElement(root, "Service").text = request.service_key
    if isinstance(request, PaymentRequest):
        ElementTree.SubElement(root, "PaymentReference").text = request.payment_reference
        ElementTree.SubElement(root, "Amount").text = str(request.amount)
    customer = ElementTree.SubElement(root, "CustomerInputs")
    for key, value in sorted(request.customer_inputs.items()):
        ElementTree.SubElement(customer, "Input", name=key).text = value
    return ElementTree.tostring(root, encoding="unicode")


def _soap_query(reference: str) -> str:
    root = ElementTree.Element("Query")
    ElementTree.SubElement(root, "Reference").text = reference
    return ElementTree.tostring(root, encoding="unicode")


def _parse_xml(payload: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise BillerProtocolError("AquaCo response is not valid XML") from exc


def _xml_text(root: ElementTree.Element, name: str) -> str | None:
    element = root.find(name)
    return element.text if element is not None else None


def _required_xml_text(root: ElementTree.Element, name: str) -> str:
    value = _xml_text(root, name)
    if not value:
        raise BillerProtocolError(f"AquaCo response is missing {name}")
    return value


def _soap_payment_result(root: ElementTree.Element) -> PaymentResult:
    status_text = _required_xml_text(root, "Status")
    mapping = {
        "accepted": PaymentOutcome.ACCEPTED,
        "paid": PaymentOutcome.COMPLETED,
        "failed": PaymentOutcome.FAILED,
        "unknown": PaymentOutcome.UNKNOWN,
    }
    outcome = mapping.get(status_text.lower())
    if outcome is None:
        raise BillerProtocolError("AquaCo response contains an unknown payment status")
    reference = _xml_text(root, "Reference")
    reason = _xml_text(root, "Message")
    return PaymentResult(outcome, reference, reason)
