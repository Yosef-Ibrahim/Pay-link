"""Add the columns the payment flow needs.

Revision ID: 0003_payment_flow
Revises: 0002_phase2_schema
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_payment_flow"
down_revision: str | None = "0002_phase2_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payments",
        sa.Column("biller_key", sa.String(length=80), nullable=False, server_default=""),
    )
    op.add_column(
        "payments",
        sa.Column("biller_reference", sa.String(length=120), nullable=True),
    )
    op.create_index("ix_payments_biller_reference", "payments", ["biller_reference"])
    op.add_column(
        "notifications",
        sa.Column("body", sa.String(length=500), nullable=True),
    )
    with op.batch_alter_table("idempotency_records") as batch_op:
        batch_op.create_unique_constraint("uq_idempotency_records_key", ["key"])


def downgrade() -> None:
    with op.batch_alter_table("idempotency_records") as batch_op:
        batch_op.drop_constraint("uq_idempotency_records_key", type_="unique")
    op.drop_column("notifications", "body")
    op.drop_index("ix_payments_biller_reference", table_name="payments")
    op.drop_column("payments", "biller_reference")
    op.drop_column("payments", "biller_key")
    op.drop_column("customers", "blocked_until")
