"""Shared LangGraph state definition and immutable audit helpers for Shramii VoiceOps.

Why TypedDict with `total=False`?
- LangGraph merges each node's returned partial dict into the checkpointed state.
- Keeping plain overwrite fields (instead of implicit append reducers) makes
  multi-turn conversations and `Command(resume=...)` replays easy to trace and
  avoids duplicate transcript or node-event entries on resume.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from app.core.timezone import now_ist
from app.schemas.contracts import NodeExecutionEvent

InputChannel = Literal["dtmf", "text", "speech", "no_answer", "start"]
SessionStatus = Literal[
    "active",
    "awaiting_input",
    "interrupted_human_review",
    "completed",
    "ended",
    "error",
]


class VoiceOpsState(TypedDict, total=False):
    """Complete workflow state persisted in LangGraph checkpoints per `thread_id`."""

    # Identifiers & visit context
    session_id: str
    thread_id: str
    visit_id: str
    customer_id: str
    customer_name: str
    preferred_language: str
    appliance_type: str
    scheduled_date: str
    scheduled_slot: str | None
    technician_id: str | None
    technician_name: str | None
    is_test_fixture: bool

    # Customer preferences & booking status across turns
    do_not_call: bool
    prior_confirmation_status: str
    retry_count: int
    clarification_count: int

    # Current turn input
    input_channel: str
    input_value: str

    # Accumulated conversation & execution trace
    turns: list[dict[str, Any]]
    node_events: list[dict[str, Any]]

    # Agent outputs & routing flags
    calling_outcome: str | None
    route_next: str | None
    extracted_details: dict[str, Any] | None
    rag_result: dict[str, Any] | None
    decision_status: str | None
    decision_reason: str | None
    proposed_action: dict[str, Any] | None
    available_alternatives: list[dict[str, Any]]

    # Human-in-the-loop escalation & resolution
    escalation_required: bool
    escalation_reason_code: str | None
    escalation_reason: str | None
    human_review_case_id: str | None
    human_resolution: dict[str, Any] | None

    # Persistence & UI summary fields
    db_changes: dict[str, Any]
    latest_agent_message: str
    session_status: str

    # Runtime configuration, observability, and safety flags
    llm_mode: str
    inject_error: bool
    trace_id: str | None
    trace_url: str | None
    error: str | None
    idempotency_key: str | None
    persist_to_db: bool


def record_node_event(
    state: VoiceOpsState,
    node_name: str,
    agent_name: str,
    status: str,
    summary: str,
    route_taken: str | None = None,
    duration_ms: int = 0,
    error: str | None = None,
) -> dict[str, Any]:
    """Validate and build one JSON-safe NodeExecutionEvent dictionary.

    Does not mutate `state`; pair with `append_node_event` or list unpacking
    when returning a partial update from a LangGraph node.
    """
    _ = state  # Accepted for consistent helper signature across nodes/tests.
    event = NodeExecutionEvent(
        node_name=node_name,
        agent_name=agent_name,
        status=status,  # type: ignore[arg-type]
        route_taken=route_taken,
        summary=summary,
        duration_ms=max(0, int(duration_ms)),
        error=error,
        timestamp=now_ist(),
    )
    return event.model_dump(mode="json")


def append_node_event(
    state: VoiceOpsState,
    node_name: str,
    agent_name: str,
    status: str,
    summary: str,
    route_taken: str | None = None,
    duration_ms: int = 0,
    error: str | None = None,
) -> list[dict[str, Any]]:
    """Return a new `node_events` list with the new validated event appended."""
    existing = list(state.get("node_events") or [])
    existing.append(
        record_node_event(
            state,
            node_name=node_name,
            agent_name=agent_name,
            status=status,
            summary=summary,
            route_taken=route_taken,
            duration_ms=duration_ms,
            error=error,
        )
    )
    return existing


def append_turn(
    state: VoiceOpsState,
    role: str,
    text: str,
    channel: str = "text",
    language: str | None = None,
    **extra: Any,
) -> list[dict[str, Any]]:
    """Return a new `turns` list containing the appended conversation turn.

    Stores both `text` and `content` keys so the frontend transcript viewer and
    Worker 2's contradiction detector read the same turn format cleanly.
    """
    existing = list(state.get("turns") or [])
    turn: dict[str, Any] = {
        "turn_index": len(existing) + 1,
        "role": role,
        "channel": channel,
        "text": text,
        "content": text,
        "language": language or state.get("preferred_language") or "en",
        "timestamp": now_ist().isoformat(),
    }
    turn.update(extra)
    existing.append(turn)
    return existing


def build_initial_state(**overrides: Any) -> VoiceOpsState:
    """Create a baseline VoiceOpsState with safe defaults for tests or new calls."""
    base: VoiceOpsState = {
        "session_id": "",
        "thread_id": "",
        "visit_id": "",
        "customer_id": "",
        "customer_name": "Valued Customer",
        "preferred_language": "en",
        "appliance_type": "appliance",
        "scheduled_date": "",
        "scheduled_slot": None,
        "technician_id": None,
        "technician_name": None,
        "is_test_fixture": False,
        "do_not_call": False,
        "prior_confirmation_status": "scheduled",
        "retry_count": 0,
        "clarification_count": 0,
        "input_channel": "start",
        "input_value": "",
        "turns": [],
        "node_events": [],
        "calling_outcome": None,
        "route_next": None,
        "extracted_details": None,
        "rag_result": None,
        "decision_status": None,
        "decision_reason": None,
        "proposed_action": None,
        "available_alternatives": [],
        "escalation_required": False,
        "escalation_reason_code": None,
        "escalation_reason": None,
        "human_review_case_id": None,
        "human_resolution": None,
        "db_changes": {},
        "latest_agent_message": "",
        "session_status": "active",
        "llm_mode": "mock",
        "inject_error": False,
        "trace_id": None,
        "trace_url": None,
        "error": None,
        "idempotency_key": None,
        "persist_to_db": True,
    }
    base.update(overrides)  # type: ignore[typeddict-item]
    return base
