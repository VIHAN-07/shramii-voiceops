"""Shared Pydantic contracts for Shramii VoiceOps.

Single source of truth imported by LangGraph agents, RAG extractor,
FastAPI routes, services, repositories, tests, and JSONL validator.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FIXED_TIME_SLOTS: tuple[str, ...] = (
    "09:00-11:00",
    "11:00-13:00",
    "14:00-16:00",
    "16:00-18:00",
)

SUPPORTED_APPLIANCES: tuple[str, ...] = (
    "washing_machine",
    "refrigerator",
    "ac",
    "microwave",
    "geyser",
    "ro_purifier",
)


class IntentType(str, Enum):
    CONFIRM = "confirm"
    CANCEL = "cancel"
    RESCHEDULE = "reschedule"
    ASK_QUESTION = "ask_question"
    SAFETY_EMERGENCY = "safety_emergency"
    DO_NOT_CALL = "do_not_call"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"


class ConfirmationStatus(str, Enum):
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    UNCONFIRMED = "unconfirmed"
    PENDING_FOLLOWUP = "pending_followup"
    HUMAN_REVIEW = "human_review"
    SAFETY_ESCALATED = "safety_escalated"
    DNC_PAUSED = "dnc_paused"


class UrgencyLevel(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class LanguageCode(str, Enum):
    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"


class ChannelType(str, Enum):
    DTMF = "dtmf"
    TEXT = "text"
    SPEECH = "speech"
    SYSTEM = "system"
    NO_ANSWER = "no_answer"


class DetailExtraction(BaseModel):
    """Structured output schema produced by the Detail Agent and LangChain extractor.

    Unknown facts MUST be null — never hallucinated.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_id: str | None = Field(default=None, description="Fictional customer identifier, e.g. CUST-001")
    visit_id: str | None = Field(default=None, description="Fictional visit identifier, e.g. VIS-001")
    intent: IntentType = Field(default=IntentType.UNKNOWN, description="Primary detected customer intent")
    confirmation_status: ConfirmationStatus = Field(
        default=ConfirmationStatus.UNCONFIRMED,
        description="Proposed confirmation status after interpreting the utterance",
    )
    appliance_type: str | None = Field(
        default=None,
        description="One of washing_machine, refrigerator, ac, microwave, geyser, ro_purifier, or null",
    )
    appliance_problem: str | None = Field(
        default=None,
        description="Reported malfunction or symptom; null if not stated",
    )
    landmark: str | None = Field(
        default=None,
        description="Address landmark for technician navigation; null if not stated",
    )
    preferred_date: str | None = Field(
        default=None,
        description="ISO date YYYY-MM-DD when explicit or resolved relative to IST tomorrow; else null",
    )
    preferred_time_slot: str | None = Field(
        default=None,
        description="Exact slot label from 09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00; else null",
    )
    urgency: UrgencyLevel = Field(default=UrgencyLevel.NORMAL)
    language: LanguageCode = Field(default=LanguageCode.EN)
    clarification_required: bool = Field(default=False)
    clarification_question: str | None = Field(default=None)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    do_not_call: bool = Field(default=False)
    safety_hazard_detected: bool = Field(default=False)
    contradiction_detected: bool = Field(default=False)
    explicit_facts: list[str] = Field(
        default_factory=list,
        description="Facts explicitly stated by the customer",
    )
    inferred_fields: list[str] = Field(
        default_factory=list,
        description="Field names inferred rather than stated verbatim",
    )
    additional_notes: str | None = Field(default=None)

    @field_validator("preferred_time_slot")
    @classmethod
    def validate_slot(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if value not in FIXED_TIME_SLOTS:
            raise ValueError(f"preferred_time_slot must be one of {FIXED_TIME_SLOTS} or null, got {value!r}")
        return value

    @field_validator("appliance_type")
    @classmethod
    def validate_appliance(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        normalized = value.lower().strip().replace(" ", "_").replace("-", "_")
        aliases = {
            "fridge": "refrigerator",
            "air_conditioner": "ac",
            "water_heater": "geyser",
            "water_purifier": "ro_purifier",
            "ro": "ro_purifier",
            "oven": "microwave",
            "washer": "washing_machine",
        }
        normalized = aliases.get(normalized, normalized)
        if normalized not in SUPPORTED_APPLIANCES:
            return None
        return normalized

    @field_validator("preferred_date")
    @classmethod
    def validate_date(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        date.fromisoformat(value)
        return value


class RAGSource(BaseModel):
    doc_id: str
    title: str
    category: str
    excerpt: str
    score: float = Field(description="Similarity score normalized 0.0 (unrelated) to 1.0 (exact match)")
    score_interpretation: str = Field(
        default="Cosine similarity converted from Chroma distance (1 - distance), higher is better."
    )
    language: str = "en"


class RAGQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    language: LanguageCode = LanguageCode.EN
    top_k: int = Field(default=3, ge=1, le=8)


class RAGQueryResult(BaseModel):
    query: str
    answer: str
    sources: list[RAGSource] = Field(default_factory=list)
    top_score: float = 0.0
    grounded: bool = False
    grounding_status: Literal["grounded", "partial_fee_only_unknown_repair_cost", "unsupported"] = "unsupported"
    escalate_to_human: bool = False
    escalation_reason: str | None = None
    model_used: str = "mock"
    embedding_backend: str = "unknown"
    embedding_model: str = "unknown"
    fallback_active: bool = False


class NodeExecutionEvent(BaseModel):
    node_name: str
    agent_name: str
    status: Literal["started", "completed", "interrupted", "error", "skipped"]
    route_taken: str | None = None
    summary: str
    duration_ms: int = 0
    error: str | None = None
    timestamp: datetime


class StartCallRequest(BaseModel):
    visit_id: str
    language: LanguageCode = LanguageCode.EN
    is_test_fixture: bool = False


class CallInputRequest(BaseModel):
    channel: Literal["dtmf", "text", "speech"]
    value: str = Field(min_length=1, max_length=2000)
    language: LanguageCode | None = None
    idempotency_key: str | None = None


class CallSessionResponse(BaseModel):
    session_id: str
    thread_id: str
    visit_id: str
    customer_id: str
    customer_name: str
    appliance_type: str
    scheduled_date: str
    scheduled_slot: str | None = None
    technician_name: str | None = None
    language: LanguageCode
    status: Literal["active", "awaiting_input", "interrupted_human_review", "completed", "ended", "error"]
    call_outcome: str | None = None
    confirmation_status: str
    do_not_call: bool = False
    retry_count: int = 0
    clarification_count: int = 0
    latest_agent_message: str
    extracted_details: dict[str, Any] | None = None
    decision_reason: str | None = None
    rag_result: dict[str, Any] | None = None
    human_review_case_id: str | None = None
    available_alternatives: list[dict[str, Any]] = Field(default_factory=list)
    trace_id: str | None = None
    trace_url: str | None = None
    llm_mode: str = "gemini"
    is_simulation: bool = True
    turns: list[dict[str, Any]] = Field(default_factory=list)
    node_events: list[dict[str, Any]] = Field(default_factory=list)


class ScheduleAssignRequest(BaseModel):
    visit_id: str | None = None
    waiting_list_id: str | None = None
    technician_slot_id: int
    reason: str = Field(default="Manual dispatcher adjustment", max_length=500)
    idempotency_key: str | None = None


class WaitlistOfferRequest(BaseModel):
    technician_slot_id: int
    reason: str | None = None


class WaitlistRespondRequest(BaseModel):
    accepted: bool
    response_note: str | None = None
    idempotency_key: str | None = None


class HumanReviewResolveRequest(BaseModel):
    action: Literal["approve", "reject", "confirm", "cancel", "reschedule", "resolve"]
    preferred_slot: str | None = None
    technician_slot_id: int | None = None
    notes: str = Field(default="", max_length=1000)
    override_fields: dict[str, Any] = Field(default_factory=dict)
    resolved_by: str = Field(default="human_operator", max_length=120)
    idempotency_key: str | None = None


class CampaignRequest(BaseModel):
    scenario: Literal["realistic_mix", "confirm_all_eligible", "dry_run"] = "realistic_mix"
    include_previously_unconfirmed: bool = False


class DemoResetRequest(BaseModel):
    confirm: str


class APIErrorResponse(BaseModel):
    error: str
    detail: str
    code: str
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
