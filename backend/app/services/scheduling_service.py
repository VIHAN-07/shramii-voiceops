"""Deterministic, transaction-safe scheduling service for Shramii VoiceOps.

Concurrency & Integrity Guarantees:
1. Row-level locking via `SELECT ... FOR UPDATE` on `technician_slots` in deterministic
   ascending `slot_id` order (deadlock-free).
2. PostgreSQL partial unique index `uq_final_schedule_active_slot` and `btree_gist`
   exclusion constraint enforce double-booking prevention at the DB layer.
3. `IntegrityError` is caught around nested savepoints so failed reschedules preserve
   the original booking untouched and return structured 409 conflicts with alternatives.
4. Waiting-list slots are NEVER auto-allocated — only allocated after explicit
   `respond_to_waitlist_offer(..., accepted=True)`.
5. Do-Not-Call (DNC) stops automated outreach without silently cancelling booked visits.
6. Test fixture visits (`is_test_fixture=True`) are strictly isolated to fixture slots.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.logging import get_logger
from app.core.timezone import now_ist, tomorrow_ist
from app.database.outbox import enqueue_outbox_event, flush_outbox_events
from app.models.orm import (
    ACTIVE_SCHEDULE_STATUSES,
    Customer,
    FinalSchedule,
    TechnicianSlot,
    VISIT_STATUSES,
    WaitingListEntry,
)
from app.repositories import scheduling_repo, visit_repo
from app.schemas.contracts import FIXED_TIME_SLOTS

logger = get_logger(__name__)


def _is_expired(expires_at: Any) -> bool:
    if expires_at is None:
        return False
    return bool(expires_at <= now_ist())


def check_idempotency(session: Session, key: str | None) -> dict[str, Any] | None:
    """Return cached response metadata for an existing non-expired idempotency key."""
    if not key:
        return None
    record = scheduling_repo.get_idempotency_record(session, key)
    if record is None or _is_expired(record.expires_at):
        return None
    return {
        "idempotency_key": record.idempotency_key,
        "scope": record.scope,
        "status_code": record.status_code,
        "body": dict(record.response_body or {}),
    }


def store_idempotency(
    session: Session,
    key: str | None,
    scope: str,
    status_code: int,
    body: dict[str, Any],
    *,
    ttl_hours: int = 24,
    commit: bool = False,
) -> None:
    """Persist an idempotency record safely inside the active or new transaction."""
    if not key:
        return
    expires_at = now_ist() + timedelta(hours=ttl_hours) if ttl_hours > 0 else None
    try:
        with session.begin_nested():
            scheduling_repo.save_idempotency_record(
                session,
                idempotency_key=key,
                scope=scope,
                status_code=status_code,
                response_body=body,
                expires_at=expires_at,
                flush=True,
            )
        if commit:
            session.commit()
    except IntegrityError:
        # Concurrent duplicate insert for same key; safe to ignore
        logger.debug("Idempotency key %s already stored concurrently", key)


def _maybe_flush_outbox(session: Session, mongo_db: Any, flush_outbox: bool) -> dict[str, Any] | None:
    if not flush_outbox:
        return None
    try:
        return flush_outbox_events(session, mongo_db=mongo_db, commit=True)
    except Exception as exc:
        logger.warning("Post-commit outbox flush failed gracefully: %s", exc)
        return {"processed": 0, "synced": 0, "failed": 0, "mongo_available": False, "error": str(exc)}


def _has_skill(slot: TechnicianSlot, appliance_type: str | None) -> bool:
    if not appliance_type:
        return True
    if slot.technician is None or not slot.technician.active:
        return False
    return appliance_type in (slot.technician.skills or [])


def get_available_slots(
    session: Session,
    service_date: date | None = None,
    appliance_type: str | None = None,
    preferred_slot: str | None = None,
    *,
    include_fixtures: bool = False,
) -> list[dict[str, Any]]:
    """Return available slots matching optional appliance skill, with preferred slot ranked first."""
    target_date = service_date or tomorrow_ist()
    slots = scheduling_repo.list_available_slots(
        session,
        target_date,
        appliance_type=appliance_type,
        slot_label=None,
        include_fixtures=include_fixtures,
    )
    items: list[dict[str, Any]] = []
    for slot in slots:
        row = scheduling_repo.slot_to_dict(slot)
        row["preferred_match"] = bool(preferred_slot and slot.slot_label == preferred_slot)
        items.append(row)
    items.sort(
        key=lambda r: (
            not r["preferred_match"],
            r.get("start_time") or "",
            r.get("technician_id") or "",
            r.get("slot_id") or 0,
        )
    )
    return items


def get_schedule_by_technician(
    session: Session,
    service_date: date | None = None,
    include_fixtures: bool = False,
) -> dict[str, Any]:
    """Return full slot schedule grouped by technician with utilization metrics."""
    target_date = service_date or tomorrow_ist()
    techs = visit_repo.list_technicians(
        session, active_only=True, include_fixtures=include_fixtures
    )
    slots = scheduling_repo.list_slots_by_date(
        session, target_date, include_fixtures=include_fixtures
    )
    active_entries = scheduling_repo.list_active_schedules_for_date(
        session, target_date, include_fixtures=include_fixtures
    )
    entry_by_slot: dict[int, FinalSchedule] = {
        e.technician_slot_id: e for e in active_entries
    }

    grouped: dict[str, dict[str, Any]] = {}
    for tech in techs:
        grouped[tech.technician_id] = {
            "technician_id": tech.technician_id,
            "technician_name": tech.full_name,
            "phone_number": tech.phone_number,
            "zone": tech.zone,
            "skills": list(tech.skills or []),
            "slots": [],
        }

    booked_count = 0
    available_count = 0
    held_count = 0

    for slot in slots:
        entry = entry_by_slot.get(slot.slot_id)
        slot_dict = scheduling_repo.slot_to_dict(slot)
        if entry is not None:
            booked_count += 1
            visit = entry.visit
            cust = entry.customer
            slot_dict.update(
                {
                    "occupied": True,
                    "schedule_id": entry.schedule_id,
                    "schedule_status": entry.status,
                    "allocation_source": entry.allocation_source,
                    "decision_reason": entry.reason,
                    "visit_id": entry.visit_id,
                    "waiting_list_id": entry.waiting_list_id,
                    "customer_id": entry.customer_id,
                    "customer_name": cust.full_name if cust else None,
                    "customer_phone": cust.phone_number if cust else None,
                    "do_not_call": bool(cust.do_not_call) if cust else False,
                    "appliance_type": visit.appliance_type if visit else None,
                    "issue_description": visit.issue_description if visit else None,
                    "visit_status": visit.status if visit else None,
                    "urgency": visit.urgency if visit else None,
                }
            )
        else:
            if slot.status == "held":
                held_count += 1
            elif slot.status == "available":
                available_count += 1
            slot_dict.update(
                {
                    "occupied": slot.status != "available",
                    "schedule_id": None,
                    "schedule_status": "held" if slot.status == "held" else "available",
                    "allocation_source": None,
                    "decision_reason": None,
                    "visit_id": None,
                    "waiting_list_id": None,
                    "customer_id": None,
                    "customer_name": None,
                    "customer_phone": None,
                    "do_not_call": False,
                    "appliance_type": None,
                    "issue_description": None,
                    "visit_status": None,
                    "urgency": None,
                }
            )

        if slot.technician_id not in grouped:
            grouped[slot.technician_id] = {
                "technician_id": slot.technician_id,
                "technician_name": slot.technician.full_name if slot.technician else slot.technician_id,
                "phone_number": slot.technician.phone_number if slot.technician else None,
                "zone": slot.technician.zone if slot.technician else None,
                "skills": list(slot.technician.skills or []) if slot.technician else [],
                "slots": [],
            }
        grouped[slot.technician_id]["slots"].append(slot_dict)

    total_slots = len(slots)
    utilization_pct = round((booked_count / total_slots) * 100.0, 1) if total_slots else 0.0

    return {
        "service_date": target_date.isoformat(),
        "total_slots": total_slots,
        "booked_slots": booked_count,
        "held_slots": held_count,
        "available_slots": available_count,
        "utilization_pct": utilization_pct,
        "technicians": list(grouped.values()),
    }


def find_eligible_waitlist_for_slot(
    session: Session,
    slot_id: int,
    *,
    require_preferred_slot: bool = True,
) -> list[dict[str, Any]]:
    """Find waiting-list entries eligible for a released slot (skill + date + non-DNC + priority)."""
    slot = scheduling_repo.get_slot(session, slot_id)
    if slot is None or slot.technician is None:
        return []

    tech_skills = set(slot.technician.skills or [])
    stmt = (
        select(WaitingListEntry)
        .options(joinedload(WaitingListEntry.customer))
        .where(
            WaitingListEntry.status == "waiting",
            WaitingListEntry.preferred_date == slot.service_date,
            WaitingListEntry.is_test_fixture.is_(bool(slot.is_test_fixture)),
        )
        .order_by(WaitingListEntry.priority.asc(), WaitingListEntry.created_at.asc())
    )
    entries = list(session.execute(stmt).scalars().all())
    eligible: list[dict[str, Any]] = []
    for entry in entries:
        if entry.customer is not None and entry.customer.do_not_call:
            continue
        if entry.appliance_type not in tech_skills:
            continue
        preferred_slots = list(entry.preferred_slots or [])
        slot_match = slot.slot_label in preferred_slots
        if require_preferred_slot and not slot_match:
            continue
        item = scheduling_repo.waitlist_to_dict(entry)
        item["preferred_slot_match"] = slot_match
        item["skill_match"] = True
        item["candidate_slot_id"] = slot.slot_id
        item["candidate_slot_label"] = slot.slot_label
        item["candidate_technician_id"] = slot.technician_id
        item["candidate_technician_name"] = slot.technician.full_name
        eligible.append(item)

    eligible.sort(key=lambda e: (not e["preferred_slot_match"], e["priority"], e.get("created_at") or ""))
    return eligible


def confirm_visit_slot(
    session: Session,
    visit_id: str,
    reason: str = "Customer confirmed tomorrow's visit.",
    idempotency_key: str | None = None,
    *,
    session_id: str | None = None,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Confirm a visit's currently assigned slot inside a locked transaction."""
    cached = check_idempotency(session, idempotency_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    visit = visit_repo.get_visit_with_relations(session, visit_id)
    if visit is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "visit_not_found",
            "message": f"Visit '{visit_id}' not found.",
        }

    is_fixture = bool(visit.is_test_fixture)
    if visit.technician_slot_id is None:
        alternatives = get_available_slots(
            session,
            visit.scheduled_date,
            appliance_type=visit.appliance_type,
            preferred_slot=visit.preferred_time_slot,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "no_assigned_slot",
            "message": f"Visit '{visit_id}' has no assigned slot to confirm.",
            "alternatives": alternatives,
        }

    locked = scheduling_repo.lock_slots_for_update(session, [visit.technician_slot_id])
    slot = locked.get(visit.technician_slot_id)
    if slot is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "slot_not_found",
            "message": f"Assigned slot {visit.technician_slot_id} no longer exists.",
        }

    if not _has_skill(slot, visit.appliance_type):
        alternatives = get_available_slots(
            session,
            visit.scheduled_date,
            appliance_type=visit.appliance_type,
            preferred_slot=slot.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 422,
            "code": "skill_mismatch",
            "message": f"Technician '{slot.technician_id}' is not certified for '{visit.appliance_type}'.",
            "alternatives": alternatives,
        }

    active_for_slot = scheduling_repo.get_active_schedule_for_slot(session, slot.slot_id)
    if active_for_slot is not None and active_for_slot.visit_id != visit.visit_id:
        alternatives = get_available_slots(
            session,
            visit.scheduled_date,
            appliance_type=visit.appliance_type,
            preferred_slot=slot.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_occupied",
            "message": f"Slot {slot.slot_label} ({slot.technician_id}) is already booked by another visit.",
            "alternatives": alternatives,
        }

    try:
        with session.begin_nested():
            if active_for_slot is not None:
                schedule_entry = scheduling_repo.update_schedule_entry(
                    session,
                    active_for_slot,
                    status="confirmed",
                    allocation_source="customer_confirmed",
                    reason=reason,
                )
            else:
                schedule_entry = scheduling_repo.create_schedule_entry(
                    session,
                    technician_slot_id=slot.slot_id,
                    visit_id=visit.visit_id,
                    customer_id=visit.customer_id,
                    technician_id=slot.technician_id,
                    service_date=slot.service_date,
                    slot_label=slot.slot_label,
                    status="confirmed",
                    allocation_source="customer_confirmed",
                    reason=reason,
                    is_test_fixture=is_fixture,
                )
            scheduling_repo.set_slot_status(session, slot, "booked")
            visit_repo.update_visit_fields(
                session,
                visit,
                status="confirmed",
                last_call_outcome="confirmed",
                decision_reason=reason,
            )
    except IntegrityError as exc:
        logger.warning("IntegrityError confirming visit %s: %s", visit_id, exc)
        alternatives = get_available_slots(
            session,
            visit.scheduled_date,
            appliance_type=visit.appliance_type,
            preferred_slot=slot.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_conflict_integrity_error",
            "message": "Database double-booking constraint prevented confirming this slot.",
            "alternatives": alternatives,
        }

    enqueue_outbox_event(
        session,
        event_type="visit_confirmed",
        mongo_collection="agent_decision_logs",
        visit_id=visit.visit_id,
        customer_id=visit.customer_id,
        session_id=session_id,
        aggregate_type="visit",
        aggregate_id=visit.visit_id,
        is_test_fixture=is_fixture,
        payload={
            "action": "confirm_visit_slot",
            "confirmation_status": "confirmed",
            "slot_id": slot.slot_id,
            "slot_label": slot.slot_label,
            "technician_id": slot.technician_id,
            "decision_reason": reason,
            "escalated_to_human": False,
            "needs_human_attention": False,
        },
    )

    body: dict[str, Any] = {
        "ok": True,
        "status_code": 200,
        "action": "confirmed",
        "visit": visit_repo.visit_to_dict(visit),
        "schedule": scheduling_repo.schedule_to_dict(schedule_entry),
        "slot": scheduling_repo.slot_to_dict(slot),
        "reason": reason,
    }
    store_idempotency(session, idempotency_key, "confirm_visit", 200, body)
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body


