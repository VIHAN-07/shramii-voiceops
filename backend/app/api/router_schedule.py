"""Schedule grid, available slots, and conflict-safe manual assignment endpoints."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_mongo, normalize_slot
from app.core.timezone import tomorrow_ist
from app.repositories import scheduling_repo
from app.schemas.contracts import APIErrorResponse, FIXED_TIME_SLOTS, ScheduleAssignRequest
from app.services import scheduling_service

router = APIRouter(prefix="/schedule", tags=["Schedule"])


def _parse_date(raw: str | None) -> date:
    if not raw:
        return tomorrow_ist()
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD.") from exc


@router.get("", summary="Get tomorrow's schedule grouped by technician")
def get_schedule(
    service_date: str | None = Query(default=None, alias="date"),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    target = _parse_date(service_date)
    raw = scheduling_service.get_schedule_by_technician(
        db, service_date=target, include_fixtures=include_fixtures
    )
    tech_lanes = []
    for tech in raw.get("technicians") or []:
        normalized_slots = [normalize_slot(s) for s in (tech.get("slots") or [])]
        tech_lanes.append(
            {
                **tech,
                "name": tech.get("technician_name") or tech.get("technician_id"),
                "slots": normalized_slots,
            }
        )
    return {
        **raw,
        "date": raw["service_date"],
        "tomorrow_date": tomorrow_ist().isoformat(),
        "time_slots": list(FIXED_TIME_SLOTS),
        "technicians": tech_lanes,
    }


@router.get("/slots", summary="List all technician slots with occupancy status")
def list_schedule_slots(
    service_date: str | None = Query(default=None, alias="date"),
    technician_id: str | None = Query(default=None),
    slot_label: str | None = Query(default=None),
    status: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    target = _parse_date(service_date)
    grouped = scheduling_service.get_schedule_by_technician(
        db, service_date=target, include_fixtures=include_fixtures
    )
    results: list[dict[str, Any]] = []
    for tech in grouped.get("technicians") or []:
        if technician_id and tech["technician_id"] != technician_id:
            continue
        for slot in tech.get("slots") or []:
            if slot_label and slot.get("slot_label") != slot_label:
                continue
            if status and slot.get("status") != status and slot.get("schedule_status") != status:
                continue
            results.append(normalize_slot(slot))
    return results


@router.post("/assign", summary="Validated manual reschedule or waitlist offer (returns 409 on conflict)")
def assign_schedule(
    payload: ScheduleAssignRequest,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> Any:
    if bool(payload.visit_id) == bool(payload.waiting_list_id):
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(
                error="invalid_assignment_target",
                detail="Provide exactly one of 'visit_id' or 'waiting_list_id'.",
                code="invalid_assignment_target",
                alternatives=[],
            ).model_dump(),
        )

    if payload.visit_id:
        res = scheduling_service.reschedule_visit_slot(
            db,
            visit_id=payload.visit_id,
            target_slot_id=payload.technician_slot_id,
            reason=payload.reason,
            idempotency_key=payload.idempotency_key,
            allocation_source="manual_dispatch",
            mongo_db=mongo_db,
        )
        if not res.get("ok"):
            alts = [normalize_slot(a) for a in (res.get("alternatives") or [])]
            return JSONResponse(
                status_code=int(res.get("status_code") or 409),
                content=APIErrorResponse(
                    error=str(res.get("code") or "schedule_conflict"),
                    detail=str(res.get("message") or "Requested slot is unavailable."),
                    code=str(res.get("code") or "schedule_conflict"),
                    alternatives=alts,
                ).model_dump(),
            )
        if res.get("slot"):
            res["slot"] = normalize_slot(res["slot"])
        return res

    # Waiting-list safety policy: offer slot with hold; explicit acceptance required before allocation.
    wl_id = str(payload.waiting_list_id)
    res = scheduling_service.offer_slot_to_waitlist(
        db,
        waitlist_id=wl_id,
        slot_id=payload.technician_slot_id,
        reason=payload.reason,
        mongo_db=mongo_db,
    )
    if not res.get("ok"):
        wl_entry = scheduling_repo.get_waitlist_entry(db, wl_id)
        raw_alts = (
            scheduling_service.get_available_slots(
                db,
                wl_entry.preferred_date,
                appliance_type=wl_entry.appliance_type,
                include_fixtures=bool(wl_entry.is_test_fixture),
            )
            if wl_entry
            else []
        )
        return JSONResponse(
            status_code=int(res.get("status_code") or 409),
            content=APIErrorResponse(
                error=str(res.get("code") or "waitlist_offer_conflict"),
                detail=str(res.get("message") or "Could not offer slot to waiting-list customer."),
                code=str(res.get("code") or "waitlist_offer_conflict"),
                alternatives=[normalize_slot(a) for a in raw_alts],
            ).model_dump(),
        )
    if res.get("slot"):
        res["slot"] = normalize_slot(res["slot"])
    return res
