from collections.abc import Iterator
from decimal import Decimal
from typing import Self
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from paylink.auth import require_admin_token
from paylink.database import get_db_session
from paylink.modules.biller_catalog.models import BillerRecord, BillerServiceRecord
from paylink.modules.biller_catalog.service import (
    BillerCatalog,
    CatalogConfigurationError,
    CatalogConflict,
    CatalogNotFound,
)

router = APIRouter(prefix="/billers", tags=["biller catalog"])
admin_router = APIRouter(prefix="/admin", tags=["biller catalog administration"])


class RequiredInputCreate(BaseModel):
    field_name: str = Field(min_length=1, max_length=120)
    data_type: str = Field(min_length=1, max_length=32)


class RequiredInputResponse(RequiredInputCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class BillerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    adapter_key: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_-]*$")
    adapter_kind: str | None = Field(
        default=None,
        max_length=40,
        description=(
            "Protocol adapter the company speaks, written to config/billers.yaml so the "
            "runtime can route its payments. Leave empty to change only the database."
        ),
    )


class BillerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    active: bool | None = None


class ServiceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    minimum_amount: Decimal
    maximum_amount: Decimal
    required_inputs: list[RequiredInputCreate] = Field(default_factory=list)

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
    name: str | None = Field(default=None, min_length=1, max_length=120)
    minimum_amount: Decimal | None = None
    maximum_amount: Decimal | None = None
    active: bool | None = None

    @field_validator("minimum_amount", "maximum_amount")
    @classmethod
    def validate_money_precision(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value.as_tuple().exponent < -2):
            raise ValueError("Amounts must be finite and have at most 2 decimal places")
        return value


class ServiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    minimum_amount: Decimal
    maximum_amount: Decimal
    active: bool
    required_inputs: list[RequiredInputResponse]


class BillerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    adapter_key: str
    active: bool
    services: list[ServiceResponse]


def get_catalog(session: Session = Depends(get_db_session)) -> Iterator[BillerCatalog]:
    yield BillerCatalog(session)


def _handle_catalog_error(error: Exception) -> None:
    if isinstance(error, CatalogNotFound):
        raise HTTPException(status_code=404, detail=str(error)) from error
    if isinstance(error, CatalogConflict):
        raise HTTPException(status_code=409, detail=str(error)) from error
    if isinstance(error, CatalogConfigurationError):
        raise HTTPException(status_code=422, detail=str(error)) from error
    raise error


@router.get("", response_model=list[BillerResponse])
def list_billers(catalog: BillerCatalog = Depends(get_catalog)) -> list[BillerRecord]:
    return catalog.list_active()


@router.get("/{adapter_key}", response_model=BillerResponse)
def get_biller(adapter_key: str, catalog: BillerCatalog = Depends(get_catalog)) -> BillerRecord:
    try:
        return catalog.get_active(adapter_key)
    except CatalogNotFound as error:
        _handle_catalog_error(error)


@admin_router.post("/billers", response_model=BillerResponse, status_code=status.HTTP_201_CREATED)
def create_biller(
    request: BillerCreate,
    _actor: str = Depends(require_admin_token),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerRecord:
    try:
        return catalog.create_biller(
            name=request.name,
            adapter_key=request.adapter_key,
            adapter_kind=request.adapter_kind,
        )
    except (CatalogConflict, CatalogConfigurationError) as error:
        _handle_catalog_error(error)


@admin_router.patch("/billers/{adapter_key}", response_model=BillerResponse)
def update_biller(
    adapter_key: str,
    request: BillerUpdate,
    _actor: str = Depends(require_admin_token),
    catalog: BillerCatalog = Depends(get_catalog),
) -> BillerRecord:
    try:
        return catalog.update_biller(adapter_key, name=request.name, active=request.active)
    except (CatalogNotFound, CatalogConflict, CatalogConfigurationError) as error:
        _handle_catalog_error(error)


@admin_router.post(
    "/billers/{adapter_key}/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_service(
    adapter_key: str,
    request: ServiceCreate,
    _actor: str = Depends(require_admin_token),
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


@admin_router.patch("/services/{service_id}", response_model=ServiceResponse)
def update_service(
    service_id: UUID,
    request: ServiceUpdate,
    _actor: str = Depends(require_admin_token),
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
