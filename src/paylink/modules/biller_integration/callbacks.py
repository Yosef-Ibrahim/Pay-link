"""Signatures for the asynchronous biller callbacks.

A callback changes money: it can complete a payment or release a hold. The
endpoint therefore refuses every request that is not signed with the biller's
own secret, using the same HMAC-SHA256 scheme as the ElectroCo v2 requests:

    X-Signature: hex(HMAC-SHA256(secret, canonical callback))

The canonical callback is the four fields joined by newlines, in this order::

    biller_key\\n reference\\n status\\n message

``message`` is an empty string when the callback carries no message. The signer
signs exactly the strings it sends, so a signed callback cannot be edited in
flight. The secret is named by ``billers.<key>.callback_secret_env`` in
``/config/billers.yaml``; no secret is written in code.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Mapping

from paylink.config import Config

SIGNATURE_HEADER = "X-Signature"


class CallbackSigningNotConfigured(Exception):
    """The biller has no callback secret, so no callback can be trusted."""


def canonical_callback(
    biller_key: str,
    reference: str,
    status: str,
    message: str | None = None,
) -> bytes:
    """Return the exact bytes a biller signs for one callback."""
    return "\n".join([biller_key, reference, status, message or ""]).encode("utf-8")


def sign_callback(
    secret: str | bytes,
    *,
    biller_key: str,
    reference: str,
    status: str,
    message: str | None = None,
) -> str:
    """Return the signature a biller sends in the ``X-Signature`` header."""
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    payload = canonical_callback(biller_key, reference, status, message)
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_callback_signature(
    secret: str | bytes,
    *,
    signature: str | None,
    biller_key: str,
    reference: str,
    status: str,
    message: str | None = None,
) -> bool:
    """Compare a supplied signature with the expected one in constant time."""
    if not signature:
        return False
    expected = sign_callback(
        secret,
        biller_key=biller_key,
        reference=reference,
        status=status,
        message=message,
    )
    return hmac.compare_digest(signature.strip().lower(), expected)


def callback_secret(config: Config, biller_key: str) -> str:
    """Return the biller's callback secret, or raise when it is not configured."""
    billers = config.section("billers")
    spec = billers.get(biller_key)
    if not isinstance(spec, Mapping):
        raise CallbackSigningNotConfigured(f"Unknown biller '{biller_key}'")
    env_name = spec.get("callback_secret_env")
    if not isinstance(env_name, str) or not env_name:
        raise CallbackSigningNotConfigured(f"Biller '{biller_key}' has no callback signing secret")
    secret = os.getenv(env_name, "").strip()
    if not secret:
        raise CallbackSigningNotConfigured(f"Callback signing is not configured for '{biller_key}'")
    return secret
