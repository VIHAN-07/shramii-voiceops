"""Shramii VoiceOps FastAPI application factory, CORS, lifespan, and safe error handlers."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    router_calls,
    router_dashboard,
    router_demo,
    router_entities,
    router_health,
    router_logs,
    router_rag,
    router_reviews,
    router_schedule,
    router_test_lab,
    router_waitlist,
)
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import configure_langsmith
from app.core.security import redact_secrets
from app.database.mongodb import ensure_mongo_indexes, get_mongo_db
from app.database.outbox import flush_outbox_events
from app.database.postgres import SessionLocal, init_db_extensions_and_schema
from app.database.seed import seed_demo_data
from app.graph.checkpointer import close_checkpointer, get_checkpointer
from app.rag.vector_store import index_faq_documents
from app.schemas.contracts import APIErrorResponse

logger = get_logger(__name__)

OPENAPI_TAGS = [
    {"name": "Health", "description": "Live dependency health (PG, Mongo, Chroma, LLM, LangSmith)."},
    {"name": "Dashboard & Campaigns", "description": "Operational KPIs and DNC-safe confirmation campaigns."},
    {"name": "Entities & Graph", "description": "Customers, technicians, visits, and compiled LangGraph topology."},
    {"name": "Call Simulator", "description": "Interactive simulated outbound call sessions and SSE event stream."},
    {"name": "Schedule", "description": "Conflict-safe technician slot schedule and manual dispatch."},
    {"name": "Waiting List", "description": "Waiting-list offers requiring explicit acceptance before allocation."},
    {"name": "Human Review (HITL)", "description": "Human-in-the-loop review queue and LangGraph interrupt/resume."},
    {"name": "RAG & Knowledge Base", "description": "Grounded FAQ and ₹249 inspection fee retrieval via ChromaDB."},
    {"name": "Logs & Observability", "description": "PostgreSQL/MongoDB audit logs, demo queries, and outbox flush."},
    {"name": "Test Lab", "description": "Isolated end-to-end runner for the 8 mandatory + 6 bonus cases."},
    {"name": "Demo Admin", "description": "Guarded reset for fictional demo data only."},
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize observability, databases, idempotent fictional seed, Chroma index & outbox."""
    configure_logging()
    settings = get_settings()
    configure_langsmith()
    logger.info(
        "Starting %s (env=%s, llm_mode=%s, timezone=%s)",
        settings.app_name,
        settings.app_env,
        settings.effective_llm_mode,
        settings.timezone,
    )

    mongo_db: Any = None
    try:
        mongo_db = get_mongo_db(raise_on_error=False)
        if mongo_db is not None:
            ensure_mongo_indexes(mongo_db)
        else:
            logger.warning("MongoDB not reachable on startup; API will degrade gracefully and queue outbox.")
    except Exception as exc:
        logger.warning("MongoDB startup initialization skipped: %s", exc)

    try:
        init_db_extensions_and_schema()
        db = SessionLocal()
        try:
            seed_res = seed_demo_data(db, mongo_db=mongo_db, force_reset=False)
            logger.info("Demo seed check: %s", seed_res.get("status"))
            if mongo_db is not None:
                flush_res = flush_outbox_events(db, mongo_db=mongo_db, commit=True)
                logger.info(
                    "Startup outbox flush: processed=%s synced=%s failed=%s",
                    flush_res.get("processed", 0),
                    flush_res.get("synced", 0),
                    flush_res.get("failed", 0),
                )
        finally:
            db.close()
    except Exception as exc:
        logger.warning(
            "PostgreSQL startup initialization/seed failed (%s); /health will report accurate status.",
            type(exc).__name__,
        )

    try:
        get_checkpointer(prefer_postgres=True)
    except Exception as exc:
        logger.warning("Checkpointer init fallback triggered: %s", type(exc).__name__)

    try:
        idx_res = index_faq_documents(force_reindex=False)
        logger.info(
            "RAG FAQ index ready: status=%s count=%s backend=%s",
            idx_res.get("status"),
            idx_res.get("indexed_count"),
            idx_res.get("embedding_backend"),
        )
    except Exception as exc:
        logger.warning("ChromaDB startup indexing failed gracefully: %s", type(exc).__name__)

    yield

    close_checkpointer()
    logger.info("Shramii VoiceOps shutdown complete.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Shramii VoiceOps API",
        description=(
            "Intelligent Repair Scheduling Agent — LangGraph + Gemini/Mock + ChromaDB RAG + "
            "PostgreSQL + MongoDB (100% fictional demo data, simulated calls only)."
        ),
        version="1.0.0",
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )

    # Restricted CORS using explicit origins from config (never '*' with credentials)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept", "X-Idempotency-Key"],
    )

    # Safe global exception handlers — never leak stack traces or API keys
    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict):
            detail_msg = redact_secrets(str(exc.detail.get("detail") or exc.detail.get("message") or "Request error"))
            code = str(exc.detail.get("code") or f"http_{exc.status_code}")
            alts = list(exc.detail.get("alternatives") or [])
        else:
            detail_msg = redact_secrets(str(exc.detail))
            code = f"http_{exc.status_code}"
            alts = []
        return JSONResponse(
            status_code=exc.status_code,
            content=APIErrorResponse(
                error=code,
                detail=detail_msg,
                code=code,
                alternatives=alts,
            ).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in (first_err.get("loc") or []))
        msg = first_err.get("msg") or "Invalid request payload."
        safe_detail = redact_secrets(f"{loc}: {msg}" if loc else msg)
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error="validation_error",
                detail=safe_detail,
                code="validation_error",
                alternatives=[],
            ).model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API exception (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=APIErrorResponse(
                error="internal_server_error",
                detail="An unexpected server error occurred. Please check server logs or /api/v1/health.",
                code="internal_server_error",
                alternatives=[],
            ).model_dump(),
        )

    prefix = settings.api_prefix.rstrip("/")
    app.include_router(router_health.router, prefix=prefix)
    app.include_router(router_dashboard.router, prefix=prefix)
    app.include_router(router_entities.router, prefix=prefix)
    app.include_router(router_calls.router, prefix=prefix)
    app.include_router(router_schedule.router, prefix=prefix)
    app.include_router(router_waitlist.router, prefix=prefix)
    app.include_router(router_reviews.router, prefix=prefix)
    app.include_router(router_rag.router, prefix=prefix)
    app.include_router(router_logs.router, prefix=prefix)
    app.include_router(router_test_lab.router, prefix=prefix)
    app.include_router(router_demo.router, prefix=prefix)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, Any]:
        return {
            "app": settings.app_name,
            "status": "running",
            "is_simulation": True,
            "docs": "/docs",
            "health": f"{prefix}/health",
        }

    return app


app = create_app()
