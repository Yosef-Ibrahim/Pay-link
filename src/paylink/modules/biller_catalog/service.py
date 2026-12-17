from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from paylink.audit import record_audit
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)


class CatalogNotFound(Exception):
    pass


class CatalogConflict(Exception):
    pass


class BillerCatalog:
    def __init__(self, session: Session) -> None:
        self._session = session

    def list_active(self) -> list[BillerRecord]:
        statement = (
            select(BillerRecord)
            .where(BillerRecord.active.is_(True))
            .options(
                selectinload(
                    BillerRecord.services.and_(BillerServiceRecord.active.is_(True))
                ).selectinload(BillerServiceRecord.required_inputs)
            )
            .order_by(BillerRecord.name)
        )
        return list(self._session.scalars(statement).unique())

    def get_active(self, adapter_key: str) -> BillerRecord:
        statement = (
            select(BillerRecord)
            .where(
                BillerRecord.adapter_key == adapter_key,
                BillerRecord.active.is_(True),
            )
            .options(
                selectinload(
                    BillerRecord.services.and_(BillerServiceRecord.active.is_(True))
                ).selectinload(BillerServiceRecord.required_inputs)
            )
        )
        biller = self._session.scalar(statement)
        if biller is None:
            raise CatalogNotFound("Biller not found")
        return biller

    def get(self, adapter_key: str) -> BillerRecord:
        """Return a biller in any state (active or disabled)."""
        return self._get_admin_biller(adapter_key)

    def create_biller(self, *, name: str, adapter_key: str) -> BillerRecord:
        biller = BillerRecord(name=name, adapter_key=adapter_key, active=True)
        self._session.add(biller)
        record_audit(self._session, actor="admin", reason=f"Biller created: {adapter_key}")
        self._commit()
        return biller

    def update_biller(
        self,
        adapter_key: str,
        *,
        name: str | None = None,
        active: bool | None = None,
    ) -> BillerRecord:
        biller = self._get_admin_biller(adapter_key)
        if name is not None:
            biller.name = name
        if active is not None:
            biller.active = active
        record_audit(
            self._session,
            actor="admin",
            reason=f"Biller updated: {adapter_key} name={biller.name} active={biller.active}",
        )
        self._commit()
        return biller

    def create_service(
        self,
        adapter_key: str,
        *,
        name: str,
        minimum_amount: Decimal,
        maximum_amount: Decimal,
        required_inputs: list[tuple[str, str]],
    ) -> BillerServiceRecord:
        biller = self._get_admin_biller(adapter_key)
        service = BillerServiceRecord(
            name=name,
            minimum_amount=minimum_amount,
            maximum_amount=maximum_amount,
            active=True,
            required_inputs=[
                RequiredInputRecord(field_name=field_name, data_type=data_type)
                for field_name, data_type in required_inputs
            ],
        )
        biller.services.append(service)
        self._session.add(service)
        record_audit(
            self._session,
            actor="admin",
            reason=f"Service created: {adapter_key}/{name}",
        )
        self._commit()
        return service

    def update_service(
        self,
        service_id: UUID,
        *,
        name: str | None = None,
        minimum_amount: Decimal | None = None,
        maximum_amount: Decimal | None = None,
        active: bool | None = None,
    ) -> BillerServiceRecord:
        service = self._session.get(BillerServiceRecord, service_id)
        if service is None:
            raise CatalogNotFound("Service not found")
        if name is not None:
            service.name = name
        if minimum_amount is not None:
            service.minimum_amount = minimum_amount
        if maximum_amount is not None:
            service.maximum_amount = maximum_amount
        if active is not None:
            service.active = active
        if service.minimum_amount < 0 or service.maximum_amount < service.minimum_amount:
            raise ValueError("Service amount range is invalid")
        record_audit(
            self._session,
            actor="admin",
            reason=f"Service updated: {service.id} active={service.active}",
        )
        self._commit()
        return service

    def _get_admin_biller(self, adapter_key: str) -> BillerRecord:
        biller = self._session.scalar(
            select(BillerRecord).where(BillerRecord.adapter_key == adapter_key)
        )
        if biller is None:
            raise CatalogNotFound("Biller not found")
        return biller

    def _commit(self) -> None:
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise CatalogConflict("Catalog entry conflicts with an existing entry") from exc
