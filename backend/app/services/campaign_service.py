"""Confirmation campaign runner strictly enforcing Do-Not-Call (DNC) exclusions."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.timezone import tomorrow_ist
from app.repositories import visit_repo
from app.services import session_service

logger = get_logger(__name__)

# Realistic demo responses keyed by seeded visit IDs (matching DEVELOPMENT_PLAN.md Section 3).
_REALISTIC_MIX_PLAN: dict[str, list[dict[str, str]]] = {
    "VIS-001": [{"channel": "dtmf", "value": "1", "language": "en"}],
    "VIS-002": [
        {
            "channel": "text",
            "value": "जी हाँ, कल सुबह 09:00-11:00 की विज़िट कन्फर्म है।",
            "language": "hi",
        }
    ],
    "VIS-003": [{"channel": "dtmf", "value": "2", "language": "en"}],
    "VIS-004": [
        {
            "channel": "text",
            "value": "Please reschedule my visit to 16:00-18:00 tomorrow.",
            "language": "en",
        }
    ],
    "VIS-005": [{"channel": "dtmf", "value": "7", "language": "en"}],
    "VIS-006": [{"channel": "no_answer", "value": "", "language": "en"}],
    "VIS-007": [
        {"channel": "dtmf", "value": "1", "language": "en"},
        {"channel": "text", "value": "Actually I won't be home tomorrow.", "language": "en"},
    ],
    "VIS-008": [
        {"channel": "text", "value": "Come sometime after lunch, maybe.", "language": "en"}
    ],
    "VIS-009": [
        {"channel": "text", "value": "How much will the repair cost?", "language": "en"}
    ],
    "VIS-010": [
        {"channel": "text", "value": "Do not call me again.", "language": "en"}
    ],
}


def _classify_tally(final_status: str, counters: dict[str, int]) -> None:
    if final_status == "confirmed":
        counters["confirmed"] += 1
    elif final_status == "cancelled":
        counters["cancelled"] += 1
    elif final_status == "rescheduled":
        counters["rescheduled"] += 1
    elif final_status in ("human_review", "safety_escalated"):
        counters["human_review"] += 1
    elif final_status == "dnc_paused":
        counters["dnc_recorded"] += 1
    elif final_status in ("unconfirmed", "pending_followup", "reschedule_requested"):
        counters["unconfirmed"] += 1


def run_confirmation_campaign(
    db: Session,
    scenario: str = "realistic_mix",
    include_previously_unconfirmed: bool = False,
) -> dict[str, Any]:
    """Execute or preview tomorrow's automated confirmation campaign through LangGraph.

    Guarantees:
    - Customers with `do_not_call == True` are ALWAYS skipped (`skipped_dnc`).
    - Zero real phone calls are placed (simulation only).
    - Every processed visit flows through the real LangGraph workflow.
    """
    target_date = tomorrow_ist()
    visits = visit_repo.list_visits(db, service_date=target_date, include_fixtures=False)

    counters: dict[str, int] = {
        "processed": 0,
        "skipped_dnc": 0,
        "skipped_already_finalized": 0,
        "confirmed": 0,
        "cancelled": 0,
        "rescheduled": 0,
        "unconfirmed": 0,
        "human_review": 0,
        "dnc_recorded": 0,
        "errors": 0,
    }
    skipped_dnc_customers: list[str] = []
    results: list[dict[str, Any]] = []

    for visit in visits:
        customer = visit.customer
        customer_name = customer.full_name if customer else visit.customer_id
        lang = customer.preferred_language if customer else "en"

        # 1. Hard Do-Not-Call gate — NEVER initiate an automated call!
        if customer is not None and customer.do_not_call:
            counters["skipped_dnc"] += 1
            skipped_dnc_customers.append(visit.customer_id)
            results.append(
                {
                    "visit_id": visit.visit_id,
                    "customer_id": visit.customer_id,
                    "customer_name": customer_name,
                    "status": visit.status,
                    "outcome": "skipped_dnc",
                    "reason": "Customer flagged Do Not Call — automated call skipped; visit preserved.",
                }
            )
            continue

        # 2. Skip already finalized visits (unless caller explicitly includes unconfirmed)
        eligible_statuses = {"scheduled", "pending_followup"}
        if include_previously_unconfirmed:
            eligible_statuses.add("unconfirmed")

        if visit.status not in eligible_statuses:
            counters["skipped_already_finalized"] += 1
            results.append(
                {
                    "visit_id": visit.visit_id,
                    "customer_id": visit.customer_id,
                    "customer_name": customer_name,
                    "status": visit.status,
                    "outcome": "skipped_already_finalized",
                    "reason": f"Visit already in status '{visit.status}'.",
                }
            )
            continue

        # 3. Dry-run preview (zero DB mutations, zero workflow invocations)
        if scenario == "dry_run":
            results.append(
                {
                    "visit_id": visit.visit_id,
                    "customer_id": visit.customer_id,
                    "customer_name": customer_name,
                    "status": visit.status,
                    "outcome": "would_call",
                    "planned_steps": _REALISTIC_MIX_PLAN.get(
                        visit.visit_id, [{"channel": "dtmf", "value": "1", "language": lang}]
                    ),
                    "reason": "Eligible non-DNC visit queued for confirmation call.",
                }
            )
            continue

        # 4. Execute through real LangGraph call session orchestration
        steps = (
            _REALISTIC_MIX_PLAN.get(
                visit.visit_id, [{"channel": "dtmf", "value": "1", "language": lang}]
            )
            if scenario == "realistic_mix"
            else [{"channel": "dtmf", "value": "1", "language": lang}]
        )

        try:
            session_state = session_service.start_call_session(
                db,
                visit_id=visit.visit_id,
                language=steps[0].get("language", lang),
                is_test_fixture=False,
            )
            session_id = session_state["session_id"]

            for step in steps:
                ch = step["channel"]
                if ch == "no_answer":
                    session_state = session_service.simulate_no_answer(db, session_id)
                else:
                    session_state = session_service.submit_call_input(
                        db,
                        session_id=session_id,
                        channel=ch,
                        value=step["value"],
                        language=step.get("language", lang),
                    )
                if session_state.get("status") in ("interrupted_human_review", "ended"):
                    break

            final_status = str(session_state.get("confirmation_status") or visit.status)
            counters["processed"] += 1
            _classify_tally(final_status, counters)
            results.append(
                {
                    "visit_id": visit.visit_id,
                    "customer_id": visit.customer_id,
                    "customer_name": customer_name,
                    "session_id": session_id,
                    "status": final_status,
                    "outcome": session_state.get("call_outcome") or final_status,
                    "do_not_call": bool(session_state.get("do_not_call", False)),
                    "human_review_case_id": session_state.get("human_review_case_id"),
                    "reason": session_state.get("decision_reason") or "",
                    "trace_url": session_state.get("trace_url"),
                }
            )
        except Exception as exc:
            logger.exception("Campaign execution failed for visit '%s'", visit.visit_id)
            counters["errors"] += 1
            results.append(
                {
                    "visit_id": visit.visit_id,
                    "customer_id": visit.customer_id,
                    "customer_name": customer_name,
                    "status": visit.status,
                    "outcome": "error",
                    "reason": f"Campaign turn failed ({type(exc).__name__}); booking preserved.",
                }
            )

    eligible_preview = sum(1 for r in results if r.get("outcome") == "would_call")
    summary_text = (
        f"Dry-run preview for {target_date.isoformat()}: {eligible_preview} eligible, "
        f"{counters['skipped_dnc']} skipped (DNC)."
        if scenario == "dry_run"
        else (
            f"Campaign '{scenario}' completed for {target_date.isoformat()}: "
            f"{counters['processed']} processed, {counters['confirmed']} confirmed, "
            f"{counters['cancelled']} cancelled, {counters['rescheduled']} rescheduled, "
            f"{counters['human_review']} escalated, {counters['unconfirmed']} unconfirmed, "
            f"{counters['dnc_recorded']} DNC recorded, {counters['skipped_dnc']} skipped (DNC)."
        )
    )

    return {
        "scenario": scenario,
        "date": target_date.isoformat(),
        "is_simulation": True,
        **counters,
        "total_processed": counters["processed"],
        "pending_followup": counters["unconfirmed"],
        "eligible_count": eligible_preview if scenario == "dry_run" else counters["processed"],
        "skipped_dnc_customers": skipped_dnc_customers,
        "summary": summary_text,
        "results": results,
    }
