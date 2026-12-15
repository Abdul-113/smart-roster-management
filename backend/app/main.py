"""Minimal FastAPI application for M4 health verification."""

from __future__ import annotations

from fastapi import Depends, FastAPI, Response, status
from sqlalchemy.orm import Session

from app.db import check_db_connectivity, get_db

app = FastAPI(title="Smart Roster Management API", version="0.1.0")


@app.get("/health")
def health(response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    """Verify live database reachability via SELECT 1."""
    try:
        ok = check_db_connectivity(db)
    except Exception:
        ok = False

    if not ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "error", "database": "unreachable"}

    return {"status": "ok", "database": "reachable"}