def cancel_visit_and_release_slot(
    session: Session,
    visit_id: str,
    reason: str = "Customer cancelled visit.",
    idempotency_key: str | None = None,
    *,
    session_id: str | None = None,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Cancel a visit, release its slot under the partial unique index, and list eligible waitlist."""
    cached = check_idempotency(session, idempotency_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    visit = visit_repo.get_visit_with_relations(session, visit_id)
    if visit is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "visit_not_found",
            "message": f"Visit '{visit_id}' not found.",
        }

    is_fixture = bool(visit.is_test_fixture)
    released_slot_dict: dict[str, Any] | None = None
    eligible_waitlist: list[dict[str, Any]] = []
    released_slot_obj: TechnicianSlot | None = None

    slot_ids_to_lock = [visit.technician_slot_id] if visit.technician_slot_id is not None else []
    locked = scheduling_repo.lock_slots_for_update(session, slot_ids_to_lock)
    if visit.technician_slot_id is not None:
        released_slot_obj = locked.get(visit.technician_slot_id)

    # Cancel all active schedule rows linked to this visit
    active_entries = list(
        session.execute(
            select(FinalSchedule).where(
                FinalSchedule.visit_id == visit.visit_id,
                FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
            )
        )
        .scalars()
        .all()
    )
    for entry in active_entries:
        scheduling_repo.update_schedule_entry(
            session,
            entry,
            status="cancelled",
            reason=reason,
        )

    if released_slot_obj is not None:
        still_occupied = scheduling_repo.get_active_schedule_for_slot(
            session, released_slot_obj.slot_id
        )
        if still_occupied is None:
            scheduling_repo.set_slot_status(session, released_slot_obj, "available")
        released_slot_dict = scheduling_repo.slot_to_dict(released_slot_obj)
        eligible_waitlist = find_eligible_waitlist_for_slot(session, released_slot_obj.slot_id)

    visit_repo.update_visit_fields(
        session,
        visit,
        status="cancelled",
        last_call_outcome="cancelled",
        decision_reason=reason,
    )

    enqueue_outbox_event(
        session,
        event_type="visit_cancelled",
        mongo_collection="agent_decision_logs",
        visit_id=visit.visit_id,
        customer_id=visit.customer_id,
        session_id=session_id,
        aggregate_type="visit",
        aggregate_id=visit.visit_id,
        is_test_fixture=is_fixture,
        payload={
            "action": "cancel_visit_and_release_slot",
            "confirmation_status": "cancelled",
            "released_slot_id": released_slot_obj.slot_id if released_slot_obj else None,
            "released_slot_label": released_slot_obj.slot_label if released_slot_obj else None,
            "eligible_waitlist_ids": [w["waiting_list_id"] for w in eligible_waitlist],
            "decision_reason": reason,
            "escalated_to_human": False,
            "needs_human_attention": False,
        },
    )

    body: dict[str, Any] = {
        "ok": True,
        "status_code": 200,
        "action": "cancelled",
        "visit": visit_repo.visit_to_dict(visit),
        "released_slot": released_slot_dict,
        "eligible_waitlist": eligible_waitlist,
        "reason": reason,
    }
    store_idempotency(session, idempotency_key, "cancel_visit", 200, body)
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body


def reschedule_visit_slot(
    session: Session,
    visit_id: str,
    target_slot_label: str | None = None,
    target_slot_id: int | None = None,
    reason: str = "",
    idempotency_key: str | None = None,
    *,
    target_date: date | None = None,
    allocation_source: str = "rescheduled",
    session_id: str | None = None,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Reschedule a visit safely with ascending-ID FOR UPDATE locks and IntegrityError recovery.

    If the requested slot is occupied or incompatible, the original booking is PRESERVED
    and a structured 409/422 conflict response with available alternatives is returned.
    """
    cached = check_idempotency(session, idempotency_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    visit = visit_repo.get_visit_with_relations(session, visit_id)
    if visit is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "visit_not_found",
            "message": f"Visit '{visit_id}' not found.",
        }

    is_fixture = bool(visit.is_test_fixture)
    desired_date = target_date or visit.scheduled_date
    current_slot_id = visit.technician_slot_id

    if target_slot_id is None and not target_slot_label:
        alternatives = get_available_slots(
            session,
            desired_date,
            appliance_type=visit.appliance_type,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 400,
            "code": "missing_target_slot",
            "message": "Provide either target_slot_id or target_slot_label to reschedule.",
            "original_visit": visit_repo.visit_to_dict(visit),
            "alternatives": alternatives,
        }

    if target_slot_id is None and target_slot_label not in FIXED_TIME_SLOTS:
        alternatives = get_available_slots(
            session,
            desired_date,
            appliance_type=visit.appliance_type,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 400,
            "code": "invalid_slot_label",
            "message": f"Slot label '{target_slot_label}' is not one of {FIXED_TIME_SLOTS}.",
            "original_visit": visit_repo.visit_to_dict(visit),
            "alternatives": alternatives,
        }

    # Resolve candidate target slot IDs before locking
    candidate_ids: list[int] = []
    if target_slot_id is not None:
        probe = scheduling_repo.get_slot(session, target_slot_id)
        if probe is None:
            alternatives = get_available_slots(
                session,
                desired_date,
                appliance_type=visit.appliance_type,
                include_fixtures=is_fixture,
            )
            return {
                "ok": False,
                "status_code": 404,
                "code": "target_slot_not_found",
                "message": f"Target slot {target_slot_id} does not exist.",
                "original_visit": visit_repo.visit_to_dict(visit),
                "alternatives": alternatives,
            }
        if bool(probe.is_test_fixture) != is_fixture:
            return {
                "ok": False,
                "status_code": 403,
                "code": "fixture_isolation_violation",
                "message": "Cannot assign a demo visit to a fixture slot or vice versa.",
                "original_visit": visit_repo.visit_to_dict(visit),
                "alternatives": get_available_slots(
                    session,
                    desired_date,
                    appliance_type=visit.appliance_type,
                    include_fixtures=is_fixture,
                ),
            }
        if not _has_skill(probe, visit.appliance_type):
            alternatives = get_available_slots(
                session,
                probe.service_date,
                appliance_type=visit.appliance_type,
                preferred_slot=probe.slot_label,
                include_fixtures=is_fixture,
            )
            return {
                "ok": False,
                "status_code": 422,
                "code": "skill_mismatch",
                "message": (
                    f"Technician '{probe.technician_id}' does not support appliance "
                    f"'{visit.appliance_type}'. Original booking preserved."
                ),
                "original_visit": visit_repo.visit_to_dict(visit),
                "alternatives": alternatives,
            }
        candidate_ids = [probe.slot_id]
    else:
        matching_slots = scheduling_repo.list_slots_by_date(
            session,
            desired_date,
            slot_label=target_slot_label,
            include_fixtures=is_fixture,
        )
        skilled_candidates = [s for s in matching_slots if _has_skill(s, visit.appliance_type)]
        # Prefer keeping the same technician first, otherwise deterministic tech order
        skilled_candidates.sort(
            key=lambda s: (s.technician_id != visit.technician_id, s.technician_id, s.slot_id)
        )
        candidate_ids = [s.slot_id for s in skilled_candidates]

    # Lock current slot + all candidate target slots in deterministic ascending slot_id order
    lock_ids = list(candidate_ids)
    if current_slot_id is not None:
        lock_ids.append(current_slot_id)
    locked_map = scheduling_repo.lock_slots_for_update(session, lock_ids)

    chosen_target: TechnicianSlot | None = None
    for cid in candidate_ids:
        cand = locked_map.get(cid)
        if cand is None:
            continue
        if cid == current_slot_id:
            chosen_target = cand
            break
        existing_active = scheduling_repo.get_active_schedule_for_slot(session, cid)
        if existing_active is None and cand.status == "available":
            chosen_target = cand
            break

    if chosen_target is None:
        alternatives = get_available_slots(
            session,
            desired_date,
            appliance_type=visit.appliance_type,
            preferred_slot=target_slot_label,
            include_fixtures=is_fixture,
        )
        conflict_msg = (
            f"Requested slot {target_slot_label or target_slot_id} is already occupied "
            f"for {visit.appliance_type}. Original booking preserved."
        )
        enqueue_outbox_event(
            session,
            event_type="conflict",
            mongo_collection="agent_decision_logs",
            visit_id=visit.visit_id,
            customer_id=visit.customer_id,
            session_id=session_id,
            aggregate_type="visit",
            aggregate_id=visit.visit_id,
            is_test_fixture=is_fixture,
            payload={
                "action": "reschedule_conflict",
                "reason_code": "slot_conflict",
                "requested_slot_label": target_slot_label,
                "requested_slot_id": target_slot_id,
                "confirmation_status": "human_review",
                "decision_reason": reason or conflict_msg,
                "escalated_to_human": True,
                "needs_human_attention": True,
                "alternatives": alternatives,
            },
        )
        body = {
            "ok": False,
            "status_code": 409,
            "code": "slot_occupied",
            "message": conflict_msg,
            "original_visit": visit_repo.visit_to_dict(visit),
            "alternatives": alternatives,
            "reason": reason or conflict_msg,
        }
        store_idempotency(session, idempotency_key, "reschedule_visit", 409, body)
        if commit:
            session.commit()
        _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
        return body

    # Idempotent same-slot reschedule
    if chosen_target.slot_id == current_slot_id:
        active_same = scheduling_repo.get_active_schedule_for_slot(session, chosen_target.slot_id)
        effective_reason = reason or f"Visit already assigned to {chosen_target.slot_label}."
        if active_same is not None:
            scheduling_repo.update_schedule_entry(
                session, active_same, status="rescheduled", reason=effective_reason
            )
        visit_repo.update_visit_fields(
            session,
            visit,
            status="rescheduled",
            last_call_outcome="rescheduled",
            decision_reason=effective_reason,
        )
        body = {
            "ok": True,
            "status_code": 200,
            "action": "already_assigned",
            "visit": visit_repo.visit_to_dict(visit),
            "slot": scheduling_repo.slot_to_dict(chosen_target),
            "schedule": scheduling_repo.schedule_to_dict(active_same) if active_same else None,
            "released_slot": None,
            "eligible_waitlist": [],
            "reason": effective_reason,
        }
        store_idempotency(session, idempotency_key, "reschedule_visit", 200, body)
        if commit:
            session.commit()
        return body

    current_slot = locked_map.get(current_slot_id) if current_slot_id is not None else None
    effective_reason = reason or (
        f"Rescheduled from {visit.preferred_time_slot} to {chosen_target.slot_label} "
        f"with {chosen_target.technician_id}."
    )

    try:
        with session.begin_nested():
            # Release existing active schedule rows for this visit
            old_entries = list(
                session.execute(
                    select(FinalSchedule).where(
                        FinalSchedule.visit_id == visit.visit_id,
                        FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
                    )
                )
                .scalars()
                .all()
            )
            for old_entry in old_entries:
                scheduling_repo.update_schedule_entry(
                    session,
                    old_entry,
                    status="released",
                    reason=f"Released upon reschedule to slot {chosen_target.slot_id} ({chosen_target.slot_label}).",
                )

            if current_slot is not None:
                scheduling_repo.set_slot_status(session, current_slot, "available")

            # Insert new active row — protected by uq_final_schedule_active_slot
            new_entry = scheduling_repo.create_schedule_entry(
                session,
                technician_slot_id=chosen_target.slot_id,
                visit_id=visit.visit_id,
                customer_id=visit.customer_id,
                technician_id=chosen_target.technician_id,
                service_date=chosen_target.service_date,
                slot_label=chosen_target.slot_label,
                status="rescheduled",
                allocation_source=allocation_source,
                reason=effective_reason,
                is_test_fixture=is_fixture,
            )
            scheduling_repo.set_slot_status(session, chosen_target, "booked")
            visit_repo.update_visit_fields(
                session,
                visit,
                technician_id=chosen_target.technician_id,
                technician_slot_id=chosen_target.slot_id,
                scheduled_date=chosen_target.service_date,
                preferred_time_slot=chosen_target.slot_label,
                status="rescheduled",
                last_call_outcome="rescheduled",
                decision_reason=effective_reason,
            )
            visit.technician = chosen_target.technician
            visit.slot = chosen_target
    except IntegrityError as exc:
        logger.warning(
            "IntegrityError rescheduling visit %s to slot %s: %s (original booking preserved)",
            visit_id,
            chosen_target.slot_id,
            exc,
        )
        alternatives = get_available_slots(
            session,
            desired_date,
            appliance_type=visit.appliance_type,
            preferred_slot=target_slot_label or chosen_target.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_conflict_integrity_error",
            "message": "Double-booking prevented by PostgreSQL constraint. Original booking preserved.",
            "original_visit": visit_repo.visit_to_dict(visit),
            "alternatives": alternatives,
            "reason": effective_reason,
        }

    released_slot_dict = scheduling_repo.slot_to_dict(current_slot) if current_slot else None
    eligible_waitlist = (
        find_eligible_waitlist_for_slot(session, current_slot.slot_id)
        if current_slot is not None
        else []
    )

    enqueue_outbox_event(
        session,
        event_type="visit_rescheduled",
        mongo_collection="agent_decision_logs",
        visit_id=visit.visit_id,
        customer_id=visit.customer_id,
        session_id=session_id,
        aggregate_type="visit",
        aggregate_id=visit.visit_id,
        is_test_fixture=is_fixture,
        payload={
            "action": "reschedule_visit_slot",
            "confirmation_status": "rescheduled",
            "previous_slot_id": current_slot.slot_id if current_slot else None,
            "previous_slot_label": current_slot.slot_label if current_slot else None,
            "new_slot_id": chosen_target.slot_id,
            "new_slot_label": chosen_target.slot_label,
            "new_technician_id": chosen_target.technician_id,
            "decision_reason": effective_reason,
            "eligible_waitlist_ids": [w["waiting_list_id"] for w in eligible_waitlist],
            "escalated_to_human": False,
            "needs_human_attention": False,
        },
    )

    body = {
        "ok": True,
        "status_code": 200,
        "action": "rescheduled",
        "visit": visit_repo.visit_to_dict(visit),
        "schedule": scheduling_repo.schedule_to_dict(new_entry),
        "slot": scheduling_repo.slot_to_dict(chosen_target),
        "released_slot": released_slot_dict,
        "eligible_waitlist": eligible_waitlist,
        "reason": effective_reason,
    }
    store_idempotency(session, idempotency_key, "reschedule_visit", 200, body)
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body


def mark_visit_status(
    session: Session,
    visit_id: str,
    status: str,
    reason: str,
    *,
    urgency: str | None = None,
    dnc: bool = False,
    dnc_reason: str | None = None,
    last_call_outcome: str | None = None,
    increment_attempt: bool = False,
    schedule_status: str | None = None,
    reason_code: str | None = None,
    escalated_to_human: bool = False,
    idempotency_key: str | None = None,
    session_id: str | None = None,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Update visit status for no-answer, safety escalation, DNC, or human-review holds.

    NEVER cancels the booking or releases the slot — preserves the customer's slot hold
    so DNC/no-answer/safety events never silently drop scheduled visits.
    """
    cached = check_idempotency(session, idempotency_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    if status not in VISIT_STATUSES:
        return {
            "ok": False,
            "status_code": 400,
            "code": "invalid_visit_status",
            "message": f"Unsupported visit status '{status}'.",
        }

    visit = visit_repo.get_visit_with_relations(session, visit_id)
    if visit is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "visit_not_found",
            "message": f"Visit '{visit_id}' not found.",
        }

    if dnc:
        visit_repo.set_customer_dnc(
            session,
            visit.customer_id,
            True,
            reason=dnc_reason or reason or "Customer requested Do Not Call.",
        )

    updates: dict[str, Any] = {
        "status": status,
        "decision_reason": reason,
        "last_call_outcome": last_call_outcome or status,
    }
    if urgency is not None:
        if urgency not in ("low", "normal", "high", "critical"):
            urgency = "normal"
        updates["urgency"] = urgency
    if increment_attempt:
        updates["call_attempts"] = int(visit.call_attempts or 0) + 1

    visit_repo.update_visit_fields(session, visit, **updates)

    # Preserve slot hold! Update active schedule entry status only if caller specifies a hold status.
    target_sched_status = schedule_status
    if target_sched_status is None:
        if status in ("human_review", "safety_escalated"):
            target_sched_status = "human_review"
        elif status in ("unconfirmed", "pending_followup", "dnc_paused", "reschedule_requested"):
            target_sched_status = "pending_followup"

    active_sched = scheduling_repo.get_active_schedule_for_visit(session, visit.visit_id)
    if active_sched is not None and target_sched_status in ACTIVE_SCHEDULE_STATUSES:
        scheduling_repo.update_schedule_entry(
            session,
            active_sched,
            status=target_sched_status,
            reason=reason,
        )

    is_escalation = escalated_to_human or status in ("human_review", "safety_escalated")
    enqueue_outbox_event(
        session,
        event_type="safety_escalation" if status == "safety_escalated" else f"visit_{status}",
        mongo_collection="agent_decision_logs",
        visit_id=visit.visit_id,
        customer_id=visit.customer_id,
        session_id=session_id,
        aggregate_type="visit",
        aggregate_id=visit.visit_id,
        is_test_fixture=bool(visit.is_test_fixture),
        payload={
            "action": "mark_visit_status",
            "confirmation_status": status,
            "urgency": visit.urgency,
            "do_not_call": bool(dnc),
            "reason_code": reason_code or status,
            "decision_reason": reason,
            "escalated_to_human": is_escalation,
            "needs_human_attention": is_escalation,
            "booking_preserved": True,
        },
    )

    body: dict[str, Any] = {
        "ok": True,
        "status_code": 200,
        "action": "status_updated",
        "visit": visit_repo.visit_to_dict(visit),
        "schedule": scheduling_repo.schedule_to_dict(active_sched) if active_sched else None,
        "do_not_call": bool(visit.customer.do_not_call) if visit.customer else bool(dnc),
        "booking_preserved": True,
        "reason": reason,
    }
    store_idempotency(session, idempotency_key, "mark_visit_status", 200, body)
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body


def offer_slot_to_waitlist(
    session: Session,
    waitlist_id: str,
    slot_id: int,
    reason: str = "",
    *,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Place a temporary hold on a freed slot and offer it to a waiting-list customer.

    Does NOT allocate or create a Visit until explicit acceptance via
    `respond_to_waitlist_offer(session, waitlist_id, accepted=True)`.
    """
    entry = scheduling_repo.get_waitlist_entry_for_update(session, waitlist_id)
    if entry is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "waitlist_not_found",
            "message": f"Waiting-list entry '{waitlist_id}' not found.",
        }

    locked = scheduling_repo.lock_slots_for_update(session, [slot_id])
    slot = locked.get(slot_id)
    if slot is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "slot_not_found",
            "message": f"Slot {slot_id} not found.",
        }

    if bool(entry.is_test_fixture) != bool(slot.is_test_fixture):
        return {
            "ok": False,
            "status_code": 403,
            "code": "fixture_isolation_violation",
            "message": "Cannot offer a fixture slot to a demo waitlist entry or vice versa.",
        }

    if entry.customer is not None and entry.customer.do_not_call:
        return {
            "ok": False,
            "status_code": 409,
            "code": "customer_do_not_call",
            "message": "Cannot offer slot to a customer flagged Do Not Call.",
        }

    if entry.status == "offered" and entry.offered_slot_id == slot.slot_id:
        return {
            "ok": True,
            "status_code": 200,
            "action": "already_offered",
            "waitlist_entry": scheduling_repo.waitlist_to_dict(entry),
            "slot": scheduling_repo.slot_to_dict(slot),
            "reason": entry.decision_reason,
        }

    if entry.status != "waiting":
        return {
            "ok": False,
            "status_code": 409,
            "code": "invalid_waitlist_state",
            "message": f"Waiting-list entry '{waitlist_id}' is in status '{entry.status}', not 'waiting'.",
        }

    if not _has_skill(slot, entry.appliance_type):
        return {
            "ok": False,
            "status_code": 422,
            "code": "skill_mismatch",
            "message": f"Technician '{slot.technician_id}' is not certified for '{entry.appliance_type}'.",
        }

    active_sched = scheduling_repo.get_active_schedule_for_slot(session, slot.slot_id)
    if active_sched is not None or slot.status != "available":
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_not_available",
            "message": f"Slot {slot.slot_label} ({slot.technician_id}) is not available to offer.",
        }

    effective_reason = reason or (
        f"Offered freed slot {slot.slot_label} ({slot.technician_id}) to priority-{entry.priority} "
        f"waitlist customer pending explicit acceptance."
    )
    scheduling_repo.set_slot_status(session, slot, "held")
    scheduling_repo.update_waitlist_entry(
        session,
        entry,
        status="offered",
        offered_slot_id=slot.slot_id,
        offered_at=now_ist(),
        decision_reason=effective_reason,
    )

    enqueue_outbox_event(
        session,
        event_type="waitlist_offered",
        mongo_collection="agent_decision_logs",
        visit_id=None,
        customer_id=entry.customer_id,
        aggregate_type="waiting_list",
        aggregate_id=entry.waiting_list_id,
        is_test_fixture=bool(entry.is_test_fixture),
        payload={
            "action": "offer_slot_to_waitlist",
            "waiting_list_id": entry.waiting_list_id,
            "slot_id": slot.slot_id,
            "slot_label": slot.slot_label,
            "technician_id": slot.technician_id,
            "decision_reason": effective_reason,
            "escalated_to_human": False,
            "needs_human_attention": False,
        },
    )

    body = {
        "ok": True,
        "status_code": 200,
        "action": "offered",
        "awaiting_explicit_acceptance": True,
        "waitlist_entry": scheduling_repo.waitlist_to_dict(entry),
        "slot": scheduling_repo.slot_to_dict(slot),
        "reason": effective_reason,
    }
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body


