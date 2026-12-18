from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

import paylink.models  # noqa: F401  (registers every table on Base.metadata)
from paylink.config_api import router as config_router
from paylink.database import check_database
from paylink.modules.accounts_wallet.api import (
    accounts_admin_router,
    agents_admin_router,
    customers_router,
    wallets_router,
)
from paylink.modules.biller_catalog.api import admin_router
from paylink.modules.biller_catalog.api import router as biller_catalog_router
from paylink.modules.payment_processing.api import (
    callbacks_router,
    inquiry_router,
    payments_router,
    refund_admin_router,
    reports_router,
)
from paylink.modules.reconciliation.api import router as reconciliation_router

app = FastAPI(
    title="PayLink API",
    description="PayLink bill-payment API.",
    version="0.3.0",
)
app.include_router(biller_catalog_router)
app.include_router(admin_router)
app.include_router(customers_router)
app.include_router(wallets_router)
app.include_router(accounts_admin_router)
app.include_router(agents_admin_router)
app.include_router(config_router)
app.include_router(inquiry_router)
app.include_router(payments_router)
app.include_router(callbacks_router)
app.include_router(refund_admin_router)
app.include_router(reports_router)
app.include_router(reconciliation_router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
def readiness() -> dict[str, str]:
    try:
        check_database()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable",
        ) from exc
    return {"status": "ready", "database": "ok"}
