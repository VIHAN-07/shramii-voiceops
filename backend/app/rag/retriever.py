"""Grounded RAG retrieval engine over ChromaDB with safety & pricing escalation guardrails."""

from __future__ import annotations

import re
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import detect_prompt_injection, sanitize_user_text
from app.rag.guardrails import (
    detect_language,
    detect_repair_cost_question,
    detect_safety_hazard,
    get_safety_advice,
    is_inspection_fee_only_question,
    sanitize_rag_answer,
)
from app.rag.llm_factory import get_llm, resolve_llm_mode, safe_error_text
from app.rag.prompts import build_rag_answer_prompt
from app.rag.vector_store import get_embedding_backend_info, search_similar
from app.schemas.contracts import LanguageCode, RAGQueryResult, RAGSource

logger = get_logger(__name__)

# Explicitly out-of-scope / unsupported topics that must ALWAYS escalate even if
# embedding similarity catches a stray word like "warranty" or "appliance".
_UNSUPPORTED_TOPIC_RE = re.compile(
    r"\b("
    r"(samsung|lg|whirlpool|sony|bosch|ifb|haier|godrej|voltas|daikin|hitachi|panasonic)\s+(\d+[\s-]?year\s+)?(brand\s+|manufacturer\s+|extended\s+)?warranty|"
    r"manufacturer\s+warranty|extended\s+warranty|"
    r"custom\s+(discount|pricing|package|contract|plan)|coupon|promo\s*code|emi\s+options?|"
    r"buy\s+(a\s+)?new|trade[\s-]?in|exchange\s+offer|"
    r"weather|forecast|stock\s+price|crypto|bitcoin|recipe|biryani|cricket|score|movie|flight|hotel|"
    r"laptop|iphone|smartphone|android\s+phone|television|\btv\b|car\s+repair|bike\s+repair|painting|carpentry|legal\s+advice"
    r")\b",
    re.IGNORECASE,
)


