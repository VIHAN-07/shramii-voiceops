"""SQLAlchemy 2.x ORM models for Shramii VoiceOps (PostgreSQL).

Enforces DB-level integrity including:
- `btree_gist` ExcludeConstraint on `technician_slots(technician_id WITH =, slot_window WITH &&)`
- UniqueConstraint on `technician_slots(technician_id, service_date, slot_label)`
- Partial unique index `uq_final_schedule_active_slot` on `final_schedule(technician_slot_id)`
  for all active statuses (`confirmed`, `rescheduled`, `allocated_from_waitlist`,
  `pending_followup`, `human_review`).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint, JSONB, TSTZRANGE, Range
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.timezone import now_ist
from app.schemas.contracts import FIXED_TIME_SLOTS, SUPPORTED_APPLIANCES

ACTIVE_SCHEDULE_STATUSES: tuple[str, ...] = (
    "confirmed",
    "rescheduled",
    "allocated_from_waitlist",
    "pending_followup",
    "human_review",
)

ALL_SCHEDULE_STATUSES: tuple[str, ...] = (
    *ACTIVE_SCHEDULE_STATUSES,
    "cancelled",
    "released",
    "superseded",
)

VISIT_STATUSES: tuple[str, ...] = (
    "scheduled",
    "confirmed",
    "cancelled",
    "rescheduled",
    "reschedule_requested",
    "unconfirmed",
    "pending_followup",
    "human_review",
    "safety_escalated",
    "dnc_paused",
)

URGENCY_LEVELS: tuple[str, ...] = ("low", "normal", "high", "critical")
LANGUAGE_CODES: tuple[str, ...] = ("en", "hi", "hinglish")
CHANNEL_TYPES: tuple[str, ...] = ("dtmf", "text", "speech", "system", "no_answer")
SLOT_STATUSES: tuple[str, ...] = ("available", "booked", "held", "blocked")
WAITLIST_STATUSES: tuple[str, ...] = (
    "waiting",
    "offered",
    "accepted",
    "declined",
    "allocated",
    "expired",
    "cancelled",
)
ALLOCATION_SOURCES: tuple[str, ...] = (
    "initial_seed",
    "customer_confirmed",
    "rescheduled",
    "waitlist_accepted",
    "manual_dispatch",
    "human_review",
    "test_fixture",
    "campaign",
)
REVIEW_STATUSES: tuple[str, ...] = ("open", "in_progress", "resolved", "dismissed")
MONGO_COLLECTIONS: tuple[str, ...] = (
    "call_transcripts",
    "extracted_details",
    "agent_decision_logs",
)
OUTBOX_STATUSES: tuple[str, ...] = ("pending", "synced", "failed")


def _sql_in_list(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def make_slot_window(start_dt: datetime, end_dt: datetime) -> Range[datetime]:
    """Build a half-open PostgreSQL TSTZRANGE `[start_dt, end_dt)`."""
    return Range(start_dt, end_dt, bounds="[)")


class Base(DeclarativeBase):
    """Base class for all Shramii VoiceOps ORM models."""


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(
            f"preferred_language IN ({_sql_in_list(LANGUAGE_CODES)})",
            name="ck_customers_preferred_language",
        ),
    )

    customer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    landmark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    zone: Mapped[str] = mapped_column(String(64), nullable=False, default="Central")
    preferred_language: Mapped[str] = mapped_column(
        String(16), nullable=False, default="en"
    )
    do_not_call: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    dnc_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    dnc_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    visits: Mapped[list["Visit"]] = relationship(
        "Visit", back_populates="customer", passive_deletes=True
    )
    waiting_list_entries: Mapped[list["WaitingListEntry"]] = relationship(
        "WaitingListEntry", back_populates="customer", passive_deletes=True
    )


class Technician(Base):
    __tablename__ = "technicians"

    technician_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(32), nullable=False)
    skills: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    zone: Mapped[str] = mapped_column(String(64), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    slots: Mapped[list["TechnicianSlot"]] = relationship(
        "TechnicianSlot", back_populates="technician", passive_deletes=True
    )


class TechnicianSlot(Base):
    __tablename__ = "technician_slots"
    __table_args__ = (
        UniqueConstraint(
            "technician_id",
            "service_date",
            "slot_label",
            name="uq_technician_slots_tech_date_label",
        ),
        ExcludeConstraint(
            ("technician_id", "="),
            ("slot_window", "&&"),
            name="excl_technician_slots_no_overlap",
            using="gist",
        ),
        CheckConstraint(
            f"slot_label IN ({_sql_in_list(FIXED_TIME_SLOTS)})",
            name="ck_technician_slots_slot_label",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(SLOT_STATUSES)})",
            name="ck_technician_slots_status",
        ),
        CheckConstraint(
            "end_time > start_time",
            name="ck_technician_slots_valid_bounds",
        ),
        Index(
            "ix_technician_slots_date_label_status",
            "service_date",
            "slot_label",
            "status",
        ),
    )

    slot_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    technician_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("technicians.technician_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    slot_label: Mapped[str] = mapped_column(String(32), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    slot_window: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="available", index=True
    )
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    technician: Mapped["Technician"] = relationship(
        "Technician", back_populates="slots"
    )
    schedule_entries: Mapped[list["FinalSchedule"]] = relationship(
        "FinalSchedule", back_populates="slot"
    )


class Visit(Base):
    __tablename__ = "visits"
    __table_args__ = (
        CheckConstraint(
            f"appliance_type IN ({_sql_in_list(SUPPORTED_APPLIANCES)})",
            name="ck_visits_appliance_type",
        ),
        CheckConstraint(
            f"preferred_time_slot IS NULL OR preferred_time_slot IN ({_sql_in_list(FIXED_TIME_SLOTS)})",
            name="ck_visits_preferred_time_slot",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(VISIT_STATUSES)})",
            name="ck_visits_status",
        ),
        CheckConstraint(
            f"urgency IN ({_sql_in_list(URGENCY_LEVELS)})",
            name="ck_visits_urgency",
        ),
        CheckConstraint(
            "call_attempts >= 0",
            name="ck_visits_call_attempts_non_negative",
        ),
        Index("ix_visits_date_status", "scheduled_date", "status"),
    )

    visit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("customers.customer_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    technician_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("technicians.technician_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    technician_slot_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("technician_slots.slot_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    appliance_type: Mapped[str] = mapped_column(String(64), nullable=False)
    issue_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scheduled_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    preferred_time_slot: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_followup", index=True
    )
    urgency: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    call_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_call_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    demo_purpose: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    customer: Mapped["Customer"] = relationship("Customer", back_populates="visits")
    technician: Mapped["Technician | None"] = relationship("Technician")
    slot: Mapped["TechnicianSlot | None"] = relationship(
        "TechnicianSlot", foreign_keys=[technician_slot_id]
    )


class WaitingListEntry(Base):
    __tablename__ = "waiting_list"
    __table_args__ = (
        CheckConstraint(
            f"appliance_type IN ({_sql_in_list(SUPPORTED_APPLIANCES)})",
            name="ck_waiting_list_appliance_type",
        ),
        CheckConstraint(
            "priority >= 1",
            name="ck_waiting_list_priority_positive",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(WAITLIST_STATUSES)})",
            name="ck_waiting_list_status",
        ),
        Index("ix_waiting_list_status_priority", "status", "priority"),
    )

    waiting_list_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("customers.customer_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    appliance_type: Mapped[str] = mapped_column(String(64), nullable=False)
    issue_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_slots: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    preferred_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="waiting", index=True
    )
    offered_slot_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("technician_slots.slot_id", ondelete="SET NULL"),
        nullable=True,
    )
    offered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    response_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    allocated_visit_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("visits.visit_id", ondelete="SET NULL"),
        nullable=True,
    )
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    customer: Mapped["Customer"] = relationship(
        "Customer", back_populates="waiting_list_entries"
    )
    offered_slot: Mapped["TechnicianSlot | None"] = relationship(
        "TechnicianSlot", foreign_keys=[offered_slot_id]
    )
    allocated_visit: Mapped["Visit | None"] = relationship(
        "Visit", foreign_keys=[allocated_visit_id]
    )


class CallResponse(Base):
    __tablename__ = "call_responses"
    __table_args__ = (
        CheckConstraint(
            f"channel IN ({_sql_in_list(CHANNEL_TYPES)})",
            name="ck_call_responses_channel",
        ),
        CheckConstraint(
            f"language IN ({_sql_in_list(LANGUAGE_CODES)})",
            name="ck_call_responses_language",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_call_responses_retry_non_negative",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name="ck_call_responses_confidence_range",
        ),
    )

    response_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    visit_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("visits.visit_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("customers.customer_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    raw_input: Mapped[str | None] = mapped_column(Text, nullable=True)
    agent_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    detected_intent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confirmation_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    call_outcome: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extracted_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="mock")
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )

    visit: Mapped["Visit"] = relationship("Visit")
    customer: Mapped["Customer"] = relationship("Customer")


class FinalSchedule(Base):
    __tablename__ = "final_schedule"
    __table_args__ = (
        CheckConstraint(
            f"slot_label IN ({_sql_in_list(FIXED_TIME_SLOTS)})",
            name="ck_final_schedule_slot_label",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(ALL_SCHEDULE_STATUSES)})",
            name="ck_final_schedule_status",
        ),
        CheckConstraint(
            f"allocation_source IN ({_sql_in_list(ALLOCATION_SOURCES)})",
            name="ck_final_schedule_allocation_source",
        ),
        Index(
            "uq_final_schedule_active_slot",
            "technician_slot_id",
            unique=True,
            postgresql_where=text(
                f"status IN ({_sql_in_list(ACTIVE_SCHEDULE_STATUSES)})"
            ),
        ),
        Index(
            "ix_final_schedule_date_tech_status",
            "service_date",
            "technician_id",
            "status",
        ),
    )

    schedule_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    technician_slot_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("technician_slots.slot_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    visit_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("visits.visit_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    waiting_list_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("waiting_list.waiting_list_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    customer_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("customers.customer_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    technician_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("technicians.technician_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    slot_label: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    allocation_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="initial_seed"
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    slot: Mapped["TechnicianSlot"] = relationship(
        "TechnicianSlot", back_populates="schedule_entries"
    )
    visit: Mapped["Visit | None"] = relationship("Visit")
    waiting_list_entry: Mapped["WaitingListEntry | None"] = relationship(
        "WaitingListEntry"
    )
    customer: Mapped["Customer"] = relationship("Customer")
    technician: Mapped["Technician"] = relationship("Technician")


class HumanReviewCase(Base):
    __tablename__ = "human_review_cases"
    __table_args__ = (
        CheckConstraint(
            f"urgency IN ({_sql_in_list(URGENCY_LEVELS)})",
            name="ck_human_review_cases_urgency",
        ),
        CheckConstraint(
            f"status IN ({_sql_in_list(REVIEW_STATUSES)})",
            name="ck_human_review_cases_status",
        ),
        Index("ix_human_review_status_urgency", "status", "urgency"),
    )

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    visit_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("visits.visit_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    customer_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("customers.customer_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    waiting_list_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("waiting_list.waiting_list_id", ondelete="SET NULL"),
        nullable=True,
    )
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    urgency: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="open", index=True
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    resolution_action: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )

    visit: Mapped["Visit | None"] = relationship("Visit")
    customer: Mapped["Customer | None"] = relationship("Customer")


class SchedulingEvent(Base):
    """Transactional PG -> MongoDB outbox record for dual-database consistency."""

    __tablename__ = "scheduling_events"
    __table_args__ = (
        CheckConstraint(
            f"mongo_collection IN ({_sql_in_list(MONGO_COLLECTIONS)})",
            name="ck_scheduling_events_mongo_collection",
        ),
        CheckConstraint(
            f"mongo_sync_status IN ({_sql_in_list(OUTBOX_STATUSES)})",
            name="ck_scheduling_events_sync_status",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_scheduling_events_retry_non_negative",
        ),
        Index(
            "ix_scheduling_events_pending_created",
            "mongo_sync_status",
            "created_at",
        ),
    )

    event_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    event_uuid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    mongo_collection: Mapped[str] = mapped_column(String(64), nullable=False)
    visit_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    customer_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    aggregate_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="visit"
    )
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    mongo_sync_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", index=True
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_test_fixture: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        onupdate=now_ist,
        server_default=func.now(),
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"

    idempotency_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    response_body: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=now_ist,
        server_default=func.now(),
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