def respond_to_waitlist_offer(
    session: Session,
    waitlist_id: str,
    accepted: bool,
    response_note: str | None = None,
    idempotency_key: str | None = None,
    *,
    mongo_db: Any = None,
    commit: bool = True,
    flush_outbox: bool = True,
) -> dict[str, Any]:
    """Process customer response to a waiting-list offer.

    Strictly allocates a Visit + FinalSchedule ONLY when `accepted=True`.
    Declining safely releases the temporary slot hold back to `available`.
    """
    cached = check_idempotency(session, idempotency_key)
    if cached is not None:
        return {**cached["body"], "idempotent_replay": True}

    entry = scheduling_repo.get_waitlist_entry_for_update(session, waitlist_id)
    if entry is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "waitlist_not_found",
            "message": f"Waiting-list entry '{waitlist_id}' not found.",
        }

    if entry.status != "offered" or entry.offered_slot_id is None:
        return {
            "ok": False,
            "status_code": 409,
            "code": "no_active_offer",
            "message": (
                f"Waiting-list entry '{waitlist_id}' does not have an active slot offer "
                f"(current status: '{entry.status}')."
            ),
        }

    locked = scheduling_repo.lock_slots_for_update(session, [entry.offered_slot_id])
    slot = locked.get(entry.offered_slot_id)
    if slot is None:
        return {
            "ok": False,
            "status_code": 404,
            "code": "slot_not_found",
            "message": f"Offered slot {entry.offered_slot_id} no longer exists.",
        }

    is_fixture = bool(entry.is_test_fixture)

    if not accepted:
        decline_reason = (
            f"Customer declined offered slot {slot.slot_label} ({slot.technician_id}); "
            "slot returned to available pool."
        )
        active_sched = scheduling_repo.get_active_schedule_for_slot(session, slot.slot_id)
        if active_sched is None:
            scheduling_repo.set_slot_status(session, slot, "available")
        scheduling_repo.update_waitlist_entry(
            session,
            entry,
            status="declined",
            responded_at=now_ist(),
            response_note=response_note,
            decision_reason=decline_reason,
        )
        next_candidates = find_eligible_waitlist_for_slot(session, slot.slot_id)
        enqueue_outbox_event(
            session,
            event_type="waitlist_declined",
            mongo_collection="agent_decision_logs",
            visit_id=None,
            customer_id=entry.customer_id,
            aggregate_type="waiting_list",
            aggregate_id=entry.waiting_list_id,
            is_test_fixture=is_fixture,
            payload={
                "action": "waitlist_declined",
                "waiting_list_id": entry.waiting_list_id,
                "slot_id": slot.slot_id,
                "slot_label": slot.slot_label,
                "response_note": response_note,
                "decision_reason": decline_reason,
                "escalated_to_human": False,
                "needs_human_attention": False,
            },
        )
        body = {
            "ok": True,
            "status_code": 200,
            "action": "declined",
            "allocated": False,
            "waitlist_entry": scheduling_repo.waitlist_to_dict(entry),
            "released_slot": scheduling_repo.slot_to_dict(slot),
            "next_eligible_waitlist": next_candidates,
            "reason": decline_reason,
        }
        store_idempotency(session, idempotency_key, "waitlist_respond", 200, body)
        if commit:
            session.commit()
        _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
        return body

    # Explicit acceptance path
    if entry.customer is not None and entry.customer.do_not_call:
        return {
            "ok": False,
            "status_code": 409,
            "code": "customer_do_not_call",
            "message": "Customer is flagged Do Not Call and cannot be auto-allocated.",
        }

    if not _has_skill(slot, entry.appliance_type):
        return {
            "ok": False,
            "status_code": 422,
            "code": "skill_mismatch",
            "message": f"Technician '{slot.technician_id}' is not certified for '{entry.appliance_type}'.",
        }

    active_sched = scheduling_repo.get_active_schedule_for_slot(session, slot.slot_id)
    if active_sched is not None:
        alternatives = get_available_slots(
            session,
            slot.service_date,
            appliance_type=entry.appliance_type,
            preferred_slot=slot.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_occupied",
            "message": f"Offered slot {slot.slot_label} was already allocated to another customer.",
            "alternatives": alternatives,
        }

    allocate_reason = (
        f"Allocated freed slot {slot.slot_label} ({slot.technician_id}) after explicit "
        f"acceptance by {entry.waiting_list_id}."
    )
    candidate_visit_id = f"VIS-{entry.waiting_list_id}"
    if visit_repo.get_visit(session, candidate_visit_id) is not None:
        candidate_visit_id = f"VIS-{entry.waiting_list_id}-{uuid.uuid4().hex[:4].upper()}"

    try:
        with session.begin_nested():
            visit = visit_repo.create_visit(
                session,
                visit_id=candidate_visit_id,
                customer_id=entry.customer_id,
                technician_id=slot.technician_id,
                technician_slot_id=slot.slot_id,
                appliance_type=entry.appliance_type,
                issue_description=entry.issue_description,
                landmark=entry.customer.landmark if entry.customer else None,
                scheduled_date=slot.service_date,
                preferred_time_slot=slot.slot_label,
                status="confirmed",
                urgency="normal",
                decision_reason=allocate_reason,
                demo_purpose=f"Allocated from waitlist {entry.waiting_list_id}",
                is_test_fixture=is_fixture,
            )
            schedule_entry = scheduling_repo.create_schedule_entry(
                session,
                technician_slot_id=slot.slot_id,
                visit_id=visit.visit_id,
                waiting_list_id=entry.waiting_list_id,
                customer_id=entry.customer_id,
                technician_id=slot.technician_id,
                service_date=slot.service_date,
                slot_label=slot.slot_label,
                status="allocated_from_waitlist",
                allocation_source="waitlist_accepted",
                reason=allocate_reason,
                is_test_fixture=is_fixture,
            )
            scheduling_repo.set_slot_status(session, slot, "booked")
            scheduling_repo.update_waitlist_entry(
                session,
                entry,
                status="allocated",
                responded_at=now_ist(),
                response_note=response_note,
                allocated_visit_id=visit.visit_id,
                decision_reason=allocate_reason,
            )
    except IntegrityError as exc:
        logger.warning("IntegrityError allocating waitlist %s: %s", waitlist_id, exc)
        alternatives = get_available_slots(
            session,
            slot.service_date,
            appliance_type=entry.appliance_type,
            preferred_slot=slot.slot_label,
            include_fixtures=is_fixture,
        )
        return {
            "ok": False,
            "status_code": 409,
            "code": "slot_conflict_integrity_error",
            "message": "Database double-booking constraint prevented waitlist allocation.",
            "alternatives": alternatives,
        }

    enqueue_outbox_event(
        session,
        event_type="waitlist_allocated",
        mongo_collection="agent_decision_logs",
        visit_id=visit.visit_id,
        customer_id=entry.customer_id,
        aggregate_type="waiting_list",
        aggregate_id=entry.waiting_list_id,
        is_test_fixture=is_fixture,
        payload={
            "action": "waitlist_allocated",
            "waiting_list_id": entry.waiting_list_id,
            "visit_id": visit.visit_id,
            "slot_id": slot.slot_id,
            "slot_label": slot.slot_label,
            "technician_id": slot.technician_id,
            "response_note": response_note,
            "decision_reason": allocate_reason,
            "escalated_to_human": False,
            "needs_human_attention": False,
        },
    )

    body = {
        "ok": True,
        "status_code": 200,
        "action": "allocated_from_waitlist",
        "allocated": True,
        "waitlist_entry": scheduling_repo.waitlist_to_dict(entry),
        "visit": visit_repo.visit_to_dict(visit),
        "schedule": scheduling_repo.schedule_to_dict(schedule_entry),
        "slot": scheduling_repo.slot_to_dict(slot),
        "reason": allocate_reason,
    }
    store_idempotency(session, idempotency_key, "waitlist_respond", 200, body)
    if commit:
        session.commit()
    _maybe_flush_outbox(session, mongo_db, flush_outbox and commit)
    return body
