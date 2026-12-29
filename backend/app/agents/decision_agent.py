"""Decision Agent — deterministic scheduling evaluator with concise 1-line explanations.

Important architectural boundary:
- This node ONLY evaluates availability, waitlist eligibility, and escalation policy.
- Actual PostgreSQL mutations (`SELECT ... FOR UPDATE`, partial unique index protection,
  and idempotency keys) happen strictly inside `persist_and_schedule`.
- Waiting-list customers are NEVER silently booked here; only eligible candidates are
  surfaced so explicit customer acceptance can happen separately.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

from app.core.logging import get_logger
from app.core.timezone import tomorrow_ist
from app.database.postgres import SessionLocal
from app.graph.state import VoiceOpsState, append_node_event, append_turn
from app.repositories import visit_repo
from app.services import scheduling_service

logger = get_logger(__name__)

# Canonical 1-line decision reasons matching the Shramii assignment specification.
REASON_CONFIRMED = "Visit confirmed and original technician slot retained."
REASON_CANCELLED = (
    "Customer cancelled; released slot eligible for waiting-list allocation after explicit acceptance."
)
REASON_SLOT_UNAVAILABLE = (
    "Requested slot unavailable; alternative offered and existing booking preserved."
)
REASON_SAFETY = "Potential safety/electrical hazard detected; escalated for immediate human review."
REASON_COST_UNKNOWN = (
    "Final repair cost unknown before diagnosis; escalated for human specialist quote."
)
REASON_DNC = (
    "Customer requested do-not-call; automated communication halted and visit preserved for manual handling."
)
REASON_NO_ANSWER = "Customer did not answer; marked unconfirmed pending follow-up and slot held."
REASON_AMBIGUOUS = "Ambiguous timing could not be resolved; escalated to human reviewer."


def _parse_service_date(value: str | None) -> date:
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return tomorrow_ist()


def _summarize_waitlist(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only clean, relevant waiting-list fields for state and UI display."""
    return [
        {
            "waiting_list_id": c.get("waiting_list_id"),
            "customer_name": c.get("customer_name"),
            "priority": c.get("priority"),
            "appliance_type": c.get("appliance_type"),
            "preferred_slots": list(c.get("preferred_slots") or []),
            "candidate_slot_id": c.get("candidate_slot_id"),
            "candidate_slot_label": c.get("candidate_slot_label"),
            "candidate_technician_name": c.get("candidate_technician_name"),
        }
        for c in candidates
    ]


def _format_alt_labels(alternatives: list[dict[str, Any]]) -> str:
    if not alternatives:
        return "none currently available"
    labels = [
        f"{a.get('slot_label')} ({a.get('technician_name') or a.get('technician_id')})"
        for a in alternatives[:4]
    ]
    return ", ".join(labels)


def _detail_patch_from_extraction(extracted: dict[str, Any] | None) -> dict[str, Any]:
    """Extract optional issue/landmark updates so persist_and_schedule saves them."""
    if not extracted:
        return {}
    patch: dict[str, Any] = {}
    if extracted.get("appliance_problem"):
        patch["issue_description"] = str(extracted["appliance_problem"])
    if extracted.get("landmark"):
        patch["landmark"] = str(extracted["landmark"])
    return patch


