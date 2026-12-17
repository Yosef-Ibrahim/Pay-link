"""Everything the console writes has to survive the process that wrote it.

Each test writes through the API, then reads the value back the way a fresh
start would: a new database session, or a configuration reload straight from
the files on disk. A value that lived only in memory would fail here.
"""

from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

import paylink.models  # noqa: F401  (registers every table)
from paylink.config import clear_config_cache, get_config
from paylink.modules.accounts_wallet.models import CustomerRecord
from paylink.modules.biller_catalog.models import BillerRecord
from paylink.modules.biller_integration.errors import AdapterNotConfigured
from paylink.runtime import build_adapters

ADMIN_TOKEN = "test-admin-token"


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _biller_yaml(console_api: SimpleNamespace) -> str:
    return (console_api.config_dir / "billers.yaml").read_text(encoding="utf-8")


def test_company_added_from_the_console_is_stored_and_routable(
    console_api: SimpleNamespace,
) -> None:
    created = console_api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": "Cairo Gas", "adapter_key": "cairogas", "adapter_kind": "electroco"},
    )

    assert created.status_code == 201, created.text
    assert created.json()["adapter_key"] == "cairogas"

    # The database, read through a new session.
    with console_api.factory() as session:
        assert session.scalars(
            select(BillerRecord).where(BillerRecord.adapter_key == "cairogas")
        ).one()

    # The configuration file, read again from disk.
    clear_config_cache()
    section = get_config().section("billers")
    assert section["cairogas"] == {
        "name": "Cairo Gas",
        "adapter": "electroco",
        "base_url_env": "CAIROGAS_BASE_URL",
    }
    assert "cairogas:" in _biller_yaml(console_api)

    # And it routes a payment like a biller written in the file by hand.
    adapters = build_adapters(get_config(), httpx.AsyncClient())
    assert adapters.create("cairogas") is not None


def test_renaming_a_company_rewrites_the_configuration(
    console_api: SimpleNamespace,
) -> None:
    console_api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": "Cairo Gas", "adapter_key": "cairogas", "adapter_kind": "aquaco"},
    )

    renamed = console_api.client.patch(
        "/admin/billers/cairogas", headers=_admin(), json={"name": "Cairo Gas Company"}
    )

    assert renamed.status_code == 200, renamed.text
    clear_config_cache()
    assert get_config().section("billers")["cairogas"]["name"] == "Cairo Gas Company"
    assert get_config().section("billers")["cairogas"]["adapter"] == "aquaco"


def test_deleting_a_company_removes_its_configuration(console_api: SimpleNamespace) -> None:
    console_api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": "Cairo Gas", "adapter_key": "cairogas", "adapter_kind": "topupnet"},
    )

    deleted = console_api.client.delete("/admin/billers/cairogas", headers=_admin())

    assert deleted.status_code == 204
    clear_config_cache()
    assert "cairogas" not in get_config().section("billers")
    adapters = build_adapters(get_config(), httpx.AsyncClient())
    with pytest.raises(AdapterNotConfigured):
        adapters.create("cairogas")


def test_a_company_cannot_be_half_written(console_api: SimpleNamespace) -> None:
    rejected = console_api.client.post(
        "/admin/billers",
        headers=_admin(),
        json={"name": "Cairo Gas", "adapter_key": "cairogas", "adapter_kind": "carrier-pigeon"},
    )

    assert rejected.status_code == 422
    assert "No adapter class is registered" in rejected.json()["detail"]
    with console_api.factory() as session:
        assert session.scalars(select(BillerRecord)).all() == []
    clear_config_cache()
    assert "cairogas" not in get_config().section("billers")


def test_customer_created_from_the_console_is_committed(console_api: SimpleNamespace) -> None:
    created = console_api.client.post(
        "/admin/customers", headers=_admin(), json={"verification_level": "basic"}
    )
    assert created.status_code == 201
    customer_id = created.json()["id"]

    with console_api.factory() as session:
        stored = session.scalars(
            select(CustomerRecord).where(CustomerRecord.id == UUID(customer_id))
        ).one()
        assert stored.verification_level == "basic"

    blocked = console_api.client.post(
        f"/admin/customers/{customer_id}/block", headers=_admin(), json={"blocked": True}
    )
    assert blocked.status_code == 200
    with console_api.factory() as session:
        assert session.get(CustomerRecord, UUID(customer_id)).status == "blocked"


def test_fee_and_notification_edits_are_in_the_files_the_code_reads(
    console_api: SimpleNamespace,
) -> None:
    fees = console_api.client.patch(
        "/admin/config/fees",
        headers=_admin(),
        json={"rules": {"electroco": {"type": "fixed", "amount": "3.75"}}},
    )
    assert fees.status_code == 200, fees.text

    template = console_api.client.post(
        "/admin/notifications/templates",
        headers=_admin(),
        json={"key": "blocked_customer", "body": "Your account is on hold."},
    )
    assert template.status_code == 201

    clear_config_cache()
    config = get_config()
    assert Decimal(str(config.section("fees.rules")["electroco"]["amount"])) == Decimal("3.75")
    assert (
        config.section("notifications.templates")["blocked_customer"] == "Your account is on hold."
    )
    assert "3.75" in (console_api.config_dir / "fees.yaml").read_text(encoding="utf-8")
    assert "blocked_customer" in (console_api.config_dir / "notifications.yaml").read_text(
        encoding="utf-8"
    )
