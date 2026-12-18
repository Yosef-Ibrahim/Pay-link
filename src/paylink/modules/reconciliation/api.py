"""Reconciliation HTTP routes (P4)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.api_docs import error_responses
from paylink.audit import record_audit
from paylink.auth import Principal, require_admin
from paylink.database import get_db_session
from paylink.deps import get_runtime
from paylink.modules.biller_catalog.service import BillerCatalog, CatalogNotFound
from paylink.modules.reconciliation.models import (
    ReconciliationItemRecord,
    SettlementRunRecord,
)
from paylink.modules.reconciliation.service import ReconciliationService
from paylink.outbox import OutboxPublisher
from paylink.runtime import Runtime

router = APIRouter(prefix="/admin/reconciliation", tags=["Notifications & Reconciliation"])


class SettlementRunRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "biller_key": "electroco",
                    "settlement_file": "reference,status\nPL-ABC123DEF456,paid\n",
                }
            ]
        }
    )
    biller_key: str = Field(
        min_length=1,
        max_length=80,
        description="Biller adapter key to reconcile.",
        examples=["electroco"],
    )
    settlement_file: str = Field(
        min_length=1,
        max_length=1_000_000,
        description="CSV settlement file content with reference and status columns.",
        examples=["reference,status\nPL-ABC123DEF456,paid\n"],
    )


class DifferenceResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "5e6f7a8b-9c0d-4e1f-8a2b-3c4d5e6f7a8b",
                    "payment_id": "6f7a8b9c-0d1e-4f2a-9b3c-4d5e6f7a8b9c",
                    "difference": "Settlement says paid but PayLink payment is refunded",
                }
            ]
        },
    )
    id: UUID = Field(description="Difference row identifier.")
    payment_id: UUID | None = Field(default=None, description="Related payment id when known.")
    difference: str = Field(description="Human-readable mismatch description.")


class SettlementRunResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d",
                    "biller_key": "electroco",
                    "status": "matched",
                    "run_date": "2026-12-18T10:00:00Z",
                    "differences": [],
                }
            ]
        }
    )
    id: UUID = Field(description="Settlement run identifier.")
    biller_key: str = Field(description="Reconciled biller key.", examples=["electroco"])
    status: str = Field(description="matched or differences_found.", examples=["matched"])
    run_date: datetime = Field(description="UTC time the run started.")
    differences: list[DifferenceResponse] = Field(description="Found differences, if any.")


def _run_response(session: Session, run: SettlementRunRecord) -> SettlementRunResponse:
    items = session.scalars(
        select(ReconciliationItemRecord).where(ReconciliationItemRecord.run_id == run.id)
    ).all()
    return SettlementRunResponse(
        id=run.id,
        biller_key=run.biller_key,
        status=run.status,
        run_date=run.run_date,
        differences=[DifferenceResponse.model_validate(item) for item in items],
    )


@router.post(
    "/runs",
    response_model=SettlementRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Admin only] Start a settlement reconciliation run",
    description=(
        "Admin-only endpoint. Compares a biller settlement CSV with PayLink payments, "
        "flags differences and resolves unresolved Unknown payments when the file is "
        "conclusive. Writes an audit record."
    ),
    operation_id="admin_start_reconciliation_run",
    responses=error_responses(401, 403, 404, 422),
)
def start_run(
    request: SettlementRunRequest,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
    runtime: Runtime = Depends(get_runtime),
) -> SettlementRunResponse:
    try:
        BillerCatalog(session).get(request.biller_key)
    except CatalogNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    service = ReconciliationService(session, config=runtime.config, bus=OutboxPublisher(session))
    try:
        run = service.run(request.biller_key, request.settlement_file)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    record_audit(
        session,
        actor="admin",
        reason=f"Settlement run started: {request.biller_key}"[:500],
    )
    session.commit()
    return _run_response(session, run)


@router.get(
    "/runs/{run_id}",
    response_model=SettlementRunResponse,
    summary="[Admin only] Read a reconciliation run",
    description="Admin-only endpoint. Returns a settlement run with its differences.",
    operation_id="admin_read_reconciliation_run",
    responses=error_responses(401, 403, 404),
)
def read_run(
    run_id: UUID,
    _principal: Principal = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> SettlementRunResponse:
    run = session.get(SettlementRunRecord, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Settlement run not found")
    return _run_response(session, run)
