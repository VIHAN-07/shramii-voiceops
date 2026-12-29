"""Calling Agent — simulates outbound IVR calls, DTMF menus, retries, and fast safety/DNC gating.

Responsibilities:
1. Deliver the exact assignment greeting prompt:
   "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."
   (plus natural Hindi / Hinglish equivalents when requested).
2. Respect Do-Not-Call (DNC) immediately without cancelling or confirming the booking.
3. Handle unanswered calls (`no_answer`) using the documented follow-up hold policy.
4. Handle DTMF `1` (confirm -> Detail Agent), `2` (cancel -> Decision Agent),
   `3` (reschedule -> Detail Agent), and bounded invalid-key retries (`max_dtmf_retries`).
5. Pre-screen free-text/speech for safety hazards, DNC opt-outs, and pure FAQ/cost questions.
"""

from __future__ import annotations

import re
import time
from typing import Any

from app.core.config import get_settings
from app.core.security import sanitize_user_text
from app.graph.state import VoiceOpsState, append_node_event, append_turn
from app.rag.guardrails import (
    detect_contradiction,
    detect_do_not_call,
    detect_language,
    detect_repair_cost_question,
    detect_safety_hazard,
    extract_explicit_time_slot,
)

# Exact mandatory phrase required by the Shramii assignment specification.
EXACT_DTMF_PROMPT = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."

_FAQ_QUESTION_RE = re.compile(
    r"\b(inspection\s+fee|visit\s+fee|visiting\s+charge|cancellation\s+policy|cancel\s+policy|"
    r"reschedule\s+policy|working\s+hours|timings?|warranty|service\s+guarantee|"
    r"what\s+is\s+(the|your)|how\s+do\s+i|how\s+does|do\s+you\s+charge|is\s+there\s+a\s+fee)\b",
    re.IGNORECASE,
)

_ACTION_OR_DETAIL_RE = re.compile(
    r"\b(leak|leaking|noise|noisy|awaaz|awaz|not\s+cooling|not\s+heating|not\s+working|broken|"
    r"kharab|band|near|opposite|beside|landmark|ke\s+paas|mandir|reschedul|shift|move\s+to|"
    r"cancel\s+(my|the|it)|radd|change\s+(the\s+)?slot|not\s+home|won'?t\s+be\s+home|"
    r"after\s+lunch|tomorrow\s+afternoon|maybe)\b",
    re.IGNORECASE,
)


def _format_appliance(appliance_type: str | None) -> str:
    if not appliance_type:
        return "appliance"
    return appliance_type.replace("_", " ")


def build_initial_prompt(
    customer_name: str,
    appliance_type: str | None,
    scheduled_date: str | None,
    scheduled_slot: str | None,
    language: str = "en",
) -> str:
    """Build the outbound confirmation greeting in EN, HI, or Hinglish."""
    name = customer_name or "Customer"
    appliance = _format_appliance(appliance_type)
    date_txt = scheduled_date or "tomorrow"
    slot_txt = scheduled_slot or "your scheduled slot"
    lang = (language or "en").lower()

    if lang == "hi":
        return (
            f"नमस्ते {name}, मैं Shramii VoiceOps से कल ({date_txt}, {slot_txt}) की आपकी "
            f"{appliance} रिपेयर विज़िट के लिए कॉल कर रहा/रही हूँ। "
            f"कल की विज़िट कन्फर्म करने के लिए 1 दबाएं, रद्द करने के लिए 2 दबाएं, "
            f"और रीशेड्यूल करने के लिए 3 दबाएं। {EXACT_DTMF_PROMPT}"
        )
    if lang == "hinglish":
        return (
            f"Namaste {name}, main Shramii VoiceOps se bol raha hoon regarding aapki "
            f"{appliance} repair visit kal ({date_txt}, {slot_txt}). "
            f"Confirm karne ke liye 1 dabayein, cancel karne ke liye 2, aur reschedule karne ke liye 3 dabayein. "
            f"{EXACT_DTMF_PROMPT}"
        )
    return (
        f"Hello {name}, this is Shramii VoiceOps calling about your {appliance} repair visit "
        f"scheduled for {date_txt} ({slot_txt}). {EXACT_DTMF_PROMPT}"
    )


