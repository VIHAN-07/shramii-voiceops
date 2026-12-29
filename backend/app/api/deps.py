"""Shared FastAPI dependencies and response normalization helpers."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy.orm import Session

from app.database.mongodb import get_mongo_db
from app.database.postgres import SessionLocal


def get_db() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy Session per request and close it cleanly."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_mongo() -> Any | None:
    """Return the MongoDB Database handle when reachable, else None (never blocks requests)."""
    return get_mongo_db(raise_on_error=False)


def normalize_slot(slot: dict[str, Any]) -> dict[str, Any]:
    """Ensure every slot dict exposes both backend canonical and frontend alias keys."""
    slot_id = slot.get("slot_id") if slot.get("slot_id") is not None else slot.get("technician_slot_id")
    label = slot.get("slot_label") or slot.get("time_slot")
    s_date = slot.get("service_date") or slot.get("slot_date") or slot.get("date")
    conf_status = slot.get("visit_status") or slot.get("schedule_status") or slot.get("status")
    return {
        **slot,
        "slot_id": slot_id,
        "technician_slot_id": slot_id,
        "slot_label": label,
        "time_slot": label,
        "service_date": s_date,
        "slot_date": s_date,
        "date": s_date,
        "confirmation_status": conf_status,
    }


def normalize_customer(c: dict[str, Any]) -> dict[str, Any]:
    """Expose both `full_name`/`name`, `phone_number`/`phone`, and `preferred_language`/`language`."""
    return {
        **c,
        "name": c.get("full_name") or c.get("name") or c.get("customer_id"),
        "phone": c.get("phone_number") or c.get("phone"),
        "language": c.get("preferred_language") or c.get("language") or "en",
    }


def normalize_technician(t: dict[str, Any]) -> dict[str, Any]:
    """Expose both `full_name`/`name` and `phone_number`/`phone`."""
    return {
        **t,
        "name": t.get("full_name") or t.get("name") or t.get("technician_id"),
        "phone": t.get("phone_number") or t.get("phone"),
    }


def normalize_visit(v: dict[str, Any]) -> dict[str, Any]:
    """Expose canonical Visit fields alongside frontend `VisitRecord` keys."""
    slot_label = v.get("slot_label") or v.get("preferred_time_slot")
    status = v.get("status") or v.get("confirmation_status") or "pending_followup"
    return {
        **v,
        "phone": v.get("customer_phone") or v.get("phone"),
        "appliance_problem": v.get("issue_description") or v.get("appliance_problem"),
        "scheduled_slot": slot_label,
        "time_slot": slot_label,
        "language": v.get("preferred_language") or v.get("language") or "en",
        "confirmation_status": status,
        "call_outcome": v.get("last_call_outcome") or v.get("call_outcome"),
        "retry_count": int(v.get("call_attempts") or 0),
    }