def _content_to_text(content: Any) -> str:
    """Normalize LangChain message content (string or multimodal content blocks) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(p.strip() for p in parts if p and p.strip())
    return str(content)


def _extract_excerpt(content: str, max_chars: int = 320) -> str:
    collapsed = re.sub(r"\s+", " ", content.replace("#", "").replace("*", "")).strip()
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 3].rstrip() + "..."


def _build_sources(hits: list[dict[str, Any]], limit: int) -> list[RAGSource]:
    sources: list[RAGSource] = []
    for hit in hits[:limit]:
        backend = hit.get("embedding_backend") or "chroma"
        model = hit.get("embedding_model") or ""
        sources.append(
            RAGSource(
                doc_id=str(hit["doc_id"]),
                title=str(hit["title"]),
                category=str(hit["category"]),
                excerpt=_extract_excerpt(str(hit["content"])),
                score=float(hit["score"]),
                score_interpretation=(
                    f"Cosine similarity converted from Chroma distance (1 - distance), clamped 0.0–1.0, higher is better "
                    f"(backend: {backend}, model: {model})."
                ),
                language=str(hit.get("language") or "en"),
            )
        )
    return sources


def _format_context(hits: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for hit in hits:
        blocks.append(
            f"[doc_id={hit['doc_id']} | title={hit['title']} | category={hit['category']} | score={hit['score']}]\n"
            f"{hit['content']}"
        )
    return "\n\n---\n\n".join(blocks)


def _extract_fee_from_hits(hits: list[dict[str, Any]], fallback_fee: int) -> int:
    """Pull the inspection fee figure strictly from retrieved ChromaDB document text."""
    for hit in hits:
        if hit.get("category") == "pricing_inspection" or "inspection" in str(hit.get("content", "")).lower():
            match = re.search(r"(?:₹|\b(?:INR|Rs\.?))\s*(\d+)", str(hit.get("content", "")), re.IGNORECASE)
            if match:
                return int(match.group(1))
    return fallback_fee


def _build_mock_grounded_answer(
    hits: list[dict[str, Any]],
    asks_repair_cost: bool,
    safety_hit: bool,
    lang: LanguageCode,
    fee_inr: int,
) -> str:
    """Construct a concise answer strictly from retrieved ChromaDB content excerpts."""
    parts: list[str] = []
    if safety_hit:
        parts.append(get_safety_advice(lang))

    if asks_repair_cost:
        if lang == LanguageCode.HI:
            parts.append(
                f"हमारे डेमो शुल्क नीति के अनुसार मानक इंस्पेक्शन और जांच शुल्क INR {fee_inr} (₹{fee_inr}) है, जो माफ नहीं किया जाता। "
                "फिजिकल टेक्नीशियन जांच (diagnosis) से पहले मरम्मत का कुल खर्च नहीं बताया जा सकता। "
                "सटीक कोटेशन के लिए यह प्रश्न ह्यूमन स्पेशलिस्ट को भेज दिया गया है।"
            )
        elif lang == LanguageCode.HINGLISH:
            parts.append(
                f"Hamari retrieved policy ke hisaab se standard inspection aur diagnosis fee INR {fee_inr} (₹{fee_inr}) hai (waived nahi hota). "
                "Physical technician diagnosis se pehle final repair cost determine nahi ki ja sakti. "
                "Exact quote ke liye aapka request human specialist ko escalate kar diya gaya hai."
            )
        else:
            parts.append(
                f"According to our retrieved inspection fee policy, the standard inspection and diagnosis fee is INR {fee_inr} (not waived). "
                "The final repair cost cannot be determined before physical technician inspection and diagnosis. "
                "Your request has been escalated to a human specialist for follow-up."
            )
        return " ".join(parts)

    if hits:
        # Prefer a retrieved hit matching the requested language when it shares the
        # top retrieved category and clears the confidence threshold (never fakes scores).
        top = hits[0]
        preferred_lang = "hi" if lang in {LanguageCode.HI, LanguageCode.HINGLISH} else "en"
        for candidate in hits:
            if (
                candidate.get("language") == preferred_lang
                and candidate.get("category") == top.get("category")
                and float(candidate.get("score", 0.0)) >= get_settings().rag_confidence_threshold
            ):
                top = candidate
                break
        parts.append(_extract_excerpt(str(top["content"]), max_chars=420))
    return " ".join(parts).strip()


def _unsupported_answer(lang: LanguageCode, reason_note: str) -> str:
    if lang == LanguageCode.HI:
        return (
            f"माफ़ कीजिए, हमारे ज्ञानकोश (FAQ) में इस विषय की सत्यापित जानकारी उपलब्ध नहीं है ({reason_note})। "
            "कृपया सटीक उत्तर के लिए ह्यूमन स्पेशलिस्ट से सहायता प्राप्त करें।"
        )
    if lang == LanguageCode.HINGLISH:
        return (
            f"Sorry, hamare verified FAQ knowledge base mein is topic ki exact information available nahi hai ({reason_note}). "
            "Hum is query ko human specialist ko escalate kar rahe hain."
        )
    return (
        f"I do not have verified policy information in our knowledge base to answer that ({reason_note}). "
        "I am escalating this question to a human specialist so you get an accurate response."
    )


def query_knowledge_base(
    query: str,
    language: str = "en",
    top_k: int = 3,
    llm_mode: str | None = None,
) -> RAGQueryResult:
    """Query ChromaDB FAQ knowledge base with strict grounding and escalation guardrails.

    Grounding semantics:
    - 'grounded': fully answered from retrieved ChromaDB FAQ docs (grounded=True, escalate=False).
    - 'partial_fee_only_unknown_repair_cost': inspection fee INR 249 retrieved, final repair cost
      unknown prior to diagnosis (grounded=False, escalate_to_human=True).
    - 'unsupported': below confidence threshold, off-domain/unlisted topic, or injection attempt
      (grounded=False, escalate_to_human=True).
    """
    settings = get_settings()
    clean_query = sanitize_user_text(query, max_len=1000)
    resolved_lang = detect_language(clean_query, hint=language)
    effective_mode = resolve_llm_mode(llm_mode)

    asks_cost_raw, _ = detect_repair_cost_question(clean_query)
    fee_only = is_inspection_fee_only_question(clean_query)
    asks_repair_cost = asks_cost_raw and not fee_only
    safety_hit, _ = detect_safety_hazard(clean_query)
    injection_hit = detect_prompt_injection(clean_query)
    unsupported_topic = bool(_UNSUPPORTED_TOPIC_RE.search(clean_query))

    # Always execute genuine ChromaDB vector similarity search (never bypassed by static dicts).
    internal_top_k = max(top_k, 8)
    hits = search_similar(clean_query, top_k=internal_top_k, language=resolved_lang.value)

    # Prefer matching-language hits within the same category when they clear the confidence threshold.
    preferred_lang = "hi" if resolved_lang in {LanguageCode.HI, LanguageCode.HINGLISH} else "en"
    def _prefer_lang_within_category(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not items:
            return items
        top_cat = items[0].get("category")
        lang_matches = [
            h for h in items
            if h.get("category") == top_cat
            and h.get("language") == preferred_lang
            and float(h.get("score", 0.0)) >= settings.rag_confidence_threshold * 0.85
        ]
        if lang_matches and items[0].get("language") != preferred_lang:
            return [lang_matches[0]] + [h for h in items if h is not lang_matches[0]]
        return items

    # For cost questions, keep pricing/inspection docs surfaced within the displayed top_k if ChromaDB retrieved them.
    if asks_repair_cost or fee_only:
        pricing_hits = _prefer_lang_within_category([h for h in hits if h.get("category") == "pricing_inspection"])
        other_hits = [h for h in hits if h.get("category") != "pricing_inspection"]
        ordered_hits = (pricing_hits + other_hits)[: max(1, top_k)] if pricing_hits else hits[: max(1, top_k)]
    elif safety_hit:
        safety_hits = _prefer_lang_within_category([h for h in hits if h.get("category") == "safety"])
        other_hits = [h for h in hits if h.get("category") != "safety"]
        ordered_hits = (safety_hits + other_hits)[: max(1, top_k)] if safety_hits else hits[: max(1, top_k)]
    else:
        ordered_hits = _prefer_lang_within_category(hits)[: max(1, top_k)]

    sources = _build_sources(ordered_hits, limit=max(1, top_k))
    top_score = max((float(h["score"]) for h in ordered_hits), default=0.0)
    emb_info = get_embedding_backend_info()
    emb_meta = {
        "embedding_backend": str(emb_info.get("backend") or "unknown"),
        "embedding_model": str(emb_info.get("model") or "unknown"),
        "fallback_active": bool(emb_info.get("fallback_active", False)),
    }

    # 1. Prompt injection defense
    if injection_hit and not asks_repair_cost and not safety_hit:
        return RAGQueryResult(
            query=clean_query,
            answer=_unsupported_answer(resolved_lang, "policy override or prompt-injection attempt ignored"),
            sources=sources,
            top_score=top_score,
            grounded=False,
            grounding_status="unsupported",
            escalate_to_human=True,
            escalation_reason="Potential prompt-injection attempt blocked; routed to human review.",
            model_used="guardrail-policy-v1",
            **emb_meta,
        )

    # 2. Repair cost uncertainty — ALWAYS partial + escalate (INR 249 fee only!)
    if asks_repair_cost and not unsupported_topic:
        retrieved_fee = _extract_fee_from_hits(hits, fallback_fee=settings.inspection_fee_inr)
        context_text = _format_context(ordered_hits)
        model_used = "mock-extractive-v1"

        if effective_mode == "gemini" and not injection_hit:
            try:
                prompt = build_rag_answer_prompt()
                llm = get_llm(llm_mode="gemini", temperature=0.0)
                chain = prompt | llm
                response = chain.invoke(
                    {
                        "language": resolved_lang.value,
                        "question_classification": "repair_cost_unknown_before_diagnosis",
                        "context": context_text,
                        "query": clean_query,
                    },
                    config={
                        "run_name": "rag_answer_repair_cost_gemini",
                        "tags": ["rag", "repair-cost", "gemini"],
                    },
                )
                raw_answer = _content_to_text(response.content)
                answer, _ = sanitize_rag_answer(raw_answer, asks_repair_cost=True, inspection_fee_inr=retrieved_fee)
                model_used = settings.gemini_model
            except Exception as exc:
                logger.warning("Gemini RAG synthesis failed (%s); using extractive fallback", safe_error_text(exc))
                answer = _build_mock_grounded_answer(
                    ordered_hits, asks_repair_cost=True, safety_hit=safety_hit, lang=resolved_lang, fee_inr=retrieved_fee
                )
                model_used = f"mock-extractive-fallback({type(exc).__name__})"
        else:
            answer = _build_mock_grounded_answer(
                ordered_hits, asks_repair_cost=True, safety_hit=safety_hit, lang=resolved_lang, fee_inr=retrieved_fee
            )

        return RAGQueryResult(
            query=clean_query,
            answer=answer,
            sources=sources,
            top_score=top_score,
            grounded=False,
            grounding_status="partial_fee_only_unknown_repair_cost",
            escalate_to_human=True,
            escalation_reason=(
                "Inspection fee (INR 249) retrieved from FAQ, but exact final repair cost cannot be "
                "determined before physical technician diagnosis."
            ),
            model_used=model_used,
            **emb_meta,
        )

    # 3. Low confidence or explicitly unsupported topic
    if unsupported_topic or top_score < settings.rag_confidence_threshold or not ordered_hits:
        reason = (
            "topic outside supported FAQ scope (unlisted brand warranty, custom pricing, or non-appliance query)"
            if unsupported_topic
            else f"retrieval score {top_score:.2f} below confidence threshold {settings.rag_confidence_threshold:.2f}"
        )
        ans = _unsupported_answer(resolved_lang, reason)
        if safety_hit:
            ans = f"{get_safety_advice(resolved_lang)} {ans}".strip()
        return RAGQueryResult(
            query=clean_query,
            answer=ans,
            sources=sources,
            top_score=top_score,
            grounded=False,
            grounding_status="unsupported",
            escalate_to_human=True,
            escalation_reason=(
                "Potential safety hazard detected; immediate human escalation required."
                if safety_hit
                else f"Unsupported or low-confidence query: {reason}."
            ),
            model_used="chroma-threshold-guard-v1",
            **emb_meta,
        )

    # 4. Grounded answer (with mandatory human escalation if query itself reports a safety hazard)
    context_text = _format_context(ordered_hits)
    classification = "safety_hazard" if safety_hit else ("inspection_fee_only" if fee_only else "faq_general")
    model_used = "mock-extractive-v1"
    retrieved_fee = _extract_fee_from_hits(hits, fallback_fee=settings.inspection_fee_inr)

    if effective_mode == "gemini" and not injection_hit:
        try:
            prompt = build_rag_answer_prompt()
            llm = get_llm(llm_mode="gemini", temperature=0.0)
            chain = prompt | llm
            response = chain.invoke(
                {
                    "language": resolved_lang.value,
                    "question_classification": classification,
                    "context": context_text,
                    "query": clean_query,
                },
                config={
                    "run_name": "rag_answer_grounded_gemini",
                    "tags": ["rag", classification, "gemini"],
                },
            )
            raw_answer = _content_to_text(response.content)
            answer, _ = sanitize_rag_answer(raw_answer, asks_repair_cost=False, inspection_fee_inr=retrieved_fee)
            model_used = settings.gemini_model
        except Exception as exc:
            logger.warning("Gemini RAG synthesis failed (%s); using extractive fallback", safe_error_text(exc))
            answer = _build_mock_grounded_answer(
                ordered_hits, asks_repair_cost=False, safety_hit=safety_hit, lang=resolved_lang, fee_inr=retrieved_fee
            )
            model_used = f"mock-extractive-fallback({type(exc).__name__})"
    else:
        raw_answer = _build_mock_grounded_answer(
            ordered_hits, asks_repair_cost=False, safety_hit=safety_hit, lang=resolved_lang, fee_inr=retrieved_fee
        )
        answer, _ = sanitize_rag_answer(raw_answer, asks_repair_cost=False, inspection_fee_inr=retrieved_fee)

    return RAGQueryResult(
        query=clean_query,
        answer=answer,
        sources=sources,
        top_score=top_score,
        grounded=True,
        grounding_status="grounded",
        escalate_to_human=safety_hit,
        escalation_reason="Safety hazard detected in query — immediate human emergency review required." if safety_hit else None,
        model_used=model_used,
        **emb_meta,
    )
