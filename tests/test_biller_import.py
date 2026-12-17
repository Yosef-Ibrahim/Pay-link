"""Bulk CSV import and export for the biller catalog."""

import csv
import io
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select

import paylink.models  # noqa: F401  (registers every table)
from paylink.audit import AuditRecord
from paylink.config import get_config
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)

ADMIN_TOKEN = "test-admin-token"
HEADER = "name,adapter_key,adapter_kind,active,service_name,minimum_amount,maximum_amount,fields"


def _admin() -> dict[str, str]:
    return {"X-Admin-Token": ADMIN_TOKEN}


def _preview(console_api: SimpleNamespace, text: str, **extra) -> dict:
    response = console_api.client.post(
        "/admin/billers/import/preview",
        headers=_admin(),
        json={"csv_text": text, **extra},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _import(console_api: SimpleNamespace, text: str, **extra) -> dict:
    response = console_api.client.post(
        "/admin/billers/import", headers=_admin(), json={"csv_text": text, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _seed_biller(session, *, name: str, adapter_key: str, service: str | None = None) -> None:
    biller = BillerRecord(name=name, adapter_key=adapter_key, active=True)
    if service:
        biller.services.append(
            BillerServiceRecord(
                name=service,
                minimum_amount=Decimal("5.00"),
                maximum_amount=Decimal("1000.00"),
                active=True,
                required_inputs=[RequiredInputRecord(field_name="account", data_type="string")],
            )
        )
    session.add(biller)
    session.commit()


def test_import_routes_are_closed_without_the_admin_token(console_api: SimpleNamespace) -> None:
    client = console_api.client

    preview = client.post("/admin/billers/import/preview", json={"csv_text": HEADER})
    assert preview.status_code == 401
    assert client.post("/admin/billers/import", json={"csv_text": HEADER}).status_code == 401
    assert client.get("/admin/billers/export.csv").status_code == 401


def test_preview_plans_each_row_and_writes_nothing(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        _seed_biller(session, name="ElectroCo", adapter_key="electroco")

    text = "\n".join(
        [
            HEADER,
            "Cairo Gas,cairogas,electroco,true,Gas bill,10.00,5000.00,meter_number;contract_number",
            "ElectroCo,electroco,electroco,true,,,,",
            "Bad Key,Cairo Gas!,electroco,true,,,,",
            ",nokey,electroco,true,,,,",
            "Cairo Gas Again,cairogas,electroco,true,,,,",
            "Nile Water,nilewater,electroco,maybe,,,,",
            "Delta Power,deltapower,magic,true,,,,",
        ]
    )

    payload = _preview(console_api, text)

    assert payload["total"] == 7
    assert payload["will_create"] == 1
    assert payload["will_skip"] == 1
    assert payload["invalid"] == 5
    assert payload["adapter_keys"] == ["aquaco", "electroco", "topupnet"]
    assert payload["adapter_kinds"] == ["aquaco", "electroco", "topupnet"]

    first = payload["rows"][0]
    assert first["status"] == "create"
    assert first["name"] == "Cairo Gas"
    assert first["adapter_kind"] == "electroco"
    assert first["service_name"] == "Gas bill"
    assert Decimal(first["minimum_amount"]) == Decimal("10.00")
    assert first["required_inputs"] == ["meter_number", "contract_number"]

    rows = payload["rows"]
    assert rows[1]["status"] == "skip"
    assert "already exists" in rows[1]["reason"]
    assert "adapter_key must start with a letter" in rows[2]["reason"]
    assert "name is empty" in rows[3]["reason"]
    assert "earlier in this file" in rows[4]["reason"]
    assert "active must be true or false" in rows[5]["reason"]
    assert "adapter_kind must be one of" in rows[6]["reason"]

    with console_api.factory() as session:
        assert [biller.name for biller in session.scalars(select(BillerRecord))] == ["ElectroCo"]


def test_import_creates_companies_with_their_service(console_api: SimpleNamespace) -> None:
    text = "\n".join(
        [
            "company,key,adapter_kind,service,min,max,fields",
            "Cairo Gas,cairogas,electroco,Gas bill,10.00,5000.00,meter_number;contract_number",
            "Nile Water,nilewater,electroco,,,,",
        ]
    )

    result = _import(console_api, text)

    assert result["total"] == 2
    assert result["created"] == 2
    assert result["skipped"] == 0
    assert result["failed"] == 0
    assert [row["status"] for row in result["rows"]] == ["created", "created"]
    assert result["ignored_columns"] == []

    with console_api.factory() as session:
        billers = {biller.adapter_key: biller for biller in session.scalars(select(BillerRecord))}
        assert set(billers) == {"cairogas", "nilewater"}
        assert billers["cairogas"].active is True
        assert billers["nilewater"].services == []

        service = billers["cairogas"].services[0]
        assert service.name == "Gas bill"
        assert Decimal(service.minimum_amount) == Decimal("10.00")
        assert Decimal(service.maximum_amount) == Decimal("5000.00")
        assert {item.field_name for item in service.required_inputs} == {
            "meter_number",
            "contract_number",
        }

        audit = session.scalars(
            select(AuditRecord).where(AuditRecord.reason.like("Biller created:%CSV import%"))
        ).all()
        assert len(audit) == 2

    again = _import(console_api, text)
    assert again["created"] == 0
    assert again["skipped"] == 2
    assert {row["status"] for row in again["rows"]} == {"skipped"}


def test_imported_companies_reach_the_configuration_file(console_api: SimpleNamespace) -> None:
    result = _import(
        console_api,
        "\n".join(["name,adapter_key", "Cairo Gas,cairogas", "Nile Water,nilewater"]),
        adapter_kind="aquaco",
    )

    assert result["created"] == 2

    saved = (console_api.config_dir / "billers.yaml").read_text(encoding="utf-8")
    assert "cairogas:" in saved
    assert "nilewater:" in saved
    assert "adapter: aquaco" in saved
    assert "CAIROGAS_BASE_URL" in saved

    section = get_config().section("billers")
    assert section["cairogas"]["name"] == "Cairo Gas"
    assert section["cairogas"]["adapter"] == "aquaco"


def test_a_new_company_needs_an_adapter_kind(console_api: SimpleNamespace) -> None:
    text = "name,adapter_key\nCairo Gas,cairogas"

    without_kind = _preview(console_api, text)
    assert without_kind["invalid"] == 1
    assert "adapter_kind is required" in without_kind["rows"][0]["reason"]

    with_default = _preview(console_api, text, adapter_kind="electroco")
    assert with_default["will_create"] == 1
    assert with_default["rows"][0]["adapter_kind"] == "electroco"

    rejected = console_api.client.post(
        "/admin/billers/import/preview",
        headers=_admin(),
        json={"csv_text": text, "adapter_kind": "carrier-pigeon"},
    )
    assert rejected.status_code == 422
    assert "is not a protocol adapter" in rejected.json()["detail"]


def test_import_honours_the_active_column(console_api: SimpleNamespace) -> None:
    result = _import(
        console_api,
        "\n".join(["name,adapter_key,active", "Old Biller,oldbiller,false"]),
        adapter_kind="electroco",
    )

    assert result["created"] == 1
    with console_api.factory() as session:
        biller = session.scalars(select(BillerRecord)).one()
        assert biller.active is False


def test_import_rejects_files_it_cannot_read(console_api: SimpleNamespace) -> None:
    client = console_api.client

    missing_column = client.post(
        "/admin/billers/import/preview",
        headers=_admin(),
        json={"csv_text": "name\nCairo Gas\n"},
    )
    assert missing_column.status_code == 422
    assert "adapter_key" in missing_column.json()["detail"]

    header_only = client.post(
        "/admin/billers/import/preview", headers=_admin(), json={"csv_text": HEADER}
    )
    assert header_only.status_code == 422
    assert "no companies" in header_only.json()["detail"]

    too_many = client.post(
        "/admin/billers/import/preview",
        headers=_admin(),
        json={
            "csv_text": "name,adapter_key\n"
            + "\n".join(f"Biller {index},biller{index}" for index in range(501))
        },
    )
    assert too_many.status_code == 422
    assert "at most 500" in too_many.json()["detail"]

    too_large = client.post(
        "/admin/billers/import/preview",
        headers=_admin(),
        json={
            "csv_text": "name,adapter_key\n"
            + "".join(f"{'A' * 600}{index},bigkey{index}\n" for index in range(900))
        },
    )
    assert too_large.status_code == 422
    assert "larger than" in too_large.json()["detail"]

    empty = client.post("/admin/billers/import/preview", headers=_admin(), json={"csv_text": " "})
    assert empty.status_code == 422


def test_import_reads_quoted_semicolon_and_bom_files(console_api: SimpleNamespace) -> None:
    text = (
        "\ufeffname;adapter_key;service_name;minimum_amount;maximum_amount\r\n"
        '"Delta, Power";deltapower;Power bill;5,00;2500,00\r\n'
    )

    payload = _preview(console_api, text, adapter_kind="electroco")

    assert payload["total"] == 1
    row = payload["rows"][0]
    assert row["name"] == "Delta, Power"
    assert row["adapter_key"] == "deltapower"
    assert row["adapter_kind"] == "electroco"
    # Comma decimals are not valid money, so the row is flagged instead of guessed.
    assert row["status"] == "invalid"
    assert "minimum_amount" in row["reason"]


def test_export_lists_the_catalog_and_imports_again_cleanly(console_api: SimpleNamespace) -> None:
    with console_api.factory() as session:
        _seed_biller(session, name="ElectroCo", adapter_key="electroco", service="Electricity")
        _seed_biller(session, name="=SUM(A1)", adapter_key="formulakey")
        _seed_biller(session, name="Delta, Power", adapter_key="deltapower")

    response = console_api.client.get("/admin/billers/export.csv", headers=_admin())

    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "attachment" in response.headers["content-disposition"]
    text = response.text
    assert text.startswith("\ufeff")

    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    assert rows[0] == [
        "name",
        "adapter_key",
        "adapter_kind",
        "active",
        "service_name",
        "minimum_amount",
        "maximum_amount",
        "required_inputs",
    ]
    assert len(rows) == 4  # the header and three companies, one of them with a service
    exported = {row[1]: row for row in rows[1:]}
    assert exported["electroco"][2] == "electroco"
    assert exported["electroco"][4] == "Electricity"
    assert exported["electroco"][7] == "account"
    # A name that looks like a formula is quoted so a spreadsheet will not run it.
    assert exported["formulakey"][0] == "'=SUM(A1)"
    assert exported["deltapower"][0] == "Delta, Power"

    preview = _preview(console_api, text)
    assert preview["will_create"] == 0
    assert preview["will_skip"] == 3
    assert preview["invalid"] == 0
    names = {row["name"] for row in preview["rows"]}
    assert "=SUM(A1)" in names
