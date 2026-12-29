"""Multilingual Detail Agent structured extraction pipeline (Gemini LangChain + deterministic mock)."""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.observability import build_trace_url, get_langsmith_status
from app.core.security import detect_prompt_injection, sanitize_user_text
from app.core.timezone import tomorrow_ist
from app.rag.guardrails import (
    apply_safety_and_policy_guardrails,
    detect_ambiguous_time,
    detect_contradiction,
    detect_do_not_call,
    detect_language,
    detect_repair_cost_question,
    detect_safety_hazard,
    extract_explicit_time_slot,
    get_safety_advice,
    get_slot_clarification_question,
)
from app.rag.llm_factory import get_llm, resolve_llm_mode, safe_error_text
from app.rag.prompts import build_detail_extraction_prompt
from app.schemas.contracts import (
    ConfirmationStatus,
    DetailExtraction,
    IntentType,
    LanguageCode,
    UrgencyLevel,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Deterministic mock NLP pattern helpers (EN + HI Devanagari + Hinglish)
# ---------------------------------------------------------------------------

_APPLIANCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("washing_machine", re.compile(r"\b(washing\s+machine|washer|washing)\b|वॉशिंग\s*मशीन|वाशिंग\s*मशीन", re.IGNORECASE)),
    ("refrigerator", re.compile(r"\b(refrigerator|fridge)\b|फ्रिज|रेफ्रिजरेटर", re.IGNORECASE)),
    ("ac", re.compile(r"\b(air\s+conditioner|a\.?c\.?)\b|एयर\s*कंडीशनर|एसी", re.IGNORECASE)),
    ("microwave", re.compile(r"\b(microwave(\s+oven)?|oven)\b|माइक्रोवेव|ओवन", re.IGNORECASE)),
    ("geyser", re.compile(r"\b(geyser|water\s+heater)\b|गीज़र|गीजर", re.IGNORECASE)),
    ("ro_purifier", re.compile(r"\b(ro\s+(water\s+)?purifier|water\s+purifier|purifier|\bro\b)\b|आरओ|वॉटर\s*प्यूरीफायर|प्यूरीफायर", re.IGNORECASE)),
)

_PROBLEM_SIGNAL_RE = re.compile(
    r"(awaaz|awaz|noise|noisy|vibrat|sound|kharab|not\s+working|stopped\s+working|won'?t\s+turn\s+on|"
    r"not\s+cooling|cooling\s+(nahi|kam|issue|problem)|not\s+heating|heating\s+(nahi|issue|problem)|"
    r"garam\s+nahi|band\s+(ho|pad)|leak|leaking|drip|dripping|water\s+coming|paani|"
    r"burning|smell|smoke|spark|shock|current|badboo|dhuan|short[\s-]?circuit|gas\s+leak|"
    r"drain|spin|door\s+lock|tripping|trip|error\s+code|low\s+flow|taste|filter|pump|"
    r"motor\s+mein|compressor|problem|issue|fault|broken|damaged|stuck|frost|"
    r"आवाज़|आवाज|खराब|काम\s*नहीं|कूलिंग\s*नहीं|गर्म\s*नहीं|लीक|बदबू|धुआं|स्पार्क|करंट)",
    re.IGNORECASE,
)

_LANDMARK_HINGLISH_RE = re.compile(
    r"(?:^|[,.;]\s*)(?:(?:mera\s+)?ghar\s+|landmark\s*[:=-]?\s*)?([A-Za-z0-9\s.'-]{2,60}?)\s+ke\s+paas(?:\s+hai|\s+hain)?(?:[,.!;\s]|$)",
    re.IGNORECASE,
)
_LANDMARK_EN_RE = re.compile(
    r"(?:^|[,.;\s])(?:(?:my\s+)?(?:house|home|flat|place|address)\s+is\s+)?(?:near|opposite|beside|next\s+to|behind|landmark\s*[:=-]?)\s+([A-Za-z0-9\s.'-]{2,60}?)(?:[,.!;]|$)",
    re.IGNORECASE,
)
_LANDMARK_HI_RE = re.compile(
    r"(?:घर\s+)?([^\s,.।]+(?:\s+[^\s,.।]+){0,4})\s+के\s+पास",
)

