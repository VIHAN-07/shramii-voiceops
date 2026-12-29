"""Shramii VoiceOps RAG, multilingual extraction, and safety guardrail package."""

from app.rag.extractor import extract_customer_details
from app.rag.guardrails import (
    apply_safety_and_policy_guardrails,
    detect_ambiguous_time,
    detect_contradiction,
    detect_do_not_call,
    detect_injection,
    detect_language,
    detect_repair_cost_question,
    detect_safety_hazard,
    extract_explicit_time_slot,
)
from app.rag.llm_factory import get_llm, get_llm_status, resolve_llm_mode
from app.rag.loader import load_faq_documents
from app.rag.retriever import query_knowledge_base
from app.rag.vector_store import (
    check_chroma_health,
    get_collection,
    get_embedding_backend_info,
    index_faq_documents,
    list_indexed_documents,
    search_similar,
)

__all__ = [
    "apply_safety_and_policy_guardrails",
    "check_chroma_health",
    "detect_ambiguous_time",
    "detect_contradiction",
    "detect_do_not_call",
    "detect_injection",
    "detect_language",
    "detect_repair_cost_question",
    "detect_safety_hazard",
    "extract_customer_details",
    "extract_explicit_time_slot",
    "get_collection",
    "get_embedding_backend_info",
    "get_llm",
    "get_llm_status",
    "index_faq_documents",
    "list_indexed_documents",
    "load_faq_documents",
    "query_knowledge_base",
    "resolve_llm_mode",
    "search_similar",
]
