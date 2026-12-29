"""Parameterized CRUD repository for slots, final_schedule, waiting list, outbox, and idempotency."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.timezone import now_ist
from app.models.orm import (
    ACTIVE_SCHEDULE_STATUSES,
    FinalSchedule,
    IdempotencyRecord,
    SchedulingEvent,
    TechnicianSlot,
    WaitingListEntry,
)


def _is_postgres(session: Session) -> bool:
    return session.bind is not None and session.bind.dialect.name == "postgresql"


def slot_to_dict(slot: TechnicianSlot) -> dict[str, Any]:
    data: dict[str, Any] = {
        "slot_id": slot.slot_id,
        "technician_id": slot.technician_id,
        "service_date": slot.service_date.isoformat() if slot.service_date else None,
        "slot_label": slot.slot_label,
        "start_time": slot.start_time.isoformat() if slot.start_time else None,
        "end_time": slot.end_time.isoformat() if slot.end_time else None,
        "status": slot.status,
        "is_test_fixture": bool(slot.is_test_fixture),
    }
    if "technician" in slot.__dict__ and slot.technician is not None:
        data["technician_name"] = slot.technician.full_name
        data["technician_zone"] = slot.technician.zone
        data["technician_skills"] = list(slot.technician.skills or [])
    return data


def waitlist_to_dict(entry: WaitingListEntry) -> dict[str, Any]:
    data: dict[str, Any] = {
        "waiting_list_id": entry.waiting_list_id,
        "customer_id": entry.customer_id,
        "appliance_type": entry.appliance_type,
        "issue_description": entry.issue_description,
        "preferred_slots": list(entry.preferred_slots or []),
        "preferred_date": entry.preferred_date.isoformat() if entry.preferred_date else None,
        "priority": int(entry.priority),
        "status": entry.status,
        "offered_slot_id": entry.offered_slot_id,
        "offered_at": entry.offered_at.isoformat() if entry.offered_at else None,
        "responded_at": entry.responded_at.isoformat() if entry.responded_at else None,
        "response_note": entry.response_note,
        "allocated_visit_id": entry.allocated_visit_id,
        "decision_reason": entry.decision_reason,
        "is_test_fixture": bool(entry.is_test_fixture),
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }
    if "customer" in entry.__dict__ and entry.customer is not None:
        data["customer_name"] = entry.customer.full_name
        data["customer_phone"] = entry.customer.phone_number
        data["preferred_language"] = entry.customer.preferred_language
        data["do_not_call"] = bool(entry.customer.do_not_call)
    if "offered_slot" in entry.__dict__ and entry.offered_slot is not None:
        data["offered_slot_label"] = entry.offered_slot.slot_label
        data["offered_technician_id"] = entry.offered_slot.technician_id
    return data


def schedule_to_dict(entry: FinalSchedule) -> dict[str, Any]:
    return {
        "schedule_id": entry.schedule_id,
        "technician_slot_id": entry.technician_slot_id,
        "visit_id": entry.visit_id,
        "waiting_list_id": entry.waiting_list_id,
        "customer_id": entry.customer_id,
        "technician_id": entry.technician_id,
        "service_date": entry.service_date.isoformat() if entry.service_date else None,
        "slot_label": entry.slot_label,
        "status": entry.status,
        "allocation_source": entry.allocation_source,
        "reason": entry.reason,
        "is_test_fixture": bool(entry.is_test_fixture),
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }


def get_slot(session: Session, slot_id: int) -> TechnicianSlot | None:
    stmt = (
        select(TechnicianSlot)
        .options(joinedload(TechnicianSlot.technician))
        .where(TechnicianSlot.slot_id == slot_id)
    )
    return session.execute(stmt).scalar_one_or_none()


def get_slot_for_update(session: Session, slot_id: int) -> TechnicianSlot | None:
    stmt = (
        select(TechnicianSlot)
        .options(joinedload(TechnicianSlot.technician))
        .where(TechnicianSlot.slot_id == slot_id)
    )
    if _is_postgres(session):
        stmt = stmt.with_for_update(of=TechnicianSlot)
    return session.execute(stmt).scalar_one_or_none()


def lock_slots_for_update(session: Session, slot_ids: list[int]) -> dict[int, TechnicianSlot]:
    """Lock multiple TechnicianSlot rows in deterministic ascending ID order (deadlock-free)."""
    unique_ids = sorted({int(sid) for sid in slot_ids if sid is not None})
    if not unique_ids:
        return {}
    stmt = (
        select(TechnicianSlot)
        .options(joinedload(TechnicianSlot.technician))
        .where(TechnicianSlot.slot_id.in_(unique_ids))
        .order_by(TechnicianSlot.slot_id.asc())
    )
    if _is_postgres(session):
        stmt = stmt.with_for_update(of=TechnicianSlot)
    rows = list(session.execute(stmt).scalars().all())
    return {row.slot_id: row for row in rows}


def list_slots_by_date(
    session: Session,
    service_date: date,
    *,
    technician_id: str | None = None,
    slot_label: str | None = None,
    include_fixtures: bool = False,
) -> list[TechnicianSlot]:
    stmt = (
        select(TechnicianSlot)
        .options(joinedload(TechnicianSlot.technician))
        .where(
            TechnicianSlot.service_date == service_date,
            TechnicianSlot.is_test_fixture.is_(include_fixtures),
        )
    )
    if technician_id is not None:
        stmt = stmt.where(TechnicianSlot.technician_id == technician_id)
    if slot_label is not None:
        stmt = stmt.where(TechnicianSlot.slot_label == slot_label)
    stmt = stmt.order_by(
        TechnicianSlot.start_time.asc(),
        TechnicianSlot.technician_id.asc(),
        TechnicianSlot.slot_id.asc(),
    )
    return list(session.execute(stmt).scalars().all())


def list_available_slots(
    session: Session,
    service_date: date,
    *,
    appliance_type: str | None = None,
    slot_label: str | None = None,
    include_fixtures: bool = False,
) -> list[TechnicianSlot]:
    """Return slots with no active `final_schedule` row and `status == 'available'`."""
    active_subq = select(FinalSchedule.technician_slot_id).where(
        FinalSchedule.service_date == service_date,
        FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
        FinalSchedule.is_test_fixture.is_(include_fixtures),
    )
    stmt = (
        select(TechnicianSlot)
        .options(joinedload(TechnicianSlot.technician))
        .where(
            TechnicianSlot.service_date == service_date,
            TechnicianSlot.is_test_fixture.is_(include_fixtures),
            TechnicianSlot.status == "available",
            ~TechnicianSlot.slot_id.in_(active_subq),
        )
    )
    if slot_label is not None:
        stmt = stmt.where(TechnicianSlot.slot_label == slot_label)
    stmt = stmt.order_by(
        TechnicianSlot.start_time.asc(),
        TechnicianSlot.technician_id.asc(),
        TechnicianSlot.slot_id.asc(),
    )
    slots = list(session.execute(stmt).scalars().all())
    if appliance_type:
        slots = [
            s
            for s in slots
            if s.technician is not None
            and s.technician.active
            and appliance_type in (s.technician.skills or [])
        ]
    return slots


def set_slot_status(
    session: Session,
    slot: TechnicianSlot,
    status: str,
    *,
    flush: bool = True,
) -> TechnicianSlot:
    slot.status = status
    slot.updated_at = now_ist()
    if flush:
        session.flush()
    return slot


def get_active_schedule_for_slot(
    session: Session,
    technician_slot_id: int,
) -> FinalSchedule | None:
    stmt = select(FinalSchedule).where(
        FinalSchedule.technician_slot_id == technician_slot_id,
        FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
    )
    return session.execute(stmt).scalar_one_or_none()


def get_active_schedule_for_visit(
    session: Session,
    visit_id: str,
) -> FinalSchedule | None:
    stmt = (
        select(FinalSchedule)
        .where(
            FinalSchedule.visit_id == visit_id,
            FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
        )
        .order_by(FinalSchedule.schedule_id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()


def list_active_schedules_for_date(
    session: Session,
    service_date: date,
    *,
    include_fixtures: bool = False,
) -> list[FinalSchedule]:
    stmt = (
        select(FinalSchedule)
        .options(
            joinedload(FinalSchedule.visit),
            joinedload(FinalSchedule.customer),
            joinedload(FinalSchedule.technician),
            joinedload(FinalSchedule.slot),
        )
        .where(
            FinalSchedule.service_date == service_date,
            FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
            FinalSchedule.is_test_fixture.is_(include_fixtures),
        )
        .order_by(FinalSchedule.technician_id.asc(), FinalSchedule.slot_label.asc())
    )
    return list(session.execute(stmt).scalars().all())


def create_schedule_entry(
    session: Session,
    *,
    technician_slot_id: int,
    customer_id: str,
    technician_id: str,
    service_date: date,
    slot_label: str,
    status: str,
    allocation_source: str,
    reason: str,
    visit_id: str | None = None,
    waiting_list_id: str | None = None,
    is_test_fixture: bool = False,
    flush: bool = True,
) -> FinalSchedule:
    entry = FinalSchedule(
        technician_slot_id=technician_slot_id,
        visit_id=visit_id,
        waiting_list_id=waiting_list_id,
        customer_id=customer_id,
        technician_id=technician_id,
        service_date=service_date,
        slot_label=slot_label,
        status=status,
        allocation_source=allocation_source,
        reason=reason,
        is_test_fixture=is_test_fixture,
    )
    session.add(entry)
    if flush:
        session.flush()
    return entry


def update_schedule_entry(
    session: Session,
    entry: FinalSchedule,
    *,
    status: str | None = None,
    reason: str | None = None,
    allocation_source: str | None = None,
    flush: bool = True,
) -> FinalSchedule:
    if status is not None:
        entry.status = status
    if reason is not None:
        entry.reason = reason
    if allocation_source is not None:
        entry.allocation_source = allocation_source
    entry.updated_at = now_ist()
    if flush:
        session.flush()
    return entry


def get_waitlist_entry(session: Session, waiting_list_id: str) -> WaitingListEntry | None:
    stmt = (
        select(WaitingListEntry)
        .options(
            joinedload(WaitingListEntry.customer),
            joinedload(WaitingListEntry.offered_slot),
        )
        .where(WaitingListEntry.waiting_list_id == waiting_list_id)
    )
    return session.execute(stmt).scalar_one_or_none()


def get_waitlist_entry_for_update(
    session: Session,
    waiting_list_id: str,
) -> WaitingListEntry | None:
    stmt = (
        select(WaitingListEntry)
        .options(
            joinedload(WaitingListEntry.customer),
            joinedload(WaitingListEntry.offered_slot),
        )
        .where(WaitingListEntry.waiting_list_id == waiting_list_id)
    )
    if _is_postgres(session):
        stmt = stmt.with_for_update(of=WaitingListEntry)
    return session.execute(stmt).scalar_one_or_none()


def list_waitlist_entries(
    session: Session,
    *,
    status: str | None = None,
    preferred_date: date | None = None,
    include_fixtures: bool = False,
) -> list[WaitingListEntry]:
    stmt = select(WaitingListEntry).options(
        joinedload(WaitingListEntry.customer),
        joinedload(WaitingListEntry.offered_slot),
    )
    if not include_fixtures:
        stmt = stmt.where(WaitingListEntry.is_test_fixture.is_(False))
    if status is not None:
        stmt = stmt.where(WaitingListEntry.status == status)
    if preferred_date is not None:
        stmt = stmt.where(WaitingListEntry.preferred_date == preferred_date)
    stmt = stmt.order_by(WaitingListEntry.priority.asc(), WaitingListEntry.created_at.asc())
    return list(session.execute(stmt).scalars().all())


def update_waitlist_entry(
    session: Session,
    entry: WaitingListEntry,
    **fields: Any,
) -> WaitingListEntry:
    allowed = {
        "status",
        "offered_slot_id",
        "offered_at",
        "responded_at",
        "response_note",
        "allocated_visit_id",
        "decision_reason",
    }
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"Unsupported WaitingListEntry update field: {key!r}")
        setattr(entry, key, value)
    entry.updated_at = now_ist()
    session.flush()
    return entry


def get_idempotency_record(
    session: Session,
    idempotency_key: str,
) -> IdempotencyRecord | None:
    if not idempotency_key:
        return None
    return session.execute(
        select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == idempotency_key)
    ).scalar_one_or_none()


def save_idempotency_record(
    session: Session,
    *,
    idempotency_key: str,
    scope: str,
    status_code: int,
    response_body: dict[str, Any],
    expires_at: datetime | None = None,
    flush: bool = True,
) -> IdempotencyRecord:
    existing = get_idempotency_record(session, idempotency_key)
    if existing is not None:
        return existing
    record = IdempotencyRecord(
        idempotency_key=idempotency_key,
        scope=scope,
        status_code=int(status_code),
        response_body=response_body,
        expires_at=expires_at,
    )
    session.add(record)
    if flush:
        session.flush()
    return record


def list_outbox_events(
    session: Session,
    *,
    sync_status: str | None = None,
    include_fixtures: bool = False,
    limit: int = 100,
) -> list[SchedulingEvent]:
    stmt = select(SchedulingEvent)
    if not include_fixtures:
        stmt = stmt.where(SchedulingEvent.is_test_fixture.is_(False))
    if sync_status is not None:
        stmt = stmt.where(SchedulingEvent.mongo_sync_status == sync_status)
    stmt = stmt.order_by(SchedulingEvent.created_at.desc(), SchedulingEvent.event_id.desc()).limit(
        max(1, min(int(limit), 500))
    )
    return list(session.execute(stmt).scalars().all())
