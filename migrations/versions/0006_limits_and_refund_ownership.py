"""Add exact payment limits and refund ownership fields.

Revision ID: 0006_limits_refund
Revises: 0005_seed_catalog
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_limits_refund"
down_revision: str | None = "0005_seed_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.create_check_constraint(
            "ck_payments_amount_assignment_limits",
            "amount >= 5.00 AND amount <= 10000.00",
        )
    with op.batch_alter_table("refund_requests") as batch_op:
        batch_op.add_column(sa.Column("requested_by_customer_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("requested_by_agent_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("amount", sa.Numeric(12, 2), nullable=True))
        batch_op.create_foreign_key(
            "fk_refund_requests_requested_by_customer",
            "customers",
            ["requested_by_customer_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_refund_requests_requested_by_agent",
            "agents",
            ["requested_by_agent_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_refund_requests_amount_positive",
            "amount IS NULL OR amount > 0",
        )


def downgrade() -> None:
    with op.batch_alter_table("refund_requests") as batch_op:
        batch_op.drop_constraint(
            "ck_refund_requests_amount_positive",
            type_="check",
        )
        batch_op.drop_constraint(
            "fk_refund_requests_requested_by_agent",
            type_="foreignkey",
        )
        batch_op.drop_constraint(
            "fk_refund_requests_requested_by_customer",
            type_="foreignkey",
        )
        batch_op.drop_column("requested_by_agent_id")
        batch_op.drop_column("requested_by_customer_id")
        batch_op.drop_column("amount")
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_constraint(
            "ck_payments_amount_assignment_limits",
            type_="check",
        )
