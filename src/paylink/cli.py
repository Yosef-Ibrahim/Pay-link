"""Small command-line client for the PayLink API.

Usage examples:
    python -m paylink.cli health
    python -m paylink.cli billers
    python -m paylink.cli inquire electroco --input meter_number=12345
    python -m paylink.cli pay --customer-id ID --service-id ID --amount 100.00
    python -m paylink.cli payment --reference REF --history
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"


def _key_value(item: str) -> tuple[str, str]:
    key, separator, value = item.partition("=")
    if not separator or not key.strip():
        raise argparse.ArgumentTypeError("inputs must use key=value")
    return key.strip(), value


def _request(client: httpx.Client, method: str, path: str, **kwargs: Any) -> tuple[int, Any]:
    response = client.request(method, path, **kwargs)
    try:
        payload: Any = response.json()
    except ValueError:
        payload = response.text
    return response.status_code, payload


def _dispatch(client: httpx.Client, args: argparse.Namespace) -> tuple[int, Any]:
    if args.command == "health":
        return _request(client, "GET", "/health")
    if args.command == "ready":
        return _request(client, "GET", "/ready")
    if args.command == "billers":
        return _request(client, "GET", "/billers")
    if args.command == "inquire":
        return _request(
            client,
            "POST",
            "/inquiries",
            json={"biller_key": args.biller, "customer_inputs": dict(args.input or [])},
        )
    if args.command == "pay":
        headers = {"Idempotency-Key": args.idempotency_key} if args.idempotency_key else None
        payload: dict[str, Any] = {
            "customer_id": args.customer_id,
            "service_id": args.service_id,
            "amount": args.amount,
            "customer_inputs": dict(args.input or []),
        }
        if args.agent_id:
            payload["agent_id"] = args.agent_id
        return _request(client, "POST", "/payments", json=payload, headers=headers)
    if args.command == "payment":
        suffix = "/history" if args.history else ""
        return _request(client, "GET", f"/payments/{args.reference}{suffix}")
    if args.command == "daily-report":
        token = args.admin_token or os.getenv("PAYLINK_ADMIN_TOKEN")
        if not token:
            raise ValueError("daily-report needs --admin-token or PAYLINK_ADMIN_TOKEN")
        params = {"date": args.date} if args.date else None
        return _request(
            client,
            "GET",
            "/admin/reports/daily",
            params=params,
            headers={"X-Admin-Token": token},
        )
    raise ValueError(f"Unknown command '{args.command}'")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paylink", description="PayLink API client")
    parser.add_argument(
        "--base-url",
        default=os.getenv("PAYLINK_URL", DEFAULT_BASE_URL),
        help="PayLink API base URL (default: PAYLINK_URL or http://localhost:8000)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("health", help="check that the API process is alive")
    commands.add_parser("ready", help="check that the API can reach PostgreSQL")
    commands.add_parser("billers", help="list active billers and services")

    inquire = commands.add_parser("inquire", help="ask a biller for the bill amount")
    inquire.add_argument("biller", help="biller key, for example electroco")
    inquire.add_argument(
        "--input", action="append", type=_key_value, metavar="KEY=VALUE", default=[]
    )

    pay = commands.add_parser("pay", help="create a payment")
    pay.add_argument("--customer-id", required=True)
    pay.add_argument("--service-id", required=True)
    pay.add_argument("--amount", required=True)
    pay.add_argument("--agent-id")
    pay.add_argument("--idempotency-key")
    pay.add_argument("--input", action="append", type=_key_value, metavar="KEY=VALUE", default=[])

    payment = commands.add_parser("payment", help="read a payment or its full history")
    payment.add_argument("--reference", required=True)
    payment.add_argument("--history", action="store_true")

    report = commands.add_parser("daily-report", help="admin daily totals report")
    report.add_argument("--date", help="UTC date in YYYY-MM-DD format")
    report.add_argument("--admin-token")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=15.0) as client:
            status_code, payload = _dispatch(client, args)
    except (httpx.HTTPError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    if status_code >= 400:
        parser.exit(status_code, json.dumps(payload) + "\n")
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
