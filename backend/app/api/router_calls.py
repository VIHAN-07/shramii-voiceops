"""Call session simulator endpoints + Server-Sent Events (SSE) stream for live LangGraph events."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.contracts import APIErrorResponse, CallInputRequest, StartCallRequest
from app.services import session_service
from app.services.session_service import SessionError

router = APIRouter(prefix="/calls", tags=["Call Simulator"])


def _error_response(exc: SessionError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=APIErrorResponse(
            error=exc.code,
            detail=exc.detail,
            code=exc.code,
            alternatives=[],
        ).model_dump(),
    )


@router.post("/sessions", summary="Start a simulated outbound confirmation call session")
def start_call_session(
    payload: StartCallRequest,
    db: Session = Depends(get_db),
) -> Any:
    try:
        return session_service.start_call_session(
            db,
            visit_id=payload.visit_id,
            language=payload.language,
            is_test_fixture=payload.is_test_fixture,
        )
    except SessionError as exc:
        return _error_response(exc)


@router.get("/sessions", summary="List recent call sessions for workflow inspection")
def list_call_sessions(
    include_fixtures: bool = Query(default=False),
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return session_service.list_recent_sessions(db, include_fixtures=include_fixtures, limit=limit)


@router.get("/sessions/{session_id}", summary="Get full call session state, transcript, extraction & node events")
def get_call_session(
    session_id: str,
    db: Session = Depends(get_db),
) -> Any:
    try:
        return session_service.get_call_session(db, session_id)
    except SessionError as exc:
        return _error_response(exc)


@router.post("/sessions/{session_id}/input", summary="Send DTMF, text, or speech input to an active session")
def submit_call_input(
    session_id: str,
    payload: CallInputRequest,
    db: Session = Depends(get_db),
) -> Any:
    try:
        return session_service.submit_call_input(
            db,
            session_id=session_id,
            channel=payload.channel,
            value=payload.value,
            language=payload.language,
            idempotency_key=payload.idempotency_key,
        )
    except SessionError as exc:
        return _error_response(exc)


@router.post("/sessions/{session_id}/no-answer", summary="Simulate an unanswered call without cancelling slot")
def simulate_no_answer(
    session_id: str,
    db: Session = Depends(get_db),
) -> Any:
    try:
        return session_service.simulate_no_answer(db, session_id)
    except SessionError as exc:
        return _error_response(exc)


@router.post("/sessions/{session_id}/end", summary="End call session cleanly without modifying visit status")
def end_call_session(
    session_id: str,
    db: Session = Depends(get_db),
) -> Any:
    try:
        return session_service.end_call_session(db, session_id)
    except SessionError as exc:
        return _error_response(exc)


@router.get("/sessions/{session_id}/stream", summary="SSE stream of real LangGraph node execution events")
async def stream_session_events(
    session_id: str,
    db: Session = Depends(get_db),
) -> Any:
    try:
        # Validate session existence and release DB work before holding SSE stream open
        snapshot = session_service.get_call_session(db, session_id)
    except SessionError as exc:
        return _error_response(exc)

    generator = session_service.subscribe_session_events(session_id, snapshot=snapshot)
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
