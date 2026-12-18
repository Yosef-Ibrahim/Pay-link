from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from paylink.auth import make_principal_token
from paylink.database import Base, get_db_session
from paylink.main import app

ADMIN_ID = UUID("00000000-0000-0000-0000-0000000000ad")


@pytest.fixture
def client() -> Iterator[TestClient]:
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)

    def override_session() -> Iterator[Session]:
        with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_session
    try:
        test_client = TestClient(app)
        yield test_client
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def _admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_principal_token(ADMIN_ID, 'admin')}"}


def test_catalog_admin_can_create_biller_service_and_required_inputs(
    client: TestClient,
) -> None:
    biller_response = client.post(
        "/admin/billers",
        headers=_admin_headers(),
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )
    assert biller_response.status_code == 201

    service_response = client.post(
        "/admin/billers/electroco/services",
        headers=_admin_headers(),
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
        },
    )
    assert service_response.status_code == 201
    assert service_response.json()["required_inputs"][0]["field_name"] == "meter_number"

    catalog_response = client.get("/billers", headers=_admin_headers())
    assert catalog_response.status_code == 200
    assert catalog_response.json()[0]["adapter_key"] == "electroco"
    assert catalog_response.json()[0]["services"][0]["name"] == "Electricity"


def test_catalog_rejects_unauthorized_admin_requests(client: TestClient) -> None:
    response = client.post(
        "/admin/billers",
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_catalog_rejects_duplicate_billers(client: TestClient) -> None:
    payload = {"name": "ElectroCo", "adapter_key": "electroco"}
    first = client.post("/admin/billers", headers=_admin_headers(), json=payload)
    second = client.post("/admin/billers", headers=_admin_headers(), json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_catalog_hides_disabled_billers_and_services(client: TestClient) -> None:
    client.post(
        "/admin/billers",
        headers=_admin_headers(),
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )
    service_response = client.post(
        "/admin/billers/electroco/services",
        headers=_admin_headers(),
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "10000.00",
            "required_inputs": [],
        },
    )
    service_id = service_response.json()["id"]

    disabled_service = client.patch(
        f"/admin/services/{service_id}",
        headers=_admin_headers(),
        json={"active": False},
    )
    assert disabled_service.status_code == 200
    assert client.get("/billers/electroco", headers=_admin_headers()).json()["services"] == []

    disabled_biller = client.patch(
        "/admin/billers/electroco",
        headers=_admin_headers(),
        json={"active": False},
    )
    assert disabled_biller.status_code == 200
    assert client.get("/billers/electroco", headers=_admin_headers()).status_code == 404
    assert client.get("/billers", headers=_admin_headers()).json() == []


def test_catalog_rejects_invalid_service_amount_ranges(client: TestClient) -> None:
    client.post(
        "/admin/billers",
        headers=_admin_headers(),
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )
    response = client.post(
        "/admin/billers/electroco/services",
        headers=_admin_headers(),
        json={
            "name": "Electricity",
            "minimum_amount": "100.00",
            "maximum_amount": "5.00",
            "required_inputs": [],
        },
    )

    assert response.status_code == 422


def test_catalog_admin_errors_for_unknown_and_invalid_updates(client: TestClient) -> None:
    headers = _admin_headers()
    missing = "00000000-0000-0000-0000-000000000000"

    assert (
        client.patch("/admin/billers/missing", headers=headers, json={"active": False}).status_code
        == 404
    )
    assert (
        client.post(
            "/admin/billers/missing/services",
            headers=headers,
            json={
                "name": "X",
                "minimum_amount": "5.00",
                "maximum_amount": "10.00",
                "required_inputs": [],
            },
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/admin/services/{missing}", headers=headers, json={"active": False}
        ).status_code
        == 404
    )
    client.post(
        "/admin/billers",
        headers=headers,
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )
    service = client.post(
        "/admin/billers/electroco/services",
        headers=headers,
        json={
            "name": "Electricity",
            "minimum_amount": "5.00",
            "maximum_amount": "100.00",
            "required_inputs": [],
        },
    ).json()
    invalid_range = client.patch(
        f"/admin/services/{service['id']}",
        headers=headers,
        json={"minimum_amount": "200.00"},
    )
    duplicate_inputs = client.post(
        "/admin/billers/electroco/services",
        headers=headers,
        json={
            "name": "Gas",
            "minimum_amount": "5.00",
            "maximum_amount": "100.00",
            "required_inputs": [
                {"field_name": "meter", "data_type": "string"},
                {"field_name": "meter", "data_type": "string"},
            ],
        },
    )

    assert invalid_range.status_code == 422
    assert duplicate_inputs.status_code == 422


def test_catalog_admin_api_requires_a_bearer_token() -> None:
    response = TestClient(app).post(
        "/admin/billers",
        json={"name": "ElectroCo", "adapter_key": "electroco"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
