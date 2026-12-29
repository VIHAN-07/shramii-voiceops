"""Human-in-the-loop (HITL) review queue and real LangGraph interrupt/resume endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo, normalize_slot
from app.core.logging import get_logger
from app.graph.workflow import get_thread_state, resume_human_review
from app.repositories import mongo_repo, review_repo
from app.schemas.contracts import APIErrorResponse, HumanReviewResolveRequest
from app.services import scheduling_service, session_service

logger = get_logger(__name__)
router = APIRouter(prefix="/human-review", tags=["Human Review (HITL)"])


def _enrich_review_case(
    case_dict: dict[str, Any],
    *,
    graph_state: dict[str, Any] | None = None,
    mongo_transcripts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = dict(case_dict.get("payload_json") or {})
    turns = list(payload.get("turns") or [])
    if not turns and mongo_transcripts:
        tx0 = mongo_transcripts[0]
        if isinstance(tx0.get("turns"), list):
            turns = list(tx0["turns"])
    extracted = payload.get("extracted_details")
    rag_res = payload.get("rag_result")
    alternatives = [normalize_slot(a) for a in (payload.get("available_alternatives") or [])]

    return {
        **case_dict,
        "id": case_dict["case_id"],
        "category": case_dict.get("reason_code"),
        "reason": case_dict.get("summary"),
        "escalation_reason": case_dict.get("summary"),
        "decision_reason": payload.get("decision_reason") or case_dict.get("summary"),
        "transcript": turns,
        "conversation_transcript": turns,
        "extracted_details": extracted,
        "extracted_json": extracted,
        "rag_result": rag_res,
        "available_alternatives": alternatives,
        "trace_id": payload.get("trace_id"),
        "trace_url": payload.get("trace_url"),
        "graph_state": graph_state,
    }


@router.get("", summary="List human review escalation cases")
def list_human_review_cases(
    status: str | None = Query(default=None),
    urgency: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = review_repo.list_human_review_cases(
        db,
        status=status,
        urgency=urgency,
        reason_code=reason_code,
        include_fixtures=include_fixtures,
    )
    return [_enrich_review_case(review_repo.human_review_to_dict(c)) for c in rows]


@router.get("/{case_id}", summary="Get human review case detail, transcript, extraction & LangGraph state")
def get_human_review_case(
    case_id: str,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> dict[str, Any]:
    case = review_repo.get_human_review_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Human review case '{case_id}' not found.")

    case_dict = review_repo.human_review_to_dict(case)
    graph_state = get_thread_state(case.thread_id) if case.thread_id else None
    tx_docs = (
        mongo_repo.list_transcripts(
            mongo_db,
            session_id=case.session_id,
            include_fixtures=bool(case.is_test_fixture),
            limit=5,
        )
        if case.session_id
        else []
    )
    return _enrich_review_case(case_dict, graph_state=graph_state, mongo_transcripts=tx_docs)


@router.post("/{case_id}/resolve", summary="Resolve a human review case and resume the interrupted LangGraph")
def resolve_human_review(
    case_id: str,
    payload: HumanReviewResolveRequest,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> Any:
    case = review_repo.get_human_review_case(db, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail=f"Human review case '{case_id}' not found.")

    idem_key = payload.idempotency_key or f"review:{case_id}:{payload.action}"
    cached = scheduling_service.check_idempotency(db, idem_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    if case.status in ("resolved", "dismissed"):
        return JSONResponse(
            status_code=409,
            content=APIErrorResponse(
                error="case_already_resolved",
                detail=f"Human review case '{case_id}' is already '{case.status}'.",
                code="case_already_resolved",
                alternatives=[],
            ).model_dump(),
        )

    resolution = {
        "action": payload.action,
        "preferred_slot": payload.preferred_slot,
        "technician_slot_id": payload.technician_slot_id,
        "notes": payload.notes,
        "override_fields": payload.override_fields,
        "resolved_by": payload.resolved_by,
        "idempotency_key": idem_key,
    }

    # Check if a real interrupted LangGraph checkpoint is waiting on `case.thread_id`
    thread_id = case.thread_id
    pending_state = get_thread_state(thread_id) if thread_id else None
    if thread_id and pending_state and pending_state.get("interrupted"):
        try:
            resumed = resume_human_review(thread_id=thread_id, resolution=resolution)
        except Exception as exc:
            logger.exception("Failed to resume LangGraph thread '%s' for case '%s'", thread_id, case_id)
            return JSONResponse(
                status_code=500,
                content=APIErrorResponse(
                    error="resume_failed",
                    detail="Failed to resume the interrupted workflow thread.",
                    code="resume_failed",
                    alternatives=[],
                ).model_dump(),
            )

        session_service.sync_session_after_resume(case.session_id, resumed)
        db.expire_all()
        updated_case = review_repo.get_human_review_case(db, case_id)
        db_changes = resumed.get("db_changes") or {}
        if not db_changes.get("ok", True) and db_changes.get("status_code") == 409:
            alts = [normalize_slot(a) for a in (resumed.get("available_alternatives") or [])]
            return JSONResponse(
                status_code=409,
                content=APIErrorResponse(
                    error="slot_conflict",
                    detail=str(resumed.get("decision_reason") or "Requested slot is occupied."),
                    code="slot_conflict",
                    alternatives=alts,
                ).model_dump(),
            )

        return {
            "ok": True,
            "langgraph_resumed": True,
            "case": _enrich_review_case(
                review_repo.human_review_to_dict(updated_case) if updated_case else review_repo.human_review_to_dict(case)
            ),
            "decision_status": resumed.get("decision_status"),
            "decision_reason": resumed.get("decision_reason"),
            "latest_agent_message": resumed.get("latest_agent_message"),
            "trace_id": resumed.get("trace_id"),
            "trace_url": resumed.get("trace_url"),
            "db_changes": db_changes,
        }

    # Direct fallback when a case has no pending LangGraph interrupt checkpoint
    op_result: dict[str, Any] = {"ok": True}
    if case.visit_id:
        note = payload.notes or f"Resolved manually by {payload.resolved_by} ({payload.action})."
        if payload.action == "confirm":
            op_result = scheduling_service.confirm_visit_slot(
                db, case.visit_id, reason=note, idempotency_key=f"{idem_key}:op", mongo_db=mongo_db
            )
        elif payload.action == "cancel":
            op_result = scheduling_service.cancel_visit_and_release_slot(
                db, case.visit_id, reason=note, idempotency_key=f"{idem_key}:op", mongo_db=mongo_db
            )
        elif payload.action == "reschedule" or (
            payload.action == "approve" and (payload.preferred_slot or payload.technician_slot_id)
        ):
            op_result = scheduling_service.reschedule_visit_slot(
                db,
                case.visit_id,
                target_slot_label=payload.preferred_slot,
                target_slot_id=payload.technician_slot_id,
                reason=note,
                allocation_source="human_review",
                idempotency_key=f"{idem_key}:op",
                mongo_db=mongo_db,
            )
        else:
            preserved = "safety_escalated" if case.reason_code == "safety_hazard" else "pending_followup"
            op_result = scheduling_service.mark_visit_status(
                db,
                case.visit_id,
                status=preserved,
                reason=note,
                last_call_outcome=f"review_{payload.action}",
                idempotency_key=f"{idem_key}:op",
                mongo_db=mongo_db,
            )

        if not op_result.get("ok"):
            alts = [normalize_slot(a) for a in (op_result.get("alternatives") or [])]
            return JSONResponse(
                status_code=int(op_result.get("status_code") or 409),
                content=APIErrorResponse(
                    error=str(op_result.get("code") or "resolution_conflict"),
                    detail=str(op_result.get("message") or "Resolution could not be applied."),
                    code=str(op_result.get("code") or "resolution_conflict"),
                    alternatives=alts,
                ).model_dump(),
            )

    review_repo.resolve_human_review_case(
        db,
        case,
        resolution_action=payload.action,
        resolution_notes=payload.notes,
        resolved_by=payload.resolved_by,
        status="dismissed" if payload.action == "reject" else "resolved",
    )
    db.commit()
    return {
        "ok": True,
        "langgraph_resumed": False,
        "case": _enrich_review_case(review_repo.human_review_to_dict(case)),
        "decision_status": (op_result.get("visit") or {}).get("status"),
        "decision_reason": op_result.get("reason") or payload.notes,
    }
