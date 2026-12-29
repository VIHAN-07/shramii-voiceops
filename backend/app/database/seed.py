"""Idempotent fictional demo seed data, safe demo reset, and isolated Test Lab fixtures.

Seeds EXACTLY:
- 3 technicians (`TECH-01`..`TECH-03`)
- 12 slots for dynamic IST `tomorrow_ist()` (3 techs x 4 fixed 2-hour slots)
- 10 initially booked visits (`VIS-001`..`VIS-010`) with `11:00-13:00` 100% occupied
- 4 waiting-list entries (`WL-001`..`WL-004`)
- 10 active `final_schedule` rows (`status='pending_followup'`) protected by
  `uq_final_schedule_active_slot` from the very start.

All phone numbers (`+91-90000-xxxxx`), names, and addresses are 100% fictional.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.timezone import parse_slot_bounds, tomorrow_ist
from app.database.mongodb import MONGO_REQUIRED_COLLECTIONS
from app.models.orm import (
    CallResponse,
    Customer,
    FinalSchedule,
    HumanReviewCase,
    IdempotencyRecord,
    SchedulingEvent,
    Technician,
    TechnicianSlot,
    Visit,
    WaitingListEntry,
    make_slot_window,
)
from app.schemas.contracts import FIXED_TIME_SLOTS

logger = get_logger(__name__)

DEMO_TECHNICIANS: tuple[dict[str, Any], ...] = (
    {
        "technician_id": "TECH-01",
        "full_name": "Rajesh Kulkarni",
        "phone_number": "+91-90000-01001",
        "skills": ["washing_machine", "refrigerator", "microwave"],
        "zone": "Central",
    },
    {
        "technician_id": "TECH-02",
        "full_name": "Meera Deshmukh",
        "phone_number": "+91-90000-01002",
        "skills": ["ac", "refrigerator", "geyser"],
        "zone": "West",
    },
    {
        "technician_id": "TECH-03",
        "full_name": "Arjun Nair",
        "phone_number": "+91-90000-01003",
        "skills": ["washing_machine", "ac", "ro_purifier", "microwave"],
        "zone": "South",
    },
)

DEMO_VISIT_SPECS: tuple[dict[str, Any], ...] = (
    {
        "visit_id": "VIS-001",
        "customer_id": "CUST-001",
        "full_name": "Aarav Sharma",
        "phone_number": "+91-90000-00001",
        "address": "Flat 204, Fictional Lotus Residency, MG Road, Pune",
        "landmark": "Near City Garden Gate 2",
        "zone": "Central",
        "language": "en",
        "appliance_type": "washing_machine",
        "issue_description": "Drum vibrates loudly during spin cycle",
        "technician_id": "TECH-01",
        "slot_label": "09:00-11:00",
        "demo_purpose": "Standard EN confirmation",
    },
    {
        "visit_id": "VIS-002",
        "customer_id": "CUST-002",
        "full_name": "Priya Verma",
        "phone_number": "+91-90000-00002",
        "address": "14B, Fictional Shivaji Nagar Heights, Baner, Pune",
        "landmark": "Opposite Green Mart Bakery",
        "zone": "West",
        "language": "hi",
        "appliance_type": "refrigerator",
        "issue_description": "Lower compartment cooling is weak",
        "technician_id": "TECH-02",
        "slot_label": "09:00-11:00",
        "demo_purpose": "Hindi / Hinglish confirmation",
    },
    {
        "visit_id": "VIS-003",
        "customer_id": "CUST-003",
        "full_name": "Rohan Joshi",
        "phone_number": "+91-90000-00003",
        "address": "Row House 7, Fictional Palm Enclave, Koregaon Park, Pune",
        "landmark": "Next to Banyan Circle",
        "zone": "South",
        "language": "en",
        "appliance_type": "ac",
        "issue_description": "Split AC blowing warm air",
        "technician_id": "TECH-03",
        "slot_label": "09:00-11:00",
        "demo_purpose": "Cancellation frees slot for WL-001",
    },
    {
        "visit_id": "VIS-004",
        "customer_id": "CUST-004",
        "full_name": "Sneha Iyer",
        "phone_number": "+91-90000-00004",
        "address": "C-502, Fictional Lakeview Towers, Camp, Pune",
        "landmark": "Behind Metro Footbridge",
        "zone": "Central",
        "language": "en",
        "appliance_type": "washing_machine",
        "issue_description": "Water inlet draining slowly",
        "technician_id": "TECH-01",
        "slot_label": "11:00-13:00",
        "demo_purpose": "Valid reschedule to 16:00-18:00",
    },
    {
        "visit_id": "VIS-005",
        "customer_id": "CUST-005",
        "full_name": "Vikram Patel",
        "phone_number": "+91-90000-00005",
        "address": "9, Fictional Orchid Avenue, Aundh, Pune",
        "landmark": "Near Horizon Pharmacy",
        "zone": "West",
        "language": "en",
        "appliance_type": "ac",
        "issue_description": "Indoor unit dripping water occasionally",
        "technician_id": "TECH-02",
        "slot_label": "11:00-13:00",
        "demo_purpose": "Case 1: Presses 7 (wrong key retry)",
    },
    {
        "visit_id": "VIS-006",
        "customer_id": "CUST-006",
        "full_name": "Ananya Gupta",
        "phone_number": "+91-90000-00006",
        "address": "A-103, Fictional Maple Courts, Hadapsar, Pune",
        "landmark": "Beside Eastside Bus Stop",
        "zone": "South",
        "language": "en",
        "appliance_type": "microwave",
        "issue_description": "Turntable plate stops mid-cycle",
        "technician_id": "TECH-03",
        "slot_label": "11:00-13:00",
        "demo_purpose": "Case 2: No answer",
    },
    {
        "visit_id": "VIS-007",
        "customer_id": "CUST-007",
        "full_name": "Kabir Mehta",
        "phone_number": "+91-90000-00007",
        "address": "301, Fictional Cedar Plaza, Shivajinagar, Pune",
        "landmark": "Near Old Clock Tower",
        "zone": "Central",
        "language": "en",
        "appliance_type": "refrigerator",
        "issue_description": "Ice build-up in freezer compartment",
        "technician_id": "TECH-01",
        "slot_label": "14:00-16:00",
        "demo_purpose": "Case 3: Presses 1, then not home",
    },
    {
        "visit_id": "VIS-008",
        "customer_id": "CUST-008",
        "full_name": "Deepa Reddy",
        "phone_number": "+91-90000-00008",
        "address": "18, Fictional Riverbend Colony, Kothrud, Pune",
        "landmark": "Opposite Sunrise Stationery",
        "zone": "West",
        "language": "en",
        "appliance_type": "geyser",
        "issue_description": "Hot water runs out after 5 minutes",
        "technician_id": "TECH-02",
        "slot_label": "14:00-16:00",
        "demo_purpose": "Case 4: Ambiguous time request",
    },
    {
        "visit_id": "VIS-009",
        "customer_id": "CUST-009",
        "full_name": "Siddharth Rao",
        "phone_number": "+91-90000-00009",
        "address": "B-804, Fictional Skyline Terrace, Kondhwa, Pune",
        "landmark": "Near Central Park Fountain",
        "zone": "South",
        "language": "en",
        "appliance_type": "ro_purifier",
        "issue_description": "Low water flow from RO tap",
        "technician_id": "TECH-03",
        "slot_label": "14:00-16:00",
        "demo_purpose": "Case 6 (burning smell) / Case 7 (repair cost)",
    },
    {
        "visit_id": "VIS-010",
        "customer_id": "CUST-010",
        "full_name": "Neha Kapoor",
        "phone_number": "+91-90000-00010",
        "address": "55, Fictional Gulmohar Lane, Deccan, Pune",
        "landmark": "Next to Library Corner",
        "zone": "Central",
        "language": "en",
        "appliance_type": "washing_machine",
        "issue_description": "Door latch requires firm press to close",
        "technician_id": "TECH-01",
        "slot_label": "16:00-18:00",
        "demo_purpose": "Case 8: Do not call me again",
    },
)

DEMO_WAITLIST_SPECS: tuple[dict[str, Any], ...] = (
    {
        "waiting_list_id": "WL-001",
        "customer_id": "CUST-011",
        "full_name": "Manoj Tiwari",
        "phone_number": "+91-90000-00011",
        "address": "12, Fictional Ashoka Flats, Wakad, Pune",
        "landmark": "Near Oakwood Signal",
        "zone": "South",
        "language": "en",
        "appliance_type": "ac",
        "issue_description": "Routine cooling check and filter cleaning",
        "preferred_slots": ["09:00-11:00", "11:00-13:00"],
        "priority": 1,
    },
    {
        "waiting_list_id": "WL-002",
        "customer_id": "CUST-012",
        "full_name": "Kavita Singh",
        "phone_number": "+91-90000-00012",
        "address": "D-201, Fictional Silverline Apartments, Viman Nagar, Pune",
        "landmark": "Opposite Maple Supermarket",
        "zone": "Central",
        "language": "hi",
        "appliance_type": "washing_machine",
        "issue_description": "Error code flashing before rinse cycle",
        "preferred_slots": ["11:00-13:00", "14:00-16:00"],
        "priority": 2,
    },
    {
        "waiting_list_id": "WL-003",
        "customer_id": "CUST-013",
        "full_name": "Amit Kulkarni",
        "phone_number": "+91-90000-00013",
        "address": "4, Fictional Terrace View, Pashan, Pune",
        "landmark": "Near Hilltop Bakery",
        "zone": "West",
        "language": "hinglish",
        "appliance_type": "refrigerator",
        "issue_description": "Compressor humming loudly at night",
        "preferred_slots": ["09:00-11:00", "16:00-18:00"],
        "priority": 3,
    },
    {
        "waiting_list_id": "WL-004",
        "customer_id": "CUST-014",
        "full_name": "Pooja Menon",
        "phone_number": "+91-90000-00014",
        "address": "G-12, Fictional Courtyard Homes, Magarpatta, Pune",
        "landmark": "Beside Fountain Walk",
        "zone": "South",
        "language": "en",
        "appliance_type": "microwave",
        "issue_description": "Display panel flickering intermittently",
        "preferred_slots": ["14:00-16:00", "16:00-18:00"],
        "priority": 4,
    },
)


def _delete_scoped_pg_rows(session: Session, *, is_test_fixture: bool) -> dict[str, int]:
    """Delete rows matching `is_test_fixture` in safe reverse FK dependency order."""
    deleted: dict[str, int] = {}
    models = (
        ("scheduling_events", SchedulingEvent),
        ("human_review_cases", HumanReviewCase),
        ("call_responses", CallResponse),
        ("final_schedule", FinalSchedule),
        ("waiting_list", WaitingListEntry),
        ("visits", Visit),
        ("technician_slots", TechnicianSlot),
        ("customers", Customer),
        ("technicians", Technician),
    )
    for label, model in models:
        res = session.execute(
            delete(model).where(model.is_test_fixture.is_(is_test_fixture))
        )
        deleted[label] = int(res.rowcount or 0)
    return deleted


def _clean_mongo_docs(mongo_db: Any, *, is_test_fixture: bool) -> dict[str, int]:
    """Delete MongoDB documents scoped strictly by `is_test_fixture`."""
    if mongo_db is None:
        return {}
    counts: dict[str, int] = {}
    query = (
        {"is_test_fixture": True}
        if is_test_fixture
        else {"is_test_fixture": {"$ne": True}}
    )
    for coll in MONGO_REQUIRED_COLLECTIONS:
        try:
            res = mongo_db[coll].delete_many(query)
            counts[coll] = int(getattr(res, "deleted_count", 0))
        except Exception as exc:
            logger.warning("Failed to clean Mongo collection '%s': %s", coll, exc)
            counts[coll] = -1
    return counts


def seed_demo_data(
    session: Session,
    mongo_db: Any = None,
    force_reset: bool = False,
) -> dict[str, Any]:
    """Idempotently seed demo technicians, slots, 10 visits, and 4 waiting-list entries.

    If demo records already exist and `force_reset=False`, returns `status='already_seeded'`
    without overwriting runtime mutations.
    """
    if force_reset:
        return reset_demo_data(session, mongo_db=mongo_db)

    existing_techs = int(
        session.execute(
            select(func.count(Technician.technician_id)).where(
                Technician.is_test_fixture.is_(False)
            )
        ).scalar_one()
    )
    existing_visits = int(
        session.execute(
            select(func.count(Visit.visit_id)).where(Visit.is_test_fixture.is_(False))
        ).scalar_one()
    )
    if existing_techs >= len(DEMO_TECHNICIANS) and existing_visits >= len(DEMO_VISIT_SPECS):
        return {
            "status": "already_seeded",
            "technicians": existing_techs,
            "visits": existing_visits,
            "service_date": tomorrow_ist().isoformat(),
        }

    # Partial seed guard: clean non-fixture rows before re-populating cleanly
    if existing_techs > 0 or existing_visits > 0:
        _delete_scoped_pg_rows(session, is_test_fixture=False)
        session.flush()

    service_date = tomorrow_ist()

    # 1. Technicians (3)
    for spec in DEMO_TECHNICIANS:
        session.add(
            Technician(
                technician_id=spec["technician_id"],
                full_name=spec["full_name"],
                phone_number=spec["phone_number"],
                skills=list(spec["skills"]),
                zone=spec["zone"],
                active=True,
                is_test_fixture=False,
            )
        )
    session.flush()

    # 2. Slots (3 techs x 4 fixed slots = 12)
    slot_lookup: dict[tuple[str, str], TechnicianSlot] = {}
    for tech in DEMO_TECHNICIANS:
        for slot_label in FIXED_TIME_SLOTS:
            start_dt, end_dt = parse_slot_bounds(service_date, slot_label)
            slot = TechnicianSlot(
                technician_id=tech["technician_id"],
                service_date=service_date,
                slot_label=slot_label,
                start_time=start_dt,
                end_time=end_dt,
                slot_window=make_slot_window(start_dt, end_dt),
                status="available",
                is_test_fixture=False,
            )
            session.add(slot)
            slot_lookup[(tech["technician_id"], slot_label)] = slot
    session.flush()

    # 3. Customers + Visits (10) + initial FinalSchedule rows (status='pending_followup')
    for spec in DEMO_VISIT_SPECS:
        session.add(
            Customer(
                customer_id=spec["customer_id"],
                full_name=spec["full_name"],
                phone_number=spec["phone_number"],
                address=spec["address"],
                landmark=spec["landmark"],
                zone=spec["zone"],
                preferred_language=spec["language"],
                do_not_call=False,
                is_test_fixture=False,
            )
        )
        session.flush()

        slot = slot_lookup[(spec["technician_id"], spec["slot_label"])]
        slot.status = "booked"

        visit = Visit(
            visit_id=spec["visit_id"],
            customer_id=spec["customer_id"],
            technician_id=spec["technician_id"],
            technician_slot_id=slot.slot_id,
            appliance_type=spec["appliance_type"],
            issue_description=spec["issue_description"],
            landmark=spec["landmark"],
            scheduled_date=service_date,
            preferred_time_slot=spec["slot_label"],
            status="pending_followup",
            urgency="normal",
            call_attempts=0,
            last_call_outcome=None,
            decision_reason="Initial scheduled visit awaiting tomorrow confirmation call.",
            demo_purpose=spec["demo_purpose"],
            is_test_fixture=False,
        )
        session.add(visit)
        session.flush()

        session.add(
            FinalSchedule(
                technician_slot_id=slot.slot_id,
                visit_id=visit.visit_id,
                waiting_list_id=None,
                customer_id=spec["customer_id"],
                technician_id=spec["technician_id"],
                service_date=service_date,
                slot_label=spec["slot_label"],
                status="pending_followup",
                allocation_source="initial_seed",
                reason="Initial demo booking protected by partial unique index.",
                is_test_fixture=False,
            )
        )

    # 4. Waiting-list customers + entries (4)
    for spec in DEMO_WAITLIST_SPECS:
        session.add(
            Customer(
                customer_id=spec["customer_id"],
                full_name=spec["full_name"],
                phone_number=spec["phone_number"],
                address=spec["address"],
                landmark=spec["landmark"],
                zone=spec["zone"],
                preferred_language=spec["language"],
                do_not_call=False,
                is_test_fixture=False,
            )
        )
        session.flush()

        session.add(
            WaitingListEntry(
                waiting_list_id=spec["waiting_list_id"],
                customer_id=spec["customer_id"],
                appliance_type=spec["appliance_type"],
                issue_description=spec["issue_description"],
                preferred_slots=list(spec["preferred_slots"]),
                preferred_date=service_date,
                priority=spec["priority"],
                status="waiting",
                decision_reason="Waiting for eligible slot release and explicit customer acceptance.",
                is_test_fixture=False,
            )
        )

    session.commit()
    logger.info(
        "Seeded demo data for %s: 3 technicians, 12 slots, 10 visits, 4 waiting list entries",
        service_date.isoformat(),
    )
    return {
        "status": "seeded",
        "service_date": service_date.isoformat(),
        "technicians": len(DEMO_TECHNICIANS),
        "slots": len(slot_lookup),
        "visits": len(DEMO_VISIT_SPECS),
        "waiting_list": len(DEMO_WAITLIST_SPECS),
        "open_slots": len(slot_lookup) - len(DEMO_VISIT_SPECS),
        "mongo_cleaned": _clean_mongo_docs(mongo_db, is_test_fixture=False) if mongo_db is not None else {},
    }


def reset_demo_data(session: Session, mongo_db: Any = None) -> dict[str, Any]:
    """Safely delete ONLY fictional demo records (preserving isolated test fixtures) and re-seed."""
    deleted_pg = _delete_scoped_pg_rows(session, is_test_fixture=False)
    # Remove demo idempotency records while leaving fixture-prefixed keys untouched
    session.execute(
        delete(IdempotencyRecord).where(~IdempotencyRecord.idempotency_key.like("fix:%"))
    )
    session.commit()

    deleted_mongo = _clean_mongo_docs(mongo_db, is_test_fixture=False)
    seeded = seed_demo_data(session, mongo_db=None, force_reset=False)
    return {
        "status": "reset_complete",
        "deleted_pg": deleted_pg,
        "deleted_mongo": deleted_mongo,
        "seeded": seeded,
    }


def _sanitize_tag(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_").upper()
    return (cleaned or "CASE")[:16]


def create_test_fixture_visit(
    session: Session,
    case_id: str,
    *,
    appliance_type: str = "washing_machine",
    slot_label: str = "09:00-11:00",
    technician_id: str | None = None,
    language: str = "en",
    customer_name: str | None = None,
    issue_description: str | None = None,
    landmark: str | None = None,
    occupy_slot_labels: list[str] | None = None,
    service_date: date | None = None,
    run_tag: str | None = None,
) -> dict[str, Any]:
    """Create an isolated Test Lab fixture that NEVER touches tomorrow's demo schedule.

    Uses dedicated fixture technicians (`TECH-FIX-<TAG>-01..03`) and `is_test_fixture=True`
    on every created row so concurrent Test Lab runs cannot collide with each other or with
    the 10 main demo visits.
    """
    case_slug = _sanitize_tag(case_id)
    tag = _sanitize_tag(run_tag) if run_tag else uuid.uuid4().hex[:6].upper()
    prefix = f"FIX-{case_slug}-{tag}"
    target_date = service_date or (tomorrow_ist() + timedelta(days=30))

    if slot_label not in FIXED_TIME_SLOTS:
        raise ValueError(f"slot_label must be one of {FIXED_TIME_SLOTS}, got {slot_label!r}")

    # Create 3 isolated fixture technicians mirroring real skills
    fixture_techs: list[Technician] = []
    hint_map: dict[str, Technician] = {}
    for idx, spec in enumerate(DEMO_TECHNICIANS, start=1):
        tech = Technician(
            technician_id=f"TECH-{prefix}-{idx:02d}",
            full_name=f"{spec['full_name']} (Fixture)",
            phone_number=f"+91-90009-{idx:05d}",
            skills=list(spec["skills"]),
            zone=spec["zone"],
            active=True,
            is_test_fixture=True,
        )
        session.add(tech)
        fixture_techs.append(tech)
        hint_map[spec["technician_id"]] = tech
    session.flush()

    # Pick primary technician matching appliance skill (or hint if valid and skilled)
    chosen_tech: Technician | None = None
    if technician_id and technician_id in hint_map:
        candidate = hint_map[technician_id]
        if appliance_type in (candidate.skills or []):
            chosen_tech = candidate
    if chosen_tech is None:
        for tech in fixture_techs:
            if appliance_type in (tech.skills or []):
                chosen_tech = tech
                break
    if chosen_tech is None:
        chosen_tech = fixture_techs[0]

    # Create all 4 fixed slots for each fixture tech on the isolated fixture date
    slot_map: dict[tuple[str, str], TechnicianSlot] = {}
    for tech in fixture_techs:
        for label in FIXED_TIME_SLOTS:
            start_dt, end_dt = parse_slot_bounds(target_date, label)
            slot = TechnicianSlot(
                technician_id=tech.technician_id,
                service_date=target_date,
                slot_label=label,
                start_time=start_dt,
                end_time=end_dt,
                slot_window=make_slot_window(start_dt, end_dt),
                status="available",
                is_test_fixture=True,
            )
            session.add(slot)
            slot_map[(tech.technician_id, label)] = slot
    session.flush()

    # Create fixture customer + primary visit
    customer = Customer(
        customer_id=f"CUST-{prefix}",
        full_name=customer_name or f"Test Fixture ({case_id})",
        phone_number="+91-90000-99901",
        address="Flat 101, Fictional Test Lab Tower, Pune",
        landmark=landmark or "Near Fixture Gate",
        zone=chosen_tech.zone,
        preferred_language=language if language in ("en", "hi", "hinglish") else "en",
        do_not_call=False,
        is_test_fixture=True,
    )
    session.add(customer)
    session.flush()

    primary_slot = slot_map[(chosen_tech.technician_id, slot_label)]
    primary_slot.status = "booked"

    visit = Visit(
        visit_id=f"VIS-{prefix}",
        customer_id=customer.customer_id,
        technician_id=chosen_tech.technician_id,
        technician_slot_id=primary_slot.slot_id,
        appliance_type=appliance_type,
        issue_description=issue_description or f"Isolated fixture issue for {case_id}",
        landmark=customer.landmark,
        scheduled_date=target_date,
        preferred_time_slot=slot_label,
        status="pending_followup",
        urgency="normal",
        call_attempts=0,
        decision_reason=f"Test Lab fixture initialized for {case_id}.",
        demo_purpose=f"Test Lab fixture: {case_id}",
        is_test_fixture=True,
    )
    session.add(visit)
    session.flush()

    session.add(
        FinalSchedule(
            technician_slot_id=primary_slot.slot_id,
            visit_id=visit.visit_id,
            customer_id=customer.customer_id,
            technician_id=chosen_tech.technician_id,
            service_date=target_date,
            slot_label=slot_label,
            status="pending_followup",
            allocation_source="test_fixture",
            reason=f"Isolated fixture booking for {case_id}.",
            is_test_fixture=True,
        )
    )

    # Optionally occupy all fixture techs for specific slot labels (e.g. Case 5: 11:00-13:00 full)
    blocker_visits: list[str] = []
    for occ_label in occupy_slot_labels or []:
        if occ_label not in FIXED_TIME_SLOTS:
            continue
        for idx, tech in enumerate(fixture_techs, start=1):
            occ_slot = slot_map[(tech.technician_id, occ_label)]
            if occ_slot.slot_id == primary_slot.slot_id:
                continue
            occ_cust = Customer(
                customer_id=f"CUST-{prefix}-BLK-{occ_label.replace(':', '').replace('-', '')}-{idx}",
                full_name=f"Fixture Blocker {idx}",
                phone_number=f"+91-90000-9910{idx}",
                address="Fictional Fixture Blocker Address, Pune",
                landmark="Fixture Block",
                zone=tech.zone,
                preferred_language="en",
                do_not_call=False,
                is_test_fixture=True,
            )
            session.add(occ_cust)
            session.flush()

            occ_slot.status = "booked"
            occ_appliance = (tech.skills or [appliance_type])[0]
            occ_visit = Visit(
                visit_id=f"VIS-{prefix}-BLK-{occ_label.replace(':', '').replace('-', '')}-{idx}",
                customer_id=occ_cust.customer_id,
                technician_id=tech.technician_id,
                technician_slot_id=occ_slot.slot_id,
                appliance_type=occ_appliance,
                issue_description=f"Occupied slot fixture ({occ_label})",
                scheduled_date=target_date,
                preferred_time_slot=occ_label,
                status="confirmed",
                urgency="normal",
                decision_reason=f"Fixture slot intentionally occupied for {case_id}.",
                demo_purpose=f"Fixture blocker for {case_id}",
                is_test_fixture=True,
            )
            session.add(occ_visit)
            session.flush()

            session.add(
                FinalSchedule(
                    technician_slot_id=occ_slot.slot_id,
                    visit_id=occ_visit.visit_id,
                    customer_id=occ_cust.customer_id,
                    technician_id=tech.technician_id,
                    service_date=target_date,
                    slot_label=occ_label,
                    status="confirmed",
                    allocation_source="test_fixture",
                    reason=f"Intentional full-slot blocker for {case_id}.",
                    is_test_fixture=True,
                )
            )
            blocker_visits.append(occ_visit.visit_id)

    session.commit()

    return {
        "case_id": case_id,
        "fixture_prefix": prefix,
        "visit_id": visit.visit_id,
        "customer_id": customer.customer_id,
        "technician_id": chosen_tech.technician_id,
        "technician_slot_id": primary_slot.slot_id,
        "service_date": target_date.isoformat(),
        "slot_label": slot_label,
        "appliance_type": appliance_type,
        "blocker_visit_ids": blocker_visits,
        "fixture_technician_ids": [t.technician_id for t in fixture_techs],
    }


def cleanup_test_fixtures(
    session: Session,
    mongo_db: Any = None,
    *,
    fixture_prefix: str | None = None,
) -> dict[str, Any]:
    """Delete isolated Test Lab fixtures from PostgreSQL and MongoDB."""
    if not fixture_prefix:
        deleted_pg = _delete_scoped_pg_rows(session, is_test_fixture=True)
        session.execute(
            delete(IdempotencyRecord).where(IdempotencyRecord.idempotency_key.like("fix:%"))
        )
        session.commit()
        deleted_mongo = _clean_mongo_docs(mongo_db, is_test_fixture=True)
        return {
            "status": "cleaned_all_fixtures",
            "deleted_pg": deleted_pg,
            "deleted_mongo": deleted_mongo,
        }

    pattern = f"%{fixture_prefix}%"
    deleted_pg: dict[str, int] = {}
    deleted_pg["scheduling_events"] = int(
        session.execute(
            delete(SchedulingEvent).where(
                SchedulingEvent.is_test_fixture.is_(True),
                (
                    SchedulingEvent.visit_id.like(pattern)
                    | SchedulingEvent.customer_id.like(pattern)
                    | SchedulingEvent.aggregate_id.like(pattern)
                ),
            )
        ).rowcount
        or 0
    )
    deleted_pg["human_review_cases"] = int(
        session.execute(
            delete(HumanReviewCase).where(
                HumanReviewCase.is_test_fixture.is_(True),
                HumanReviewCase.visit_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["call_responses"] = int(
        session.execute(
            delete(CallResponse).where(
                CallResponse.is_test_fixture.is_(True),
                CallResponse.visit_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["final_schedule"] = int(
        session.execute(
            delete(FinalSchedule).where(
                FinalSchedule.is_test_fixture.is_(True),
                FinalSchedule.technician_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["waiting_list"] = int(
        session.execute(
            delete(WaitingListEntry).where(
                WaitingListEntry.is_test_fixture.is_(True),
                WaitingListEntry.customer_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["visits"] = int(
        session.execute(
            delete(Visit).where(
                Visit.is_test_fixture.is_(True),
                Visit.visit_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["technician_slots"] = int(
        session.execute(
            delete(TechnicianSlot).where(
                TechnicianSlot.is_test_fixture.is_(True),
                TechnicianSlot.technician_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["customers"] = int(
        session.execute(
            delete(Customer).where(
                Customer.is_test_fixture.is_(True),
                Customer.customer_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    deleted_pg["technicians"] = int(
        session.execute(
            delete(Technician).where(
                Technician.is_test_fixture.is_(True),
                Technician.technician_id.like(pattern),
            )
        ).rowcount
        or 0
    )
    session.commit()

    deleted_mongo: dict[str, int] = {}
    if mongo_db is not None:
        for coll in MONGO_REQUIRED_COLLECTIONS:
            try:
                res = mongo_db[coll].delete_many(
                    {
                        "is_test_fixture": True,
                        "visit_id": {"$regex": re.escape(fixture_prefix)},
                    }
                )
                deleted_mongo[coll] = int(getattr(res, "deleted_count", 0))
            except Exception as exc:
                logger.warning("Failed to clean fixture docs from '%s': %s", coll, exc)
                deleted_mongo[coll] = -1

    return {
        "status": "cleaned_prefix",
        "fixture_prefix": fixture_prefix,
        "deleted_pg": deleted_pg,
        "deleted_mongo": deleted_mongo,
    }


if __name__ == "__main__":
    import json

    from app.database.mongodb import get_mongo_db
    from app.database.postgres import SessionLocal, init_db_extensions_and_schema

    init_db_extensions_and_schema()
    _db = SessionLocal()
    try:
        _mongo = get_mongo_db(raise_on_error=False)
        _summary = seed_demo_data(_db, mongo_db=_mongo, force_reset=False)
        print(json.dumps(_summary, indent=2, default=str))
    finally:
        _db.close()
