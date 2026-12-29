"""Complete LangGraph StateGraph workflow for Shramii VoiceOps.

Graph Flow:
    START -> load_context -> calling_agent
      calling_agent -> [detail_agent | rag_retrieval | decision_agent |
                        safety_escalation | human_review_interrupt |
                        persist_and_schedule | END (await)]
      detail_agent  -> [safety_escalation | rag_retrieval | clarification_node |
                        decision_agent | human_review_interrupt | persist_and_schedule]
      rag_retrieval -> [safety_escalation | human_review_interrupt | persist_and_schedule]
      clarification_node -> persist_and_schedule
      safety_escalation  -> human_review_interrupt
      decision_agent     -> [persist_and_schedule | human_review_interrupt | clarification_node]
      human_review_interrupt -> persist_and_schedule
      persist_and_schedule   -> END

Key Design Guarantees:
1. Human-in-the-loop pauses use real `langgraph.types.interrupt(...)` and resume
   with `Command(resume=resolution)` backed by `PostgresSaver` (fallback `MemorySaver`).
2. `HumanReviewCase` is persisted idempotently BEFORE `interrupt(...)` fires, so
   resuming never duplicates review cases or side effects.
3. All PostgreSQL schedule mutations run inside `persist_and_schedule` via
   `scheduling_service` (`SELECT ... FOR UPDATE`, partial unique index, idempotency).
4. MongoDB transcripts/extractions/decisions sync through the transactional PG outbox
   so partial MongoDB outages never roll back committed PostgreSQL bookings.
"""

from __future__ import annotations

import time
import uuid
from datetime import date
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.agents.calling_agent import calling_agent_node, route_after_calling
from app.agents.decision_agent import (
    REASON_AMBIGUOUS,
    REASON_COST_UNKNOWN,
    REASON_SAFETY,
    decision_agent_node,
    route_after_decision,
)
from app.agents.detail_agent import detail_agent_node, route_after_detail
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.observability import build_trace_url, get_langsmith_status
from app.core.timezone import now_ist, tomorrow_ist
from app.database.outbox import enqueue_outbox_event, flush_outbox_events
from app.database.postgres import SessionLocal
from app.graph.checkpointer import get_checkpointer
from app.graph.state import VoiceOpsState, append_node_event, append_turn
from app.rag.guardrails import (
    detect_safety_hazard,
    get_safety_advice,
    get_slot_clarification_question,
)
from app.rag.retriever import query_knowledge_base
from app.repositories import review_repo, visit_repo
from app.services import scheduling_service

logger = get_logger(__name__)

_VALID_HUMAN_ACTIONS = {"approve", "reject", "confirm", "cancel", "reschedule", "resolve"}

_ESCALATION_URGENCY_MAP = {
    "safety_hazard": "critical",
    "slot_conflict": "high",
    "llm_error": "high",
    "contradiction_unresolved": "high",
    "repair_cost_unknown": "normal",
    "rag_unsupported": "normal",
    "unresolved_ambiguity": "normal",
    "max_dtmf_retries": "normal",
}


# ---------------------------------------------------------------------------
# Small persistence helpers (outbox + safe Mongo flush + call_responses)
# ---------------------------------------------------------------------------


def _safe_flush_outbox(db: Any) -> dict[str, Any]:
    """Flush PG -> Mongo outbox without ever failing the committed PG transaction."""
    try:
        return flush_outbox_events(db, commit=True)
    except Exception as exc:
        logger.warning("Outbox flush deferred gracefully (Mongo unavailable?): %s", exc)
        return {
            "processed": 0,
            "synced": 0,
            "failed": 0,
            "mongo_available": False,
            "error": str(exc),
        }


def _enqueue_turn_audit_events(
    db: Any,
    state: VoiceOpsState,
    *,
    decision_status: str | None,
    decision_reason: str | None,
    extra_decision_payload: dict[str, Any] | None = None,
    include_decision_log: bool = False,
) -> list[str]:
    """Write transcript, extraction, and optional decision outbox rows inside caller's TX."""
    enqueued: list[str] = []
    session_id = state.get("session_id") or state.get("thread_id") or "unknown"
    visit_id = state.get("visit_id") or None
    customer_id = state.get("customer_id") or None
    is_fixture = bool(state.get("is_test_fixture", False))
    turns = list(state.get("turns") or [])
    turn_marker = f"{len(turns)}:{state.get('input_channel')}:{state.get('calling_outcome')}"

    # Deterministic UUIDv5 keys prevent duplicate Mongo docs on retries or replays.
    tx_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"shramii:transcript:{session_id}:{turn_marker}"))
    enqueue_outbox_event(
        db,
        event_type="call_transcript",
        mongo_collection="call_transcripts",
        event_uuid=tx_uuid,
        visit_id=visit_id,
        customer_id=customer_id,
        session_id=session_id,
        aggregate_type="session",
        aggregate_id=session_id,
        is_test_fixture=is_fixture,
        payload={
            "thread_id": state.get("thread_id"),
            "language": state.get("preferred_language") or "en",
            "channel": state.get("input_channel") or "text",
            "turns": turns,
            "latest_agent_message": state.get("latest_agent_message") or "",
            "session_status": state.get("session_status") or "active",
            "trace_id": state.get("trace_id"),
            "trace_url": state.get("trace_url"),
        },
    )
    enqueued.append("call_transcripts")

    extracted = state.get("extracted_details")
    if extracted:
        ext_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"shramii:extraction:{session_id}:{turn_marker}"))
        enqueue_outbox_event(
            db,
            event_type="extracted_details",
            mongo_collection="extracted_details",
            event_uuid=ext_uuid,
            visit_id=visit_id,
            customer_id=customer_id,
            session_id=session_id,
            aggregate_type="visit",
            aggregate_id=visit_id or session_id,
            is_test_fixture=is_fixture,
            payload={
                "thread_id": state.get("thread_id"),
                "intent": extracted.get("intent"),
                "confirmation_status": extracted.get("confirmation_status"),
                "safety_hazard_detected": bool(extracted.get("safety_hazard_detected")),
                "do_not_call": bool(extracted.get("do_not_call")),
                "contradiction_detected": bool(extracted.get("contradiction_detected")),
                "extracted_json": extracted,
                "llm_mode": state.get("llm_mode") or "mock",
                "trace_id": state.get("trace_id"),
            },
        )
        enqueued.append("extracted_details")

    if include_decision_log:
        dec_uuid = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"shramii:decision:{session_id}:{turn_marker}:{decision_status}:{state.get('human_review_case_id')}",
            )
        )
        payload: dict[str, Any] = {
            "thread_id": state.get("thread_id"),
            "confirmation_status": decision_status,
            "decision_reason": decision_reason,
            "calling_outcome": state.get("calling_outcome"),
            "escalated_to_human": bool(state.get("escalation_required")),
            "needs_human_attention": bool(state.get("escalation_required")),
            "reason_code": state.get("escalation_reason_code"),
            "human_review_case_id": state.get("human_review_case_id"),
            "error": state.get("error"),
            "rag_result": state.get("rag_result"),
            "trace_id": state.get("trace_id"),
            "trace_url": state.get("trace_url"),
        }
        if extra_decision_payload:
            payload.update(extra_decision_payload)
        enqueue_outbox_event(
            db,
            event_type="error" if state.get("error") else "agent_decision",
            mongo_collection="agent_decision_logs",
            event_uuid=dec_uuid,
            visit_id=visit_id,
            customer_id=customer_id,
            session_id=session_id,
            aggregate_type="visit",
            aggregate_id=visit_id or session_id,
            is_test_fixture=is_fixture,
            payload=payload,
        )
        enqueued.append("agent_decision_logs")

    return enqueued


