"""Live PostgreSQL + MongoDB + ChromaDB + LangGraph integration tests.

Skips cleanly with clear reasons ONLY when PostgreSQL and/or MongoDB are unreachable.
Never weakens assertions or substitutes fake databases for live integration checks.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, select

from app.core.timezone import tomorrow_ist
from app.database.outbox import enqueue_outbox_event, flush_outbox_events
from app.database.seed import create_test_fixture_visit
from app.database.sql_queries import (
    MONGO_HUMAN_REVIEW_QUERY_DOC,
    TOMORROW_SCHEDULE_SQL,
    execute_mongo_human_review_query,
    execute_tomorrow_schedule_query,
)
from app.models.orm import (
    Customer,
    FinalSchedule,
    SchedulingEvent,
    Visit,
    WaitingListEntry,
)
from app.services import campaign_service, scheduling_service, session_service, test_lab_service
from conftest import requires_live_dbs

ALL_CASE_IDS = [c["case_id"] for c in test_lab_service.TEST_CASE_CATALOG]
MANDATORY_CASE_IDS = [c["case_id"] for c in test_lab_service.TEST_CASE_CATALOG if c["is_mandatory"]]
BONUS_CASE_IDS = [c["case_id"] for c in test_lab_service.TEST_CASE_CATALOG if not c["is_mandatory"]]


@requires_live_dbs
class TestAssignmentCasesLiveDB:
    def test_catalog_contains_8_mandatory_and_6_bonus_cases(self) -> None:
        assert len(MANDATORY_CASE_IDS) == 8
        assert len(BONUS_CASE_IDS) == 6
        assert len(ALL_CASE_IDS) == 14

    @pytest.mark.parametrize("case_id", ALL_CASE_IDS)
    def test_all_14_cases_pass_end_to_end(
        self,
        db_session: Any,
        mongo_db: Any,  # noqa: ARG002
        indexed_chroma: dict[str, Any],  # noqa: ARG002
        case_id: str,
    ) -> None:
        before_demo_visits = int(
            db_session.execute(
                select(func.count(Visit.visit_id)).where(Visit.is_test_fixture.is_(False))
            ).scalar_one()
        )
        report = test_lab_service.run_test_case(db_session, case_id)
        failed_checks = [a for a in report["db_assertions"] if not a["passed"]]
        assert report["error"] is None, f"{case_id} raised unexpected error: {report['error']}"
        assert report["passed"] is True, f"{case_id} failed assertions: {failed_checks}"

        # Ensure isolated Test Lab runs never alter the main 10-visit demo count.
        db_session.expire_all()
        after_demo_visits = int(
            db_session.execute(
                select(func.count(Visit.visit_id)).where(Visit.is_test_fixture.is_(False))
            ).scalar_one()
        )
        assert after_demo_visits == before_demo_visits

    def test_dnc_customer_excluded_from_campaign(self, db_session: Any) -> None:
        cust = db_session.get(Customer, "CUST-010")
        assert cust is not None
        prev_dnc = cust.do_not_call
        prev_reason = cust.dnc_reason
        prev_updated = cust.dnc_updated_at
        try:
            cust.do_not_call = True
            cust.dnc_reason = "QA DNC exclusion test"
            db_session.commit()

            report = campaign_service.run_confirmation_campaign(db_session, scenario="dry_run")
            assert "CUST-010" in report["skipped_dnc_customers"]
            assert report["skipped_dnc"] >= 1
            entry = next(r for r in report["results"] if r["customer_id"] == "CUST-010")
            assert entry["outcome"] == "skipped_dnc"
        finally:
            cust.do_not_call = prev_dnc
            cust.dnc_reason = prev_reason
            cust.dnc_updated_at = prev_updated
            db_session.commit()

    def test_waitlist_requires_explicit_acceptance_before_allocation(
        self,
        db_session: Any,
        fixture_cleanup: list[str],
    ) -> None:
        fixture_date = tomorrow_ist() + timedelta(days=45)
        fx = create_test_fixture_visit(
            db_session,
            "qa-wl-explicit",
            appliance_type="ac",
            slot_label="09:00-11:00",
            technician_id="TECH-03",
            service_date=fixture_date,
        )
        fixture_cleanup.append(fx["fixture_prefix"])

        wl_cust_id = f"CUST-{fx['fixture_prefix']}-WL"
        wl_id = f"WL-{fx['fixture_prefix']}"
        db_session.add(
            Customer(
                customer_id=wl_cust_id,
                full_name="QA Waitlist Customer",
                phone_number="+91-90000-88776",
                address="Fictional QA Lane",
                landmark="QA Gate",
                zone="South",
                preferred_language="en",
                do_not_call=False,
                is_test_fixture=True,
            )
        )
        db_session.flush()
        db_session.add(
            WaitingListEntry(
                waiting_list_id=wl_id,
                customer_id=wl_cust_id,
                appliance_type="ac",
                issue_description="AC inspection",
                preferred_slots=["09:00-11:00"],
                preferred_date=fixture_date,
                priority=1,
                status="waiting",
                is_test_fixture=True,
            )
        )
        db_session.commit()

        # Cancel frees slot, does NOT auto-allocate waitlist entry
        cancel = scheduling_service.cancel_visit_and_release_slot(db_session, fx["visit_id"], reason="QA cancel")
        assert cancel["ok"] is True
        db_session.expire_all()
        wl = db_session.get(WaitingListEntry, wl_id)
        assert wl is not None and wl.status == "waiting" and wl.allocated_visit_id is None

        # Offering holds the slot without creating a Visit or FinalSchedule row
        offer = scheduling_service.offer_slot_to_waitlist(db_session, wl_id, fx["technician_slot_id"])
        assert offer["ok"] is True
        db_session.expire_all()
        wl = db_session.get(WaitingListEntry, wl_id)
        assert wl is not None and wl.status == "offered" and wl.allocated_visit_id is None
        sched_cnt = int(
            db_session.execute(
                select(func.count(FinalSchedule.schedule_id)).where(
                    FinalSchedule.technician_slot_id == fx["technician_slot_id"],
                    FinalSchedule.status == "allocated_from_waitlist",
                )
            ).scalar_one()
        )
        assert sched_cnt == 0

        # Decline returns slot to available pool without allocating
        decline = scheduling_service.respond_to_waitlist_offer(db_session, wl_id, accepted=False, response_note="Busy")
        assert decline["ok"] is True and decline["allocated"] is False
        assert decline["released_slot"]["status"] == "available"

        # Reset waitlist to waiting to verify explicit acceptance path
        wl = db_session.get(WaitingListEntry, wl_id)
        assert wl is not None
        wl.status = "waiting"
        wl.offered_slot_id = None
        db_session.commit()

        offer2 = scheduling_service.offer_slot_to_waitlist(db_session, wl_id, fx["technician_slot_id"])
        assert offer2["ok"] is True
        accept = scheduling_service.respond_to_waitlist_offer(db_session, wl_id, accepted=True, response_note="Yes!")
        assert accept["ok"] is True and accept["allocated"] is True
        assert accept["schedule"]["allocation_source"] == "waitlist_accepted"
        assert accept["schedule"]["status"] == "allocated_from_waitlist"

    def test_sql_schedule_query_and_mongo_human_review_query(
        self,
        db_session: Any,
        mongo_db: Any,
        fixture_cleanup: list[str],
    ) -> None:
        # 1. Assignment SQL query
        assert "FROM technicians" in TOMORROW_SCHEDULE_SQL
        sql_res = execute_tomorrow_schedule_query(db_session, include_fixtures=False)
        assert sql_res["row_count"] == 12
        assert len(sql_res["by_technician"]) == 3
        occupied = [r for r in sql_res["rows"] if r["schedule_id"] is not None]
        assert len(occupied) == 10

        # 2. Assignment MongoDB human-review query
        assert MONGO_HUMAN_REVIEW_QUERY_DOC["collection"] == "agent_decision_logs"
        fx = create_test_fixture_visit(
            db_session,
            "qa-mongo-hr",
            appliance_type="ro_purifier",
            slot_label="14:00-16:00",
            service_date=tomorrow_ist() + timedelta(days=46),
        )
        fixture_cleanup.append(fx["fixture_prefix"])

        sess = session_service.start_call_session(db_session, fx["visit_id"], language="en", is_test_fixture=True)
        sess = session_service.submit_call_input(
            db_session, sess["session_id"], "text", "There is a burning smell from my purifier!", language="en"
        )
        assert sess["status"] == "interrupted_human_review"

        mongo_res = execute_mongo_human_review_query(mongo_db, include_fixtures=True, limit=100)
        assert mongo_res["available"] is True
        assert mongo_res["count"] >= 1
        assert any(d.get("visit_id") == fx["visit_id"] for d in mongo_res["documents"])
        assert all("_id" not in d for d in mongo_res["documents"])

    def test_outbox_partial_failure_marks_failed_then_recovers_on_flush(
        self,
        db_session: Any,
        mongo_db: Any,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        event_uuid = f"qa-outbox-{uuid.uuid4().hex}"
        try:
            enqueue_outbox_event(
                db_session,
                event_type="qa_outbox_recovery",
                mongo_collection="agent_decision_logs",
                event_uuid=event_uuid,
                visit_id=None,
                customer_id=None,
                aggregate_type="qa",
                aggregate_id=event_uuid,
                is_test_fixture=True,
                payload={"decision_reason": "QA outbox partial-failure test", "escalated_to_human": False},
            )
            db_session.commit()

            # Simulate MongoDB outage during flush by making get_mongo_db return None.
            import app.database.outbox as outbox_mod

            monkeypatch.setattr(outbox_mod, "get_mongo_db", lambda **_kw: None)
            fail_res = flush_outbox_events(db_session, mongo_db=None, commit=True)
            assert fail_res["mongo_available"] is False
            assert fail_res["failed"] >= 1

            db_session.expire_all()
            ev = db_session.execute(
                select(SchedulingEvent).where(SchedulingEvent.event_uuid == event_uuid)
            ).scalar_one()
            assert ev.mongo_sync_status == "failed"
            assert ev.retry_count == 1
            assert ev.last_error is not None

            # Recover: flush again with live mongo_db.
            recover_res = flush_outbox_events(db_session, mongo_db=mongo_db, commit=True)
            assert recover_res["mongo_available"] is True
            assert recover_res["synced"] >= 1

            db_session.expire_all()
            ev = db_session.execute(
                select(SchedulingEvent).where(SchedulingEvent.event_uuid == event_uuid)
            ).scalar_one()
            assert ev.mongo_sync_status == "synced"
            assert ev.synced_at is not None

            doc = mongo_db["agent_decision_logs"].find_one({"event_uuid": event_uuid})
            assert doc is not None
        finally:
            db_session.execute(delete(SchedulingEvent).where(SchedulingEvent.event_uuid == event_uuid))
            db_session.commit()
            mongo_db["agent_decision_logs"].delete_many({"event_uuid": event_uuid})
