"""Import every ORM model so ``Base.metadata`` is complete.

Import this module before ``Base.metadata.create_all`` or an Alembic autogenerate.
"""

from paylink.audit import AuditRecord
from paylink.modules.accounts_wallet.models import (
    AgentRecord,
    CustomerRecord,
    FundingSourceRecord,
    FundingTransactionRecord,
    LedgerEntryRecord,
    RefundRequestRecord,
    WalletRecord,
)
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
    FeeRuleRecord,
    RequiredInputRecord,
)
from paylink.modules.notifications.models import NotificationRecord
from paylink.modules.payment_processing.models import (
    IdempotencyRecord,
    PaymentAttemptRecord,
    PaymentRecord,
)
from paylink.modules.reconciliation.models import (
    ReconciliationItemRecord,
    ReconciliationWatchRecord,
    SettlementRunRecord,
)
from paylink.outbox import EventDeliveryRecord, EventOutboxRecord

__all__ = [
    "AgentRecord",
    "AuditRecord",
    "BillerRecord",
    "BillerServiceRecord",
    "CustomerRecord",
    "EventDeliveryRecord",
    "EventOutboxRecord",
    "FeeRuleRecord",
    "FundingSourceRecord",
    "FundingTransactionRecord",
    "IdempotencyRecord",
    "LedgerEntryRecord",
    "NotificationRecord",
    "PaymentAttemptRecord",
    "PaymentRecord",
    "ReconciliationItemRecord",
    "ReconciliationWatchRecord",
    "RefundRequestRecord",
    "RequiredInputRecord",
    "SettlementRunRecord",
    "WalletRecord",
]
