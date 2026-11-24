from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from paylink.database import check_database

app = FastAPI(
    title="PayLink API",
    description="Phase 1 service foundation. Payment features are planned for Phase 2.",
    version="0.1.0",
)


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