def _record_call_response(
    db: Any,
    state: VoiceOpsState,
    *,
    confirmation_status: str | None,
    call_outcome: str | None,
    decision_reason: str | None,
) -> int | None:
    """Persist one turn audit row into PostgreSQL `call_responses`."""
    visit_id = state.get("visit_id")
    customer_id = state.get("customer_id")
    if not visit_id or not customer_id:
        return None
    channel = (state.get("input_channel") or "text").lower()
    if channel == "start":
        channel = "system"
    if channel not in {"dtmf", "text", "speech", "system", "no_answer"}:
        channel = "text"

    lang = (state.get("preferred_language") or "en").lower()
    if lang not in {"en", "hi", "hinglish"}:
        lang = "en"

    extracted = state.get("extracted_details") or {}
    row = visit_repo.create_call_response(
        db,
        session_id=state.get("session_id") or state.get("thread_id") or "unknown",
        thread_id=state.get("thread_id"),
        visit_id=visit_id,
        customer_id=customer_id,
        channel=channel,
        language=lang,
        raw_input=str(state.get("input_value") or ""),
        agent_message=str(state.get("latest_agent_message") or ""),
        detected_intent=extracted.get("intent"),
        confirmation_status=confirmation_status,
        call_outcome=call_outcome,
        retry_count=int(state.get("retry_count") or 0),
        confidence=extracted.get("confidence"),
        extracted_json=extracted or None,
        decision_reason=decision_reason,
        trace_id=state.get("trace_id"),
        llm_mode=str(state.get("llm_mode") or "mock"),
        is_test_fixture=bool(state.get("is_test_fixture", False)),
        flush=True,
    )
    return int(row.response_id)


def _apply_visit_detail_patch(db: Any, visit_id: str, extracted: dict[str, Any] | None) -> list[str]:
    """Save newly reported appliance problem or landmark onto the Visit row."""
    if not visit_id or not extracted:
        return []
    updates: dict[str, Any] = {}
    if extracted.get("appliance_problem"):
        updates["issue_description"] = str(extracted["appliance_problem"])[:1000]
    if extracted.get("landmark"):
        updates["landmark"] = str(extracted["landmark"])[:255]
    if not updates:
        return []
    visit = visit_repo.get_visit(db, visit_id)
    if visit is None:
        return []
    visit_repo.update_visit_fields(db, visit, **updates)
    return sorted(updates.keys())


# ---------------------------------------------------------------------------
# Graph nodes
# ---------------------------------------------------------------------------


def load_context_node(state: VoiceOpsState) -> dict[str, Any]:
    """Load fresh visit/customer/slot context from PostgreSQL and initialize defaults."""
    started = time.perf_counter()
    settings = get_settings()
    persist_to_db = bool(state.get("persist_to_db", True))
    visit_id = state.get("visit_id") or ""
    thread_id = state.get("thread_id") or state.get("session_id") or str(uuid.uuid4())
    session_id = state.get("session_id") or thread_id

    updates: dict[str, Any] = {
        "session_id": session_id,
        "thread_id": thread_id,
        "persist_to_db": persist_to_db,
        "retry_count": int(state.get("retry_count") or 0),
        "clarification_count": int(state.get("clarification_count") or 0),
        "turns": list(state.get("turns") or []),
        "node_events": list(state.get("node_events") or []),
        "available_alternatives": list(state.get("available_alternatives") or []),
        "db_changes": dict(state.get("db_changes") or {}),
        "llm_mode": str(state.get("llm_mode") or settings.effective_llm_mode),
        "scheduled_date": state.get("scheduled_date") or tomorrow_ist().isoformat(),
        "prior_confirmation_status": state.get("prior_confirmation_status") or "scheduled",
        "do_not_call": bool(state.get("do_not_call", False)),
        "escalation_required": False,
        "escalation_reason_code": None,
        "escalation_reason": None,
        "error": None,
        "route_next": None,
    }

    summary = f"Initialized state in mock/no-DB mode for visit '{visit_id or 'N/A'}'."
    if persist_to_db and visit_id:
        try:
            db = SessionLocal()
            try:
                visit = visit_repo.get_visit_with_relations(db, visit_id)
                if visit is not None:
                    cust = visit.customer
                    tech = visit.technician
                    slot = visit.slot
                    updates.update(
                        {
                            "customer_id": visit.customer_id,
                            "customer_name": cust.full_name if cust else updates.get("customer_name", "Customer"),
                            "appliance_type": visit.appliance_type,
                            "scheduled_date": visit.scheduled_date.isoformat(),
                            "scheduled_slot": slot.slot_label if slot else visit.preferred_time_slot,
                            "technician_id": visit.technician_id,
                            "technician_name": tech.full_name if tech else None,
                            "is_test_fixture": bool(visit.is_test_fixture),
                            "do_not_call": bool(cust.do_not_call) if cust else bool(state.get("do_not_call")),
                        }
                    )
                    # Honor explicit session language override; otherwise take customer preference.
                    if not state.get("preferred_language") and cust is not None:
                        updates["preferred_language"] = cust.preferred_language
                    # Keep in-flight `unconfirmed` state if already cleared inside this call;
                    # on initial start always reflect the database visit status.
                    if not state.get("turns") or state.get("input_channel") == "start":
                        updates["prior_confirmation_status"] = visit.status
                    summary = (
                        f"Loaded {visit.visit_id} ({updates.get('customer_name')}, "
                        f"{visit.appliance_type}, {updates.get('scheduled_slot')}, dnc={updates['do_not_call']})."
                    )
                else:
                    summary = f"Visit '{visit_id}' not found in DB; continuing with supplied state."
            finally:
                db.close()
        except Exception as exc:
            logger.warning("load_context could not reach DB for %s: %s", visit_id, exc)
            summary = f"DB unavailable in load_context ({type(exc).__name__}); continuing with supplied state."

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    updates["node_events"] = append_node_event(
        state,
        node_name="load_context",
        agent_name="Orchestrator",
        status="completed",
        route_taken="calling_agent",
        summary=summary,
        duration_ms=elapsed_ms,
    )
    return updates


