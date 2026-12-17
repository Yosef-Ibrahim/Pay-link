"""Seed the three built-in billers, their services and required inputs.

Revision ID: 0005_seed_catalog
Revises: 0004_event_bus
"""

from collections.abc import Sequence
from uuid import NAMESPACE_URL, UUID, uuid5

import sqlalchemy as sa
from alembic import op

revision: str = "0005_seed_catalog"
down_revision: str | None = "0004_event_bus"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BILLERS = (
    ("electroco", "ElectroCo", "Electricity", "meter_number"),
    ("aquaco", "AquaCo", "Water", "account_number"),
    ("topupnet", "TopUpNet", "Mobile top-up", "phone"),
)


def _uid(*parts: str) -> UUID:
    return uuid5(NAMESPACE_URL, "https://paylink.local/seed/" + "/".join(parts))


billers = sa.table(
    "billers",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("adapter_key", sa.String()),
    sa.column("active", sa.Boolean()),
)
services = sa.table(
    "biller_services",
    sa.column("id", sa.Uuid()),
    sa.column("biller_id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("minimum_amount", sa.Numeric(12, 2)),
    sa.column("maximum_amount", sa.Numeric(12, 2)),
    sa.column("active", sa.Boolean()),
)
required_inputs = sa.table(
    "required_inputs",
    sa.column("id", sa.Uuid()),
    sa.column("service_id", sa.Uuid()),
    sa.column("field_name", sa.String()),
    sa.column("data_type", sa.String()),
)


def upgrade() -> None:
    bind = op.get_bind()
    for adapter_key, name, service_name, field_name in BILLERS:
        existing = bind.execute(
            sa.select(billers.c.id).where(billers.c.adapter_key == adapter_key)
        ).scalar_one_or_none()
        if existing is not None:
            continue
        biller_id = _uid("biller", adapter_key)
        service_id = _uid("service", adapter_key, service_name)
        input_id = _uid("input", adapter_key, field_name)
        bind.execute(
            billers.insert().values(
                id=biller_id,
                name=name,
                adapter_key=adapter_key,
                active=True,
            )
        )
        bind.execute(
            services.insert().values(
                id=service_id,
                biller_id=biller_id,
                name=service_name,
                minimum_amount="5.00",
                maximum_amount="10000.00",
                active=True,
            )
        )
        bind.execute(
            required_inputs.insert().values(
                id=input_id,
                service_id=service_id,
                field_name=field_name,
                data_type="string",
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    input_ids = [
        _uid("input", adapter_key, field_name)
        for adapter_key, _name, _service_name, field_name in BILLERS
    ]
    service_ids = [
        _uid("service", adapter_key, service_name)
        for adapter_key, _name, service_name, _field_name in BILLERS
    ]
    biller_ids = [_uid("biller", adapter_key) for adapter_key, *_rest in BILLERS]
    bind.execute(required_inputs.delete().where(required_inputs.c.id.in_(input_ids)))
    bind.execute(services.delete().where(services.c.id.in_(service_ids)))
    bind.execute(billers.delete().where(billers.c.id.in_(biller_ids)))
