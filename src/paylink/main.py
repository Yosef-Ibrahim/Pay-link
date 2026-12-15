from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from paylink.database import check_database
from paylink.modules.biller_catalog.api import admin_router
from paylink.modules.biller_catalog.api import router as biller_catalog_router

app = FastAPI(
    title="PayLink API",
    description="PayLink bill-payment API.",
    version="0.2.0",
)
app.include_router(biller_catalog_router)
app.include_router(admin_router)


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