def build_invalid_dtmf_prompt(
    invalid_value: str,
    retry_count: int,
    max_retries: int,
    language: str = "en",
) -> str:
    """Explain valid keypad options cleanly on wrong DTMF input."""
    shown = invalid_value or "(blank)"
    lang = (language or "en").lower()
    if lang == "hi":
        return (
            f"आपने अमान्य कुंजी '{shown}' दबाई है (प्रयास {retry_count}/{max_retries})। "
            f"कृपया सही विकल्प चुनें: 1 कन्फर्म करने के लिए, 2 रद्द करने के लिए, 3 रीशेड्यूल करने के लिए। "
            f"{EXACT_DTMF_PROMPT}"
        )
    if lang == "hinglish":
        return (
            f"Aapne invalid key '{shown}' press ki hai (attempt {retry_count}/{max_retries}). "
            f"Valid options hain: 1 confirm, 2 cancel, 3 reschedule. {EXACT_DTMF_PROMPT}"
        )
    return (
        f"Sorry, '{shown}' is not a valid option (attempt {retry_count}/{max_retries}). "
        f"Valid options are: 1 to confirm, 2 to cancel, or 3 to reschedule. {EXACT_DTMF_PROMPT}"
    )


def _dnc_blocked_message(language: str) -> str:
    lang = (language or "en").lower()
    if lang == "hi":
        return (
            "इस ग्राहक ने 'Do Not Call' विकल्प चुना हुआ है। स्वचालित कॉल रोक दी गई है; "
            "मौजूदा बुकिंग रद्द नहीं की गई है और मैनुअल फॉलो-अप के लिए सुरक्षित रखी गई है।"
        )
    if lang == "hinglish":
        return (
            "Is customer ka Do Not Call flag active hai. Automated call turant stop kar di gayi hai; "
            "existing booking cancel nahi ki gayi hai aur manual handling ke liye preserved hai."
        )
    return (
        "This customer is opted into Do Not Call (DNC). Automated outbound outreach has been halted "
        "immediately; the existing visit record is preserved (not cancelled) for manual handling."
    )


def _is_pure_faq_or_cost_question(text: str) -> bool:
    """Return True for cost/FAQ questions without mixed scheduling actions or problem details."""
    cost_hit, _ = detect_repair_cost_question(text)
    faq_hit = bool(_FAQ_QUESTION_RE.search(text))
    if not (cost_hit or faq_hit):
        return False
    # If the customer also provides problem symptoms, landmarks, or reschedule/cancel requests,
    # route to Detail Agent first so structured fields are never dropped.
    if _ACTION_OR_DETAIL_RE.search(text) or extract_explicit_time_slot(text) is not None:
        return False
    return True


