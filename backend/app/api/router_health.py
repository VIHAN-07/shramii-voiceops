"""Health endpoint reporting live PostgreSQL, MongoDB, ChromaDB, LLM, LangSmith & checkpointer status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.observability import get_langsmith_status
from app.core.timezone import tomorrow_ist
from app.database.mongodb import check_mongo_health
from app.database.postgres import check_postgres_health
from app.graph.checkpointer import get_checkpointer_backend
from app.rag.llm_factory import get_llm_status
from app.rag.vector_store import check_chroma_health

router = APIRouter(tags=["Health"])


@router.get("/health", summary="Check status of PostgreSQL, MongoDB, ChromaDB, LLM, and LangSmith")
def health_check() -> dict[str, Any]:
    settings = get_settings()
    pg = check_postgres_health()
    mongo = check_mongo_health()
    chroma = check_chroma_health()
    llm = get_llm_status()
    langsmith = get_langsmith_status()
    checkpointer_backend = get_checkpointer_backend()

    pg_ok = pg.get("status") == "healthy"
    mongo_ok = mongo.get("status") == "healthy"
    chroma_ok = bool(chroma.get("healthy", chroma.get("status") in ("ok", "healthy")))

    if pg_ok and mongo_ok and chroma_ok:
        overall = "healthy"
    elif pg_ok:
        overall = "degraded"
    else:
        overall = "unhealthy"

    if settings.app_env == "production":
        for service in (pg, mongo, chroma):
            if "error" in service:
                service["error"] = "Check the service logs for details."

    return {
        "status": overall,
        "app_name": settings.app_name,
        "environment": settings.app_env,
        "is_simulation": True,
        "timezone": settings.timezone,
        "tomorrow_date": tomorrow_ist().isoformat(),
        "postgres": pg,
        "mongodb": mongo,
        "chromadb": chroma,
        "llm": llm,
        "llm_mode": llm["effective_mode"],
        "gemini_model": llm["gemini_model"],
        "langsmith": langsmith,
        "langsmith_enabled": langsmith["enabled"],
        "langsmith_project": langsmith["project"],
        "checkpointer_backend": checkpointer_backend,
        "services": {
            "postgres": pg,
            "mongodb": mongo,
            "chromadb": chroma,
            "langsmith": langsmith,
        },
    }
