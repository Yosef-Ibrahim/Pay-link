"""Funding sources, and the ledger row that belongs to them.

A wallet top-up now has a funding side: a mock card or bank account. This
migration adds those accounts (``funding_sources``), the movement that joins
one to a wallet (``funding_transactions``), and lets one ``ledger_entries`` row
belong to a funding source instead of a wallet, so a successful top-up can
write both sides of the same movement.

Revision ID: 0007_funding_sources
Revises: 0006_customer_auth
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import Uuid

revision: str = "0007_funding_sources"
down_revision: str | None = "0006_customer_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "funding_sources",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("owner_id", Uuid(), nullable=False),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("opening_balance", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "owner_type IN ('customer', 'agent')", name="ck_funding_sources_owner_type"
        ),
        sa.CheckConstraint("kind IN ('card', 'bank_account')", name="ck_funding_sources_kind"),
        sa.CheckConstraint("status IN ('active', 'removed')", name="ck_funding_sources_status"),
        sa.CheckConstraint("opening_balance >= 0", name="ck_funding_sources_opening_balance"),
        sa.PrimaryKeyConstraint("id", name="pk_funding_sources"),
    )
    op.create_index("ix_funding_sources_owner", "funding_sources", ["owner_type", "owner_id"])

    with op.batch_alter_table("ledger_entries") as batch:
        batch.add_column(sa.Column("funding_source_id", Uuid(), nullable=True))
        batch.alter_column("wallet_id", existing_type=Uuid(), nullable=True)
        batch.create_foreign_key(
            "fk_ledger_entries_funding_source_id_funding_sources",
            "funding_sources",
            ["funding_source_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint(
            "ck_ledger_entries_one_account",
            "(wallet_id IS NULL) <> (funding_source_id IS NULL)",
        )
        batch.create_index("ix_ledger_entries_funding_source_id", ["funding_source_id"])

    op.create_table(
        "funding_transactions",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("funding_source_id", Uuid(), nullable=False),
        sa.Column("wallet_id", Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("provider_reference", sa.String(length=120), nullable=True),
        sa.Column("failure_reason", sa.String(length=255), nullable=True),
        sa.Column("source_entry_id", Uuid(), nullable=True),
        sa.Column("wallet_entry_id", Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('succeeded', 'declined', 'failed')",
            name="ck_funding_transactions_status",
        ),
        sa.CheckConstraint("amount > 0", name="ck_funding_transactions_amount_positive"),
        sa.ForeignKeyConstraint(
            ["funding_source_id"],
            ["funding_sources.id"],
            name="fk_funding_transactions_funding_source_id_funding_sources",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["wallet_id"],
            ["wallets.id"],
            name="fk_funding_transactions_wallet_id_wallets",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_entry_id"],
            ["ledger_entries.id"],
            name="fk_funding_transactions_source_entry_id_ledger_entries",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["wallet_entry_id"],
            ["ledger_entries.id"],
            name="fk_funding_transactions_wallet_entry_id_ledger_entries",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_funding_transactions_idempotency_key"),
        sa.PrimaryKeyConstraint("id", name="pk_funding_transactions"),
    )
    op.create_index(
        "ix_funding_transactions_source",
        "funding_transactions",
        ["funding_source_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_funding_transactions_source", table_name="funding_transactions")
    op.drop_table("funding_transactions")
    with op.batch_alter_table("ledger_entries") as batch:
        batch.drop_index("ix_ledger_entries_funding_source_id")
        batch.drop_constraint("ck_ledger_entries_one_account", type_="check")
        batch.drop_constraint(
            "fk_ledger_entries_funding_source_id_funding_sources", type_="foreignkey"
        )
        batch.alter_column("wallet_id", existing_type=Uuid(), nullable=False)
        batch.drop_column("funding_source_id")
    op.drop_index("ix_funding_sources_owner", table_name="funding_sources")
    op.drop_table("funding_sources")
