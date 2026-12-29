"""Dashboard metrics and tomorrow's confirmation campaign router."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo
from app.core.config import get_settings
from app.core.timezone import tomorrow_ist
from app.repositories import mongo_repo, review_repo, scheduling_repo, visit_repo
from app.schemas.contracts import CampaignRequest
from app.services import campaign_service, scheduling_service

router = APIRouter(tags=["Dashboard & Campaigns"])


@router.get("/dashboard/metrics", summary="Real database KPI metrics, charts, and recent decisions")
def dashboard_metrics(
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> dict[str, Any]:
    settings = get_settings()
    target_date = tomorrow_ist()

    visits = visit_repo.list_visits(db, service_date=target_date, include_fixtures=False)
    customers = visit_repo.list_customers(db, include_fixtures=False)
    waitlist = scheduling_repo.list_waitlist_entries(db, include_fixtures=False)
    open_reviews = review_repo.list_human_review_cases(db, status="open", include_fixtures=False)
    schedule = scheduling_service.get_schedule_by_technician(db, service_date=target_date, include_fixtures=False)

    status_counts = Counter(v.status for v in visits)
    confirmed = status_counts.get("confirmed", 0)
    cancelled = status_counts.get("cancelled", 0)
    rescheduled = status_counts.get("rescheduled", 0)
    unconfirmed = status_counts.get("unconfirmed", 0)
    pending = (
        status_counts.get("scheduled", 0)
        + status_counts.get("pending_followup", 0)
        + status_counts.get("reschedule_requested", 0)
        + unconfirmed
    )
    dnc_customers = sum(1 for c in customers if c.do_not_call)
    active_waitlist = sum(1 for w in waitlist if w.status in ("waiting", "offered"))

    technician_utilization: list[dict[str, Any]] = []
    for tech in schedule.get("technicians") or []:
        slots = tech.get("slots") or []
        total = len(slots)
        booked = sum(1 for s in slots if s.get("occupied"))
        tech_confirmed = sum(1 for s in slots if s.get("visit_status") == "confirmed")
        available = sum(1 for s in slots if not s.get("occupied") and s.get("status") == "available")
        util_pct = round((booked / total) * 100.0, 1) if total else 0.0
        technician_utilization.append(
            {
                "technician_id": tech["technician_id"],
                "technician_name": tech["technician_name"],
                "booked": booked,
                "booked_slots": booked,
                "confirmed": tech_confirmed,
                "available": available,
                "available_slots": available,
                "total": total,
                "total_slots": total,
                "utilization_pct": util_pct,
            }
        )

    outcome_labels = {
        "confirmed": "Confirmed",
        "rescheduled": "Rescheduled",
        "cancelled": "Cancelled",
        "pending_followup": "Pending Follow-up",
        "unconfirmed": "Unconfirmed",
        "human_review": "Human Review",
        "safety_escalated": "Safety Escalated",
        "dnc_paused": "DNC Paused",
        "scheduled": "Scheduled",
        "reschedule_requested": "Reschedule Req.",
    }
    call_outcomes = [
        {
            "outcome": status,
            "name": outcome_labels.get(status, status.replace("_", " ").title()),
            "label": outcome_labels.get(status, status.replace("_", " ").title()),
            "count": count,
        }
        for status, count in status_counts.items()
        if count > 0
    ]

    # Prefer MongoDB agent decision logs, fall back to PostgreSQL outbox events
    recent_activity: list[dict[str, Any]] = []
    mongo_decisions = mongo_repo.list_decision_logs(mongo_db, include_fixtures=False, limit=12)
    if mongo_decisions:
        for idx, doc in enumerate(mongo_decisions):
            recent_activity.append(
                {
                    "id": doc.get("event_uuid") or idx,
                    "event_type": doc.get("event_type") or "agent_decision",
                    "action": doc.get("action") or doc.get("reason_code") or doc.get("confirmation_status"),
                    "summary": doc.get("decision_reason") or doc.get("event_type") or "Agent decision logged",
                    "message": doc.get("decision_reason"),
                    "decision_reason": doc.get("decision_reason"),
                    "visit_id": doc.get("visit_id"),
                    "customer_id": doc.get("customer_id"),
                    "status": doc.get("confirmation_status") or doc.get("status"),
                    "trace_id": doc.get("trace_id"),
                    "trace_url": doc.get("trace_url"),
                    "timestamp": doc.get("created_at"),
                    "created_at": doc.get("created_at"),
                }
            )
    else:
        outbox_rows = scheduling_repo.list_outbox_events(db, include_fixtures=False, limit=12)
        for ev in outbox_rows:
            payload = ev.payload_json or {}
            recent_activity.append(
                {
                    "id": ev.event_uuid,
                    "event_type": ev.event_type,
                    "action": payload.get("action") or ev.event_type,
                    "summary": payload.get("decision_reason") or f"{ev.event_type} ({ev.visit_id or ev.aggregate_id})",
                    "message": payload.get("decision_reason"),
                    "decision_reason": payload.get("decision_reason"),
                    "visit_id": ev.visit_id,
                    "customer_id": ev.customer_id,
                    "status": payload.get("confirmation_status") or ev.mongo_sync_status,
                    "trace_id": payload.get("trace_id"),
                    "trace_url": payload.get("trace_url"),
                    "timestamp": ev.created_at.isoformat() if ev.created_at else None,
                    "created_at": ev.created_at.isoformat() if ev.created_at else None,
                }
            )

    return {
        "tomorrow_date": target_date.isoformat(),
        "timezone": settings.timezone,
        "is_simulation": True,
        "llm_mode": settings.effective_llm_mode,
        "total_scheduled": len(visits),
        "confirmed": confirmed,
        "cancelled": cancelled,
        "pending": pending,
        "rescheduled": rescheduled,
        "unconfirmed": unconfirmed,
        "available_slots": schedule.get("available_slots", 0),
        "total_slots": schedule.get("total_slots", 0),
        "waiting_list": active_waitlist,
        "human_review": len(open_reviews),
        "do_not_call": dnc_customers,
        "technician_utilization": technician_utilization,
        "call_outcomes": call_outcomes,
        "recent_activity": recent_activity,
    }


@router.post("/campaigns/confirm-tomorrow", summary="Run or preview tomorrow's confirmation campaign (skips DNC)")
def confirm_tomorrow_campaign(
    payload: CampaignRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return campaign_service.run_confirmation_campaign(
        db,
        scenario=payload.scenario,
        include_previously_unconfirmed=payload.include_previously_unconfirmed,
    )