def rag_retrieval_node(state: VoiceOpsState) -> dict[str, Any]:
    """Retrieve grounded FAQ / inspection fee policy from ChromaDB and enforce escalation."""
    started = time.perf_counter()
    query = str(state.get("input_value") or "").strip()
    lang = (state.get("preferred_language") or "en").lower()

    try:
        result = query_knowledge_base(
            query=query,
            language=lang,
            top_k=3,
            llm_mode=state.get("llm_mode") or None,
        )
        rag_dict = result.model_dump(mode="json")
    except Exception as exc:
        err_text = str(exc)
        reason = f"RAG knowledge lookup failed ({type(exc).__name__}); escalated to human specialist."
        fallback_msg = (
            "I could not verify that information right now due to a knowledge-base error. "
            "Your booking is unchanged, and I have escalated this question to a human specialist."
        )
        turns = append_turn(state, role="assistant", text=fallback_msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="rag_retrieval",
            agent_name="RAGAgent",
            status="error",
            route_taken="human_review_interrupt",
            summary=f"RAG retrieval failed ({type(exc).__name__}); escalating to human review.",
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=err_text,
        )
        return {
            "rag_result": None,
            "error": err_text,
            "escalation_required": True,
            "escalation_reason_code": "rag_error",
            "escalation_reason": reason,
            "decision_status": "human_review",
            "decision_reason": reason,
            "latest_agent_message": fallback_msg,
            "turns": turns,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    turns = append_turn(state, role="assistant", text=result.answer, channel="system", language=lang)
    safety_hit, _ = detect_safety_hazard(query)

    if safety_hit:
        events = append_node_event(
            state,
            node_name="rag_retrieval",
            agent_name="RAGAgent",
            status="completed",
            route_taken="safety_escalation",
            summary="Safety hazard detected inside RAG query; routing to emergency safety escalation.",
            duration_ms=elapsed_ms,
        )
        return {
            "rag_result": rag_dict,
            "latest_agent_message": result.answer,
            "turns": turns,
            "node_events": events,
            "escalation_required": True,
            "escalation_reason_code": "safety_hazard",
            "escalation_reason": REASON_SAFETY,
            "route_next": "safety_escalation",
        }

    if result.escalate_to_human:
        if result.grounding_status == "partial_fee_only_unknown_repair_cost":
            reason_code = "repair_cost_unknown"
            decision_reason = REASON_COST_UNKNOWN
        else:
            reason_code = "rag_unsupported"
            decision_reason = (
                result.escalation_reason
                or "Query outside verified FAQ scope; escalated to human specialist."
            )
        events = append_node_event(
            state,
            node_name="rag_retrieval",
            agent_name="RAGAgent",
            status="completed",
            route_taken="human_review_interrupt",
            summary=(
                f"RAG status={result.grounding_status}, top_score={result.top_score:.2f}; "
                f"escalating ({reason_code}) to human specialist."
            ),
            duration_ms=elapsed_ms,
        )
        return {
            "rag_result": rag_dict,
            "latest_agent_message": result.answer,
            "turns": turns,
            "decision_status": "human_review",
            "decision_reason": decision_reason,
            "escalation_required": True,
            "escalation_reason_code": reason_code,
            "escalation_reason": decision_reason,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # Grounded FAQ answer — keep booking untouched and let customer continue.
    follow_up = f"{result.answer} Would you like to confirm (1), cancel (2), or reschedule (3) your visit?"
    turns = append_turn(state, role="assistant", text=follow_up, channel="system", language=lang)
    decision_reason = f"Answered from grounded FAQ knowledge base (score={result.top_score:.2f})."
    events = append_node_event(
        state,
        node_name="rag_retrieval",
        agent_name="RAGAgent",
        status="completed",
        route_taken="persist_and_schedule",
        summary=f"Grounded FAQ answer retrieved (top_score={result.top_score:.2f}); no escalation needed.",
        duration_ms=elapsed_ms,
    )
    return {
        "rag_result": rag_dict,
        "latest_agent_message": follow_up,
        "turns": turns,
        "decision_status": state.get("prior_confirmation_status") or "scheduled",
        "decision_reason": decision_reason,
        "escalation_required": False,
        "session_status": "awaiting_input",
        "node_events": events,
        "route_next": "persist_and_schedule",
    }


def route_after_rag(state: VoiceOpsState) -> str:
    """Conditional edge selector after `rag_retrieval`."""
    route = state.get("route_next") or "persist_and_schedule"
    allowed = {"safety_escalation", "human_review_interrupt", "persist_and_schedule"}
    return route if route in allowed else "persist_and_schedule"


def clarification_node(state: VoiceOpsState) -> dict[str, Any]:
    """Ask a focused EN/HI/Hinglish clarification question and pause turn awaiting input."""
    started = time.perf_counter()
    lang = (state.get("preferred_language") or "en").lower()
    extracted = state.get("extracted_details") or {}
    calling_outcome = state.get("calling_outcome") or ""

    if extracted.get("contradiction_detected"):
        if lang == "hi":
            prompt = (
                "समझ गया — आपने पहले कन्फर्म किया था, इसलिए हमने कन्फर्मेशन हटाकर स्थिति 'unconfirmed' कर दी है। "
                "क्या आप कल की विज़िट रद्द (2) करना चाहते हैं या किसी स्पष्ट स्लॉट में रीशेड्यूल करना चाहते हैं: "
                "09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00?"
            )
        elif lang == "hinglish":
            prompt = (
                "Samajh gaya — aapne pehle confirm kiya tha, isliye humne booking status 'unconfirmed' kar diya hai. "
                "Kya aap visit cancel (2) karna chahte hain ya kisi exact slot mein reschedule: "
                "09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00?"
            )
        else:
            prompt = (
                "Got it — since you previously confirmed, we have cleared the confirmation and marked your visit "
                "unconfirmed. Would you like to cancel (2), or reschedule to an exact slot: "
                "09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00?"
            )
    elif calling_outcome == "dtmf_reschedule":
        slot_q = get_slot_clarification_question(lang)
        if lang == "hi":
            prompt = f"बिल्कुल, हम आपकी विज़िट रीशेड्यूल कर देंगे। {slot_q} कृपया कोई समस्या या लैंडमार्क भी बताएं।"
        elif lang == "hinglish":
            prompt = f"Bilkul, hum aapki visit reschedule kar denge. {slot_q} Koi problem ya landmark ho to woh bhi share karein."
        else:
            prompt = f"Sure, I can help reschedule your visit. {slot_q} You may also share your appliance issue or landmark."
    elif extracted.get("clarification_question"):
        prompt = str(extracted["clarification_question"])
    else:
        prompt = get_slot_clarification_question(lang)

    turns = append_turn(state, role="assistant", text=prompt, channel="system", language=lang)
    events = append_node_event(
        state,
        node_name="clarification_node",
        agent_name="CallingAgent",
        status="completed",
        route_taken="persist_and_schedule",
        summary=f"Issued focused '{lang}' clarification prompt; keeping session awaiting_input.",
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return {
        "latest_agent_message": prompt,
        "turns": turns,
        "node_events": events,
        "session_status": "awaiting_input",
        "route_next": "persist_and_schedule",
    }


def safety_escalation_node(state: VoiceOpsState) -> dict[str, Any]:
    """Emit mandatory non-DIY safety guidance and elevate urgency to critical."""
    started = time.perf_counter()
    lang = (state.get("preferred_language") or "en").lower()
    advice = get_safety_advice(lang)

    extracted = dict(state.get("extracted_details") or {})
    extracted["safety_hazard_detected"] = True
    extracted["urgency"] = "critical"
    extracted["confirmation_status"] = "safety_escalated"
    if not extracted.get("intent"):
        extracted["intent"] = "safety_emergency"

    turns = append_turn(state, role="assistant", text=advice, channel="system", language=lang)
    events = append_node_event(
        state,
        node_name="safety_escalation",
        agent_name="SafetyGuard",
        status="completed",
        route_taken="human_review_interrupt",
        summary="Issued non-DIY emergency safety advice; elevated urgency=critical for immediate HITL review.",
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return {
        "extracted_details": extracted,
        "escalation_required": True,
        "escalation_reason_code": "safety_hazard",
        "escalation_reason": REASON_SAFETY,
        "decision_status": "safety_escalated",
        "decision_reason": REASON_SAFETY,
        "latest_agent_message": advice,
        "turns": turns,
        "node_events": events,
        "route_next": "human_review_interrupt",
    }


def human_review_interrupt_node(state: VoiceOpsState) -> dict[str, Any]:
    """Persist a HumanReviewCase idempotently, then pause via `langgraph.types.interrupt()`.

    Important LangGraph behavior:
    When `Command(resume=resolution)` resumes this thread, LangGraph re-executes this
    node from the top and `interrupt(payload)` returns `resolution`. Checking for an
    existing open `HumanReviewCase` guarantees zero duplicate rows or side effects.
    """
    started = time.perf_counter()
    reason_code = str(state.get("escalation_reason_code") or "human_review")
    summary = str(
        state.get("escalation_reason")
        or state.get("decision_reason")
        or "Case escalated for human review."
    )
    urgency = _ESCALATION_URGENCY_MAP.get(reason_code, "normal")
    extracted = state.get("extracted_details") or {}
    if extracted.get("safety_hazard_detected") or reason_code == "safety_hazard":
        urgency = "critical"

    visit_id = state.get("visit_id") or ""
    customer_id = state.get("customer_id") or ""
    session_id = state.get("session_id") or state.get("thread_id") or "unknown"
    thread_id = state.get("thread_id") or session_id
    persist_to_db = bool(state.get("persist_to_db", True))
    is_fixture = bool(state.get("is_test_fixture", False))
    target_visit_status = "safety_escalated" if reason_code == "safety_hazard" else "human_review"

    case_id = state.get("human_review_case_id") or ""

    # Persist HumanReviewCase + visit hold BEFORE calling interrupt().
    if persist_to_db:
        try:
            db = SessionLocal()
            try:
                existing_case = None
                if case_id:
                    existing_case = review_repo.get_human_review_case(db, case_id)
                if existing_case is None and visit_id:
                    existing_case = review_repo.get_open_review_case_for_visit(
                        db, visit_id, reason_code=reason_code
                    )

                if existing_case is not None:
                    case_id = existing_case.case_id
                else:
                    case = review_repo.create_human_review_case(
                        db,
                        reason_code=reason_code,
                        summary=summary,
                        urgency=urgency,
                        session_id=session_id,
                        thread_id=thread_id,
                        visit_id=visit_id or None,
                        customer_id=customer_id or None,
                        payload_json={
                            "escalation_reason_code": reason_code,
                            "decision_reason": state.get("decision_reason") or summary,
                            "extracted_details": extracted or None,
                            "rag_result": state.get("rag_result"),
                            "available_alternatives": list(state.get("available_alternatives") or []),
                            "turns": list(state.get("turns") or []),
                            "latest_agent_message": state.get("latest_agent_message") or "",
                            "error": state.get("error"),
                            "trace_id": state.get("trace_id"),
                            "trace_url": state.get("trace_url"),
                        },
                        is_test_fixture=is_fixture,
                        flush=True,
                    )
                    case_id = case.case_id

                    if visit_id:
                        _apply_visit_detail_patch(db, visit_id, extracted)
                        scheduling_service.mark_visit_status(
                            db,
                            visit_id,
                            status=target_visit_status,
                            reason=state.get("decision_reason") or summary,
                            urgency=urgency,
                            last_call_outcome=target_visit_status,
                            reason_code=reason_code,
                            escalated_to_human=True,
                            idempotency_key=f"review_open:{session_id}:{reason_code}:{case_id}",
                            session_id=session_id,
                            commit=False,
                            flush_outbox=False,
                        )

                    _record_call_response(
                        db,
                        state,
                        confirmation_status=target_visit_status,
                        call_outcome=reason_code,
                        decision_reason=state.get("decision_reason") or summary,
                    )
                    _enqueue_turn_audit_events(
                        db,
                        {
                            **state,
                            "human_review_case_id": case_id,
                            "session_status": "interrupted_human_review",
                            "escalation_required": True,
                            "escalation_reason_code": reason_code,
                        },
                        decision_status=target_visit_status,
                        decision_reason=state.get("decision_reason") or summary,
                        include_decision_log=True,
                        extra_decision_payload={
                            "human_review_case_id": case_id,
                            "urgency": urgency,
                            "booking_preserved": True,
                        },
                    )
                    db.commit()
                    _safe_flush_outbox(db)
            finally:
                db.close()
        except Exception as exc:
            logger.warning("Failed to persist HumanReviewCase before interrupt: %s", exc)
            if not case_id:
                det_tag = uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"shramii:hr-local:{thread_id}:{session_id}:{reason_code}",
                ).hex[:6].upper()
                case_id = f"HR-LOCAL-{det_tag}"
    elif not case_id:
        det_tag = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"shramii:hr-mock:{thread_id}:{session_id}:{reason_code}",
        ).hex[:6].upper()
        case_id = f"HR-MOCK-{det_tag}"

    interrupt_payload: dict[str, Any] = {
        "case_id": case_id,
        "human_review_case_id": case_id,
        "session_id": session_id,
        "thread_id": thread_id,
        "visit_id": visit_id,
        "customer_id": customer_id,
        "reason_code": reason_code,
        "escalation_reason_code": reason_code,
        "escalation_reason": summary,
        "decision_status": target_visit_status,
        "decision_reason": state.get("decision_reason") or summary,
        "urgency": urgency,
        "latest_agent_message": state.get("latest_agent_message") or summary,
        "available_alternatives": list(state.get("available_alternatives") or []),
        "extracted_details": extracted or None,
        "rag_result": state.get("rag_result"),
        "session_status": "interrupted_human_review",
    }

    # Pause graph execution cleanly via LangGraph native interrupt().
    raw_resolution = interrupt(interrupt_payload)

    # ---- Execution continues here ONLY after Command(resume=resolution) ----
    if not isinstance(raw_resolution, dict):
        raise ValueError(f"Human review resolution must be a dict, got {type(raw_resolution).__name__}")

    action = str(raw_resolution.get("action") or "").strip().lower()
    if action not in _VALID_HUMAN_ACTIONS:
        raise ValueError(
            f"Invalid human review action {action!r}; expected one of {sorted(_VALID_HUMAN_ACTIONS)}"
        )

    normalized_resolution: dict[str, Any] = {
        "action": action,
        "preferred_slot": raw_resolution.get("preferred_slot"),
        "technician_slot_id": raw_resolution.get("technician_slot_id"),
        "notes": str(raw_resolution.get("notes") or "").strip(),
        "override_fields": dict(raw_resolution.get("override_fields") or {}),
        "resolved_by": str(raw_resolution.get("resolved_by") or "human_operator"),
        "resolved_at": now_ist().isoformat(),
    }
    idem_key = raw_resolution.get("idempotency_key") or f"review:{case_id}:{action}"

    events = append_node_event(
        state,
        node_name="human_review_interrupt",
        agent_name="HumanReview",
        status="completed",
        route_taken="persist_and_schedule",
        summary=(
            f"Human review case {case_id} resumed with action='{action}' "
            f"by {normalized_resolution['resolved_by']}."
        ),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return {
        "human_review_case_id": case_id,
        "human_resolution": normalized_resolution,
        "idempotency_key": idem_key,
        "escalation_required": True,
        "escalation_reason_code": reason_code,
        "decision_status": target_visit_status,
        "decision_reason": state.get("decision_reason") or summary,
        "session_status": "active",
        "node_events": events,
        "route_next": "persist_and_schedule",
    }


def _apply_human_resolution_db(db: Any, state: VoiceOpsState) -> dict[str, Any]:
    """Execute the operator's approved human-review action atomically and close the case."""
    resolution = dict(state.get("human_resolution") or {})
    action = str(resolution.get("action") or "resolve").lower()
    notes = str(resolution.get("notes") or "").strip()
    resolved_by = str(resolution.get("resolved_by") or "human_operator")
    case_id = state.get("human_review_case_id") or ""
    visit_id = state.get("visit_id") or ""
    session_id = state.get("session_id") or state.get("thread_id") or "unknown"
    reason_code = str(state.get("escalation_reason_code") or "")
    idem_key = state.get("idempotency_key") or f"review:{case_id}:{action}"
    preferred_slot = resolution.get("preferred_slot")
    tech_slot_id = resolution.get("technician_slot_id")
    override_fields = dict(resolution.get("override_fields") or {})

    # Prevent duplicate side effects if the same resume request is replayed.
    cached = scheduling_service.check_idempotency(db, idem_key)
    if cached is not None:
        return {
            "idempotent_replay": True,
            "decision_status": cached["body"].get("decision_status") or state.get("decision_status"),
            "decision_reason": cached["body"].get("decision_reason") or state.get("decision_reason"),
            "latest_agent_message": cached["body"].get("latest_agent_message") or state.get("latest_agent_message"),
            "db_changes": {"idempotent_replay": True, "case_id": case_id, "action": action},
        }

    op_result: dict[str, Any] = {"ok": True, "action": action}
    final_status = state.get("decision_status") or "human_review"
    final_reason = notes or f"Human reviewer '{resolved_by}' resolved case {case_id} ({action})."

    if visit_id:
        # Apply safe operator overrides first if supplied.
        visit = visit_repo.get_visit(db, visit_id)
        if visit is not None and override_fields:
            allowed_overrides = {
                k: v
                for k, v in override_fields.items()
                if k in {"issue_description", "landmark", "urgency", "preferred_time_slot"}
            }
            if allowed_overrides:
                visit_repo.update_visit_fields(db, visit, **allowed_overrides)

        if action == "confirm":
            op_result = scheduling_service.confirm_visit_slot(
                db,
                visit_id,
                reason=final_reason,
                idempotency_key=f"{idem_key}:op",
                session_id=session_id,
                commit=False,
                flush_outbox=False,
            )
            final_status = "confirmed" if op_result.get("ok") else "human_review"
        elif action == "cancel":
            op_result = scheduling_service.cancel_visit_and_release_slot(
                db,
                visit_id,
                reason=final_reason,
                idempotency_key=f"{idem_key}:op",
                session_id=session_id,
                commit=False,
                flush_outbox=False,
            )
            final_status = "cancelled" if op_result.get("ok") else "human_review"
        elif action == "reschedule" or (action == "approve" and (preferred_slot or tech_slot_id)):
            op_result = scheduling_service.reschedule_visit_slot(
                db,
                visit_id,
                target_slot_label=preferred_slot,
                target_slot_id=tech_slot_id,
                reason=final_reason,
                allocation_source="human_review",
                idempotency_key=f"{idem_key}:op",
                session_id=session_id,
                commit=False,
                flush_outbox=False,
            )
            final_status = "rescheduled" if op_result.get("ok") else "human_review"
            if not op_result.get("ok"):
                final_reason = str(op_result.get("message") or final_reason)
        elif action == "reject":
            preserved_status = "safety_escalated" if reason_code == "safety_hazard" else "pending_followup"
            op_result = scheduling_service.mark_visit_status(
                db,
                visit_id,
                status=preserved_status,
                reason=final_reason,
                last_call_outcome=f"review_{action}",
                reason_code=reason_code or "human_review",
                idempotency_key=f"{idem_key}:op",
                session_id=session_id,
                commit=False,
                flush_outbox=False,
            )
            final_status = preserved_status
        else:
            # 'approve' or 'resolve': preserve safety/DNC holds safely; otherwise mark pending_followup.
            if reason_code == "safety_hazard":
                preserved_status = "safety_escalated"
            elif state.get("do_not_call"):
                preserved_status = "dnc_paused"
            else:
                preserved_status = "pending_followup"
            op_result = scheduling_service.mark_visit_status(
                db,
                visit_id,
                status=preserved_status,
                reason=final_reason,
                dnc=bool(state.get("do_not_call")),
                last_call_outcome=f"review_{action}",
                reason_code=reason_code or "human_review",
                idempotency_key=f"{idem_key}:op",
                session_id=session_id,
                commit=False,
                flush_outbox=False,
            )
            final_status = preserved_status

    op_ok = bool(op_result.get("ok", True))
    op_status_code = int(op_result.get("status_code") or (200 if op_ok else 409))

    # Only close HumanReviewCase and cache idempotency when the operation actually succeeded
    # (never mark a conflicted 409 reschedule as resolved or poison future retries!).
    if op_ok:
        if case_id:
            case_obj = review_repo.get_human_review_case(db, case_id)
            if case_obj is not None:
                review_repo.resolve_human_review_case(
                    db,
                    case_obj,
                    resolution_action=action,
                    resolution_notes=notes or final_reason,
                    resolved_by=resolved_by,
                    status="dismissed" if action == "reject" else "resolved",
                    flush=True,
                )

        agent_msg = f"Human review case {case_id} resolved ({action}). {final_reason}"
        scheduling_service.store_idempotency(
            db,
            idem_key,
            "human_review_resolve",
            200,
            {
                "case_id": case_id,
                "action": action,
                "decision_status": final_status,
                "decision_reason": final_reason,
                "latest_agent_message": agent_msg,
            },
            commit=False,
        )
    else:
        agent_msg = f"Human review case {case_id} kept open ({action} blocked with {op_status_code}). {final_reason}"

    return {
        "decision_status": final_status,
        "decision_reason": final_reason,
        "latest_agent_message": agent_msg,
        "available_alternatives": list(op_result.get("alternatives") or state.get("available_alternatives") or []),
        "db_changes": {
            "postgres_action": f"human_review_{action}",
            "ok": op_ok,
            "status_code": op_status_code,
            "case_id": case_id,
            "visit_status": final_status,
            "eligible_waitlist": op_result.get("eligible_waitlist") or [],
        },
    }


def persist_and_schedule_node(state: VoiceOpsState) -> dict[str, Any]:
    """Single transactional persistence boundary for PostgreSQL + PG->Mongo outbox."""
    started = time.perf_counter()
    persist_to_db = bool(state.get("persist_to_db", True))
    visit_id = state.get("visit_id") or ""
    session_id = state.get("session_id") or state.get("thread_id") or "unknown"
    is_awaiting = state.get("session_status") == "awaiting_input"
    has_resolution = bool(state.get("human_resolution"))
    proposed = dict(state.get("proposed_action") or {})
    action_type = str(proposed.get("type") or "")
    extracted = state.get("extracted_details") or {}

    decision_status = state.get("decision_status") or state.get("prior_confirmation_status") or "scheduled"
    decision_reason = state.get("decision_reason") or ""
    latest_msg = state.get("latest_agent_message") or ""
    alternatives = list(state.get("available_alternatives") or [])
    new_prior_status = state.get("prior_confirmation_status") or decision_status
    final_session_status = "awaiting_input" if is_awaiting else "completed"
    db_changes: dict[str, Any] = {"persisted": False}

    # Pure smoke / diagram mode without database side effects.
    if not persist_to_db:
        if has_resolution:
            action = str((state.get("human_resolution") or {}).get("action") or "resolve")
            decision_status = (
                "confirmed"
                if action == "confirm"
                else ("cancelled" if action == "cancel" else ("rescheduled" if action == "reschedule" else decision_status))
            )
            final_session_status = "completed"
        elif decision_status in ("dnc_paused", "no_answer"):
            final_session_status = "ended"
        db_changes = {"persisted": False, "mode": "no_db_smoke", "proposed_action": action_type or None}
        events = append_node_event(
            state,
            node_name="persist_and_schedule",
            agent_name="PersistenceNode",
            status="skipped",
            route_taken="__end__",
            summary="persist_to_db=False; skipped database writes (smoke/diagram mode).",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        return {
            "decision_status": decision_status,
            "session_status": final_session_status,
            "db_changes": db_changes,
            "node_events": events,
        }

    # Full PostgreSQL transaction + idempotency + outbox MongoDB sync.
    try:
        db = SessionLocal()
        try:
            # Case A: Resumed after Human-in-the-Loop review.
            if has_resolution:
                resolved = _apply_human_resolution_db(db, state)
                decision_status = resolved["decision_status"]
                decision_reason = resolved["decision_reason"]
                latest_msg = resolved["latest_agent_message"]
                alternatives = list(resolved.get("available_alternatives") or alternatives)
                new_prior_status = decision_status
                db_changes = dict(resolved["db_changes"])
                db_changes["persisted"] = True
                final_session_status = "completed"

                turns = append_turn(
                    state,
                    role="assistant",
                    text=latest_msg,
                    channel="system",
                    language=state.get("preferred_language") or "en",
                )
                state_for_audit: VoiceOpsState = {
                    **state,
                    "turns": turns,
                    "decision_status": decision_status,
                    "decision_reason": decision_reason,
                    "latest_agent_message": latest_msg,
                    "session_status": final_session_status,
                }
                resp_id = _record_call_response(
                    db,
                    state_for_audit,
                    confirmation_status=decision_status,
                    call_outcome=f"human_review_{(state.get('human_resolution') or {}).get('action')}",
                    decision_reason=decision_reason,
                )
                db_changes["call_response_id"] = resp_id
                db_changes["mongo_outbox_collections"] = _enqueue_turn_audit_events(
                    db,
                    state_for_audit,
                    decision_status=decision_status,
                    decision_reason=decision_reason,
                    include_decision_log=True,
                    extra_decision_payload={"human_resolution": state.get("human_resolution")},
                )
                db.commit()
                outbox_res = _safe_flush_outbox(db)
                db_changes["outbox_flush"] = outbox_res
                events = append_node_event(
                    state,
                    node_name="persist_and_schedule",
                    agent_name="PersistenceNode",
                    status="completed",
                    route_taken="__end__",
                    summary=f"Applied human review resolution ({decision_status}); PG committed, Mongo synced={outbox_res.get('synced', 0)}.",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
                return {
                    "decision_status": decision_status,
                    "decision_reason": decision_reason,
                    "prior_confirmation_status": new_prior_status,
                    "latest_agent_message": latest_msg,
                    "available_alternatives": alternatives,
                    "turns": turns,
                    "session_status": final_session_status,
                    "db_changes": db_changes,
                    "node_events": events,
                }

            # Case B: Intermediate awaiting turn (invalid DTMF, clarification, contradiction override, grounded RAG).
            if is_awaiting:
                patched_fields = _apply_visit_detail_patch(db, visit_id, extracted)
                db_changes = {"persisted": True, "patched_fields": patched_fields}
                # Crucially persist contradiction override immediately so DB never stays 'confirmed'!
                if visit_id and extracted.get("contradiction_detected") and decision_status == "unconfirmed":
                    scheduling_service.mark_visit_status(
                        db,
                        visit_id,
                        status="unconfirmed",
                        reason=decision_reason or "Prior confirmation cleared due to contradictory response.",
                        last_call_outcome="contradiction_cleared",
                        reason_code="contradiction",
                        session_id=session_id,
                        commit=False,
                        flush_outbox=False,
                    )
                    db_changes["postgres_action"] = "override_to_unconfirmed"
                    new_prior_status = "unconfirmed"

                resp_id = _record_call_response(
                    db,
                    state,
                    confirmation_status=decision_status if extracted.get("contradiction_detected") else state.get("prior_confirmation_status"),
                    call_outcome=state.get("calling_outcome") or "awaiting_input",
                    decision_reason=decision_reason or "Awaiting further customer input.",
                )
                db_changes["call_response_id"] = resp_id
                should_log_decision = bool(
                    state.get("calling_outcome") == "invalid_dtmf"
                    or extracted.get("contradiction_detected")
                    or state.get("rag_result")
                )
                db_changes["mongo_outbox_collections"] = _enqueue_turn_audit_events(
                    db,
                    state,
                    decision_status=decision_status,
                    decision_reason=decision_reason,
                    include_decision_log=should_log_decision,
                )
                db.commit()
                outbox_res = _safe_flush_outbox(db)
                db_changes["outbox_flush"] = outbox_res
                events = append_node_event(
                    state,
                    node_name="persist_and_schedule",
                    agent_name="PersistenceNode",
                    status="completed",
                    route_taken="__end__",
                    summary=f"Persisted awaiting turn (outcome={state.get('calling_outcome')}, booking preserved).",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
                return {
                    "prior_confirmation_status": new_prior_status,
                    "session_status": "awaiting_input",
                    "db_changes": db_changes,
                    "node_events": events,
                }

            # Case C: Automated scheduling action (confirm / cancel / reschedule / DNC / no_answer).
            idem_key = (
                state.get("idempotency_key")
                or f"turn:{session_id}:{len(state.get('turns') or [])}:{action_type or decision_status}"
            )
            patched_fields = _apply_visit_detail_patch(db, visit_id, extracted)
            op_result: dict[str, Any] = {"ok": True}

            if visit_id and action_type == "confirm":
                op_result = scheduling_service.confirm_visit_slot(
                    db,
                    visit_id,
                    reason=decision_reason,
                    idempotency_key=idem_key,
                    session_id=session_id,
                    commit=False,
                    flush_outbox=False,
                )
                final_session_status = "completed"
            elif visit_id and action_type == "cancel":
                op_result = scheduling_service.cancel_visit_and_release_slot(
                    db,
                    visit_id,
                    reason=decision_reason,
                    idempotency_key=idem_key,
                    session_id=session_id,
                    commit=False,
                    flush_outbox=False,
                )
                final_session_status = "completed"
            elif visit_id and action_type == "reschedule":
                target_date_val = None
                if proposed.get("target_date"):
                    try:
                        target_date_val = date.fromisoformat(str(proposed["target_date"]))
                    except ValueError:
                        target_date_val = None
                op_result = scheduling_service.reschedule_visit_slot(
                    db,
                    visit_id,
                    target_slot_label=proposed.get("target_slot_label"),
                    target_slot_id=proposed.get("target_slot_id"),
                    target_date=target_date_val,
                    reason=decision_reason,
                    idempotency_key=idem_key,
                    session_id=session_id,
                    commit=False,
                    flush_outbox=False,
                )
                if not op_result.get("ok") and op_result.get("status_code") == 409:
                    # Race-condition double-booking caught cleanly by PG constraint/lock!
                    decision_status = "human_review"
                    decision_reason = "Requested slot unavailable; alternative offered and existing booking preserved."
                    alternatives = list(op_result.get("alternatives") or [])
                    latest_msg = str(op_result.get("message") or decision_reason)
                    review_repo.create_human_review_case(
                        db,
                        reason_code="slot_conflict",
                        summary=latest_msg,
                        urgency="high",
                        session_id=session_id,
                        thread_id=state.get("thread_id"),
                        visit_id=visit_id,
                        customer_id=state.get("customer_id"),
                        payload_json={"alternatives": alternatives},
                        is_test_fixture=bool(state.get("is_test_fixture", False)),
                    )
                final_session_status = "completed"
            elif visit_id and action_type == "mark_status":
                status_val = str(proposed.get("status") or decision_status)
                op_result = scheduling_service.mark_visit_status(
                    db,
                    visit_id,
                    status=status_val,
                    reason=decision_reason,
                    dnc=bool(proposed.get("dnc", False)),
                    dnc_reason=proposed.get("dnc_reason"),
                    last_call_outcome=proposed.get("last_call_outcome"),
                    increment_attempt=bool(proposed.get("increment_attempt", False)),
                    reason_code=proposed.get("reason_code"),
                    idempotency_key=idem_key,
                    session_id=session_id,
                    commit=False,
                    flush_outbox=False,
                )
                final_session_status = "ended" if status_val in ("dnc_paused",) else "completed"

            resp_id = _record_call_response(
                db,
                {**state, "decision_status": decision_status, "decision_reason": decision_reason, "latest_agent_message": latest_msg},
                confirmation_status=decision_status,
                call_outcome=state.get("calling_outcome") or action_type or decision_status,
                decision_reason=decision_reason,
            )
            outbox_colls = _enqueue_turn_audit_events(
                db,
                {**state, "decision_status": decision_status, "decision_reason": decision_reason, "session_status": final_session_status},
                decision_status=decision_status,
                decision_reason=decision_reason,
                include_decision_log=False,  # scheduling_service already enqueued the canonical decision outbox row!
            )
            db.commit()
            outbox_res = _safe_flush_outbox(db)
            db_changes = {
                "persisted": True,
                "postgres_action": action_type or decision_status,
                "ok": bool(op_result.get("ok", True)),
                "status_code": op_result.get("status_code", 200),
                "idempotent_replay": bool(op_result.get("idempotent_replay", False)),
                "patched_fields": patched_fields,
                "call_response_id": resp_id,
                "released_slot": op_result.get("released_slot"),
                "eligible_waitlist": op_result.get("eligible_waitlist") or proposed.get("eligible_waitlist") or [],
                "mongo_outbox_collections": outbox_colls,
                "outbox_flush": outbox_res,
            }
            slot_info = op_result.get("slot") or {}
            updated_slot = slot_info.get("slot_label") or state.get("scheduled_slot")
            updated_tech_id = slot_info.get("technician_id") or state.get("technician_id")
            updated_tech_name = slot_info.get("technician_name") or state.get("technician_name")

            events = append_node_event(
                state,
                node_name="persist_and_schedule",
                agent_name="PersistenceNode",
                status="completed",
                route_taken="__end__",
                summary=(
                    f"Committed '{action_type or decision_status}' (ok={db_changes['ok']}, "
                    f"mongo_synced={outbox_res.get('synced', 0)}, mongo_failed={outbox_res.get('failed', 0)})."
                ),
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            return {
                "decision_status": decision_status,
                "decision_reason": decision_reason,
                "prior_confirmation_status": decision_status if action_type in ("confirm", "cancel", "reschedule") else new_prior_status,
                "scheduled_slot": updated_slot,
                "technician_id": updated_tech_id,
                "technician_name": updated_tech_name,
                "latest_agent_message": latest_msg,
                "available_alternatives": alternatives,
                "session_status": final_session_status,
                "db_changes": db_changes,
                "node_events": events,
            }
        finally:
            db.close()
    except Exception as exc:
        logger.error("persist_and_schedule failed for visit '%s': %s", visit_id, exc)
        err_text = str(exc)
        events = append_node_event(
            state,
            node_name="persist_and_schedule",
            agent_name="PersistenceNode",
            status="error",
            route_taken="__end__",
            summary=f"Persistence error ({type(exc).__name__}); surfaced cleanly without silent data loss.",
            duration_ms=int((time.perf_counter() - started) * 1000),
            error=err_text,
        )
        return {
            "error": err_text,
            "session_status": "error",
            "db_changes": {"persisted": False, "error": err_text},
            "node_events": events,
        }


# ---------------------------------------------------------------------------
# Graph builder, compiler, topology & runtime execution helpers
# ---------------------------------------------------------------------------


def build_workflow_graph() -> StateGraph:
    """Construct the uncompiled Shramii VoiceOps LangGraph StateGraph."""
    graph = StateGraph(VoiceOpsState)

    graph.add_node("load_context", load_context_node)
    graph.add_node("calling_agent", calling_agent_node)
    graph.add_node("detail_agent", detail_agent_node)
    graph.add_node("rag_retrieval", rag_retrieval_node)
    graph.add_node("clarification_node", clarification_node)
    graph.add_node("safety_escalation", safety_escalation_node)
    graph.add_node("decision_agent", decision_agent_node)
    graph.add_node("human_review_interrupt", human_review_interrupt_node)
    graph.add_node("persist_and_schedule", persist_and_schedule_node)

    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "calling_agent")

    graph.add_conditional_edges(
        "calling_agent",
        route_after_calling,
        {
            "detail_agent": "detail_agent",
            "rag_retrieval": "rag_retrieval",
            "decision_agent": "decision_agent",
            "safety_escalation": "safety_escalation",
            "human_review_interrupt": "human_review_interrupt",
            "persist_and_schedule": "persist_and_schedule",
            "await": END,
        },
    )

    graph.add_conditional_edges(
        "detail_agent",
        route_after_detail,
        {
            "safety_escalation": "safety_escalation",
            "rag_retrieval": "rag_retrieval",
            "clarification_node": "clarification_node",
            "decision_agent": "decision_agent",
            "human_review_interrupt": "human_review_interrupt",
            "persist_and_schedule": "persist_and_schedule",
        },
    )

    graph.add_conditional_edges(
        "rag_retrieval",
        route_after_rag,
        {
            "safety_escalation": "safety_escalation",
            "human_review_interrupt": "human_review_interrupt",
            "persist_and_schedule": "persist_and_schedule",
        },
    )

    graph.add_edge("clarification_node", "persist_and_schedule")
    graph.add_edge("safety_escalation", "human_review_interrupt")

    graph.add_conditional_edges(
        "decision_agent",
        route_after_decision,
        {
            "persist_and_schedule": "persist_and_schedule",
            "human_review_interrupt": "human_review_interrupt",
            "clarification_node": "clarification_node",
        },
    )

    graph.add_edge("human_review_interrupt", "persist_and_schedule")
    graph.add_edge("persist_and_schedule", END)
    return graph


def compile_workflow(checkpointer: Any = None):
    """Compile the VoiceOps StateGraph with the supplied or configured checkpointer."""
    builder = build_workflow_graph()
    saver = checkpointer if checkpointer is not None else get_checkpointer()
    return builder.compile(checkpointer=saver)


def get_workflow_graph(checkpointer: Any = None):
    """Return the compiled LangGraph application (alias expected by scripts/services)."""
    return compile_workflow(checkpointer=checkpointer)


def get_graph_topology() -> dict[str, Any]:
    """Return `{nodes, edges, mermaid}` extracted from the real compiled LangGraph graph."""
    from langgraph.checkpoint.memory import MemorySaver

    from app.graph.diagram import get_topology_metadata

    compiled = compile_workflow(checkpointer=MemorySaver())
    return get_topology_metadata(compiled)


def _extract_interrupt_payload(raw_result: dict[str, Any]) -> dict[str, Any] | None:
    """Safely extract the first LangGraph interrupt payload across 0.2.x–1.1.x shapes."""
    interrupts = raw_result.get("__interrupt__")
    if not interrupts:
        return None
    first = interrupts[0]
    val = getattr(first, "value", None)
    if isinstance(val, dict):
        return dict(val)
    if isinstance(first, dict):
        return dict(first.get("value", first))
    return {"raw": str(first)}


def _build_run_config(
    thread_id: str,
    run_uuid: uuid.UUID,
    run_name: str,
    tags: list[str],
    metadata: dict[str, Any],
    config_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "configurable": {"thread_id": thread_id},
        "run_id": run_uuid,
        "run_name": run_name,
        "tags": tags,
        "metadata": metadata,
    }
    if config_extra:
        for k, v in config_extra.items():
            if k == "configurable" and isinstance(v, dict):
                cfg["configurable"] = {**cfg["configurable"], **v}
            elif k == "tags" and isinstance(v, list):
                cfg["tags"] = [*cfg["tags"], *v]
            elif k == "metadata" and isinstance(v, dict):
                cfg["metadata"] = {**cfg["metadata"], **v}
            else:
                cfg[k] = v
    return cfg


def _normalize_output_state(
    compiled: Any,
    cfg: dict[str, Any],
    raw_result: dict[str, Any],
    run_uuid: uuid.UUID,
    trace_url: str | None,
) -> dict[str, Any]:
    """Overlay LangGraph interrupt metadata so callers always see HITL status cleanly."""
    output = dict(raw_result) if isinstance(raw_result, dict) else {}
    output.pop("__interrupt__", None)

    payload = _extract_interrupt_payload(raw_result) if isinstance(raw_result, dict) else None
    if payload is not None:
        # Merge checkpointed snapshot values underneath interrupt payload fields.
        try:
            snapshot = compiled.get_state(cfg)
            if snapshot and isinstance(snapshot.values, dict):
                merged = dict(snapshot.values)
                merged.update(output)
                output = merged
        except Exception:
            pass

        output.update(
            {
                "interrupted": True,
                "interrupt_payload": payload,
                "session_status": "interrupted_human_review",
                "human_review_case_id": payload.get("case_id") or payload.get("human_review_case_id"),
                "escalation_required": True,
                "escalation_reason_code": payload.get("reason_code") or payload.get("escalation_reason_code"),
                "escalation_reason": payload.get("escalation_reason") or output.get("escalation_reason"),
                "decision_status": payload.get("decision_status") or "human_review",
                "decision_reason": payload.get("decision_reason") or output.get("decision_reason"),
                "latest_agent_message": payload.get("latest_agent_message") or output.get("latest_agent_message"),
            }
        )
        if payload.get("available_alternatives"):
            output["available_alternatives"] = list(payload["available_alternatives"])
    else:
        output["interrupted"] = False

    if not output.get("trace_id"):
        output["trace_id"] = str(run_uuid)
    if trace_url and not output.get("trace_url"):
        output["trace_url"] = trace_url
    elif not output.get("trace_url"):
        output["trace_url"] = None

    return output


def run_voiceops_turn(
    input_state: dict[str, Any],
    thread_id: str,
    checkpointer: Any = None,
    config_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one VoiceOps LangGraph turn for `thread_id` and return normalized state."""
    compiled = compile_workflow(checkpointer=checkpointer)
    run_uuid = uuid.uuid4()
    langsmith_enabled = bool(get_langsmith_status().get("enabled"))
    trace_url = build_trace_url(str(run_uuid)) if langsmith_enabled else None

    turn_payload = dict(input_state or {})
    turn_payload.setdefault("thread_id", thread_id)
    turn_payload.setdefault("trace_id", str(run_uuid))
    if trace_url:
        turn_payload.setdefault("trace_url", trace_url)
    # Reset per-turn transient flags so stale resumes/faults never bleed into a new turn.
    turn_payload.setdefault("human_resolution", None)
    turn_payload.setdefault("proposed_action", None)
    turn_payload.setdefault("inject_error", False)

    cfg = _build_run_config(
        thread_id=thread_id,
        run_uuid=run_uuid,
        run_name="shramii_voiceops_turn",
        tags=[
            "shramii-voiceops",
            f"channel:{turn_payload.get('input_channel', 'unknown')}",
            f"mode:{turn_payload.get('llm_mode', get_settings().effective_llm_mode)}",
        ],
        metadata={
            "thread_id": thread_id,
            "visit_id": turn_payload.get("visit_id"),
            "session_id": turn_payload.get("session_id"),
            "is_test_fixture": bool(turn_payload.get("is_test_fixture", False)),
            "inject_error": bool(turn_payload.get("inject_error", False)),
        },
        config_extra=config_extra,
    )

    raw_result = compiled.invoke(turn_payload, config=cfg)
    return _normalize_output_state(compiled, cfg, raw_result, run_uuid, trace_url)


def resume_human_review(
    thread_id: str,
    resolution: dict[str, Any],
    checkpointer: Any = None,
    config_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resume an interrupted LangGraph thread using `Command(resume=resolution)`."""
    # Validate resolution BEFORE invoking Command(resume=...) so invalid input
    # never queues into and poisons the LangGraph checkpointed thread.
    if not isinstance(resolution, dict):
        raise ValueError(f"Human review resolution must be a dict, got {type(resolution).__name__}")
    action = str(resolution.get("action") or "").strip().lower()
    if action not in _VALID_HUMAN_ACTIONS:
        raise ValueError(
            f"Invalid human review action {action!r}; expected one of {sorted(_VALID_HUMAN_ACTIONS)}"
        )

    compiled = compile_workflow(checkpointer=checkpointer)
    run_uuid = uuid.uuid4()
    langsmith_enabled = bool(get_langsmith_status().get("enabled"))
    trace_url = build_trace_url(str(run_uuid)) if langsmith_enabled else None

    cfg = _build_run_config(
        thread_id=thread_id,
        run_uuid=run_uuid,
        run_name="shramii_voiceops_human_resume",
        tags=["shramii-voiceops", "human-review", "resume"],
        metadata={
            "thread_id": thread_id,
            "resolution_action": (resolution or {}).get("action"),
            "resolved_by": (resolution or {}).get("resolved_by", "human_operator"),
        },
        config_extra=config_extra,
    )

    raw_result = compiled.invoke(Command(resume=resolution), config=cfg)
    return _normalize_output_state(compiled, cfg, raw_result, run_uuid, trace_url)


def get_thread_state(thread_id: str, checkpointer: Any = None) -> dict[str, Any] | None:
    """Inspect the latest checkpointed state (including any pending interrupt) for `thread_id`."""
    compiled = compile_workflow(checkpointer=checkpointer)
    cfg = {"configurable": {"thread_id": thread_id}}
    try:
        snapshot = compiled.get_state(cfg)
    except Exception as exc:
        logger.warning("Failed to read thread state for '%s': %s", thread_id, exc)
        return None

    if snapshot is None:
        return None
    values = dict(snapshot.values or {}) if isinstance(snapshot.values, dict) else {}
    if not values and not getattr(snapshot, "tasks", None):
        return None

    pending_payload: dict[str, Any] | None = None
    for task in getattr(snapshot, "tasks", None) or []:
        task_interrupts = getattr(task, "interrupts", None) or []
        if task_interrupts:
            val = getattr(task_interrupts[0], "value", None)
            if isinstance(val, dict):
                pending_payload = dict(val)
                break

    if pending_payload is not None:
        values.update(
            {
                "interrupted": True,
                "interrupt_payload": pending_payload,
                "session_status": "interrupted_human_review",
                "human_review_case_id": pending_payload.get("case_id") or pending_payload.get("human_review_case_id"),
                "escalation_required": True,
                "escalation_reason_code": pending_payload.get("reason_code"),
                "decision_status": pending_payload.get("decision_status") or "human_review",
                "decision_reason": pending_payload.get("decision_reason") or values.get("decision_reason"),
                "latest_agent_message": pending_payload.get("latest_agent_message") or values.get("latest_agent_message"),
            }
        )
    else:
        values.setdefault("interrupted", False)

    return values
