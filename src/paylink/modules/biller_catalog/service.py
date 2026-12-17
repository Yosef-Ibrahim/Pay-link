from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from paylink.audit import record_audit
from paylink.config import ConfigError
from paylink.modules.biller_catalog import configuration
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    RequiredInputRecord,
)


class CatalogNotFound(Exception):
    pass


class CatalogConflict(Exception):
    pass


class CatalogConfigurationError(Exception):
    """The catalog could not be written to config/billers.yaml."""


@dataclass(frozen=True)
class NewService:
    """A first service to create together with its biller."""

    name: str
    minimum_amount: Decimal
    maximum_amount: Decimal
    required_inputs: tuple[str, ...] = ()
    data_type: str = "string"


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

    def create_biller(
        self,
        *,
        name: str,
        adapter_key: str,
        active: bool = True,
        service: NewService | None = None,
        note: str | None = None,
        adapter_kind: str | None = None,
    ) -> BillerRecord:
        """Create a biller, optionally with its first service.

        ``adapter_kind`` also writes the entry into ``config/billers.yaml``, so
        a company added from the console routes a payment exactly like one
        written in the configuration by hand.
        """
        biller = BillerRecord(name=name, adapter_key=adapter_key, active=active)
        if service is not None:
            biller.services.append(
                BillerServiceRecord(
                    name=service.name,
                    minimum_amount=service.minimum_amount,
                    maximum_amount=service.maximum_amount,
                    active=True,
                    required_inputs=[
                        RequiredInputRecord(field_name=field_name, data_type=service.data_type)
                        for field_name in service.required_inputs
                    ],
                )
            )
        self._session.add(biller)
        # Surface a duplicate name or key before the configuration file changes.
        self._flush()
        if adapter_kind is not None:
            try:
                configuration.register_biller(
                    adapter_key=adapter_key, name=name, adapter_kind=adapter_kind
                )
            except ConfigError as error:
                self._session.rollback()
                raise CatalogConfigurationError(str(error)) from error
        reason = f"Biller created: {adapter_key}"
        if note:
            reason = f"{reason} ({note})"
        record_audit(self._session, actor="admin", reason=reason)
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
        self._flush()
        if name is not None:
            try:
                configuration.rename_biller(adapter_key=adapter_key, name=name)
            except ConfigError as error:
                self._session.rollback()
                raise CatalogConfigurationError(str(error)) from error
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

    def _flush(self) -> None:
        try:
            self._session.flush()
        except IntegrityError as exc:
            self._session.rollback()
            raise CatalogConflict("Catalog entry conflicts with an existing entry") from exc

    def _commit(self) -> None:
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise CatalogConflict("Catalog entry conflicts with an existing entry") from exc
