"""Waiting list endpoints enforcing explicit acceptance before slot allocation."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo, normalize_slot
from app.repositories import scheduling_repo, visit_repo
from app.schemas.contracts import APIErrorResponse, WaitlistOfferRequest, WaitlistRespondRequest
from app.services import scheduling_service

router = APIRouter(prefix="/waiting-list", tags=["Waiting List"])


@router.get("", summary="List waiting-list entries with computed skill match & eligible open slots")
def list_waiting_list(
    status: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    entries = scheduling_repo.list_waitlist_entries(
        db, status=status, include_fixtures=include_fixtures
    )
    techs = visit_repo.list_technicians(db, active_only=True, include_fixtures=include_fixtures)
    result: list[dict[str, Any]] = []

    for entry in entries:
        item = scheduling_repo.waitlist_to_dict(entry)
        matching_techs = [
            t.full_name for t in techs if entry.appliance_type in (t.skills or [])
        ]
        avail = scheduling_service.get_available_slots(
            db,
            entry.preferred_date,
            appliance_type=entry.appliance_type,
            include_fixtures=bool(entry.is_test_fixture),
        )
        preferred_set = set(entry.preferred_slots or [])
        eligible_slots = []
        for s in avail:
            ns = normalize_slot(s)
            ns["preferred_slot_match"] = ns.get("slot_label") in preferred_set
            eligible_slots.append(ns)
        eligible_slots.sort(key=lambda s: not s["preferred_slot_match"])

        dnc = bool(entry.customer.do_not_call) if entry.customer else False
        offered_tech_name = None
        if entry.offered_slot is not None and entry.offered_slot.technician is not None:
            offered_tech_name = entry.offered_slot.technician.full_name

        item.update(
            {
                "id": entry.waiting_list_id,
                "phone": item.get("customer_phone"),
                "appliance_problem": entry.issue_description,
                "skill_match": bool(matching_techs),
                "matching_technicians": matching_techs,
                "eligible_slots": eligible_slots,
                "eligible": bool(eligible_slots) and not dnc and entry.status == "waiting",
                "offered_technician_name": offered_tech_name,
                "notes": entry.response_note or entry.decision_reason,
            }
        )
        result.append(item)
    return result


@router.post("/{waiting_list_id}/offer", summary="Hold and offer a freed slot to an eligible waitlist customer")
def offer_waitlist_slot(
    waiting_list_id: str,
    payload: WaitlistOfferRequest,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> Any:
    res = scheduling_service.offer_slot_to_waitlist(
        db,
        waitlist_id=waiting_list_id,
        slot_id=payload.technician_slot_id,
        reason=payload.reason or "",
        mongo_db=mongo_db,
    )
    if not res.get("ok"):
        return JSONResponse(
            status_code=int(res.get("status_code") or 409),
            content=APIErrorResponse(
                error=str(res.get("code") or "offer_failed"),
                detail=str(res.get("message") or "Could not offer slot."),
                code=str(res.get("code") or "offer_failed"),
                alternatives=[],
            ).model_dump(),
        )
    if res.get("slot"):
        res["slot"] = normalize_slot(res["slot"])
    return res


@router.post("/{waiting_list_id}/respond", summary="Record explicit acceptance/decline for a waitlist offer")
def respond_waitlist_offer(
    waiting_list_id: str,
    payload: WaitlistRespondRequest,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> Any:
    res = scheduling_service.respond_to_waitlist_offer(
        db,
        waitlist_id=waiting_list_id,
        accepted=payload.accepted,
        response_note=payload.response_note,
        idempotency_key=payload.idempotency_key,
        mongo_db=mongo_db,
    )
    if not res.get("ok"):
        alts = [normalize_slot(a) for a in (res.get("alternatives") or [])]
        return JSONResponse(
            status_code=int(res.get("status_code") or 409),
            content=APIErrorResponse(
                error=str(res.get("code") or "respond_failed"),
                detail=str(res.get("message") or "Could not record waitlist response."),
                code=str(res.get("code") or "respond_failed"),
                alternatives=alts,
            ).model_dump(),
        )
    if res.get("slot"):
        res["slot"] = normalize_slot(res["slot"])
    return res