_CANCEL_RE = re.compile(
    r"^\s*2\s*$|\b(cancel(\s+it|\s+my\s+visit|\s+tomorrow)?|cancel\s+kar(\s+do|\s+dena|\s+dijiye)?|"
    r"radd(\s+kar\s+do)?|don'?t\s+come|do\s+not\s+come|mat\s+aana)\b|रद्द|कैंसल|मत\s*आना",
    re.IGNORECASE,
)
_RESCHEDULE_RE = re.compile(
    r"^\s*3\s*$|\b(reschedul(e|ing)|re-schedule|shift(\s+to|\s+it)?|move(\s+it|\s+my\s+visit)?\s+to|"
    r"change\s+(the\s+)?(time|slot|visit)|postpone|another\s+slot|later\s+slot|different\s+slot|"
    r"samay\s+badal|slot\s+badal|badal\s+do|time\s+change|dusre\s+slot)\b|रीशेड्यूल|समय\s*बदल|स्लॉट\s*बदल",
    re.IGNORECASE,
)
_CONFIRM_RE = re.compile(
    r"^\s*1\s*$|\b(confirm(ed|ing)?|yes|yeah|yep|yup|sure|okay|ok|fine|sounds\s+good|works\s+for\s+me|"
    r"i'?ll\s+be\s+(home|there|available)|please\s+come|come\s+tomorrow|see\s+you|"
    r"haan|ha|ji\s+haan|theek\s+hai|thik\s+hai|aa\s+jao|aa\s+jana|dekhne\s+aana|pakka)\b|"
    r"कन्फर्म|कनफर्म|हाँ|हां|जी\s*हाँ|ठीक\s*है|आ\s*जाओ|आ\s*जाइए",
    re.IGNORECASE,
)
_HIGH_URGENCY_RE = re.compile(
    r"\b(urgent|urgently|asap|immediately|right\s+now|today\s+itself|emergency|jaldi|turant|abhi|"
    r"spoiling|flooding|major\s+leak|burst|elderly|baby|patient|medicine)\b|तुरंत|जल्दी|अत्यावश्यक",
    re.IGNORECASE,
)
_LOW_URGENCY_RE = re.compile(r"\b(no\s+rush|not\s+urgent|whenever\s+convenient|fursat\s+mein)\b", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_RELATIVE_TOMORROW_RE = re.compile(r"\b(tomorrow|tmrw|tmr|kal)\b|कल", re.IGNORECASE)


def _format_history_for_prompt(conversation_history: list[dict[str, Any]] | None) -> str:
    if not conversation_history:
        return "None"
    lines: list[str] = []
    for item in conversation_history[-10:]:
        if not isinstance(item, dict):
            continue
        role = sanitize_user_text(str(item.get("role") or item.get("speaker") or "turn"), max_len=40)
        content = sanitize_user_text(str(item.get("content") or item.get("text") or item.get("value") or ""), max_len=400)
        channel = item.get("channel")
        prefix = f"{role} ({channel})" if channel else role
        lines.append(f"- {prefix}: {content}")
    return "\n".join(lines) if lines else "None"


def _extract_appliance(text: str) -> str | None:
    for canonical, pat in _APPLIANCE_PATTERNS:
        if pat.search(text):
            return canonical
    return None


def _extract_landmark(text: str) -> str | None:
    for pat in (_LANDMARK_HINGLISH_RE, _LANDMARK_EN_RE, _LANDMARK_HI_RE):
        match = pat.search(text)
        if match:
            candidate = match.group(1).strip(" .,-:;")
            # Strip leading boilerplate words like "ghar", "mera ghar", "house"
            candidate = re.sub(r"^(?:mera\s+|mere\s+|meri\s+)?(?:ghar|house|home|place)\s+", "", candidate, flags=re.IGNORECASE).strip()
            if 2 <= len(candidate) <= 60:
                return candidate
    return None


def _extract_problem(text: str) -> str | None:
    clauses = re.split(r"[,;\n।]+|\band\s+(?=(?:my\s+home|ghar|near|landmark)\b)", text, flags=re.IGNORECASE)
    matched: list[str] = []
    for clause in clauses:
        cleaned = clause.strip(" .")
        if not cleaned:
            continue
        if _PROBLEM_SIGNAL_RE.search(cleaned):
            # Avoid including landmark-only phrases or pure "I confirm" prefixes
            if re.search(r"\bke\s+paas\b", cleaned, re.IGNORECASE) and not re.search(
                r"(awaaz|leak|badboo|dhuan|spark|shock|kharab|band|cooling|heating)", cleaned, re.IGNORECASE
            ):
                continue
            cleaned = re.sub(
                r"^(?:kal\s+)?(?:washing\s+machine|refrigerator|fridge|ac|microwave|geyser|ro\s+purifier)\s+dekhne\s+aana\s*",
                "",
                cleaned,
                flags=re.IGNORECASE,
            ).strip(" .,-")
            if cleaned:
                matched.append(cleaned)
    if not matched:
        return None
    return "; ".join(matched)[:240]


def _mock_extract(
    utterance: str,
    customer_id: str | None,
    visit_id: str | None,
    resolved_language: LanguageCode,
    prior_status: str | None,
    conversation_history: list[dict[str, Any]] | None,
    tomorrow_date: str,
) -> DetailExtraction:
    """Deterministic multilingual rule-based extractor implementing the exact DetailExtraction contract."""
    explicit_facts: list[str] = []
    inferred_fields: list[str] = []

    appliance = _extract_appliance(utterance)
    if appliance:
        explicit_facts.append(f"appliance_type={appliance}")

    problem = _extract_problem(utterance)
    if problem:
        explicit_facts.append(f"problem={problem}")

    landmark = _extract_landmark(utterance)
    if landmark:
        explicit_facts.append(f"landmark={landmark}")

    # Date resolution
    preferred_date: str | None = None
    iso_match = _ISO_DATE_RE.search(utterance)
    if iso_match:
        preferred_date = iso_match.group(1)
        explicit_facts.append(f"preferred_date={preferred_date}")
    elif _RELATIVE_TOMORROW_RE.search(utterance):
        preferred_date = tomorrow_date
        inferred_fields.append("preferred_date")

    # Slot extraction vs ambiguity
    explicit_slot = extract_explicit_time_slot(utterance)
    ambiguous_time, _ = detect_ambiguous_time(utterance)
    if explicit_slot:
        explicit_facts.append(f"preferred_time_slot={explicit_slot}")

    # High-level policy signals
    safety_hit, _ = detect_safety_hazard(utterance)
    dnc_hit, _ = detect_do_not_call(utterance)
    cost_hit, _ = detect_repair_cost_question(utterance)
    contradiction_hit, _ = detect_contradiction(
        utterance, prior_status=prior_status, conversation_history=conversation_history
    )

    # Urgency
    urgency = UrgencyLevel.NORMAL
    if safety_hit:
        urgency = UrgencyLevel.CRITICAL
    elif _HIGH_URGENCY_RE.search(utterance):
        urgency = UrgencyLevel.HIGH
    elif _LOW_URGENCY_RE.search(utterance):
        urgency = UrgencyLevel.LOW

    # Determine intent, confirmation_status, clarification_required, confidence
    intent = IntentType.UNKNOWN
    status = ConfirmationStatus.UNCONFIRMED
    clarification_required = False
    clarification_question: str | None = None
    confidence = 0.55
    additional_notes: str | None = None

    if safety_hit:
        intent = IntentType.SAFETY_EMERGENCY
        status = ConfirmationStatus.SAFETY_ESCALATED
        confidence = 0.96
        explicit_facts.append("safety_hazard_reported")
        additional_notes = get_safety_advice(resolved_language)
    elif dnc_hit:
        intent = IntentType.DO_NOT_CALL
        status = ConfirmationStatus.DNC_PAUSED
        confidence = 0.97
        explicit_facts.append("do_not_call_requested")
        additional_notes = "Customer requested no further automated calls; visit record preserved."
    elif contradiction_hit:
        intent = IntentType.CANCEL if _CANCEL_RE.search(utterance) else IntentType.RESCHEDULE
        status = ConfirmationStatus.HUMAN_REVIEW
        clarification_required = True
        confidence = 0.88
        explicit_facts.append("availability_reversal_after_confirmation")
        inferred_fields.append("confirmation_status")
    elif cost_hit or ("?" in utterance and not _CONFIRM_RE.search(utterance) and not _CANCEL_RE.search(utterance) and not _RESCHEDULE_RE.search(utterance)):
        intent = IntentType.ASK_QUESTION
        status = ConfirmationStatus.UNCONFIRMED
        confidence = 0.86
        explicit_facts.append("customer_asked_question")
        if cost_hit:
            additional_notes = "Repair cost inquiry requires RAG inspection-fee lookup and human quote escalation."
    elif _CANCEL_RE.search(utterance):
        intent = IntentType.CANCEL
        status = ConfirmationStatus.CANCELLED
        confidence = 0.93
        explicit_facts.append("cancellation_requested")
    elif _RESCHEDULE_RE.search(utterance):
        intent = IntentType.RESCHEDULE
        status = ConfirmationStatus.RESCHEDULE_REQUESTED
        if explicit_slot is None:
            clarification_required = True
            clarification_question = get_slot_clarification_question(resolved_language)
            confidence = 0.78
        else:
            confidence = 0.92
        explicit_facts.append("reschedule_requested")
    elif ambiguous_time and explicit_slot is None:
        intent = IntentType.AMBIGUOUS
        status = ConfirmationStatus.UNCONFIRMED
        clarification_required = True
        clarification_question = get_slot_clarification_question(resolved_language)
        confidence = 0.72
        explicit_facts.append("ambiguous_time_preference")
    elif _CONFIRM_RE.search(utterance):
        intent = IntentType.CONFIRM
        # When customer describes a visit request/problem without specifying an exact slot,
        # keep clarification_required=True so the flow clarifies the 2-hour slot window.
        if (problem or landmark) and explicit_slot is None and not re.fullmatch(r"\s*(1|yes|confirm|haan|ji\s+haan)[.!।]?\s*", utterance, re.IGNORECASE):
            status = ConfirmationStatus.UNCONFIRMED
            clarification_required = True
            clarification_question = get_slot_clarification_question(resolved_language)
            confidence = 0.84
        elif re.fullmatch(r"\s*(yes|haan|ok|okay|sure|yes,?\s*tomorrow\s*works)[.!।]?\s*", utterance, re.IGNORECASE) and not appliance and not explicit_slot:
            # Bare confirmation of an already-scheduled visit vs missing info
            status = ConfirmationStatus.CONFIRMED
            confidence = 0.86
        else:
            status = ConfirmationStatus.CONFIRMED
            confidence = 0.91
        explicit_facts.append("visit_confirmation_signal")
    else:
        intent = IntentType.UNKNOWN
        status = ConfirmationStatus.UNCONFIRMED
        clarification_required = True
        confidence = 0.42
        clarification_question = (
            "कृपया बताएं: आप कल की विज़िट कन्फर्म (1), रद्द (2), या रीशेड्यूल (3) करना चाहते हैं? कृपया उपकरण और स्लॉट भी बताएं।"
            if resolved_language == LanguageCode.HI
            else (
                "Please bataiye: aap kal ki visit confirm (1), cancel (2), ya reschedule (3) karna chahte hain? Appliance aur exact slot bhi share karein."
                if resolved_language == LanguageCode.HINGLISH
                else "Could you please clarify whether you want to confirm (1), cancel (2), or reschedule (3) your visit, and share your appliance issue and preferred time slot?"
            )
        )

    extraction = DetailExtraction(
        customer_id=customer_id,
        visit_id=visit_id,
        intent=intent,
        confirmation_status=status,
        appliance_type=appliance,
        appliance_problem=problem,
        landmark=landmark,
        preferred_date=preferred_date,
        preferred_time_slot=explicit_slot,
        urgency=urgency,
        language=resolved_language,
        clarification_required=clarification_required,
        clarification_question=clarification_question,
        confidence=confidence,
        do_not_call=dnc_hit,
        safety_hazard_detected=safety_hit,
        contradiction_detected=contradiction_hit,
        explicit_facts=explicit_facts,
        inferred_fields=inferred_fields,
        additional_notes=additional_notes,
    )
    return extraction


def extract_customer_details(
    utterance: str,
    customer_id: str | None = None,
    visit_id: str | None = None,
    language: str | None = None,
    prior_status: str | None = None,
    conversation_history: list[dict[str, Any]] | None = None,
    tomorrow_date: str | None = None,
    llm_mode: str | None = None,
    inject_error: bool = False,
) -> tuple[DetailExtraction, dict[str, Any]]:
    """Extract validated DetailExtraction from an EN/HI/Hinglish customer utterance.

    In 'gemini' mode, runs a genuine LangChain `prompt | llm.with_structured_output(DetailExtraction)`
    chain traced natively by LangSmith. In 'mock' mode, runs the deterministic multilingual adapter.
    Deterministic safety/policy/contradiction/slot guardrails run after BOTH modes.

    Returns:
        (DetailExtraction, metadata_dict)
    """
    started = time.perf_counter()
    settings = get_settings()
    clean_utterance = sanitize_user_text(utterance)
    resolved_tomorrow = tomorrow_date or tomorrow_ist().isoformat()
    resolved_lang = detect_language(clean_utterance, hint=language)
    injection_flagged = detect_prompt_injection(clean_utterance)

    try:
        effective_mode = resolve_llm_mode(llm_mode)
    except ValueError:
        effective_mode = settings.effective_llm_mode

    langsmith_enabled = get_langsmith_status().get("enabled", False)
    run_id = uuid.uuid4() if langsmith_enabled else None

    metadata: dict[str, Any] = {
        "ok": True,
        "model_mode": effective_mode,
        "model_name": settings.gemini_model if effective_mode == "gemini" else "deterministic-mock-v1",
        "latency_ms": 0,
        "guardrails_triggered": [],
        "error": None,
        "error_type": None,
        "fault_injected": False,
        "prompt_injection_detected": injection_flagged,
        "trace_run_id": str(run_id) if run_id else None,
        "trace_url": build_trace_url(str(run_id)) if run_id else None,
        "tomorrow_date": resolved_tomorrow,
    }

    # Controllable fault-injection path for Test Lab / honest LangSmith failed-trace verification.
    if inject_error:
        metadata["fault_injected"] = True
        try:
            prompt = build_detail_extraction_prompt()
            fault_llm = get_llm(llm_mode=effective_mode, inject_fault=True)
            chain = prompt | fault_llm
            invoke_config: dict[str, Any] = {
                "run_name": "detail_agent_fault_injected_trace",
                "tags": ["detail-agent", "fault-injection", "test-lab"],
                "metadata": {
                    "customer_id": customer_id,
                    "visit_id": visit_id,
                    "language": resolved_lang.value,
                },
            }
            if run_id is not None:
                invoke_config["run_id"] = run_id
            chain.invoke(
                {
                    "customer_id": customer_id or "UNKNOWN",
                    "visit_id": visit_id or "UNKNOWN",
                    "tomorrow_date": resolved_tomorrow,
                    "language": resolved_lang.value,
                    "prior_status": prior_status or "scheduled",
                    "conversation_history": _format_history_for_prompt(conversation_history),
                    "utterance": clean_utterance,
                },
                config=invoke_config,
            )
        except Exception as exc:
            err_text = safe_error_text(exc)
            metadata["ok"] = False
            metadata["error"] = err_text
            metadata["error_type"] = type(exc).__name__
            metadata["latency_ms"] = int((time.perf_counter() - started) * 1000)
            logger.warning("Controlled fault injection executed (error_type=%s): %s", type(exc).__name__, err_text)
            fallback = DetailExtraction(
                customer_id=customer_id,
                visit_id=visit_id,
                intent=IntentType.UNKNOWN,
                confirmation_status=ConfirmationStatus.HUMAN_REVIEW,
                language=resolved_lang,
                clarification_required=True,
                confidence=0.0,
                additional_notes=f"LLM extraction failed ({type(exc).__name__}); escalated to human review.",
            )
            fallback, triggered = apply_safety_and_policy_guardrails(
                fallback, clean_utterance, prior_status=prior_status, conversation_history=conversation_history
            )
            metadata["guardrails_triggered"] = triggered
            return fallback, metadata

    # Live Gemini LangChain structured extraction mode
    if effective_mode == "gemini":
        try:
            prompt = build_detail_extraction_prompt()
            llm = get_llm(llm_mode="gemini", temperature=0.0)
            structured_llm = llm.with_structured_output(DetailExtraction)
            chain = prompt | structured_llm
            invoke_config = {
                "run_name": "detail_agent_extract_gemini",
                "tags": ["detail-agent", "gemini", f"lang:{resolved_lang.value}"],
                "metadata": {
                    "customer_id": customer_id,
                    "visit_id": visit_id,
                    "prior_status": prior_status or "scheduled",
                    "model": settings.gemini_model,
                },
            }
            if run_id is not None:
                invoke_config["run_id"] = run_id

            raw_result = chain.invoke(
                {
                    "customer_id": customer_id or "UNKNOWN",
                    "visit_id": visit_id or "UNKNOWN",
                    "tomorrow_date": resolved_tomorrow,
                    "language": resolved_lang.value,
                    "prior_status": prior_status or "scheduled",
                    "conversation_history": _format_history_for_prompt(conversation_history),
                    "utterance": clean_utterance,
                },
                config=invoke_config,
            )

            if isinstance(raw_result, DetailExtraction):
                extraction = raw_result
            elif isinstance(raw_result, dict):
                extraction = DetailExtraction.model_validate(raw_result)
            elif isinstance(raw_result, str):
                extraction = DetailExtraction.model_validate(json.loads(raw_result))
            else:
                raise ValueError(f"Unexpected structured output type: {type(raw_result).__name__}")

            # Ensure caller IDs stay bound cleanly
            patch: dict[str, Any] = {}
            if customer_id and not extraction.customer_id:
                patch["customer_id"] = customer_id
            if visit_id and not extraction.visit_id:
                patch["visit_id"] = visit_id
            if patch:
                extraction = extraction.model_copy(update=patch)

            extraction, triggered = apply_safety_and_policy_guardrails(
                extraction,
                clean_utterance,
                prior_status=prior_status,
                conversation_history=conversation_history,
            )
            metadata["guardrails_triggered"] = triggered
            metadata["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return extraction, metadata
        except Exception as exc:
            err_text = safe_error_text(exc)
            logger.error("Gemini structured extraction failed (%s): %s", type(exc).__name__, err_text)
            metadata["ok"] = False
            metadata["error"] = err_text
            metadata["error_type"] = type(exc).__name__
            metadata["latency_ms"] = int((time.perf_counter() - started) * 1000)
            fallback = DetailExtraction(
                customer_id=customer_id,
                visit_id=visit_id,
                intent=IntentType.UNKNOWN,
                confirmation_status=ConfirmationStatus.HUMAN_REVIEW,
                language=resolved_lang,
                clarification_required=True,
                confidence=0.0,
                additional_notes=f"Structured extraction failed ({type(exc).__name__}); routed to human review.",
            )
            fallback, triggered = apply_safety_and_policy_guardrails(
                fallback,
                clean_utterance,
                prior_status=prior_status,
                conversation_history=conversation_history,
            )
            metadata["guardrails_triggered"] = triggered
            return fallback, metadata

    # Deterministic mock extraction mode (same schema + same guardrails)
    extraction = _mock_extract(
        utterance=clean_utterance,
        customer_id=customer_id,
        visit_id=visit_id,
        resolved_language=resolved_lang,
        prior_status=prior_status,
        conversation_history=conversation_history,
        tomorrow_date=resolved_tomorrow,
    )
    extraction, triggered = apply_safety_and_policy_guardrails(
        extraction,
        clean_utterance,
        prior_status=prior_status,
        conversation_history=conversation_history,
    )
    metadata["guardrails_triggered"] = triggered
    metadata["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return extraction, metadata
