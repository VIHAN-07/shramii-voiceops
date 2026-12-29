"""Detail Agent — extracts validated multilingual JSON (`DetailExtraction`) from customer input.

Uses Worker 2's `app.rag.extractor.extract_customer_details(...)`, which executes either
genuine Gemini LangChain structured output OR the deterministic local adapter followed
by identical Python safety/policy/contradiction/slot guardrails.
"""

from __future__ import annotations

import re
import time
from typing import Any

from app.core.config import get_settings
from app.core.timezone import tomorrow_ist
from app.graph.state import VoiceOpsState, append_node_event, append_turn
from app.rag.extractor import extract_customer_details
from app.rag.guardrails import detect_repair_cost_question
from app.schemas.contracts import ConfirmationStatus, IntentType, UrgencyLevel


_EXPLICIT_CANCEL_RE = re.compile(
    r"^\s*2\s*$|\b(cancel(\s+it|\s+my\s+visit|\s+tomorrow)?|cancel\s+kar(\s+do|\s+dena|\s+dijiye)?|"
    r"radd(\s+kar\s+do)?|don'?t\s+come|do\s+not\s+come|mat\s+aana)\b|रद्द|कैंसल|मत\s*आना",
    re.IGNORECASE,
)


def _llm_error_message(language: str, error_type: str) -> str:
    lang = (language or "en").lower()
    if lang == "hi":
        return (
            "तकनीकी त्रुटि के कारण आपका संदेश स्वचालित रूप से प्रोसेस नहीं हो सका। "
            "आपकी बुकिंग सुरक्षित है और यह केस ह्यूमन रिव्यू के लिए भेज दिया गया है।"
        )
    if lang == "hinglish":
        return (
            "Technical error ki wajah se aapka message automatically process nahi ho saka. "
            "Aapki booking safe hai aur ye case human review ke liye escalate kar diya gaya hai."
        )
    return (
        f"We hit a temporary processing issue ({error_type}) while reading your message. "
        "Your existing visit has NOT been altered, and this case has been escalated to a human reviewer."
    )


def _ambiguity_escalation_message(language: str) -> str:
    lang = (language or "en").lower()
    if lang == "hi":
        return (
            "हम अभी भी आपका स्पष्ट समय स्लॉट निश्चित नहीं कर पाए। आपकी मौजूदा बुकिंग सुरक्षित रखी गई है "
            "और यह केस सटीक समय तय करने के लिए ह्यूमन रिव्यूअर को भेज दिया गया है।"
        )
    if lang == "hinglish":
        return (
            "Hum abhi bhi exact 2-hour time slot confirm nahi kar paaye. Aapki existing booking safe hai "
            "aur isse human reviewer ko escalate kar diya gaya hai."
        )
    return (
        "We could not resolve an exact two-hour time slot after multiple clarifications. "
        "Your existing booking has been preserved, and a human reviewer will follow up to finalize timing."
    )


