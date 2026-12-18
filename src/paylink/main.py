from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

import paylink.models  # noqa: F401  (registers every table on Base.metadata)
from paylink.admin_console import console_router
from paylink.api_docs import (
    ErrorResponse,
    build_app_kwargs,
    error_responses,
    use_shared_error_schema,
)
from paylink.config import get_config
from paylink.config_api import router as config_router
from paylink.database import check_database
from paylink.modules.accounts_wallet.api import (
    accounts_admin_router,
    agents_admin_router,
    customers_router,
    wallets_router,
)
from paylink.modules.auth.api import router as auth_router
from paylink.modules.auth.service import bootstrap_startup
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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate auth settings and seed the admin account before serving."""
    bootstrap_startup()
    yield


app = FastAPI(**build_app_kwargs(get_config()), lifespan=lifespan)
use_shared_error_schema(app)
app.include_router(auth_router)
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
app.include_router(console_router)


@app.get(
    "/health",
    tags=["Health"],
    summary="Liveness check",
    description="Public endpoint. Returns ok when the API process is running.",
    operation_id="health_check",
)
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(
    "/ready",
    tags=["Health"],
    summary="Readiness check",
    description=(
        "Public health probe. Checks that the API can query the database. "
        "Returns 503 when the database is unavailable."
    ),
    operation_id="readiness_check",
    responses={
        200: {"description": "Database connection is ready."},
        **error_responses(503),
    },
)
def readiness() -> dict[str, str]:
    try:
        check_database()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable",
        ) from exc
    return {"status": "ready", "database": "ok"}


__all__ = ["ErrorResponse", "app"]

# The two web apps are static files only, mounted after every API route so a
# page can never take the place of an API route.
#
#   http://127.0.0.1:8000/          -> the admin / operations console
#   http://127.0.0.1:8000/customer/ -> the customer wallet app
#
# The console is mounted on "/" last, so it only answers paths no route and no
# other mount already claimed.
app.mount(
    "/customer",
    StaticFiles(directory=Path(__file__).parent / "customer", html=True),
    name="customer",
)
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).parent / "admin", html=True),
    name="admin",
)

