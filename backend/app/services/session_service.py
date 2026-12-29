"""Call session orchestration, durable state reconstruction, and SSE streaming."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import redact_secrets, sanitize_user_text
from app.core.timezone import now_ist, tomorrow_ist
from app.graph.state import build_initial_state
from app.graph.workflow import get_thread_state, run_voiceops_turn
from app.repositories import mongo_repo, visit_repo
from app.schemas.contracts import CallSessionResponse, LanguageCode

logger = get_logger(__name__)

_lock = threading.Lock()
_SESSIONS: dict[str, dict[str, Any]] = {}
_SUBSCRIBERS: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any] | None]]]] = {}
_MAX_IN_MEMORY_SESSIONS = 200

_TERMINAL_SSE_STATUSES = frozenset({"ended"})


class SessionError(Exception):
    """Domain error with explicit HTTP status code for API routers."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


def _event_fingerprint(ev: dict[str, Any]) -> str:
    return f"{ev.get('node_name')}|{ev.get('status')}|{ev.get('timestamp')}|{ev.get('summary')}"


def _normalize_language(lang: str | LanguageCode | None, fallback: str = "en") -> str:
    raw = lang.value if isinstance(lang, LanguageCode) else (lang or fallback)
    cleaned = str(raw).strip().lower()
    return cleaned if cleaned in ("en", "hi", "hinglish") else "en"


def _prune_sessions_locked() -> None:
    if len(_SESSIONS) <= _MAX_IN_MEMORY_SESSIONS:
        return
    ordered = sorted(
        _SESSIONS.items(),
        key=lambda item: item[1].get("updated_at") or item[1].get("created_at") or "",
    )
    overflow = len(_SESSIONS) - _MAX_IN_MEMORY_SESSIONS
    for sid, _ in ordered[:overflow]:
        if not _SUBSCRIBERS.get(sid):
            _SESSIONS.pop(sid, None)


def _publish_events(session_id: str, events: list[dict[str, Any]], close_stream: bool = False) -> None:
    with _lock:
        subs = list(_SUBSCRIBERS.get(session_id) or [])
    for loop, queue in subs:
        for ev in events:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, ev)
            except RuntimeError:
                pass
        if close_stream:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except RuntimeError:
                pass


