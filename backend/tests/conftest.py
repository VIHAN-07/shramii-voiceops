"""Shared pytest configuration and fixtures for Shramii VoiceOps.

Defaults to deterministic offline execution (`LLM_MODE=mock`, `EMBEDDING_MODE=hash_fallback`,
`LANGSMITH_TRACING=false`) and skips live PostgreSQL/MongoDB tests cleanly ONLY when the
backing database server is genuinely unreachable.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Create an isolated temporary ChromaDB directory for the test session so tests
# never mutate workspace vector indexes on disk.
_TEMP_CHROMA_DIR = tempfile.mkdtemp(prefix="voiceops_chroma_test_")

# Deterministic offline defaults (caller env vars still win if explicitly set).
os.environ.setdefault("LLM_MODE", "mock")
os.environ.setdefault("EMBEDDING_MODE", "hash_fallback")
os.environ.setdefault("LANGSMITH_TRACING", "false")
os.environ.setdefault("MONGO_TIMEOUT_MS", "800")
os.environ.setdefault("CHROMA_PERSIST_DIR", _TEMP_CHROMA_DIR)

# Clear cached settings/clients so env defaults take effect cleanly before imports.
from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()


def _probe_postgres() -> tuple[bool, str]:
    """Probe PostgreSQL once with a short connect timeout."""
    settings = get_settings()
    dsn = settings.database_url.strip()
    if not dsn.startswith(("postgresql", "postgres")):
        return False, f"DATABASE_URL is not PostgreSQL ({dsn.split(':', 1)[0]})"

    libpq_dsn = dsn
    if libpq_dsn.startswith("postgresql+psycopg://"):
        libpq_dsn = "postgresql://" + libpq_dsn[len("postgresql+psycopg://") :]
    elif libpq_dsn.startswith("postgresql+psycopg2://"):
        libpq_dsn = "postgresql://" + libpq_dsn[len("postgresql+psycopg2://") :]

    try:
        import psycopg

        with psycopg.connect(libpq_dsn, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return True, ""
    except Exception as exc:
        return False, f"PostgreSQL unreachable: {type(exc).__name__}"


def _probe_mongo() -> tuple[bool, str]:
    """Probe MongoDB once with a short serverSelectionTimeoutMS."""
    settings = get_settings()
    try:
        from pymongo import MongoClient

        client: MongoClient[dict[str, Any]] = MongoClient(
            settings.mongodb_url,
            serverSelectionTimeoutMS=800,
            connectTimeoutMS=800,
            socketTimeoutMS=800,
        )
        try:
            client.admin.command("ping")
        finally:
            client.close()
        return True, ""
    except Exception as exc:
        return False, f"MongoDB unreachable: {type(exc).__name__}"


PG_AVAILABLE, PG_SKIP_REASON = _probe_postgres()
MONGO_AVAILABLE, MONGO_SKIP_REASON = _probe_mongo()
BOTH_DB_AVAILABLE = PG_AVAILABLE and MONGO_AVAILABLE
BOTH_DB_SKIP_REASON = (
    PG_SKIP_REASON
    if not PG_AVAILABLE
    else (MONGO_SKIP_REASON if not MONGO_AVAILABLE else "")
)

requires_postgres = pytest.mark.skipif(not PG_AVAILABLE, reason=PG_SKIP_REASON or "PostgreSQL unavailable")
requires_mongo = pytest.mark.skipif(not MONGO_AVAILABLE, reason=MONGO_SKIP_REASON or "MongoDB unavailable")
requires_live_dbs = pytest.mark.skipif(
    not BOTH_DB_AVAILABLE,
    reason=BOTH_DB_SKIP_REASON or "PostgreSQL and/or MongoDB unavailable",
)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:  # noqa: ARG001
    """Clean up temporary ChromaDB directory and cached handles after the test session."""
    try:
        from app.rag.vector_store import reset_vector_store_cache

        reset_vector_store_cache()
    except Exception:
        pass
    try:
        from app.database.mongodb import reset_mongo_client

        reset_mongo_client()
    except Exception:
        pass
    try:
        from app.graph.checkpointer import close_checkpointer

        close_checkpointer()
    except Exception:
        pass
    shutil.rmtree(_TEMP_CHROMA_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def indexed_chroma() -> dict[str, Any]:
    """Ensure FAQ documents are indexed into the isolated temporary ChromaDB store once."""
    from app.rag.vector_store import index_faq_documents, reset_vector_store_cache

    reset_vector_store_cache()
    result = index_faq_documents(force_reindex=True)
    assert result["indexed_count"] > 0, "Expected at least one FAQ document indexed into ChromaDB"
    return result


@pytest.fixture(scope="session")
def _ensure_pg_schema_and_seed() -> None:
    """Initialize extensions, schema, and idempotent demo seed when PostgreSQL is reachable."""
    if not PG_AVAILABLE:
        pytest.skip(PG_SKIP_REASON)
    from app.database.mongodb import ensure_mongo_indexes, get_mongo_db
    from app.database.postgres import SessionLocal, init_db_extensions_and_schema
    from app.database.seed import seed_demo_data

    init_db_extensions_and_schema()
    mongo = get_mongo_db(raise_on_error=False) if MONGO_AVAILABLE else None
    if mongo is not None:
        ensure_mongo_indexes(mongo)
    db = SessionLocal()
    try:
        seed_demo_data(db, mongo_db=mongo, force_reset=False)
    finally:
        db.close()


@pytest.fixture
def db_session(_ensure_pg_schema_and_seed: None) -> Generator[Any, None, None]:
    """Yield a live PostgreSQL SQLAlchemy session and roll back/close safely on teardown."""
    from app.database.postgres import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        try:
            session.rollback()
        except Exception:
            pass
        session.close()


@pytest.fixture
def mongo_db() -> Any:
    """Yield a live MongoDB database handle or skip cleanly if MongoDB is unreachable."""
    if not MONGO_AVAILABLE:
        pytest.skip(MONGO_SKIP_REASON)
    from app.database.mongodb import ensure_mongo_indexes, get_mongo_db

    db = get_mongo_db(raise_on_error=True)
    ensure_mongo_indexes(db)
    return db


@pytest.fixture
def api_client(indexed_chroma: dict[str, Any]) -> Generator[Any, None, None]:  # noqa: ARG001
    """Provide a FastAPI TestClient without running destructive startup hooks."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app()
    client = TestClient(app, raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def fixture_cleanup(db_session: Any) -> Generator[list[str], None, None]:
    """Track created Test Lab fixture prefixes and delete them cleanly after each test."""
    prefixes: list[str] = []
    yield prefixes
    from app.database.mongodb import get_mongo_db
    from app.database.seed import cleanup_test_fixtures

    mongo = get_mongo_db(raise_on_error=False) if MONGO_AVAILABLE else None
    for prefix in prefixes:
        try:
            db_session.rollback()
            cleanup_test_fixtures(db_session, mongo_db=mongo, fixture_prefix=prefix)
        except Exception:
            pass
