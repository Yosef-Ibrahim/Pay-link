"""Import every ORM model so ``Base.metadata`` is complete.

Import this module before ``Base.metadata.create_all`` or an Alembic autogenerate.
"""

from paylink.audit import AuditRecord
from paylink.modules.accounts_wallet.models import (
    AgentRecord,
    CustomerRecord,
    LedgerEntryRecord,
    RefundRequestRecord,
    WalletRecord,
)
from paylink.modules.biller_catalog.models import (
    BillerRecord,
    BillerServiceRecord,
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
    SettlementRunRecord,
)

__all__ = [
    "AgentRecord",
    "AuditRecord",
    "BillerRecord",
    "BillerServiceRecord",
    "CustomerRecord",
    "IdempotencyRecord",
    "LedgerEntryRecord",
    "NotificationRecord",
    "PaymentAttemptRecord",
    "PaymentRecord",
    "ReconciliationItemRecord",
    "RefundRequestRecord",
    "RequiredInputRecord",
    "SettlementRunRecord",
    "WalletRecord",
]
