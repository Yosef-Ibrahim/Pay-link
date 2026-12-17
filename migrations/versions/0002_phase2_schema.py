"""Create the shared Phase 2 schema.

Revision ID: 0002_phase2_schema
Revises: 0001_phase1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import Uuid

revision: str = "0002_phase2_schema"
down_revision: str | None = "0001_phase1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("verification_level", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "verification_level IN ('basic', 'verified')",
            name="ck_customers_verification_level",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customers"),
    )
    op.create_table(
        "agents",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_agents"),
    )
    op.create_table(
        "billers",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("adapter_key", sa.String(length=80), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_billers"),
        sa.UniqueConstraint("adapter_key", name="uq_billers_adapter_key"),
        sa.UniqueConstraint("name", name="uq_billers_name"),
    )
    op.create_table(
        "wallets",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("owner_id", Uuid(), nullable=False),
        sa.Column("owner_type", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="EGP", nullable=False),
        sa.CheckConstraint("owner_type IN ('customer', 'agent')", name="ck_wallets_owner_type"),
        sa.CheckConstraint("currency = 'EGP'", name="ck_wallets_currency"),
        sa.PrimaryKeyConstraint("id", name="pk_wallets"),
        sa.UniqueConstraint("owner_type", "owner_id", name="uq_wallets_owner"),
    )
    op.create_table(
        "biller_services",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("biller_id", Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("minimum_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("maximum_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("minimum_amount >= 0", name="ck_biller_services_minimum_amount"),
        sa.CheckConstraint(
            "maximum_amount >= minimum_amount",
            name="ck_biller_services_amount_range",
        ),
        sa.ForeignKeyConstraint(
            ["biller_id"],
            ["billers.id"],
            name="fk_biller_services_biller_id_billers",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_biller_services"),
        sa.UniqueConstraint("biller_id", "name", name="uq_biller_services_biller_name"),
    )
    op.create_index("ix_biller_services_biller_id", "biller_services", ["biller_id"])
    op.create_table(
        "fee_rules",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("service_id", Uuid(), nullable=False),
        sa.Column("rule_type", sa.String(length=32), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR starts_at <= ends_at",
            name="ck_fee_rules_date_range",
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["biller_services.id"],
            name="fk_fee_rules_service_id_biller_services",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_fee_rules"),
    )
    op.create_index("ix_fee_rules_service_id", "fee_rules", ["service_id"])
    op.create_table(
        "required_inputs",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("service_id", Uuid(), nullable=False),
        sa.Column("field_name", sa.String(length=120), nullable=False),
        sa.Column("data_type", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["biller_services.id"],
            name="fk_required_inputs_service_id_biller_services",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_required_inputs"),
        sa.UniqueConstraint("service_id", "field_name", name="uq_required_inputs_service_field"),
    )
    op.create_index("ix_required_inputs_service_id", "required_inputs", ["service_id"])
    op.create_table(
        "payments",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("customer_id", Uuid(), nullable=False),
        sa.Column("agent_id", Uuid(), nullable=True),
        sa.Column("service_id", Uuid(), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("fee", sa.Numeric(12, 2), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        sa.CheckConstraint("fee >= 0", name="ck_payments_fee_nonnegative"),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name="fk_payments_agent_id_agents",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name="fk_payments_customer_id_customers",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["service_id"],
            ["biller_services.id"],
            name="fk_payments_service_id_biller_services",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payments"),
        sa.UniqueConstraint("reference", name="uq_payments_reference"),
    )
    op.create_index("ix_payments_customer_id", "payments", ["customer_id"])
    op.create_index("ix_payments_service_id", "payments", ["service_id"])
    op.create_index("ix_payments_state", "payments", ["state"])
    op.create_table(
        "ledger_entries",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("wallet_id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("entry_type", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_ledger_entries_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["wallet_id"],
            ["wallets.id"],
            name="fk_ledger_entries_wallet_id_wallets",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ledger_entries"),
    )
    op.create_index("ix_ledger_entries_wallet_id", "ledger_entries", ["wallet_id"])
    op.create_index("ix_ledger_entries_payment_id", "ledger_entries", ["payment_id"])
    op.create_table(
        "payment_attempts",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=False),
        sa.Column("biller_reference", sa.String(length=120), nullable=True),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column(
            "attempted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_payment_attempts_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_payment_attempts"),
    )
    op.create_index("ix_payment_attempts_payment_id", "payment_attempts", ["payment_id"])
    op.create_table(
        "idempotency_records",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_idempotency_records_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_idempotency_records"),
    )
    op.create_index("ix_idempotency_records_key", "idempotency_records", ["key"])
    op.create_table(
        "notifications",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint("retry_count >= 0", name="ck_notifications_retry_count"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_notifications_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_notifications"),
    )
    op.create_index("ix_notifications_payment_id", "notifications", ["payment_id"])
    op.create_table(
        "audit_records",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=True),
        sa.Column("wallet_id", Uuid(), nullable=True),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_audit_records_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["wallet_id"],
            ["wallets.id"],
            name="fk_audit_records_wallet_id_wallets",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_audit_records"),
    )
    op.create_index("ix_audit_records_payment_id", "audit_records", ["payment_id"])
    op.create_index("ix_audit_records_wallet_id", "audit_records", ["wallet_id"])
    op.create_table(
        "refund_requests",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=120), nullable=True),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_refund_requests_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_refund_requests"),
    )
    op.create_index("ix_refund_requests_payment_id", "refund_requests", ["payment_id"])
    op.create_table(
        "settlement_runs",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("biller_key", sa.String(length=80), nullable=False),
        sa.Column("run_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["biller_key"],
            ["billers.adapter_key"],
            name="fk_settlement_runs_biller_key_billers",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_settlement_runs"),
    )
    op.create_index("ix_settlement_runs_biller_key", "settlement_runs", ["biller_key"])
    op.create_table(
        "reconciliation_items",
        sa.Column("id", Uuid(), nullable=False),
        sa.Column("run_id", Uuid(), nullable=False),
        sa.Column("payment_id", Uuid(), nullable=True),
        sa.Column("difference", sa.String(length=500), nullable=False),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payments.id"],
            name="fk_reconciliation_items_payment_id_payments",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["settlement_runs.id"],
            name="fk_reconciliation_items_run_id_settlement_runs",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_reconciliation_items"),
    )
    op.create_index("ix_reconciliation_items_run_id", "reconciliation_items", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_reconciliation_items_run_id", table_name="reconciliation_items")
    op.drop_table("reconciliation_items")
    op.drop_index("ix_settlement_runs_biller_key", table_name="settlement_runs")
    op.drop_table("settlement_runs")
    op.drop_index("ix_refund_requests_payment_id", table_name="refund_requests")
    op.drop_table("refund_requests")
    op.drop_index("ix_audit_records_wallet_id", table_name="audit_records")
    op.drop_index("ix_audit_records_payment_id", table_name="audit_records")
    op.drop_table("audit_records")
    op.drop_index("ix_notifications_payment_id", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_idempotency_records_key", table_name="idempotency_records")
    op.drop_table("idempotency_records")
    op.drop_index("ix_payment_attempts_payment_id", table_name="payment_attempts")
    op.drop_table("payment_attempts")
    op.drop_index("ix_ledger_entries_payment_id", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_wallet_id", table_name="ledger_entries")
    op.drop_table("ledger_entries")
    op.drop_index("ix_payments_state", table_name="payments")
    op.drop_index("ix_payments_service_id", table_name="payments")
    op.drop_index("ix_payments_customer_id", table_name="payments")
    op.drop_table("payments")
    op.drop_index("ix_required_inputs_service_id", table_name="required_inputs")
    op.drop_table("required_inputs")
    op.drop_index("ix_fee_rules_service_id", table_name="fee_rules")
    op.drop_table("fee_rules")
    op.drop_index("ix_biller_services_biller_id", table_name="biller_services")
    op.drop_table("biller_services")
    op.drop_table("wallets")
    op.drop_table("billers")
    op.drop_table("agents")
    op.drop_table("customers")
