"""Parameterized CRUD repository for customers, technicians, visits, and call responses."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.timezone import now_ist
from app.models.orm import CallResponse, Customer, Technician, Visit


def customer_to_dict(c: Customer) -> dict[str, Any]:
    return {
        "customer_id": c.customer_id,
        "full_name": c.full_name,
        "phone_number": c.phone_number,
        "address": c.address,
        "landmark": c.landmark,
        "zone": c.zone,
        "preferred_language": c.preferred_language,
        "do_not_call": bool(c.do_not_call),
        "dnc_reason": c.dnc_reason,
        "dnc_updated_at": c.dnc_updated_at.isoformat() if c.dnc_updated_at else None,
        "is_test_fixture": bool(c.is_test_fixture),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def technician_to_dict(t: Technician) -> dict[str, Any]:
    return {
        "technician_id": t.technician_id,
        "full_name": t.full_name,
        "phone_number": t.phone_number,
        "skills": list(t.skills or []),
        "zone": t.zone,
        "active": bool(t.active),
        "is_test_fixture": bool(t.is_test_fixture),
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


def visit_to_dict(v: Visit, *, include_relations: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "visit_id": v.visit_id,
        "customer_id": v.customer_id,
        "technician_id": v.technician_id,
        "technician_slot_id": v.technician_slot_id,
        "appliance_type": v.appliance_type,
        "issue_description": v.issue_description,
        "landmark": v.landmark,
        "scheduled_date": v.scheduled_date.isoformat() if v.scheduled_date else None,
        "preferred_time_slot": v.preferred_time_slot,
        "status": v.status,
        "urgency": v.urgency,
        "call_attempts": int(v.call_attempts),
        "last_call_outcome": v.last_call_outcome,
        "decision_reason": v.decision_reason,
        "demo_purpose": v.demo_purpose,
        "is_test_fixture": bool(v.is_test_fixture),
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "updated_at": v.updated_at.isoformat() if v.updated_at else None,
    }
    if include_relations:
        if "customer" in v.__dict__ and v.customer is not None:
            data["customer_name"] = v.customer.full_name
            data["customer_phone"] = v.customer.phone_number
            data["preferred_language"] = v.customer.preferred_language
            data["do_not_call"] = bool(v.customer.do_not_call)
            data["address"] = v.customer.address
        if "technician" in v.__dict__ and v.technician is not None:
            data["technician_name"] = v.technician.full_name
            data["technician_zone"] = v.technician.zone
        if "slot" in v.__dict__ and v.slot is not None:
            data["slot_label"] = v.slot.slot_label
            data["slot_status"] = v.slot.status
    return data


def call_response_to_dict(r: CallResponse) -> dict[str, Any]:
    return {
        "response_id": r.response_id,
        "session_id": r.session_id,
        "thread_id": r.thread_id,
        "visit_id": r.visit_id,
        "customer_id": r.customer_id,
        "channel": r.channel,
        "language": r.language,
        "raw_input": r.raw_input,
        "agent_message": r.agent_message,
        "detected_intent": r.detected_intent,
        "confirmation_status": r.confirmation_status,
        "call_outcome": r.call_outcome,
        "retry_count": int(r.retry_count),
        "confidence": r.confidence,
        "extracted_json": r.extracted_json,
        "decision_reason": r.decision_reason,
        "trace_id": r.trace_id,
        "llm_mode": r.llm_mode,
        "is_test_fixture": bool(r.is_test_fixture),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def get_customer(session: Session, customer_id: str) -> Customer | None:
    return session.execute(
        select(Customer).where(Customer.customer_id == customer_id)
    ).scalar_one_or_none()


def list_customers(
    session: Session,
    *,
    do_not_call: bool | None = None,
    include_fixtures: bool = False,
) -> list[Customer]:
    stmt = select(Customer)
    if not include_fixtures:
        stmt = stmt.where(Customer.is_test_fixture.is_(False))
    if do_not_call is not None:
        stmt = stmt.where(Customer.do_not_call.is_(do_not_call))
    stmt = stmt.order_by(Customer.customer_id.asc())
    return list(session.execute(stmt).scalars().all())


def set_customer_dnc(
    session: Session,
    customer_id: str,
    do_not_call: bool,
    reason: str | None = None,
    *,
    flush: bool = True,
) -> Customer | None:
    customer = get_customer(session, customer_id)
    if customer is None:
        return None
    customer.do_not_call = bool(do_not_call)
    customer.dnc_reason = reason
    customer.dnc_updated_at = now_ist()
    customer.updated_at = now_ist()
    if flush:
        session.flush()
    return customer


def get_technician(session: Session, technician_id: str) -> Technician | None:
    return session.execute(
        select(Technician).where(Technician.technician_id == technician_id)
    ).scalar_one_or_none()


def list_technicians(
    session: Session,
    *,
    active_only: bool = True,
    appliance_type: str | None = None,
    include_fixtures: bool = False,
) -> list[Technician]:
    stmt = select(Technician)
    if not include_fixtures:
        stmt = stmt.where(Technician.is_test_fixture.is_(False))
    if active_only:
        stmt = stmt.where(Technician.active.is_(True))
    stmt = stmt.order_by(Technician.technician_id.asc())
    techs = list(session.execute(stmt).scalars().all())
    if appliance_type:
        techs = [t for t in techs if appliance_type in (t.skills or [])]
    return techs


def get_visit(session: Session, visit_id: str) -> Visit | None:
    return session.execute(
        select(Visit).where(Visit.visit_id == visit_id)
    ).scalar_one_or_none()


def get_visit_with_relations(session: Session, visit_id: str) -> Visit | None:
    stmt = (
        select(Visit)
        .options(
            joinedload(Visit.customer),
            joinedload(Visit.technician),
            joinedload(Visit.slot),
        )
        .where(Visit.visit_id == visit_id)
    )
    return session.execute(stmt).scalar_one_or_none()


def list_visits(
    session: Session,
    *,
    service_date: date | None = None,
    status: str | None = None,
    customer_id: str | None = None,
    technician_id: str | None = None,
    include_fixtures: bool = False,
) -> list[Visit]:
    stmt = select(Visit).options(
        joinedload(Visit.customer),
        joinedload(Visit.technician),
        joinedload(Visit.slot),
    )
    if not include_fixtures:
        stmt = stmt.where(Visit.is_test_fixture.is_(False))
    if service_date is not None:
        stmt = stmt.where(Visit.scheduled_date == service_date)
    if status is not None:
        stmt = stmt.where(Visit.status == status)
    if customer_id is not None:
        stmt = stmt.where(Visit.customer_id == customer_id)
    if technician_id is not None:
        stmt = stmt.where(Visit.technician_id == technician_id)
    stmt = stmt.order_by(Visit.scheduled_date.asc(), Visit.visit_id.asc())
    return list(session.execute(stmt).scalars().all())


def create_visit(
    session: Session,
    *,
    visit_id: str,
    customer_id: str,
    appliance_type: str,
    scheduled_date: date,
    technician_id: str | None = None,
    technician_slot_id: int | None = None,
    issue_description: str | None = None,
    landmark: str | None = None,
    preferred_time_slot: str | None = None,
    status: str = "pending_followup",
    urgency: str = "normal",
    decision_reason: str | None = None,
    demo_purpose: str | None = None,
    is_test_fixture: bool = False,
    flush: bool = True,
) -> Visit:
    visit = Visit(
        visit_id=visit_id,
        customer_id=customer_id,
        technician_id=technician_id,
        technician_slot_id=technician_slot_id,
        appliance_type=appliance_type,
        issue_description=issue_description,
        landmark=landmark,
        scheduled_date=scheduled_date,
        preferred_time_slot=preferred_time_slot,
        status=status,
        urgency=urgency,
        call_attempts=0,
        decision_reason=decision_reason,
        demo_purpose=demo_purpose,
        is_test_fixture=is_test_fixture,
    )
    session.add(visit)
    if flush:
        session.flush()
    return visit


def update_visit_fields(
    session: Session,
    visit: Visit,
    **fields: Any,
) -> Visit:
    allowed = {
        "technician_id",
        "technician_slot_id",
        "appliance_type",
        "issue_description",
        "landmark",
        "scheduled_date",
        "preferred_time_slot",
        "status",
        "urgency",
        "call_attempts",
        "last_call_outcome",
        "decision_reason",
    }
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"Unsupported Visit update field: {key!r}")
        setattr(visit, key, value)
    visit.updated_at = now_ist()
    session.flush()
    return visit


def increment_call_attempts(
    session: Session,
    visit: Visit,
    outcome: str | None = None,
) -> Visit:
    visit.call_attempts = int(visit.call_attempts or 0) + 1
    if outcome is not None:
        visit.last_call_outcome = outcome
    visit.updated_at = now_ist()
    session.flush()
    return visit


def create_call_response(
    session: Session,
    *,
    session_id: str,
    visit_id: str,
    customer_id: str,
    channel: str,
    language: str = "en",
    thread_id: str | None = None,
    raw_input: str | None = None,
    agent_message: str | None = None,
    detected_intent: str | None = None,
    confirmation_status: str | None = None,
    call_outcome: str | None = None,
    retry_count: int = 0,
    confidence: float | None = None,
    extracted_json: dict[str, Any] | None = None,
    decision_reason: str | None = None,
    trace_id: str | None = None,
    llm_mode: str = "mock",
    is_test_fixture: bool = False,
    flush: bool = True,
) -> CallResponse:
    row = CallResponse(
        session_id=session_id,
        thread_id=thread_id,
        visit_id=visit_id,
        customer_id=customer_id,
        channel=channel,
        language=language,
        raw_input=raw_input,
        agent_message=agent_message,
        detected_intent=detected_intent,
        confirmation_status=confirmation_status,
        call_outcome=call_outcome,
        retry_count=retry_count,
        confidence=confidence,
        extracted_json=extracted_json,
        decision_reason=decision_reason,
        trace_id=trace_id,
        llm_mode=llm_mode,
        is_test_fixture=is_test_fixture,
    )
    session.add(row)
    if flush:
        session.flush()
    return row


def list_call_responses(
    session: Session,
    *,
    session_id: str | None = None,
    visit_id: str | None = None,
    customer_id: str | None = None,
    include_fixtures: bool = False,
    limit: int = 100,
) -> list[CallResponse]:
    stmt = select(CallResponse)
    if not include_fixtures:
        stmt = stmt.where(CallResponse.is_test_fixture.is_(False))
    if session_id is not None:
        stmt = stmt.where(CallResponse.session_id == session_id)
    if visit_id is not None:
        stmt = stmt.where(CallResponse.visit_id == visit_id)
    if customer_id is not None:
        stmt = stmt.where(CallResponse.customer_id == customer_id)
    stmt = stmt.order_by(CallResponse.created_at.desc(), CallResponse.response_id.desc()).limit(
        max(1, min(int(limit), 500))
    )
    return list(session.execute(stmt).scalars().all())


def get_latest_call_response_for_visit(
    session: Session,
    visit_id: str,
) -> CallResponse | None:
    stmt = (
        select(CallResponse)
        .where(CallResponse.visit_id == visit_id)
        .order_by(CallResponse.created_at.desc(), CallResponse.response_id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()
