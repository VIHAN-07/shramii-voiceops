"""Isolated Test Lab endpoints for the 8 mandatory assignment cases + 6 bonus scenarios."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.services import test_lab_service

router = APIRouter(prefix="/test-lab", tags=["Test Lab"])


@router.get("/cases", summary="List metadata and latest results for all 8 mandatory + 6 bonus test cases")
def list_cases() -> dict[str, Any]:
    cases = test_lab_service.list_test_cases()
    return {
        "total": len(cases),
        "mandatory_count": sum(1 for c in cases if c["is_mandatory"]),
        "bonus_count": sum(1 for c in cases if not c["is_mandatory"]),
        "cases": cases,
    }


@router.post("/run/{case_id}", summary="Run one isolated Test Lab case through real LangGraph, PG, RAG & Mongo")
def run_one_case(
    case_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return test_lab_service.run_test_case(db, case_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown test case '{case_id}'.") from exc


@router.post("/run-all", summary="Run all 8 mandatory test cases in isolation and store latest reports")
def run_all_cases(
    include_bonus: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return test_lab_service.run_all_mandatory_tests(db, include_bonus=include_bonus)
