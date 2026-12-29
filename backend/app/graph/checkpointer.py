"""LangGraph checkpointer factory with PostgreSQL persistence and safe MemorySaver fallback.

In production/Docker/local PostgreSQL runs, `PostgresSaver` stores every LangGraph
checkpoint in PostgreSQL so interrupted human-review threads survive server restarts.
In isolated unit tests or diagram generation (or when PostgreSQL is unreachable), we
fall back cleanly to `MemorySaver` while reporting the active backend honestly.
"""

from __future__ import annotations

import threading
from typing import Any, Literal

from langgraph.checkpoint.memory import MemorySaver

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_lock = threading.Lock()
_postgres_pool: Any = None
_postgres_saver: Any = None
_memory_saver: MemorySaver | None = None
_active_backend: Literal["postgres", "memory"] = "memory"


def _normalize_postgres_dsn(database_url: str) -> str:
    """Convert SQLAlchemy-style Postgres URLs to a standard psycopg libpq DSN."""
    url = database_url.strip()
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + url[len("postgresql+psycopg2://") :]
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def _try_init_postgres_saver() -> Any | None:
    """Attempt to initialize `PostgresSaver` using a `psycopg_pool.ConnectionPool`."""
    settings = get_settings()
    dsn = _normalize_postgres_dsn(settings.database_url)
    if not dsn.startswith("postgresql://"):
        logger.info("DATABASE_URL is not PostgreSQL; using MemorySaver checkpointer.")
        return None

    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        logger.warning(
            "PostgreSQL checkpointer packages unavailable (%s); falling back to MemorySaver.",
            exc,
        )
        return None

    pool = None
    try:
        pool = ConnectionPool(
            conninfo=dsn,
            min_size=1,
            max_size=5,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
                "connect_timeout": 3,
            },
        )
        pool.open(wait=True, timeout=5.0)
        saver = PostgresSaver(pool)
        saver.setup()
        global _postgres_pool
        _postgres_pool = pool
        logger.info("LangGraph PostgresSaver initialized and checkpoint tables verified.")
        return saver
    except Exception as exc:
        logger.warning(
            "Could not connect PostgresSaver (%s); falling back to MemorySaver.",
            exc,
        )
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
        return None


def get_checkpointer(prefer_postgres: bool = True) -> Any:
    """Return a cached LangGraph checkpointer (`PostgresSaver` when reachable, else `MemorySaver`)."""
    global _postgres_saver, _memory_saver, _active_backend

    with _lock:
        if not prefer_postgres:
            if _memory_saver is None:
                _memory_saver = MemorySaver()
            _active_backend = "memory"
            return _memory_saver

        if _postgres_saver is not None:
            _active_backend = "postgres"
            return _postgres_saver

        saver = _try_init_postgres_saver()
        if saver is not None:
            _postgres_saver = saver
            _active_backend = "postgres"
            return _postgres_saver

        if _memory_saver is None:
            _memory_saver = MemorySaver()
        _active_backend = "memory"
        return _memory_saver


def get_checkpointer_backend() -> Literal["postgres", "memory"]:
    """Report which checkpointer backend is currently active ('postgres' or 'memory')."""
    return _active_backend


def close_checkpointer() -> None:
    """Cleanly close the PostgreSQL checkpointer connection pool on app shutdown."""
    global _postgres_pool, _postgres_saver
    with _lock:
        if _postgres_pool is not None:
            try:
                _postgres_pool.close()
            except Exception as exc:
                logger.warning("Error closing checkpointer pool: %s", exc)
        _postgres_pool = None
        _postgres_saver = None


def reset_checkpointer_for_tests() -> None:
    """Close and reset all cached checkpointers so unit tests start isolated."""
    global _memory_saver, _active_backend
    close_checkpointer()
    with _lock:
        _memory_saver = None
        _active_backend = "memory"
