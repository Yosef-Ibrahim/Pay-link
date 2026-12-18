from collections.abc import Iterator
from decimal import Decimal
from typing import Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from paylink.api_docs import error_responses
from paylink.auth import Principal, get_current_user, require_admin
from paylink.database import get_db_session
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_catalog.service import (
    BillerCatalog,
    CatalogConflict,
    CatalogNotFound,
)

router = APIRouter(prefix="/billers", tags=["Billers"])
admin_router = APIRouter(prefix="/admin", tags=["Admin"])


class RequiredInputCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"field_name": "meter_number", "data_type": "string"}]}
    )
    field_name: str = Field(
        min_length=1,
        max_length=120,
        description="Input key the payment must include.",
        examples=["meter_number"],
    )
    data_type: str = Field(
        min_length=1,
        max_length=32,
        description="Value type label, for example string or number.",
        examples=["string"],
    )


class RequiredInputResponse(RequiredInputCreate):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e",
                    "field_name": "meter_number",
                    "data_type": "string",
                }
            ]
        },
    )
    id: UUID = Field(description="Required input identifier.")


class BillerCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"name": "ElectroCo", "adapter_key": "electroco"}]}
    )
    name: str = Field(
        min_length=1, max_length=120, description="Biller display name.", examples=["ElectroCo"]
    )
    adapter_key: str = Field(
        min_length=1,
        max_length=80,
        pattern=r"^[a-z][a-z0-9_-]*$",
        description="Stable lower-case key used in routes and config.",
        examples=["electroco"],
    )


class BillerUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"active": False}]})
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=120,
        description="New biller display name.",
        examples=["ElectroCo"],
    )
    active: bool | None = Field(
        default=None, description="Enable or disable the biller in the public catalog."
    )


class ServiceCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Electricity",
                    "minimum_amount": "5.00",
                    "maximum_amount": "10000.00",
                    "required_inputs": [{"field_name": "meter_number", "data_type": "string"}],
                }
            ]
        }
    )
    name: str = Field(
        min_length=1, max_length=120, description="Service display name.", examples=["Electricity"]
    )
    minimum_amount: Decimal = Field(description="Minimum bill amount in EGP.", examples=["5.00"])
    maximum_amount: Decimal = Field(
        description="Maximum bill amount in EGP.", examples=["10000.00"]
    )
    required_inputs: list[RequiredInputCreate] = Field(
        default_factory=list,
        max_length=20,
        description="Customer inputs that every payment for this service must include.",
    )

    @field_validator("minimum_amount", "maximum_amount")
    @classmethod
    def validate_money_precision(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value.as_tuple().exponent < -2:
            raise ValueError("Amounts must be finite and have at most 2 decimal places")
        return value

    @model_validator(mode="after")
    def validate_amount_range(self) -> Self:
        if self.minimum_amount < 0 or self.maximum_amount < self.minimum_amount:
            raise ValueError("Amount range must be non-negative and ordered")
        field_names = [item.field_name for item in self.required_inputs]
        if len(field_names) != len(set(field_names)):
            raise ValueError("Required input field names must be unique")
        return self


class ServiceUpdate(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"active": False}]})
    name: str | None = Field(
        default=None, min_length=1, max_length=120, description="New service name."
    )
    minimum_amount: Decimal | None = Field(
        default=None, description="New minimum amount in EGP.", examples=["5.00"]
    )
    maximum_amount: Decimal | None = Field(
        default=None, description="New maximum amount in EGP.", examples=["10000.00"]
    )
    active: bool | None = Field(
        default=None, description="Enable or disable the service in the public catalog."
    )

    @field_validator("minimum_amount", "maximum_amount")
    @classmethod
    def validate_money_precision(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value.as_tuple().exponent < -2):
            raise ValueError("Amounts must be finite and have at most 2 decimal places")
        return value


class ServiceResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f",
                    "name": "Electricity",
                    "minimum_amount": "5.00",
                    "maximum_amount": "10000.00",
                    "active": True,
                    "required_inputs": [
                        {
                            "id": "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e",
                            "field_name": "meter_number",
                            "data_type": "string",
                        }
                    ],
                }
            ]
        },
    )
    id: UUID = Field(description="Service identifier.")
    name: str = Field(description="Service display name.", examples=["Electricity"])
    minimum_amount: Decimal = Field(description="Minimum bill amount in EGP.", examples=["5.00"])
    maximum_amount: Decimal = Field(
        description="Maximum bill amount in EGP.", examples=["10000.00"]
    )
    active: bool = Field(description="Whether the service is listed publicly.", examples=[True])
    required_inputs: list[RequiredInputResponse] = Field(
        description="Inputs every payment for this service must include."
    )


class BillerResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "4d5e6f7a-8b9c-4d0e-9f1a-2b3c4d5e6f7a",
                    "name": "ElectroCo",
                    "adapter_key": "electroco",
                    "active": True,
                    "services": [
                        {
                            "id": "3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f",
                            "name": "Electricity",
                            "minimum_amount": "5.00",
                            "maximum_amount": "10000.00",
                            "active": True,
                            "required_inputs": [],
                        }
                    ],
                }
            ]
        },
    )
    id: UUID = Field(description="Biller identifier.")
    name: str = Field(description="Biller display name.", examples=["ElectroCo"])
    adapter_key: str = Field(description="Stable adapter key.", examples=["electroco"])
    active: bool = Field(description="Whether the biller is active.", examples=[True])
    services: list[ServiceResponse] = Field(description="Active services for this biller.")


def get_catalog(session: Session = Depends(get_db_session)) -> Iterator[BillerCatalog]:
    yield BillerCatalog(session)


def _handle_catalog_error(error: Exception) -> None:
    if isinstance(error, CatalogNotFound):
        raise HTTPException(status_code=404, detail=str(error)) from error
    if isinstance(error, CatalogConflict):
        raise HTTPException(status_code=409, detail=str(error)) from error
    raise error


@router.get(
    "",
    response_model=list[BillerResponse],
    summary="List active billers",
    description=(
        "Protected endpoint for any authenticated user. Lists active billers with their "
        "active services and required inputs."
    ),
    operation_id="list_billers",
    responses=error_responses(401),
)
def list_billers(
    _principal: Principal = Depends(get_current_user),
    catalog: BillerCatalog = Depends(get_catalog),
) -> list[BillerRecord]:
    return catalog.list_active()


@router.get(
    "/{adapter_key}",
    response_model=BillerResponse,
    summary="Read one active biller",
    description=(
        "Protected endpoint for any authenticated user. Returns an active biller, its "
        "active services and required inputs. Disabled billers return 404."
    ),
    operation_id="get_biller",
    responses=error_responses(401, 404),
)
def get_biller(
    adapter_key: str,
    _principal: Principal = Depends(get_current_user),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerRecord:
    try:
        return catalog.get_active(adapter_key)
    except CatalogNotFound as error:
        _handle_catalog_error(error)


@admin_router.post(
    "/billers",
    response_model=BillerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Admin only] Create a biller",
    description=(
        "Admin-only endpoint. Adds a biller to the catalog. Duplicate names or adapter "
        "keys return 409. Writes an audit record."
    ),
    operation_id="admin_create_biller",
    responses=error_responses(401, 403, 409, 422),
)
def create_biller(
    request: BillerCreate,
    _principal: Principal = Depends(require_admin),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerRecord:
    try:
        return catalog.create_biller(name=request.name, adapter_key=request.adapter_key)
    except CatalogConflict as error:
        _handle_catalog_error(error)


@admin_router.patch(
    "/billers/{adapter_key}",
    response_model=BillerResponse,
    summary="[Admin only] Update a biller",
    description=(
        "Admin-only endpoint. Changes a biller name or active flag. Disabling hides the "
        "biller from the public catalog. Writes an audit record."
    ),
    operation_id="admin_update_biller",
    responses=error_responses(401, 403, 404, 409, 422),
)
def update_biller(
    adapter_key: str,
    request: BillerUpdate,
    _principal: Principal = Depends(require_admin),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerRecord:
    try:
        return catalog.update_biller(adapter_key, name=request.name, active=request.active)
    except (CatalogNotFound, CatalogConflict) as error:
        _handle_catalog_error(error)


@admin_router.post(
    "/billers/{adapter_key}/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Admin only] Add a service to a biller",
    description=(
        "Admin-only endpoint. Creates a biller service with amount limits and required "
        "inputs. Duplicate service names return 409. Writes an audit record."
    ),
    operation_id="admin_create_service",
    responses=error_responses(401, 403, 404, 409, 422),
)
def create_service(
    adapter_key: str,
    request: ServiceCreate,
    _principal: Principal = Depends(require_admin),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerServiceRecord:
    try:
        return catalog.create_service(
            adapter_key,
            name=request.name,
            minimum_amount=request.minimum_amount,
            maximum_amount=request.maximum_amount,
            required_inputs=[
                (required_input.field_name, required_input.data_type)
                for required_input in request.required_inputs
            ],
        )
    except (CatalogNotFound, CatalogConflict) as error:
        _handle_catalog_error(error)


@admin_router.patch(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="[Admin only] Update a biller service",
    description=(
        "Admin-only endpoint. Changes service name, amount limits or active flag. "
        "Invalid ranges return 422. Writes an audit record."
    ),
    operation_id="admin_update_service",
    responses=error_responses(401, 403, 404, 422),
)
def update_service(
    service_id: UUID,
    request: ServiceUpdate,
    _principal: Principal = Depends(require_admin),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerServiceRecord:
    try:
        return catalog.update_service(
            service_id,
            name=request.name,
            minimum_amount=request.minimum_amount,
            maximum_amount=request.maximum_amount,
            active=request.active,
        )
    except (CatalogNotFound, CatalogConflict) as error:
        _handle_catalog_error(error)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