def detail_agent_node(state: VoiceOpsState) -> dict[str, Any]:
    """Run structured detail extraction and apply routing policy decisions."""
    started = time.perf_counter()
    settings = get_settings()
    channel = (state.get("input_channel") or "text").strip().lower()
    utterance = str(state.get("input_value") or "").strip()
    calling_outcome = state.get("calling_outcome") or ""
    lang = (state.get("preferred_language") or "en").lower()
    prior_status = state.get("prior_confirmation_status") or "scheduled"
    clarification_count = int(state.get("clarification_count") or 0)
    max_clarifications = max(1, int(settings.max_clarification_retries))
    tomorrow_date = state.get("scheduled_date") or tomorrow_ist().isoformat()

    # Pass prior turns excluding any duplicate trailing prompt if needed.
    turns_history = list(state.get("turns") or [])

    extraction, meta = extract_customer_details(
        utterance=utterance,
        customer_id=state.get("customer_id") or None,
        visit_id=state.get("visit_id") or None,
        language=lang,
        prior_status=prior_status,
        conversation_history=turns_history,
        tomorrow_date=tomorrow_date,
        llm_mode=state.get("llm_mode") or None,
        inject_error=bool(state.get("inject_error", False)),
    )

    def _elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    extracted_dict = extraction.model_dump(mode="json")
    resolved_lang = extraction.language.value

    # Attach LangSmith trace URL from extractor only when state lacks one.
    trace_updates: dict[str, Any] = {}
    if not state.get("trace_url") and meta.get("trace_url"):
        trace_updates["trace_url"] = meta["trace_url"]
    if not state.get("trace_id") and meta.get("trace_run_id"):
        trace_updates["trace_id"] = meta["trace_run_id"]

    # 1. LLM / structured-output fault -> honest error capture + HITL escalation.
    if not meta.get("ok", True):
        err_type = str(meta.get("error_type") or "LLMError")
        err_text = str(meta.get("error") or "Structured extraction failed")
        reason = f"Structured extraction failed ({err_type}); escalated to human review."
        msg = _llm_error_message(resolved_lang, err_type)
        turns = append_turn(state, role="assistant", text=msg, channel="system", language=resolved_lang)
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="error",
            route_taken="human_review_interrupt",
            summary=f"Extraction fault ({err_type}); escalating to human review without modifying visit.",
            duration_ms=_elapsed(),
            error=err_text,
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "extracted_details": extracted_dict,
            "error": err_text,
            "escalation_required": True,
            "escalation_reason_code": "llm_error",
            "escalation_reason": reason,
            "decision_status": "human_review",
            "decision_reason": reason,
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # 2. Safety hazard -> ALWAYS immediate emergency escalation (urgency=critical).
    if extraction.safety_hazard_detected:
        extracted_dict["urgency"] = UrgencyLevel.CRITICAL.value
        reason = "Potential safety/electrical hazard detected; escalated for immediate human review."
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="completed",
            route_taken="safety_escalation",
            summary="Safety hazard detected in extracted details; urgency elevated to critical.",
            duration_ms=_elapsed(),
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "extracted_details": extracted_dict,
            "escalation_required": True,
            "escalation_reason_code": "safety_hazard",
            "escalation_reason": reason,
            "node_events": events,
            "route_next": "safety_escalation",
        }

    # 3. Do-Not-Call opt-out -> pause automated outreach, preserve booking!
    if extraction.do_not_call:
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="completed",
            route_taken="decision_agent",
            summary="Do-not-call intent extracted; routing to Decision Agent to pause outreach and preserve visit.",
            duration_ms=_elapsed(),
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "extracted_details": extracted_dict,
            "do_not_call": True,
            "node_events": events,
            "route_next": "decision_agent",
        }

    # 4. Contradiction after prior confirmation -> IMMEDIATELY clear confirmation!
    #    Never let a contradictory conversation remain marked `confirmed`.
    if extraction.contradiction_detected:
        # Only bypass clarification if the customer EXPLICITLY stated cancel wording
        # (so e.g. "Actually I won't be home" with LLM-inferred intent='cancel' still
        # overrides to 'unconfirmed' and asks cancel vs reschedule!).
        explicit_cancel = extraction.intent == IntentType.CANCEL and bool(_EXPLICIT_CANCEL_RE.search(utterance))
        explicit_reschedule_slot = (
            extraction.intent == IntentType.RESCHEDULE and extraction.preferred_time_slot is not None
        )
        if explicit_cancel or explicit_reschedule_slot:
            events = append_node_event(
                state,
                node_name="detail_agent",
                agent_name="DetailAgent",
                status="completed",
                route_taken="decision_agent",
                summary=(
                    f"Contradiction cleared prior confirmation; customer explicitly chose "
                    f"'{extraction.intent.value}' (slot={extraction.preferred_time_slot})."
                ),
                duration_ms=_elapsed(),
            )
            return {
                **trace_updates,
                "preferred_language": resolved_lang,
                "prior_confirmation_status": "unconfirmed",
                "extracted_details": extracted_dict,
                "decision_status": "unconfirmed",
                "decision_reason": (
                    "Customer reversed prior confirmation and provided an explicit update; "
                    "applying new instruction."
                ),
                "node_events": events,
                "route_next": "decision_agent",
            }

        new_clar = clarification_count + 1
        if new_clar < max_clarifications:
            events = append_node_event(
                state,
                node_name="detail_agent",
                agent_name="DetailAgent",
                status="completed",
                route_taken="clarification_node",
                summary=(
                    f"Contradiction detected after prior confirmation! Overrode status to 'unconfirmed' "
                    f"and asking cancel vs reschedule ({new_clar}/{max_clarifications})."
                ),
                duration_ms=_elapsed(),
            )
            return {
                **trace_updates,
                "preferred_language": resolved_lang,
                "prior_confirmation_status": "unconfirmed",
                "clarification_count": new_clar,
                "extracted_details": extracted_dict,
                "decision_status": "unconfirmed",
                "decision_reason": (
                    "Customer reversed prior confirmation (reported unavailability); "
                    "confirmation cleared pending cancel or reschedule choice."
                ),
                "node_events": events,
                "route_next": "clarification_node",
            }

        reason = (
            "Contradictory availability response after confirmation could not be resolved; "
            "escalated to human reviewer and confirmation cleared."
        )
        msg = _ambiguity_escalation_message(resolved_lang)
        turns = append_turn(state, role="assistant", text=msg, channel="system", language=resolved_lang)
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="completed",
            route_taken="human_review_interrupt",
            summary="Contradiction remained unresolved past clarification limit; escalating.",
            duration_ms=_elapsed(),
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "prior_confirmation_status": "unconfirmed",
            "clarification_count": new_clar,
            "extracted_details": extracted_dict,
            "escalation_required": True,
            "escalation_reason_code": "contradiction_unresolved",
            "escalation_reason": reason,
            "decision_status": "human_review",
            "decision_reason": reason,
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # 5. Repair-cost or general FAQ inquiry -> RAG Retrieval.
    asks_cost, _ = detect_repair_cost_question(utterance)
    if extraction.intent == IntentType.ASK_QUESTION or asks_cost:
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="completed",
            route_taken="rag_retrieval",
            summary="Question or repair-cost inquiry detected; routing to grounded RAG retrieval.",
            duration_ms=_elapsed(),
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "extracted_details": extracted_dict,
            "node_events": events,
            "route_next": "rag_retrieval",
        }

    # 6. Multi-turn follow-up helpers (stay honest by recording inferred fields explicitly).
    prev_extracted = state.get("extracted_details") or {}
    # 6a. Customer replied with an exact slot like "16:00-18:00" after a reschedule/clarification prompt.
    if (
        extraction.preferred_time_slot is not None
        and extraction.intent in (IntentType.UNKNOWN, IntentType.AMBIGUOUS)
        and (
            calling_outcome == "dtmf_reschedule"
            or clarification_count > 0
            or prev_extracted.get("intent") in ("reschedule", "ambiguous")
            or extraction.preferred_time_slot != state.get("scheduled_slot")
        )
    ):
        inferred = list(extracted_dict.get("inferred_fields") or [])
        if "intent" not in inferred:
            inferred.append("intent")
        extracted_dict.update(
            {
                "intent": IntentType.RESCHEDULE.value,
                "confirmation_status": ConfirmationStatus.RESCHEDULE_REQUESTED.value,
                "clarification_required": False,
                "clarification_question": None,
                "inferred_fields": inferred,
            }
        )
        extraction = extraction.model_copy(
            update={
                "intent": IntentType.RESCHEDULE,
                "confirmation_status": ConfirmationStatus.RESCHEDULE_REQUESTED,
                "clarification_required": False,
                "clarification_question": None,
                "inferred_fields": inferred,
            }
        )

    # 6b. Customer already pressed DTMF 1 and now shares problem description / landmark without changing slot.
    if (
        prior_status == "confirmed"
        and calling_outcome != "dtmf_confirm"
        and calling_outcome != "dtmf_reschedule"
        and extraction.intent == IntentType.UNKNOWN
        and (extraction.appliance_problem or extraction.landmark)
        and extraction.preferred_time_slot is None
    ):
        inferred = list(extracted_dict.get("inferred_fields") or [])
        if "intent" not in inferred:
            inferred.append("intent")
        extracted_dict.update(
            {
                "intent": IntentType.CONFIRM.value,
                "confirmation_status": ConfirmationStatus.CONFIRMED.value,
                "clarification_required": False,
                "clarification_question": None,
                "inferred_fields": inferred,
            }
        )
        extraction = extraction.model_copy(
            update={
                "intent": IntentType.CONFIRM,
                "confirmation_status": ConfirmationStatus.CONFIRMED,
                "clarification_required": False,
                "clarification_question": None,
                "inferred_fields": inferred,
            }
        )

    # 7. Clarification needed (missing slot after DTMF 3, vague timing, or missing details).
    if extraction.clarification_required:
        # Pressing DTMF 3 starts a reschedule conversation; ask for a slot without consuming a retry.
        if channel == "dtmf" and calling_outcome == "dtmf_reschedule":
            events = append_node_event(
                state,
                node_name="detail_agent",
                agent_name="DetailAgent",
                status="completed",
                route_taken="clarification_node",
                summary="DTMF 3 received; asking customer for preferred 2-hour slot and any appliance details.",
                duration_ms=_elapsed(),
            )
            return {
                **trace_updates,
                "preferred_language": resolved_lang,
                "extracted_details": extracted_dict,
                "node_events": events,
                "route_next": "clarification_node",
            }

        new_clar = clarification_count + 1
        if new_clar < max_clarifications:
            events = append_node_event(
                state,
                node_name="detail_agent",
                agent_name="DetailAgent",
                status="completed",
                route_taken="clarification_node",
                summary=(
                    f"Ambiguous or incomplete details (intent={extraction.intent.value}); "
                    f"requesting focused clarification ({new_clar}/{max_clarifications})."
                ),
                duration_ms=_elapsed(),
            )
            return {
                **trace_updates,
                "preferred_language": resolved_lang,
                "clarification_count": new_clar,
                "extracted_details": extracted_dict,
                "node_events": events,
                "route_next": "clarification_node",
            }

        reason = "Ambiguous timing could not be resolved; escalated to human reviewer."
        msg = _ambiguity_escalation_message(resolved_lang)
        turns = append_turn(state, role="assistant", text=msg, channel="system", language=resolved_lang)
        events = append_node_event(
            state,
            node_name="detail_agent",
            agent_name="DetailAgent",
            status="completed",
            route_taken="human_review_interrupt",
            summary=f"Clarification limit reached ({new_clar}/{max_clarifications}); escalating to human review.",
            duration_ms=_elapsed(),
        )
        return {
            **trace_updates,
            "preferred_language": resolved_lang,
            "clarification_count": new_clar,
            "extracted_details": extracted_dict,
            "escalation_required": True,
            "escalation_reason_code": "unresolved_ambiguity",
            "escalation_reason": reason,
            "decision_status": "human_review",
            "decision_reason": reason,
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # 8. Clear structured intent ready for deterministic Decision Agent evaluation.
    inferred_note = (
        f", inferred={extracted_dict['inferred_fields']}"
        if extracted_dict.get("inferred_fields")
        else ""
    )
    events = append_node_event(
        state,
        node_name="detail_agent",
        agent_name="DetailAgent",
        status="completed",
        route_taken="decision_agent",
        summary=(
            f"Extracted intent={extraction.intent.value}, slot={extraction.preferred_time_slot}, "
            f"appliance={extraction.appliance_type}, lang={resolved_lang}, "
            f"mode={meta.get('model_mode')}{inferred_note}."
        ),
        duration_ms=_elapsed(),
    )
    return {
        **trace_updates,
        "preferred_language": resolved_lang,
        "extracted_details": extracted_dict,
        "node_events": events,
        "route_next": "decision_agent",
    }


def route_after_detail(state: VoiceOpsState) -> str:
    """Conditional edge selector after `detail_agent`."""
    route = state.get("route_next") or "decision_agent"
    allowed = {
        "safety_escalation",
        "rag_retrieval",
        "clarification_node",
        "decision_agent",
        "human_review_interrupt",
        "persist_and_schedule",
    }
    return route if route in allowed else "decision_agent"
