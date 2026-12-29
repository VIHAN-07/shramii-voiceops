"""Initial PostgreSQL schema for Shramii VoiceOps with btree_gist & partial unique index.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Required for GiST exclusion constraint combining scalar (=) and range (&&) operators
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # 1. customers
    op.create_table(
        "customers",
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("landmark", sa.String(length=255), nullable=True),
        sa.Column("zone", sa.String(length=64), nullable=False, server_default="Central"),
        sa.Column("preferred_language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("do_not_call", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("dnc_reason", sa.Text(), nullable=True),
        sa.Column("dnc_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "preferred_language IN ('en', 'hi', 'hinglish')",
            name="ck_customers_preferred_language",
        ),
        sa.PrimaryKeyConstraint("customer_id"),
    )
    op.create_index("ix_customers_do_not_call", "customers", ["do_not_call"])
    op.create_index("ix_customers_is_test_fixture", "customers", ["is_test_fixture"])

    # 2. technicians
    op.create_table(
        "technicians",
        sa.Column("technician_id", sa.String(length=64), nullable=False),
        sa.Column("full_name", sa.String(length=150), nullable=False),
        sa.Column("phone_number", sa.String(length=32), nullable=False),
        sa.Column("skills", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("zone", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("technician_id"),
    )
    op.create_index("ix_technicians_is_test_fixture", "technicians", ["is_test_fixture"])

    # 3. technician_slots
    op.create_table(
        "technician_slots",
        sa.Column("slot_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("technician_id", sa.String(length=64), nullable=False),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("slot_label", sa.String(length=32), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("slot_window", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="available"),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["technician_id"], ["technicians.technician_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("slot_id"),
        sa.UniqueConstraint(
            "technician_id",
            "service_date",
            "slot_label",
            name="uq_technician_slots_tech_date_label",
        ),
        postgresql.ExcludeConstraint(
            ("technician_id", "="),
            ("slot_window", "&&"),
            name="excl_technician_slots_no_overlap",
            using="gist",
        ),
        sa.CheckConstraint(
            "slot_label IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')",
            name="ck_technician_slots_slot_label",
        ),
        sa.CheckConstraint(
            "status IN ('available', 'booked', 'held', 'blocked')",
            name="ck_technician_slots_status",
        ),
        sa.CheckConstraint("end_time > start_time", name="ck_technician_slots_valid_bounds"),
    )
    op.create_index("ix_technician_slots_technician_id", "technician_slots", ["technician_id"])
    op.create_index("ix_technician_slots_service_date", "technician_slots", ["service_date"])
    op.create_index("ix_technician_slots_status", "technician_slots", ["status"])
    op.create_index("ix_technician_slots_is_test_fixture", "technician_slots", ["is_test_fixture"])
    op.create_index(
        "ix_technician_slots_date_label_status",
        "technician_slots",
        ["service_date", "slot_label", "status"],
    )

    # 4. visits
    op.create_table(
        "visits",
        sa.Column("visit_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("technician_id", sa.String(length=64), nullable=True),
        sa.Column("technician_slot_id", sa.Integer(), nullable=True),
        sa.Column("appliance_type", sa.String(length=64), nullable=False),
        sa.Column("issue_description", sa.Text(), nullable=True),
        sa.Column("landmark", sa.String(length=255), nullable=True),
        sa.Column("scheduled_date", sa.Date(), nullable=False),
        sa.Column("preferred_time_slot", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending_followup"),
        sa.Column("urgency", sa.String(length=16), nullable=False, server_default="normal"),
        sa.Column("call_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_call_outcome", sa.String(length=64), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("demo_purpose", sa.String(length=255), nullable=True),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["technician_id"], ["technicians.technician_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["technician_slot_id"], ["technician_slots.slot_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("visit_id"),
        sa.CheckConstraint(
            "appliance_type IN ('washing_machine', 'refrigerator', 'ac', 'microwave', 'geyser', 'ro_purifier')",
            name="ck_visits_appliance_type",
        ),
        sa.CheckConstraint(
            "preferred_time_slot IS NULL OR preferred_time_slot IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')",
            name="ck_visits_preferred_time_slot",
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'cancelled', 'rescheduled', 'reschedule_requested', 'unconfirmed', 'pending_followup', 'human_review', 'safety_escalated', 'dnc_paused')",
            name="ck_visits_status",
        ),
        sa.CheckConstraint(
            "urgency IN ('low', 'normal', 'high', 'critical')",
            name="ck_visits_urgency",
        ),
        sa.CheckConstraint("call_attempts >= 0", name="ck_visits_call_attempts_non_negative"),
    )
    op.create_index("ix_visits_customer_id", "visits", ["customer_id"])
    op.create_index("ix_visits_technician_id", "visits", ["technician_id"])
    op.create_index("ix_visits_technician_slot_id", "visits", ["technician_slot_id"])
    op.create_index("ix_visits_scheduled_date", "visits", ["scheduled_date"])
    op.create_index("ix_visits_status", "visits", ["status"])
    op.create_index("ix_visits_is_test_fixture", "visits", ["is_test_fixture"])
    op.create_index("ix_visits_date_status", "visits", ["scheduled_date", "status"])

    # 5. waiting_list
    op.create_table(
        "waiting_list",
        sa.Column("waiting_list_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("appliance_type", sa.String(length=64), nullable=False),
        sa.Column("issue_description", sa.Text(), nullable=True),
        sa.Column("preferred_slots", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("preferred_date", sa.Date(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="waiting"),
        sa.Column("offered_slot_id", sa.Integer(), nullable=True),
        sa.Column("offered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_note", sa.Text(), nullable=True),
        sa.Column("allocated_visit_id", sa.String(length=64), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offered_slot_id"], ["technician_slots.slot_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["allocated_visit_id"], ["visits.visit_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("waiting_list_id"),
        sa.CheckConstraint(
            "appliance_type IN ('washing_machine', 'refrigerator', 'ac', 'microwave', 'geyser', 'ro_purifier')",
            name="ck_waiting_list_appliance_type",
        ),
        sa.CheckConstraint("priority >= 1", name="ck_waiting_list_priority_positive"),
        sa.CheckConstraint(
            "status IN ('waiting', 'offered', 'accepted', 'declined', 'allocated', 'expired', 'cancelled')",
            name="ck_waiting_list_status",
        ),
    )
    op.create_index("ix_waiting_list_customer_id", "waiting_list", ["customer_id"])
    op.create_index("ix_waiting_list_preferred_date", "waiting_list", ["preferred_date"])
    op.create_index("ix_waiting_list_priority", "waiting_list", ["priority"])
    op.create_index("ix_waiting_list_status", "waiting_list", ["status"])
    op.create_index("ix_waiting_list_is_test_fixture", "waiting_list", ["is_test_fixture"])
    op.create_index("ix_waiting_list_status_priority", "waiting_list", ["status", "priority"])

    # 6. call_responses
    op.create_table(
        "call_responses",
        sa.Column("response_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("thread_id", sa.String(length=64), nullable=True),
        sa.Column("visit_id", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("raw_input", sa.Text(), nullable=True),
        sa.Column("agent_message", sa.Text(), nullable=True),
        sa.Column("detected_intent", sa.String(length=32), nullable=True),
        sa.Column("confirmation_status", sa.String(length=32), nullable=True),
        sa.Column("call_outcome", sa.String(length=64), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("extracted_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("llm_mode", sa.String(length=16), nullable=False, server_default="mock"),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["visit_id"], ["visits.visit_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("response_id"),
        sa.CheckConstraint(
            "channel IN ('dtmf', 'text', 'speech', 'system', 'no_answer')",
            name="ck_call_responses_channel",
        ),
        sa.CheckConstraint(
            "language IN ('en', 'hi', 'hinglish')",
            name="ck_call_responses_language",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_call_responses_retry_non_negative"),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name="ck_call_responses_confidence_range",
        ),
    )
    op.create_index("ix_call_responses_session_id", "call_responses", ["session_id"])
    op.create_index("ix_call_responses_thread_id", "call_responses", ["thread_id"])
    op.create_index("ix_call_responses_visit_id", "call_responses", ["visit_id"])
    op.create_index("ix_call_responses_customer_id", "call_responses", ["customer_id"])
    op.create_index("ix_call_responses_is_test_fixture", "call_responses", ["is_test_fixture"])

    # 7. final_schedule (with partial unique index preventing double-booking)
    op.create_table(
        "final_schedule",
        sa.Column("schedule_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("technician_slot_id", sa.Integer(), nullable=False),
        sa.Column("visit_id", sa.String(length=64), nullable=True),
        sa.Column("waiting_list_id", sa.String(length=64), nullable=True),
        sa.Column("customer_id", sa.String(length=64), nullable=False),
        sa.Column("technician_id", sa.String(length=64), nullable=False),
        sa.Column("service_date", sa.Date(), nullable=False),
        sa.Column("slot_label", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("allocation_source", sa.String(length=32), nullable=False, server_default="initial_seed"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["technician_slot_id"], ["technician_slots.slot_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["visit_id"], ["visits.visit_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["waiting_list_id"], ["waiting_list.waiting_list_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["technician_id"], ["technicians.technician_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("schedule_id"),
        sa.CheckConstraint(
            "slot_label IN ('09:00-11:00', '11:00-13:00', '14:00-16:00', '16:00-18:00')",
            name="ck_final_schedule_slot_label",
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'rescheduled', 'allocated_from_waitlist', 'pending_followup', 'human_review', 'cancelled', 'released', 'superseded')",
            name="ck_final_schedule_status",
        ),
        sa.CheckConstraint(
            "allocation_source IN ('initial_seed', 'customer_confirmed', 'rescheduled', 'waitlist_accepted', 'manual_dispatch', 'human_review', 'test_fixture', 'campaign')",
            name="ck_final_schedule_allocation_source",
        ),
    )
    op.create_index("ix_final_schedule_technician_slot_id", "final_schedule", ["technician_slot_id"])
    op.create_index("ix_final_schedule_visit_id", "final_schedule", ["visit_id"])
    op.create_index("ix_final_schedule_waiting_list_id", "final_schedule", ["waiting_list_id"])
    op.create_index("ix_final_schedule_customer_id", "final_schedule", ["customer_id"])
    op.create_index("ix_final_schedule_technician_id", "final_schedule", ["technician_id"])
    op.create_index("ix_final_schedule_service_date", "final_schedule", ["service_date"])
    op.create_index("ix_final_schedule_status", "final_schedule", ["status"])
    op.create_index("ix_final_schedule_is_test_fixture", "final_schedule", ["is_test_fixture"])
    op.create_index(
        "ix_final_schedule_date_tech_status",
        "final_schedule",
        ["service_date", "technician_id", "status"],
    )
    op.create_index(
        "uq_final_schedule_active_slot",
        "final_schedule",
        ["technician_slot_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('confirmed', 'rescheduled', 'allocated_from_waitlist', 'pending_followup', 'human_review')"
        ),
    )

    # 8. human_review_cases
    op.create_table(
        "human_review_cases",
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("thread_id", sa.String(length=64), nullable=True),
        sa.Column("visit_id", sa.String(length=64), nullable=True),
        sa.Column("customer_id", sa.String(length=64), nullable=True),
        sa.Column("waiting_list_id", sa.String(length=64), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("urgency", sa.String(length=16), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("resolution_action", sa.String(length=32), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.String(length=120), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["visit_id"], ["visits.visit_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.customer_id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["waiting_list_id"], ["waiting_list.waiting_list_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("case_id"),
        sa.CheckConstraint(
            "urgency IN ('low', 'normal', 'high', 'critical')",
            name="ck_human_review_cases_urgency",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved', 'dismissed')",
            name="ck_human_review_cases_status",
        ),
    )
    op.create_index("ix_human_review_cases_session_id", "human_review_cases", ["session_id"])
    op.create_index("ix_human_review_cases_thread_id", "human_review_cases", ["thread_id"])
    op.create_index("ix_human_review_cases_visit_id", "human_review_cases", ["visit_id"])
    op.create_index("ix_human_review_cases_customer_id", "human_review_cases", ["customer_id"])
    op.create_index("ix_human_review_cases_reason_code", "human_review_cases", ["reason_code"])
    op.create_index("ix_human_review_cases_status", "human_review_cases", ["status"])
    op.create_index("ix_human_review_cases_is_test_fixture", "human_review_cases", ["is_test_fixture"])
    op.create_index("ix_human_review_status_urgency", "human_review_cases", ["status", "urgency"])

    # 9. scheduling_events (PG -> Mongo outbox)
    op.create_table(
        "scheduling_events",
        sa.Column("event_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_uuid", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("mongo_collection", sa.String(length=64), nullable=False),
        sa.Column("visit_id", sa.String(length=64), nullable=True),
        sa.Column("customer_id", sa.String(length=64), nullable=True),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("aggregate_type", sa.String(length=32), nullable=False, server_default="visit"),
        sa.Column("aggregate_id", sa.String(length=64), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("mongo_sync_status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_test_fixture", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("event_id"),
        sa.UniqueConstraint("event_uuid", name="uq_scheduling_events_event_uuid"),
        sa.CheckConstraint(
            "mongo_collection IN ('call_transcripts', 'extracted_details', 'agent_decision_logs')",
            name="ck_scheduling_events_mongo_collection",
        ),
        sa.CheckConstraint(
            "mongo_sync_status IN ('pending', 'synced', 'failed')",
            name="ck_scheduling_events_sync_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_scheduling_events_retry_non_negative"),
    )
    op.create_index("ix_scheduling_events_event_type", "scheduling_events", ["event_type"])
    op.create_index("ix_scheduling_events_visit_id", "scheduling_events", ["visit_id"])
    op.create_index("ix_scheduling_events_customer_id", "scheduling_events", ["customer_id"])
    op.create_index("ix_scheduling_events_session_id", "scheduling_events", ["session_id"])
    op.create_index("ix_scheduling_events_mongo_sync_status", "scheduling_events", ["mongo_sync_status"])
    op.create_index("ix_scheduling_events_is_test_fixture", "scheduling_events", ["is_test_fixture"])
    op.create_index(
        "ix_scheduling_events_pending_created",
        "scheduling_events",
        ["mongo_sync_status", "created_at"],
    )

    # 10. idempotency_records
    op.create_table(
        "idempotency_records",
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False, server_default="200"),
        sa.Column("response_body", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("idempotency_key"),
    )
    op.create_index("ix_idempotency_records_scope", "idempotency_records", ["scope"])


def downgrade() -> None:
    op.drop_table("idempotency_records")
    op.drop_table("scheduling_events")
    op.drop_table("human_review_cases")
    op.drop_table("final_schedule")
    op.drop_table("call_responses")
    op.drop_table("waiting_list")
    op.drop_table("visits")
    op.drop_table("technician_slots")
    op.drop_table("technicians")
    op.drop_table("customers")