def calling_agent_node(state: VoiceOpsState) -> dict[str, Any]:
    """Execute one Calling Agent step and decide the next node in the graph."""
    started = time.perf_counter()
    settings = get_settings()
    channel = (state.get("input_channel") or "start").strip().lower()
    raw_value = sanitize_user_text(str(state.get("input_value") or ""), max_len=2000)
    lang = (state.get("preferred_language") or "en").lower()
    retry_count = int(state.get("retry_count") or 0)
    max_retries = max(1, int(settings.max_dtmf_retries))

    def _elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    # 1. Existing Do-Not-Call safeguard — never place automated calls or alter bookings.
    if bool(state.get("do_not_call")):
        msg = _dnc_blocked_message(lang)
        turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        reason = "Customer requested do-not-call; automated communication halted and visit preserved for manual handling."
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="decision_agent",
            summary="Blocked outbound call because customer Do Not Call flag is already active.",
            duration_ms=_elapsed(),
        )
        return {
            "calling_outcome": "dnc_blocked",
            "decision_status": "dnc_paused",
            "decision_reason": reason,
            "proposed_action": {
                "type": "mark_status",
                "status": "dnc_paused",
                "dnc": True,
                "dnc_reason": "Existing Do Not Call preference",
                "last_call_outcome": "dnc_blocked",
                "reason_code": "do_not_call",
                "booking_preserved": True,
            },
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "decision_agent",
            "session_status": "active",
        }

    # 2. Initial outbound call greeting.
    if channel == "start":
        prompt = build_initial_prompt(
            customer_name=state.get("customer_name") or "Customer",
            appliance_type=state.get("appliance_type"),
            scheduled_date=state.get("scheduled_date"),
            scheduled_slot=state.get("scheduled_slot"),
            language=lang,
        )
        turns = append_turn(state, role="assistant", text=prompt, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="await",
            summary=f"Delivered initial confirmation prompt in '{lang}' with exact DTMF 1/2/3 options.",
            duration_ms=_elapsed(),
        )
        return {
            "calling_outcome": "prompted",
            "latest_agent_message": prompt,
            "turns": turns,
            "node_events": events,
            "route_next": "await",
            "session_status": "awaiting_input",
        }

    # 3. Unanswered call (`no_answer`) — documented 1-callback-window slot hold policy.
    if channel == "no_answer":
        turns = append_turn(
            state,
            role="user",
            text="[No Answer — call rang out without customer response]",
            channel="no_answer",
            language=lang,
        )
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="decision_agent",
            summary="No answer recorded; routing to Decision Agent to mark pending_followup and retain slot hold.",
            duration_ms=_elapsed(),
        )
        return {
            "calling_outcome": "no_answer",
            "prior_confirmation_status": "unconfirmed",
            "turns": turns,
            "node_events": events,
            "route_next": "decision_agent",
            "session_status": "active",
        }

    # 4. Keypad DTMF input channel.
    if channel == "dtmf":
        key = raw_value.strip()
        user_extra: dict[str, Any] = {}
        if key == "1":
            user_extra["confirmation_status"] = "confirmed"
        turns = append_turn(state, role="user", text=key, channel="dtmf", language=lang, **user_extra)

        if key == "1":
            events = append_node_event(
                state,
                node_name="calling_agent",
                agent_name="CallingAgent",
                status="completed",
                route_taken="detail_agent",
                summary="Customer pressed 1 (confirm); forwarding to Detail Agent to verify details/notes.",
                duration_ms=_elapsed(),
            )
            return {
                "calling_outcome": "dtmf_confirm",
                "prior_confirmation_status": "confirmed",
                "turns": turns,
                "node_events": events,
                "route_next": "detail_agent",
                "session_status": "active",
            }

        if key == "2":
            events = append_node_event(
                state,
                node_name="calling_agent",
                agent_name="CallingAgent",
                status="completed",
                route_taken="decision_agent",
                summary="Customer pressed 2 (cancel); routing to Decision Agent to release slot and check waitlist.",
                duration_ms=_elapsed(),
            )
            return {
                "calling_outcome": "dtmf_cancel",
                "proposed_action": {"type": "cancel"},
                "turns": turns,
                "node_events": events,
                "route_next": "decision_agent",
                "session_status": "active",
            }

        if key == "3":
            events = append_node_event(
                state,
                node_name="calling_agent",
                agent_name="CallingAgent",
                status="completed",
                route_taken="detail_agent",
                summary="Customer pressed 3 (reschedule); routing to Detail Agent to collect preferred slot and details.",
                duration_ms=_elapsed(),
            )
            return {
                "calling_outcome": "dtmf_reschedule",
                "turns": turns,
                "node_events": events,
                "route_next": "detail_agent",
                "session_status": "active",
            }

        # Invalid DTMF key — bounded retry, never confirm or cancel the booking.
        new_retry = retry_count + 1
        if new_retry >= max_retries:
            reason = (
                f"Invalid DTMF input '{key or '(blank)'}' repeated {new_retry} times "
                f"(limit {max_retries}); escalated to human review and booking preserved."
            )
            esc_msg = (
                f"हम आपकी कुंजी समझ नहीं पाए ({new_retry}/{max_retries} प्रयास)। "
                "आपकी बुकिंग सुरक्षित रखी गई है और कॉल ह्यूमन एजेंट को भेज दी गई है।"
                if lang == "hi"
                else (
                    f"Aapki keypad input samajh nahi aayi ({new_retry}/{max_retries} attempts). "
                    "Aapki existing booking preserved hai aur request human agent ko escalate kar diya gaya hai."
                    if lang == "hinglish"
                    else (
                        f"We could not capture a valid keypad option after {new_retry} attempts "
                        f"(limit {max_retries}). Your existing booking has NOT been changed and "
                        "this call has been escalated to a human specialist."
                    )
                )
            )
            turns = append_turn(
                {**state, "turns": turns},
                role="assistant",
                text=esc_msg,
                channel="system",
                language=lang,
            )
            events = append_node_event(
                state,
                node_name="calling_agent",
                agent_name="CallingAgent",
                status="completed",
                route_taken="human_review_interrupt",
                summary=f"Invalid DTMF '{key}' hit max retries ({new_retry}/{max_retries}); escalating.",
                duration_ms=_elapsed(),
            )
            return {
                "retry_count": new_retry,
                "calling_outcome": "invalid_dtmf_max_retries",
                "escalation_required": True,
                "escalation_reason_code": "max_dtmf_retries",
                "escalation_reason": reason,
                "decision_status": "human_review",
                "decision_reason": reason,
                "latest_agent_message": esc_msg,
                "turns": turns,
                "node_events": events,
                "route_next": "human_review_interrupt",
                "session_status": "active",
            }

        retry_prompt = build_invalid_dtmf_prompt(key, new_retry, max_retries, language=lang)
        turns = append_turn(
            {**state, "turns": turns},
            role="assistant",
            text=retry_prompt,
            channel="system",
            language=lang,
        )
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="persist_and_schedule",
            summary=f"Invalid DTMF '{key}'; retry {new_retry}/{max_retries}, booking unchanged, awaiting valid key.",
            duration_ms=_elapsed(),
        )
        return {
            "retry_count": new_retry,
            "calling_outcome": "invalid_dtmf",
            "latest_agent_message": retry_prompt,
            "turns": turns,
            "node_events": events,
            "route_next": "persist_and_schedule",
            "session_status": "awaiting_input",
        }

    # 5. Free-text or speech input channel — detect language and run priority pre-checks.
    detected_lang = detect_language(raw_value, hint=lang).value
    prior_turns = list(state.get("turns") or [])
    turns = append_turn(
        state,
        role="user",
        text=raw_value,
        channel=channel if channel in ("text", "speech") else "text",
        language=detected_lang,
    )

    # 5a. Safety hazard ALWAYS takes top priority.
    safety_hit, safety_triggers = detect_safety_hazard(raw_value)
    if safety_hit:
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="safety_escalation",
            summary=f"Safety hazard detected ({', '.join(safety_triggers)}); fast-routing to emergency escalation.",
            duration_ms=_elapsed(),
        )
        return {
            "preferred_language": detected_lang,
            "calling_outcome": "safety_hazard",
            "escalation_required": True,
            "escalation_reason_code": "safety_hazard",
            "escalation_reason": "Potential safety/electrical hazard detected; escalated for immediate human review.",
            "turns": turns,
            "node_events": events,
            "route_next": "safety_escalation",
            "session_status": "active",
        }

    # 5b. Do-Not-Call opt-out stops automated calls without cancelling the visit.
    dnc_hit, dnc_triggers = detect_do_not_call(raw_value)
    if dnc_hit:
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="decision_agent",
            summary=f"Do-not-call request detected ({', '.join(dnc_triggers)}); halting calls while preserving visit.",
            duration_ms=_elapsed(),
        )
        return {
            "preferred_language": detected_lang,
            "calling_outcome": "do_not_call",
            "do_not_call": True,
            "turns": turns,
            "node_events": events,
            "route_next": "decision_agent",
            "session_status": "active",
        }

    # 5c. Contradictions against prior confirmation always pass through Detail Agent.
    contradiction_hit, _ = detect_contradiction(
        raw_value,
        prior_status=state.get("prior_confirmation_status"),
        conversation_history=prior_turns,
    )
    if contradiction_hit:
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="detail_agent",
            summary="Potential contradiction with prior confirmation; routing to Detail Agent to override and clarify.",
            duration_ms=_elapsed(),
        )
        return {
            "preferred_language": detected_lang,
            "calling_outcome": "free_text_to_detail",
            "turns": turns,
            "node_events": events,
            "route_next": "detail_agent",
            "session_status": "active",
        }

    # 5d. Pure repair-cost or FAQ questions route straight to RAG Retrieval.
    if _is_pure_faq_or_cost_question(raw_value):
        events = append_node_event(
            state,
            node_name="calling_agent",
            agent_name="CallingAgent",
            status="completed",
            route_taken="rag_retrieval",
            summary="Detected repair-cost or FAQ inquiry; routing to grounded RAG knowledge retrieval.",
            duration_ms=_elapsed(),
        )
        return {
            "preferred_language": detected_lang,
            "calling_outcome": "faq_or_cost_question",
            "turns": turns,
            "node_events": events,
            "route_next": "rag_retrieval",
            "session_status": "active",
        }

    # 5e. Everything else goes to Detail Agent for structured multilingual extraction.
    events = append_node_event(
        state,
        node_name="calling_agent",
        agent_name="CallingAgent",
        status="completed",
        route_taken="detail_agent",
        summary=f"Forwarding '{detected_lang}' {channel} utterance to Detail Agent for structured JSON extraction.",
        duration_ms=_elapsed(),
    )
    return {
        "preferred_language": detected_lang,
        "calling_outcome": "free_text_to_detail",
        "turns": turns,
        "node_events": events,
        "route_next": "detail_agent",
        "session_status": "active",
    }


def route_after_calling(state: VoiceOpsState) -> str:
    """Conditional edge selector after `calling_agent`."""
    route = state.get("route_next") or "detail_agent"
    allowed = {
        "detail_agent",
        "rag_retrieval",
        "decision_agent",
        "safety_escalation",
        "human_review_interrupt",
        "persist_and_schedule",
        "await",
    }
    return route if route in allowed else "detail_agent"
