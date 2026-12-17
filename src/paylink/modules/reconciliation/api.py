"""Reconciliation HTTP routes (P4)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from paylink.audit import record_audit
from paylink.auth import require_admin_token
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

router = APIRouter(prefix="/admin/reconciliation", tags=["reconciliation"])


class SettlementRunRequest(BaseModel):
    biller_key: str = Field(min_length=1, max_length=80)
    settlement_file: str = Field(min_length=1)


class DifferenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    payment_id: UUID | None
    difference: str


class SettlementRunResponse(BaseModel):
    id: UUID
    biller_key: str
    status: str
    run_date: datetime
    differences: list[DifferenceResponse]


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


@router.post("/runs", response_model=SettlementRunResponse, status_code=status.HTTP_201_CREATED)
def start_run(
    request: SettlementRunRequest,
    _actor: str = Depends(require_admin_token),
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


@router.get("/runs/{run_id}", response_model=SettlementRunResponse)
def read_run(
    run_id: UUID,
    _actor: str = Depends(require_admin_token),
    session: Session = Depends(get_db_session),
) -> SettlementRunResponse:
    run = session.get(SettlementRunRecord, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Settlement run not found")
    return _run_response(session, run)
