"""Observability, audit logs, SQL/Mongo demo queries, and outbox flush endpoints."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo
from app.database.outbox import flush_outbox_events, get_outbox_summary
from app.database.sql_queries import execute_mongo_human_review_query, execute_tomorrow_schedule_query
from app.repositories import mongo_repo, visit_repo

router = APIRouter(prefix="/logs", tags=["Logs & Observability"])


@router.get("/calls", summary="List PostgreSQL call_responses audit logs")
def get_call_logs(
    visit_id: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = visit_repo.list_call_responses(
        db,
        visit_id=visit_id,
        session_id=session_id,
        include_fixtures=include_fixtures,
        limit=limit,
    )
    return [visit_repo.call_response_to_dict(r) for r in rows]


@router.get("/transcripts", summary="List MongoDB call_transcripts documents")
def get_transcript_logs(
    visit_id: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    mongo_db: Any = Depends(get_mongo),
) -> list[dict[str, Any]]:
    return mongo_repo.list_transcripts(
        mongo_db,
        visit_id=visit_id,
        session_id=session_id,
        include_fixtures=include_fixtures,
        limit=limit,
    )


@router.get("/extractions", summary="List MongoDB extracted_details JSON documents")
def get_extraction_logs(
    visit_id: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    intent: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    mongo_db: Any = Depends(get_mongo),
) -> list[dict[str, Any]]:
    return mongo_repo.list_extracted_details(
        mongo_db,
        visit_id=visit_id,
        session_id=session_id,
        intent=intent,
        include_fixtures=include_fixtures,
        limit=limit,
    )


@router.get("/decisions", summary="List MongoDB agent_decision_logs documents")
def get_decision_logs(
    visit_id: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    escalated_only: bool = Query(default=False),
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    mongo_db: Any = Depends(get_mongo),
) -> list[dict[str, Any]]:
    return mongo_repo.list_decision_logs(
        mongo_db,
        visit_id=visit_id,
        session_id=session_id,
        escalated_only=escalated_only,
        include_fixtures=include_fixtures,
        limit=limit,
    )


@router.get("/errors", summary="List logged error, conflict, and safety escalation events")
def get_error_logs(
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    mongo_db: Any = Depends(get_mongo),
) -> list[dict[str, Any]]:
    return mongo_repo.list_error_logs(
        mongo_db, include_fixtures=include_fixtures, limit=limit
    )


@router.get("/sql-demo", summary="Execute the assignment SQL query for tomorrow's schedule")
def get_sql_demo(
    service_date: str | None = Query(default=None, alias="date"),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    parsed: date | None = None
    if service_date:
        try:
            parsed = date.fromisoformat(service_date)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD.") from exc
    result = execute_tomorrow_schedule_query(db, service_date=parsed, include_fixtures=include_fixtures)
    columns = list(result["rows"][0].keys()) if result.get("rows") else []
    return {
        **result,
        "query": result["sql"],
        "description": "Tomorrow's finalized schedule joined across technicians, slots, visits, and customers.",
        "columns": columns,
        "outbox_summary": get_outbox_summary(db),
    }


@router.get("/mongo-demo", summary="Execute the assignment MongoDB query for human-attention decisions")
def get_mongo_demo(
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    mongo_db: Any = Depends(get_mongo),
) -> dict[str, Any]:
    result = execute_mongo_human_review_query(
        mongo_db, include_fixtures=include_fixtures, limit=limit
    )
    return {
        **result,
        "description": "All calls and agent decisions needing human attention (safety, unknown cost, conflicts, ambiguity, retries).",
        "filter": (result.get("query") or {}).get("filter", {}),
    }


@router.post("/outbox/flush", summary="Flush pending PostgreSQL -> MongoDB outbox events")
def flush_outbox(
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> dict[str, Any]:
    flushed = flush_outbox_events(db, mongo_db=mongo_db, commit=True)
    return {
        **flushed,
        "outbox_summary": get_outbox_summary(db),
    }
