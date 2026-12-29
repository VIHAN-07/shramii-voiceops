"""Parameterized CRUD repository for Human Review queue cases."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.timezone import now_ist
from app.models.orm import HumanReviewCase


def human_review_to_dict(case: HumanReviewCase) -> dict[str, Any]:
    data: dict[str, Any] = {
        "case_id": case.case_id,
        "session_id": case.session_id,
        "thread_id": case.thread_id,
        "visit_id": case.visit_id,
        "customer_id": case.customer_id,
        "waiting_list_id": case.waiting_list_id,
        "reason_code": case.reason_code,
        "summary": case.summary,
        "urgency": case.urgency,
        "status": case.status,
        "payload_json": dict(case.payload_json or {}),
        "resolution_action": case.resolution_action,
        "resolution_notes": case.resolution_notes,
        "resolved_by": case.resolved_by,
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
        "is_test_fixture": bool(case.is_test_fixture),
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "updated_at": case.updated_at.isoformat() if case.updated_at else None,
    }
    if "customer" in case.__dict__ and case.customer is not None:
        data["customer_name"] = case.customer.full_name
        data["customer_phone"] = case.customer.phone_number
        data["do_not_call"] = bool(case.customer.do_not_call)
    if "visit" in case.__dict__ and case.visit is not None:
        data["appliance_type"] = case.visit.appliance_type
        data["visit_status"] = case.visit.status
        data["preferred_time_slot"] = case.visit.preferred_time_slot
        data["scheduled_date"] = (
            case.visit.scheduled_date.isoformat() if case.visit.scheduled_date else None
        )
    return data


def create_human_review_case(
    session: Session,
    *,
    reason_code: str,
    summary: str,
    urgency: str = "normal",
    session_id: str | None = None,
    thread_id: str | None = None,
    visit_id: str | None = None,
    customer_id: str | None = None,
    waiting_list_id: str | None = None,
    payload_json: dict[str, Any] | None = None,
    case_id: str | None = None,
    is_test_fixture: bool = False,
    flush: bool = True,
) -> HumanReviewCase:
    cid = case_id or f"HR-{uuid.uuid4().hex[:8].upper()}"
    case = HumanReviewCase(
        case_id=cid,
        session_id=session_id,
        thread_id=thread_id,
        visit_id=visit_id,
        customer_id=customer_id,
        waiting_list_id=waiting_list_id,
        reason_code=reason_code,
        summary=summary,
        urgency=urgency if urgency in ("low", "normal", "high", "critical") else "normal",
        status="open",
        payload_json=dict(payload_json or {}),
        is_test_fixture=is_test_fixture,
    )
    session.add(case)
    if flush:
        session.flush()
    return case


def get_human_review_case(session: Session, case_id: str) -> HumanReviewCase | None:
    stmt = (
        select(HumanReviewCase)
        .options(
            joinedload(HumanReviewCase.customer),
            joinedload(HumanReviewCase.visit),
        )
        .where(HumanReviewCase.case_id == case_id)
    )
    return session.execute(stmt).scalar_one_or_none()


def get_open_review_case_for_visit(
    session: Session,
    visit_id: str,
    *,
    reason_code: str | None = None,
) -> HumanReviewCase | None:
    stmt = select(HumanReviewCase).where(
        HumanReviewCase.visit_id == visit_id,
        HumanReviewCase.status.in_(("open", "in_progress")),
    )
    if reason_code is not None:
        stmt = stmt.where(HumanReviewCase.reason_code == reason_code)
    stmt = stmt.order_by(HumanReviewCase.created_at.desc()).limit(1)
    return session.execute(stmt).scalar_one_or_none()


def list_human_review_cases(
    session: Session,
    *,
    status: str | None = None,
    urgency: str | None = None,
    reason_code: str | None = None,
    include_fixtures: bool = False,
    limit: int = 100,
) -> list[HumanReviewCase]:
    stmt = select(HumanReviewCase).options(
        joinedload(HumanReviewCase.customer),
        joinedload(HumanReviewCase.visit),
    )
    if not include_fixtures:
        stmt = stmt.where(HumanReviewCase.is_test_fixture.is_(False))
    if status is not None and status != "all":
        stmt = stmt.where(HumanReviewCase.status == status)
    if urgency is not None:
        stmt = stmt.where(HumanReviewCase.urgency == urgency)
    if reason_code is not None:
        stmt = stmt.where(HumanReviewCase.reason_code == reason_code)
    stmt = stmt.order_by(HumanReviewCase.created_at.desc()).limit(
        max(1, min(int(limit), 500))
    )
    return list(session.execute(stmt).scalars().all())


def resolve_human_review_case(
    session: Session,
    case: HumanReviewCase,
    *,
    resolution_action: str,
    resolution_notes: str = "",
    resolved_by: str = "human_operator",
    status: str = "resolved",
    flush: bool = True,
) -> HumanReviewCase:
    case.status = status
    case.resolution_action = resolution_action
    case.resolution_notes = resolution_notes
    case.resolved_by = resolved_by
    case.resolved_at = now_ist()
    case.updated_at = now_ist()
    if flush:
        session.flush()
    return case