def _state_to_response_dict(
    state: dict[str, Any],
    *,
    session_id: str,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    now_iso = now_ist().isoformat()
    status = str(state.get("session_status") or "awaiting_input")
    if state.get("interrupted"):
        status = "interrupted_human_review"
    allowed_statuses = {
        "active",
        "awaiting_input",
        "interrupted_human_review",
        "completed",
        "ended",
        "error",
    }
    if status not in allowed_statuses:
        status = "awaiting_input"

    confirmation_status = str(
        state.get("decision_status")
        or state.get("prior_confirmation_status")
        or "pending_followup"
    )
    lang = _normalize_language(state.get("preferred_language"))

    resp = CallSessionResponse(
        session_id=session_id,
        thread_id=str(state.get("thread_id") or session_id),
        visit_id=str(state.get("visit_id") or ""),
        customer_id=str(state.get("customer_id") or ""),
        customer_name=str(state.get("customer_name") or "Customer"),
        appliance_type=str(state.get("appliance_type") or "appliance"),
        scheduled_date=str(state.get("scheduled_date") or tomorrow_ist().isoformat()),
        scheduled_slot=state.get("scheduled_slot"),
        technician_name=state.get("technician_name"),
        language=LanguageCode(lang),
        status=status,  # type: ignore[arg-type]
        call_outcome=state.get("calling_outcome"),
        confirmation_status=confirmation_status,
        do_not_call=bool(state.get("do_not_call", False)),
        retry_count=int(state.get("retry_count") or 0),
        clarification_count=int(state.get("clarification_count") or 0),
        latest_agent_message=str(state.get("latest_agent_message") or ""),
        extracted_details=state.get("extracted_details"),
        decision_reason=state.get("decision_reason"),
        rag_result=state.get("rag_result"),
        human_review_case_id=state.get("human_review_case_id"),
        available_alternatives=list(state.get("available_alternatives") or []),
        trace_id=state.get("trace_id"),
        trace_url=state.get("trace_url"),
        llm_mode=str(state.get("llm_mode") or settings.effective_llm_mode),
        is_simulation=True,
        turns=list(state.get("turns") or []),
        node_events=list(state.get("node_events") or []),
    ).model_dump(mode="json")

    resp["is_test_fixture"] = bool(state.get("is_test_fixture", False))
    resp["created_at"] = created_at or now_iso
    resp["updated_at"] = updated_at or now_iso
    if state.get("error"):
        resp["error"] = redact_secrets(str(state["error"]))
    if state.get("db_changes"):
        resp["db_changes"] = state["db_changes"]
    return resp


def _store_session_record(session_id: str, state: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Update the in-memory session registry and return `(response_dict, new_node_events)`."""
    now_iso = now_ist().isoformat()
    with _lock:
        existing = _SESSIONS.get(session_id)
        created_at = existing.get("created_at") if existing else now_iso
        prev_fps = {_event_fingerprint(e) for e in (existing.get("node_events") or [])} if existing else set()

        record = _state_to_response_dict(
            state,
            session_id=session_id,
            created_at=created_at,
            updated_at=now_iso,
        )
        # Preserve original state snapshot pieces needed for multi-turn continuation
        record["_technician_id"] = state.get("technician_id")
        record["_prior_confirmation_status"] = (
            state.get("prior_confirmation_status")
            or state.get("decision_status")
            or "pending_followup"
        )
        record["_llm_mode"] = state.get("llm_mode") or record["llm_mode"]
        _SESSIONS[session_id] = record
        _prune_sessions_locked()

        new_events = [
            ev for ev in (record.get("node_events") or []) if _event_fingerprint(ev) not in prev_fps
        ]

    public = {k: v for k, v in record.items() if not k.startswith("_")}
    return public, new_events


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if not k.startswith("_")}


def _reconstruct_session(db: Session, session_id: str) -> dict[str, Any] | None:
    """Reconstruct session state from LangGraph checkpointer + PG + MongoDB after restart."""
    checkpoint = get_thread_state(session_id)
    if checkpoint:
        public, _ = _store_session_record(session_id, checkpoint)
        return public

    # Fall back to PostgreSQL `call_responses` + `visits` + MongoDB transcript
    responses = visit_repo.list_call_responses(
        db, session_id=session_id, include_fixtures=True, limit=50
    )
    if not responses:
        return None

    ordered = list(reversed(responses))
    latest = ordered[-1]
    visit = visit_repo.get_visit_with_relations(db, latest.visit_id)
    mongo_tx = mongo_repo.get_transcript_for_session(session_id=session_id)

    turns: list[dict[str, Any]] = []
    if mongo_tx and isinstance(mongo_tx.get("turns"), list):
        turns = list(mongo_tx["turns"])
    else:
        for idx, r in enumerate(ordered, start=1):
            if r.raw_input:
                turns.append(
                    {
                        "turn_index": len(turns) + 1,
                        "role": "user",
                        "channel": r.channel,
                        "text": r.raw_input,
                        "content": r.raw_input,
                        "language": r.language,
                        "timestamp": r.created_at.isoformat() if r.created_at else None,
                    }
                )
            if r.agent_message:
                turns.append(
                    {
                        "turn_index": len(turns) + 1,
                        "role": "assistant",
                        "channel": "system",
                        "text": r.agent_message,
                        "content": r.agent_message,
                        "language": r.language,
                        "timestamp": r.created_at.isoformat() if r.created_at else None,
                    }
                )

    derived_status = "completed"
    if visit is not None:
        if visit.status in ("human_review", "safety_escalated"):
            derived_status = "interrupted_human_review"
        elif visit.status == "dnc_paused":
            derived_status = "ended"
        elif latest.call_outcome in ("prompted", "invalid_dtmf", "awaiting_input"):
            derived_status = "awaiting_input"

    state = build_initial_state(
        session_id=session_id,
        thread_id=latest.thread_id or session_id,
        visit_id=latest.visit_id,
        customer_id=latest.customer_id,
        customer_name=visit.customer.full_name if visit and visit.customer else "Customer",
        appliance_type=visit.appliance_type if visit else "appliance",
        scheduled_date=visit.scheduled_date.isoformat() if visit else tomorrow_ist().isoformat(),
        scheduled_slot=(
            visit.slot.slot_label
            if visit and visit.slot
            else (visit.preferred_time_slot if visit else None)
        ),
        technician_id=visit.technician_id if visit else None,
        technician_name=visit.technician.full_name if visit and visit.technician else None,
        preferred_language=latest.language or "en",
        do_not_call=bool(visit.customer.do_not_call) if visit and visit.customer else False,
        prior_confirmation_status=latest.confirmation_status or (visit.status if visit else "pending_followup"),
        decision_status=latest.confirmation_status or (visit.status if visit else "pending_followup"),
        decision_reason=latest.decision_reason,
        retry_count=int(latest.retry_count or 0),
        calling_outcome=latest.call_outcome,
        latest_agent_message=latest.agent_message or "",
        extracted_details=latest.extracted_json,
        turns=turns,
        node_events=[],
        trace_id=latest.trace_id,
        llm_mode=latest.llm_mode or get_settings().effective_llm_mode,
        is_test_fixture=bool(latest.is_test_fixture),
        session_status=derived_status,
    )
    public, _ = _store_session_record(session_id, state)
    return public


def _get_internal_or_reconstruct(db: Session, session_id: str) -> dict[str, Any]:
    with _lock:
        record = _SESSIONS.get(session_id)
        if record is not None:
            return dict(record)
    rebuilt = _reconstruct_session(db, session_id)
    if rebuilt is None:
        raise SessionError(404, "session_not_found", f"Call session '{session_id}' not found.")
    with _lock:
        return dict(_SESSIONS[session_id])


def start_call_session(
    db: Session,
    visit_id: str,
    language: str | LanguageCode = "en",
    is_test_fixture: bool = False,
    inject_error: bool = False,
    llm_mode: str | None = None,
) -> dict[str, Any]:
    """Start a new simulated outbound call session via the real LangGraph workflow."""
    visit = visit_repo.get_visit_with_relations(db, visit_id)
    if visit is None:
        raise SessionError(404, "visit_not_found", f"Visit '{visit_id}' not found.")

    if bool(visit.is_test_fixture) and not is_test_fixture:
        is_test_fixture = True

    settings = get_settings()
    resolved_llm_mode = llm_mode or settings.effective_llm_mode
    lang_code = _normalize_language(
        language, fallback=visit.customer.preferred_language if visit.customer else "en"
    )
    session_id = f"CALL-{uuid.uuid4().hex[:10].upper()}"
    thread_id = session_id

    initial_state = build_initial_state(
        session_id=session_id,
        thread_id=thread_id,
        visit_id=visit.visit_id,
        customer_id=visit.customer_id,
        customer_name=visit.customer.full_name if visit.customer else "Customer",
        preferred_language=lang_code,
        appliance_type=visit.appliance_type,
        scheduled_date=visit.scheduled_date.isoformat(),
        scheduled_slot=visit.slot.slot_label if visit.slot else visit.preferred_time_slot,
        technician_id=visit.technician_id,
        technician_name=visit.technician.full_name if visit.technician else None,
        is_test_fixture=bool(visit.is_test_fixture or is_test_fixture),
        do_not_call=bool(visit.customer.do_not_call) if visit.customer else False,
        prior_confirmation_status=visit.status,
        input_channel="start",
        input_value="",
        llm_mode=resolved_llm_mode,
        inject_error=inject_error,
        persist_to_db=True,
    )

    result_state = run_voiceops_turn(initial_state, thread_id=thread_id)
    public, new_events = _store_session_record(session_id, result_state)
    _publish_events(session_id, new_events, close_stream=False)
    return public


def submit_call_input(
    db: Session,
    session_id: str,
    channel: str,
    value: str,
    language: str | LanguageCode | None = None,
    idempotency_key: str | None = None,
    inject_error: bool = False,
    llm_mode: str | None = None,
) -> dict[str, Any]:
    """Process a DTMF, text, or speech turn inside an existing call session."""
    clean_channel = str(channel).strip().lower()
    if clean_channel not in ("dtmf", "text", "speech"):
        raise SessionError(
            400,
            "invalid_channel",
            f"Channel '{channel}' is invalid; expected 'dtmf', 'text', or 'speech'.",
        )

    clean_value = sanitize_user_text(str(value or ""), max_len=2000)
    if not clean_value:
        raise SessionError(400, "empty_input", "Call input value cannot be empty.")

    record = _get_internal_or_reconstruct(db, session_id)
    current_status = record.get("status")
    if current_status == "ended":
        raise SessionError(
            409,
            "session_ended",
            f"Call session '{session_id}' has already ended.",
        )
    if current_status == "interrupted_human_review":
        raise SessionError(
            409,
            "session_interrupted_human_review",
            (
                f"Call session '{session_id}' is paused awaiting human review "
                f"(case {record.get('human_review_case_id') or 'pending'}). "
                "Resolve the human review case before sending further input."
            ),
        )

    lang_code = _normalize_language(language, fallback=str(record.get("language") or "en"))
    effective_llm = llm_mode or record.get("_llm_mode") or record.get("llm_mode") or get_settings().effective_llm_mode
    thread_id = str(record.get("thread_id") or session_id)

    turn_state: dict[str, Any] = {
        "session_id": session_id,
        "thread_id": thread_id,
        "visit_id": record.get("visit_id"),
        "customer_id": record.get("customer_id"),
        "customer_name": record.get("customer_name"),
        "appliance_type": record.get("appliance_type"),
        "scheduled_date": record.get("scheduled_date"),
        "scheduled_slot": record.get("scheduled_slot"),
        "technician_id": record.get("_technician_id"),
        "technician_name": record.get("technician_name"),
        "preferred_language": lang_code,
        "is_test_fixture": bool(record.get("is_test_fixture", False)),
        "do_not_call": bool(record.get("do_not_call", False)),
        "prior_confirmation_status": record.get("_prior_confirmation_status")
        or record.get("confirmation_status")
        or "pending_followup",
        "retry_count": int(record.get("retry_count") or 0),
        "clarification_count": int(record.get("clarification_count") or 0),
        "turns": list(record.get("turns") or []),
        "node_events": list(record.get("node_events") or []),
        "input_channel": clean_channel,
        "input_value": clean_value,
        "idempotency_key": idempotency_key,
        "llm_mode": effective_llm,
        "inject_error": bool(inject_error),
        "human_resolution": None,
        "proposed_action": None,
        "persist_to_db": True,
    }

    result_state = run_voiceops_turn(turn_state, thread_id=thread_id)
    public, new_events = _store_session_record(session_id, result_state)
    _publish_events(session_id, new_events, close_stream=False)
    return public


def simulate_no_answer(db: Session, session_id: str) -> dict[str, Any]:
    """Simulate an unanswered outbound call (`no_answer`) without cancelling the slot."""
    record = _get_internal_or_reconstruct(db, session_id)
    if record.get("status") == "ended":
        raise SessionError(409, "session_ended", f"Call session '{session_id}' has already ended.")
    if record.get("status") == "interrupted_human_review":
        raise SessionError(
            409,
            "session_interrupted_human_review",
            f"Call session '{session_id}' is paused awaiting human review.",
        )

    thread_id = str(record.get("thread_id") or session_id)
    turn_state: dict[str, Any] = {
        "session_id": session_id,
        "thread_id": thread_id,
        "visit_id": record.get("visit_id"),
        "customer_id": record.get("customer_id"),
        "customer_name": record.get("customer_name"),
        "appliance_type": record.get("appliance_type"),
        "scheduled_date": record.get("scheduled_date"),
        "scheduled_slot": record.get("scheduled_slot"),
        "technician_id": record.get("_technician_id"),
        "technician_name": record.get("technician_name"),
        "preferred_language": record.get("language") or "en",
        "is_test_fixture": bool(record.get("is_test_fixture", False)),
        "do_not_call": bool(record.get("do_not_call", False)),
        "prior_confirmation_status": record.get("_prior_confirmation_status")
        or record.get("confirmation_status")
        or "pending_followup",
        "retry_count": int(record.get("retry_count") or 0),
        "clarification_count": int(record.get("clarification_count") or 0),
        "turns": list(record.get("turns") or []),
        "node_events": list(record.get("node_events") or []),
        "input_channel": "no_answer",
        "input_value": "",
        "llm_mode": record.get("_llm_mode") or get_settings().effective_llm_mode,
        "inject_error": False,
        "human_resolution": None,
        "proposed_action": None,
        "persist_to_db": True,
    }

    result_state = run_voiceops_turn(turn_state, thread_id=thread_id)
    public, new_events = _store_session_record(session_id, result_state)
    _publish_events(session_id, new_events, close_stream=False)
    return public


def end_call_session(db: Session, session_id: str) -> dict[str, Any]:
    """Close a call session cleanly without silently altering the underlying visit status."""
    record = _get_internal_or_reconstruct(db, session_id)
    now_iso = now_ist().isoformat()

    with _lock:
        stored = _SESSIONS.get(session_id)
        if stored is None:
            stored = dict(record)
            _SESSIONS[session_id] = stored
        stored["status"] = "ended"
        stored["updated_at"] = now_iso
        end_event = {
            "node_name": "session_end",
            "agent_name": "SessionManager",
            "status": "completed",
            "route_taken": "__end__",
            "summary": "Call session closed by operator without altering existing booking status.",
            "duration_ms": 0,
            "error": None,
            "timestamp": now_iso,
        }
        events = list(stored.get("node_events") or [])
        events.append(end_event)
        stored["node_events"] = events
        public = _public_record(stored)

    _publish_events(session_id, [end_event], close_stream=True)
    return public


def sync_session_after_resume(session_id: str | None, resumed_state: dict[str, Any]) -> None:
    """Keep the session registry and live SSE subscribers in sync after HITL resume."""
    if not session_id:
        return
    try:
        _, new_events = _store_session_record(session_id, resumed_state)
        _publish_events(session_id, new_events, close_stream=False)
    except Exception as exc:
        logger.warning("Could not sync resumed session '%s': %s", session_id, exc)


def get_call_session(db: Session, session_id: str) -> dict[str, Any]:
    """Fetch a call session from memory or durably reconstruct it from checkpoint/DB."""
    with _lock:
        record = _SESSIONS.get(session_id)
        if record is not None:
            return _public_record(record)
    rebuilt = _reconstruct_session(db, session_id)
    if rebuilt is None:
        raise SessionError(404, "session_not_found", f"Call session '{session_id}' not found.")
    return rebuilt


def list_recent_sessions(
    db: Session | None = None,
    *,
    include_fixtures: bool = False,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Return recent call sessions for the Agent Workflow overlay selector."""
    safe_limit = max(1, min(int(limit), 100))
    with _lock:
        items = [
            _public_record(rec)
            for rec in _SESSIONS.values()
            if include_fixtures or not rec.get("is_test_fixture", False)
        ]
    items.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)

    if len(items) < safe_limit and db is not None:
        seen = {item["session_id"] for item in items}
        try:
            recent_rows = visit_repo.list_call_responses(
                db, include_fixtures=include_fixtures, limit=safe_limit * 3
            )
            for row in recent_rows:
                if row.session_id in seen:
                    continue
                seen.add(row.session_id)
                rebuilt = _reconstruct_session(db, row.session_id)
                if rebuilt is not None:
                    items.append(rebuilt)
                if len(items) >= safe_limit:
                    break
        except Exception as exc:
            logger.warning("Could not supplement recent sessions from DB: %s", exc)

    return items[:safe_limit]


async def subscribe_session_events(
    session_id: str,
    *,
    snapshot: dict[str, Any] | None = None,
    db: Session | None = None,
    heartbeat_seconds: float = 15.0,
) -> AsyncGenerator[str, None]:
    """Async SSE generator yielding real LangGraph `node_events` as `event: node_event`.

    Accepts a pre-fetched `snapshot` so FastAPI does not hold a PostgreSQL connection
    open for the lifetime of the SSE stream.
    """
    if snapshot is None:
        if db is not None:
            snapshot = get_call_session(db, session_id)
        else:
            with _lock:
                record = _SESSIONS.get(session_id)
                snapshot = _public_record(record) if record is not None else None
            if snapshot is None:
                raise SessionError(404, "session_not_found", f"Call session '{session_id}' not found.")
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    seen_fps: set[str] = set()

    with _lock:
        _SUBSCRIBERS.setdefault(session_id, []).append((loop, queue))

    try:
        # Replay existing LangGraph node events immediately on subscribe
        for ev in snapshot.get("node_events") or []:
            fp = _event_fingerprint(ev)
            if fp not in seen_fps:
                seen_fps.add(fp)
                yield f"event: node_event\ndata: {json.dumps(ev, default=str)}\n\n"

        # If already ended, close cleanly after replay
        if snapshot.get("status") in _TERMINAL_SSE_STATUSES:
            yield f"event: session_status\ndata: {json.dumps({'session_id': session_id, 'status': snapshot.get('status')})}\n\n"
            return

        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue

            if item is None:
                yield f"event: session_status\ndata: {json.dumps({'session_id': session_id, 'status': 'ended'})}\n\n"
                break

            fp = _event_fingerprint(item)
            if fp not in seen_fps:
                seen_fps.add(fp)
                yield f"event: node_event\ndata: {json.dumps(item, default=str)}\n\n"
    finally:
        with _lock:
            subs = _SUBSCRIBERS.get(session_id)
            if subs:
                _SUBSCRIBERS[session_id] = [(lp, q) for (lp, q) in subs if q is not queue]
                if not _SUBSCRIBERS[session_id]:
                    _SUBSCRIBERS.pop(session_id, None)
