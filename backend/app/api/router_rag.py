"""RAG knowledge base documents and grounded semantic query endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.rag.retriever import query_knowledge_base
from app.rag.vector_store import get_embedding_backend_info, list_indexed_documents
from app.schemas.contracts import RAGQueryRequest

router = APIRouter(prefix="/rag", tags=["RAG & Knowledge Base"])


@router.get("/documents", summary="List FAQ and mock inspection price list documents indexed in ChromaDB")
def get_rag_documents() -> dict[str, Any]:
    docs = list_indexed_documents()
    enriched = [
        {
            **d,
            "excerpt": (d.get("content") or "")[:240],
        }
        for d in docs
    ]
    return {
        "count": len(enriched),
        "embedding_backend": get_embedding_backend_info(),
        "documents": enriched,
    }


@router.post("/query", summary="Run grounded RAG retrieval over Shramii FAQ and inspection fee policy")
def query_rag(payload: RAGQueryRequest) -> dict[str, Any]:
    result = query_knowledge_base(
        query=payload.query,
        language=payload.language.value,
        top_k=payload.top_k,
    )
    return result.model_dump(mode="json")
