"""Guarded fictional demo data reset endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo
from app.database.seed import reset_demo_data
from app.schemas.contracts import APIErrorResponse, DemoResetRequest

router = APIRouter(prefix="/demo", tags=["Demo Admin"])


@router.post("/reset", summary="Reset ONLY fictional demo records (requires confirm='RESET_DEMO_DATA')")
def reset_demo(
    payload: DemoResetRequest,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> Any:
    if payload.confirm != "RESET_DEMO_DATA":
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(
                error="confirmation_required",
                detail="Reset rejected. Provide exact confirm='RESET_DEMO_DATA'.",
                code="confirmation_required",
                alternatives=[],
            ).model_dump(),
        )
    return reset_demo_data(db, mongo_db=mongo_db)
