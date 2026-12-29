"""Live PostgreSQL seeded-count, double-booking constraint, overlap exclusion, and race tests."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.timezone import get_tz, tomorrow_ist
from app.database.postgres import SessionLocal
from app.database.seed import create_test_fixture_visit
from app.models.orm import (
    ACTIVE_SCHEDULE_STATUSES,
    FinalSchedule,
    Technician,
    TechnicianSlot,
    Visit,
    WaitingListEntry,
    make_slot_window,
)
from app.services import scheduling_service
from conftest import requires_postgres


@requires_postgres
class TestSeededCountsAndConstraints:
    def test_exact_seeded_demo_counts_and_11_13_fully_occupied(self, db_session: Any) -> None:
        tech_count = int(
            db_session.execute(
                select(func.count(Technician.technician_id)).where(Technician.is_test_fixture.is_(False))
            ).scalar_one()
        )
        slot_count = int(
            db_session.execute(
                select(func.count(TechnicianSlot.slot_id)).where(TechnicianSlot.is_test_fixture.is_(False))
            ).scalar_one()
        )
        visit_count = int(
            db_session.execute(
                select(func.count(Visit.visit_id)).where(Visit.is_test_fixture.is_(False))
            ).scalar_one()
        )
        wl_count = int(
            db_session.execute(
                select(func.count(WaitingListEntry.waiting_list_id)).where(WaitingListEntry.is_test_fixture.is_(False))
            ).scalar_one()
        )
        active_11_13 = int(
            db_session.execute(
                select(func.count(FinalSchedule.schedule_id)).where(
                    FinalSchedule.is_test_fixture.is_(False),
                    FinalSchedule.service_date == tomorrow_ist(),
                    FinalSchedule.slot_label == "11:00-13:00",
                    FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
                )
            ).scalar_one()
        )
        assert tech_count == 3
        assert slot_count == 12
        assert visit_count == 10
        assert wl_count == 4
        assert active_11_13 == 3, f"Expected 11:00-13:00 fully occupied (3/3), got {active_11_13}"

    def test_partial_unique_index_blocks_double_booking_active_slot(
        self,
        db_session: Any,
        fixture_cleanup: list[str],
    ) -> None:
        fx = create_test_fixture_visit(
            db_session,
            "qa-uq-slot",
            appliance_type="washing_machine",
            slot_label="09:00-11:00",
            service_date=tomorrow_ist() + timedelta(days=50),
        )
        fixture_cleanup.append(fx["fixture_prefix"])

        # Attempting a second active FinalSchedule row for the same technician_slot_id MUST fail.
        dup = FinalSchedule(
            technician_slot_id=fx["technician_slot_id"],
            visit_id=None,
            customer_id=fx["customer_id"],
            technician_id=fx["technician_id"],
            service_date=tomorrow_ist() + timedelta(days=50),
            slot_label="09:00-11:00",
            status="confirmed",
            allocation_source="test_fixture",
            reason="Intentional double-booking constraint test",
            is_test_fixture=True,
        )
        with pytest.raises(IntegrityError) as exc_info:
            with db_session.begin_nested():
                db_session.add(dup)
                db_session.flush()

        assert "uq_final_schedule_active_slot" in str(exc_info.value)

        # Cancelled rows MUST still be allowed on the same slot (partial index semantics).
        cancelled = FinalSchedule(
            technician_slot_id=fx["technician_slot_id"],
            visit_id=None,
            customer_id=fx["customer_id"],
            technician_id=fx["technician_id"],
            service_date=tomorrow_ist() + timedelta(days=50),
            slot_label="09:00-11:00",
            status="cancelled",
            allocation_source="test_fixture",
            reason="Cancelled history allowed by partial index",
            is_test_fixture=True,
        )
        db_session.add(cancelled)
        db_session.commit()
        assert cancelled.schedule_id is not None

    def test_btree_gist_exclusion_constraint_blocks_overlapping_tstzrange(
        self,
        db_session: Any,
        fixture_cleanup: list[str],
    ) -> None:
        service_date = tomorrow_ist() + timedelta(days=51)
        fx = create_test_fixture_visit(
            db_session,
            "qa-overlap",
            appliance_type="ac",
            slot_label="09:00-11:00",
            service_date=service_date,
        )
        fixture_cleanup.append(fx["fixture_prefix"])

        tz = get_tz()
        # Overlapping 10:00-12:00 window (different slot_label check? use valid slot_label on a
        # synthetic window overlapping 09:00-11:00 to isolate excl_technician_slots_no_overlap).
        overlap_start = datetime.combine(service_date, time(10, 0), tzinfo=tz)
        overlap_end = datetime.combine(service_date, time(12, 0), tzinfo=tz)
        overlapping_slot = TechnicianSlot(
            technician_id=fx["technician_id"],
            service_date=service_date + timedelta(days=1),  # bypass UNIQUE(tech, date, label)
            slot_label="11:00-13:00",
            start_time=overlap_start,
            end_time=overlap_end,
            slot_window=make_slot_window(overlap_start, overlap_end),
            status="available",
            is_test_fixture=True,
        )
        with pytest.raises(IntegrityError) as exc_info:
            with db_session.begin_nested():
                db_session.add(overlapping_slot)
                db_session.flush()

        assert "excl_technician_slots_no_overlap" in str(exc_info.value)

    def test_concurrent_reschedule_race_allows_exactly_one_winner(
        self,
        db_session: Any,
        fixture_cleanup: list[str],
    ) -> None:
        service_date = tomorrow_ist() + timedelta(days=52)
        fx1 = create_test_fixture_visit(
            db_session,
            "qa-race-1",
            appliance_type="washing_machine",
            slot_label="09:00-11:00",
            technician_id="TECH-01",
            service_date=service_date,
        )
        fixture_cleanup.append(fx1["fixture_prefix"])

        # Add 3 additional visits inside the SAME fixture prefix/technician pool competing
        # for one exact open target slot_id (`16:00-18:00` on TECH-01 fixture).
        target_slot = db_session.execute(
            select(TechnicianSlot).where(
                TechnicianSlot.technician_id == fx1["technician_id"],
                TechnicianSlot.service_date == service_date,
                TechnicianSlot.slot_label == "16:00-18:00",
            )
        ).scalar_one()

        competing_visit_ids: list[str] = [fx1["visit_id"]]
        for label in ("11:00-13:00", "14:00-16:00"):
            slot = db_session.execute(
                select(TechnicianSlot).where(
                    TechnicianSlot.technician_id == fx1["technician_id"],
                    TechnicianSlot.service_date == service_date,
                    TechnicianSlot.slot_label == label,
                )
            ).scalar_one()
            slot.status = "booked"
            vid = f"VIS-{fx1['fixture_prefix']}-R-{label[:2]}"
            db_session.add(
                Visit(
                    visit_id=vid,
                    customer_id=fx1["customer_id"],
                    technician_id=fx1["technician_id"],
                    technician_slot_id=slot.slot_id,
                    appliance_type="washing_machine",
                    issue_description="Concurrent race test",
                    scheduled_date=service_date,
                    preferred_time_slot=label,
                    status="pending_followup",
                    urgency="normal",
                    is_test_fixture=True,
                )
            )
            db_session.flush()
            db_session.add(
                FinalSchedule(
                    technician_slot_id=slot.slot_id,
                    visit_id=vid,
                    customer_id=fx1["customer_id"],
                    technician_id=fx1["technician_id"],
                    service_date=service_date,
                    slot_label=label,
                    status="pending_followup",
                    allocation_source="test_fixture",
                    reason="Race setup",
                    is_test_fixture=True,
                )
            )
            competing_visit_ids.append(vid)
        db_session.commit()

        barrier = threading.Barrier(len(competing_visit_ids))

        def _attempt_reschedule(visit_id: str) -> dict[str, Any]:
            local_db = SessionLocal()
            try:
                barrier.wait(timeout=5.0)
                return scheduling_service.reschedule_visit_slot(
                    local_db,
                    visit_id=visit_id,
                    target_slot_id=target_slot.slot_id,
                    reason=f"Concurrent race attempt by {visit_id}",
                    flush_outbox=False,
                )
            finally:
                local_db.close()

        with ThreadPoolExecutor(max_workers=len(competing_visit_ids)) as pool:
            results = list(pool.map(_attempt_reschedule, competing_visit_ids))

        winners = [r for r in results if r.get("ok") and r.get("status_code") == 200]
        conflicts = [r for r in results if not r.get("ok") and r.get("status_code") == 409]
        assert len(winners) == 1, f"Expected exactly 1 winner, got {results}"
        assert len(conflicts) == len(competing_visit_ids) - 1
        for conflict in conflicts:
            assert isinstance(conflict.get("alternatives"), list)
            assert len(conflict["alternatives"]) > 0

        db_session.expire_all()
        active_on_target = int(
            db_session.execute(
                select(func.count(FinalSchedule.schedule_id)).where(
                    FinalSchedule.technician_slot_id == target_slot.slot_id,
                    FinalSchedule.status.in_(ACTIVE_SCHEDULE_STATUSES),
                )
            ).scalar_one()
        )
        assert active_on_target == 1
