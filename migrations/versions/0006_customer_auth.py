"""Customer login and the response the idempotency key replays.

Revision ID: 0006_customer_auth
Revises: 0005_seed_catalog
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_customer_auth"
down_revision: str | None = "0005_seed_catalog"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "customers",
        sa.Column("password_hash", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "idempotency_records",
        sa.Column("response_body", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("idempotency_records", "response_body")
    op.drop_column("customers", "password_hash")