def decision_agent_node(state: VoiceOpsState) -> dict[str, Any]:
    """Evaluate the turn deterministically and prepare `proposed_action` + `decision_reason`."""
    started = time.perf_counter()
    lang = (state.get("preferred_language") or "en").lower()
    calling_outcome = state.get("calling_outcome") or ""
    extracted = state.get("extracted_details") or {}
    intent = str(extracted.get("intent") or "").lower()
    persist_to_db = bool(state.get("persist_to_db", True))
    is_fixture = bool(state.get("is_test_fixture", False))
    visit_id = state.get("visit_id") or ""
    appliance = state.get("appliance_type") or extracted.get("appliance_type") or ""
    scheduled_slot = state.get("scheduled_slot")
    service_date = _parse_service_date(extracted.get("preferred_date") or state.get("scheduled_date"))
    detail_patch = _detail_patch_from_extraction(extracted)

    def _elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    # 1. Safety hazard (defensive check in case routed here directly).
    if extracted.get("safety_hazard_detected") or state.get("escalation_reason_code") == "safety_hazard":
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="human_review_interrupt",
            summary="Safety hazard confirmed; escalating immediately for critical human review.",
            duration_ms=_elapsed(),
        )
        return {
            "decision_status": "safety_escalated",
            "decision_reason": REASON_SAFETY,
            "escalation_required": True,
            "escalation_reason_code": "safety_hazard",
            "escalation_reason": REASON_SAFETY,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # 2. Do-Not-Call — stop automated calls and PRESERVE existing visit record.
    if (
        bool(state.get("do_not_call"))
        or bool(extracted.get("do_not_call"))
        or calling_outcome in ("do_not_call", "dnc_blocked")
        or intent == "do_not_call"
    ):
        if calling_outcome == "dnc_blocked" and state.get("latest_agent_message"):
            # CallingAgent already appended the DNC-blocked notice; avoid duplicating it.
            msg = str(state["latest_agent_message"])
            turns = list(state.get("turns") or [])
        else:
            if lang == "hi":
                msg = (
                    "आपकी इच्छा का सम्मान करते हुए हमने आपका नंबर 'Do Not Call' सूची में डाल दिया है। "
                    "आगे स्वचालित कॉल नहीं की जाएंगी। आपकी मौजूदा विज़िट रद्द नहीं की गई है और मैनुअल हैंडलिंग के लिए सुरक्षित है।"
                )
            elif lang == "hinglish":
                msg = (
                    "Understood — humne aapko Do Not Call par mark kar diya hai aur aage koi automated call nahi hogi. "
                    "Aapki existing booking cancel nahi ki gayi hai; woh manual handling ke liye preserved rahegi."
                )
            else:
                msg = (
                    "Understood. We have marked your profile as Do Not Call and stopped all automated calls. "
                    "Your existing visit booking has NOT been cancelled and is preserved for manual handling."
                )
            turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="persist_and_schedule",
            summary="Prepared DNC pause action; booking preserved (not cancelled).",
            duration_ms=_elapsed(),
        )
        return {
            "do_not_call": True,
            "decision_status": "dnc_paused",
            "decision_reason": REASON_DNC,
            "escalation_required": False,
            "proposed_action": {
                "type": "mark_status",
                "status": "dnc_paused",
                "dnc": True,
                "dnc_reason": "Customer requested Do Not Call",
                "last_call_outcome": "dnc_paused",
                "reason_code": "do_not_call",
                "booking_preserved": True,
                **detail_patch,
            },
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "persist_and_schedule",
        }

    # 3. No answer — retain slot hold for 1 callback window, never confirm or cancel.
    if calling_outcome == "no_answer":
        msg = (
            "No answer recorded. Visit marked unconfirmed (pending follow-up) and the current technician slot "
            f"({scheduled_slot or 'scheduled'}) is held for 1 callback window."
        )
        turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="persist_and_schedule",
            summary="Prepared pending_followup hold after unanswered call (no auto-cancel or confirm).",
            duration_ms=_elapsed(),
        )
        return {
            "prior_confirmation_status": "unconfirmed",
            "decision_status": "pending_followup",
            "decision_reason": REASON_NO_ANSWER,
            "escalation_required": False,
            "proposed_action": {
                "type": "mark_status",
                "status": "pending_followup",
                "increment_attempt": True,
                "last_call_outcome": "no_answer",
                "reason_code": "no_answer",
                "follow_up_policy": "retain_slot_hold_1_callback_window",
            },
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "persist_and_schedule",
        }

    # 4. Cancellation — release slot and report eligible waitlist (NO silent auto-booking!).
    if calling_outcome == "dtmf_cancel" or intent == "cancel":
        waitlist_candidates: list[dict[str, Any]] = []
        if persist_to_db and visit_id:
            try:
                db = SessionLocal()
                try:
                    visit = visit_repo.get_visit(db, visit_id)
                    if visit and visit.technician_slot_id is not None:
                        raw_candidates = scheduling_service.find_eligible_waitlist_for_slot(
                            db, visit.technician_slot_id
                        )
                        waitlist_candidates = _summarize_waitlist(raw_candidates)
                finally:
                    db.close()
            except Exception as exc:
                logger.warning("Read-only waitlist lookup failed for %s: %s", visit_id, exc)

        waitlist_note = (
            f" Eligible waiting-list candidate(s): "
            f"{', '.join(str(c['waiting_list_id']) for c in waitlist_candidates)} "
            "(awaiting explicit acceptance before any allocation)."
            if waitlist_candidates
            else ""
        )
        if lang == "hi":
            msg = (
                "आपकी विज़िट रद्द कर दी गई है और स्लॉट मुक्त कर दिया गया है।"
                + (
                    f" वेटिंग लिस्ट से पात्र ग्राहक केवल स्पष्ट सहमति के बाद ही आवंटित होंगे।"
                    if waitlist_candidates
                    else ""
                )
            )
        elif lang == "hinglish":
            msg = (
                "Aapki visit cancel kar di gayi hai aur slot release ho gaya hai."
                + (
                    " Eligible waiting-list customers ko explicit acceptance ke baad hi allocate kiya jayega."
                    if waitlist_candidates
                    else ""
                )
            )
        else:
            msg = f"Your visit has been cancelled and the slot has been released.{waitlist_note}"

        turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="persist_and_schedule",
            summary=(
                f"Prepared cancellation and slot release; found {len(waitlist_candidates)} "
                "eligible waitlist candidate(s) (not auto-booked)."
            ),
            duration_ms=_elapsed(),
        )
        return {
            "prior_confirmation_status": "cancelled",
            "decision_status": "cancelled",
            "decision_reason": REASON_CANCELLED,
            "escalation_required": False,
            "proposed_action": {
                "type": "cancel",
                "eligible_waitlist": waitlist_candidates,
                **detail_patch,
            },
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "persist_and_schedule",
        }

    # 5. Reschedule — check real slot availability in PostgreSQL (read-only evaluation here).
    if intent == "reschedule" or calling_outcome == "dtmf_reschedule":
        requested_slot = extracted.get("preferred_time_slot")
        if not requested_slot:
            events = append_node_event(
                state,
                node_name="decision_agent",
                agent_name="DecisionAgent",
                status="completed",
                route_taken="clarification_node",
                summary="Reschedule requested without an exact slot label; routing back for clarification.",
                duration_ms=_elapsed(),
            )
            return {
                "node_events": events,
                "route_next": "clarification_node",
            }

        # Keeping the exact same slot is equivalent to confirming it.
        if requested_slot == scheduled_slot and service_date.isoformat() == (state.get("scheduled_date") or ""):
            msg = (
                f"Your visit is already scheduled for {scheduled_slot}. "
                "We have confirmed and retained your original technician slot."
            )
            turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
            events = append_node_event(
                state,
                node_name="decision_agent",
                agent_name="DecisionAgent",
                status="completed",
                route_taken="persist_and_schedule",
                summary=f"Requested slot {requested_slot} matches existing slot; confirming original assignment.",
                duration_ms=_elapsed(),
            )
            return {
                "prior_confirmation_status": "confirmed",
                "decision_status": "confirmed",
                "decision_reason": REASON_CONFIRMED,
                "escalation_required": False,
                "proposed_action": {"type": "confirm", **detail_patch},
                "latest_agent_message": msg,
                "turns": turns,
                "node_events": events,
                "route_next": "persist_and_schedule",
            }

        available: list[dict[str, Any]] = []
        matching: list[dict[str, Any]] = []
        if persist_to_db:
            try:
                db = SessionLocal()
                try:
                    available = scheduling_service.get_available_slots(
                        db,
                        service_date,
                        appliance_type=appliance or None,
                        preferred_slot=requested_slot,
                        include_fixtures=is_fixture,
                    )
                    if is_fixture:
                        tech_id = str(state.get("technician_id") or "")
                        if tech_id.startswith("TECH-FIX-") and tech_id.count("-") >= 3:
                            fx_prefix = tech_id.rsplit("-", 1)[0] + "-"
                            available = [s for s in available if str(s.get("technician_id") or "").startswith(fx_prefix)]
                        else:
                            available = [s for s in available if bool(s.get("is_test_fixture"))]
                    matching = [s for s in available if s.get("slot_label") == requested_slot]
                finally:
                    db.close()
            except Exception as exc:
                logger.warning("Availability lookup failed for %s: %s", visit_id, exc)
                available = []
                matching = []
        else:
            # Pure mock/smoke run without database.
            matching = [
                {
                    "slot_id": None,
                    "slot_label": requested_slot,
                    "technician_id": state.get("technician_id"),
                    "technician_name": state.get("technician_name") or "Assigned Technician",
                }
            ]
            available = list(matching)

        if matching:
            # Prefer keeping the same technician if skilled and free.
            current_tech = state.get("technician_id")
            matching.sort(
                key=lambda s: (s.get("technician_id") != current_tech, str(s.get("technician_id") or ""))
            )
            chosen = matching[0]
            tech_display = chosen.get("technician_name") or chosen.get("technician_id") or "a certified technician"
            reason = f"Rescheduled to requested slot {requested_slot} with {tech_display}."
            if lang == "hi":
                msg = f"आपकी विज़िट {requested_slot} स्लॉट ({tech_display}) के लिए रीशेड्यूल कर दी गई है।"
            elif lang == "hinglish":
                msg = f"Aapki visit {requested_slot} slot ({tech_display}) ke liye reschedule kar di gayi hai."
            else:
                msg = f"Your visit has been rescheduled to {requested_slot} with {tech_display}."

            turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
            events = append_node_event(
                state,
                node_name="decision_agent",
                agent_name="DecisionAgent",
                status="completed",
                route_taken="persist_and_schedule",
                summary=f"Found open skilled slot {requested_slot} ({chosen.get('technician_id')}); proposing atomic reschedule.",
                duration_ms=_elapsed(),
            )
            return {
                "prior_confirmation_status": "rescheduled",
                "decision_status": "rescheduled",
                "decision_reason": reason,
                "escalation_required": False,
                "available_alternatives": available,
                "proposed_action": {
                    "type": "reschedule",
                    "target_slot_id": chosen.get("slot_id"),
                    "target_slot_label": requested_slot,
                    "target_date": service_date.isoformat(),
                    "target_technician_id": chosen.get("technician_id"),
                    "target_technician_name": tech_display,
                    **detail_patch,
                },
                "latest_agent_message": msg,
                "turns": turns,
                "node_events": events,
                "route_next": "persist_and_schedule",
            }

        # Case 5: Requested slot is completely occupied -> offer alternatives & preserve booking!
        alt_text = _format_alt_labels(available)
        esc_reason = (
            f"Requested slot {requested_slot} is unavailable for {appliance or 'this appliance'}; "
            f"alternatives offered ({alt_text}) and existing booking ({scheduled_slot or 'current'}) preserved."
        )
        if lang == "hi":
            msg = (
                f"माफ़ कीजिए, {requested_slot} स्लॉट पहले से भरा हुआ है। "
                f"उपलब्ध विकल्प: {alt_text}। आपकी मौजूदा बुकिंग ({scheduled_slot}) सुरक्षित रखी गई है "
                "और सहायता के लिए केस ह्यूमन रिव्यू के लिए भेजा गया है।"
            )
        elif lang == "hinglish":
            msg = (
                f"Sorry, {requested_slot} slot abhi full hai. Available alternatives: {alt_text}. "
                f"Aapki existing booking ({scheduled_slot}) preserved hai aur human reviewer help ke liye notify ho gaya hai."
            )
        else:
            msg = (
                f"Sorry, the {requested_slot} slot is fully booked. Available alternatives: {alt_text}. "
                f"Your existing booking ({scheduled_slot}) has been preserved, and this request has been "
                "escalated for human review if you'd like us to move you."
            )

        turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="human_review_interrupt",
            summary=f"Slot conflict for {requested_slot}; {len(available)} alternative(s) found, existing booking preserved.",
            duration_ms=_elapsed(),
        )
        return {
            "decision_status": "human_review",
            "decision_reason": REASON_SLOT_UNAVAILABLE,
            "escalation_required": True,
            "escalation_reason_code": "slot_conflict",
            "escalation_reason": esc_reason,
            "available_alternatives": available,
            "proposed_action": {
                "type": "slot_conflict",
                "requested_slot_label": requested_slot,
                "alternatives": available,
                "preserve_existing_booking": True,
                **detail_patch,
            },
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "human_review_interrupt",
        }

    # 6. Confirm visit and keep original technician slot.
    if intent == "confirm" or calling_outcome == "dtmf_confirm":
        slot_txt = scheduled_slot or "your scheduled slot"
        tech_txt = state.get("technician_name") or "your assigned technician"
        if calling_outcome == "dtmf_confirm":
            if lang == "hi":
                msg = (
                    f"धन्यवाद! आपकी कल की विज़िट ({slot_txt}, {tech_txt}) कन्फर्म हो गई है। "
                    "यदि उपकरण की समस्या, लैंडमार्क या कोई बदलाव बताना चाहते हैं, तो कृपया बताएं।"
                )
            elif lang == "hinglish":
                msg = (
                    f"Shukriya! Aapki kal ki visit ({slot_txt}, {tech_txt}) confirm ho gayi hai. "
                    "Agar appliance problem, landmark, ya koi update share karna ho to zaroor batayein."
                )
            else:
                msg = (
                    f"Thank you! Your visit for tomorrow ({slot_txt}) with {tech_txt} is confirmed. "
                    "If you'd like to share any appliance problem details, a landmark, or if anything changes, "
                    "please let us know."
                )
        else:
            if lang == "hi":
                msg = f"धन्यवाद! आपकी विज़िट ({slot_txt}, {tech_txt}) कन्फर्म हो गई है और स्लॉट सुरक्षित है।"
            elif lang == "hinglish":
                msg = f"Shukriya! Aapki visit ({slot_txt}, {tech_txt}) confirmed hai aur technician slot retained hai."
            else:
                msg = f"Thank you! Your visit for {slot_txt} with {tech_txt} is confirmed and your original slot is retained."

        turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
        events = append_node_event(
            state,
            node_name="decision_agent",
            agent_name="DecisionAgent",
            status="completed",
            route_taken="persist_and_schedule",
            summary="Prepared confirmation action retaining original technician slot.",
            duration_ms=_elapsed(),
        )
        return {
            "prior_confirmation_status": "confirmed",
            "decision_status": "confirmed",
            "decision_reason": REASON_CONFIRMED,
            "escalation_required": False,
            "proposed_action": {"type": "confirm", **detail_patch},
            "latest_agent_message": msg,
            "turns": turns,
            "node_events": events,
            "route_next": "persist_and_schedule",
        }

    # 7. Unrecognized fallback -> escalate safely without changing booking.
    msg = (
        "We could not determine a safe automated scheduling action for this request. "
        "Your existing booking has been preserved and escalated for human review."
    )
    turns = append_turn(state, role="assistant", text=msg, channel="system", language=lang)
    events = append_node_event(
        state,
        node_name="decision_agent",
        agent_name="DecisionAgent",
        status="completed",
        route_taken="human_review_interrupt",
        summary=f"Unclear intent='{intent}' / outcome='{calling_outcome}'; escalating to human review.",
        duration_ms=_elapsed(),
    )
    return {
        "decision_status": "human_review",
        "decision_reason": REASON_AMBIGUOUS,
        "escalation_required": True,
        "escalation_reason_code": "unresolved_ambiguity",
        "escalation_reason": REASON_AMBIGUOUS,
        "latest_agent_message": msg,
        "turns": turns,
        "node_events": events,
        "route_next": "human_review_interrupt",
    }


def route_after_decision(state: VoiceOpsState) -> str:
    """Conditional edge selector after `decision_agent`."""
    route = state.get("route_next") or "persist_and_schedule"
    allowed = {"persist_and_schedule", "human_review_interrupt", "clarification_node"}
    return route if route in allowed else "persist_and_schedule"
