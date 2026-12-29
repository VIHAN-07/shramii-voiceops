"""PostgreSQL engine, session lifecycle, schema initialization, and health check."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.orm import Base

logger = get_logger(__name__)

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _build_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    kwargs: dict[str, Any] = {
        "pool_pre_ping": True,
        "future": True,
    }
    if not url.startswith("sqlite"):
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20
        kwargs["pool_recycle"] = 1800
    return create_engine(url, **kwargs)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
    return _SessionLocal


# Lazy module-level proxies for ergonomic imports (`from app.database.postgres import engine, SessionLocal`)
class _EngineProxy:
    def __getattr__(self, name: str) -> Any:
        return getattr(get_engine(), name)


def SessionLocal() -> Session:
    """Create and return a new SQLAlchemy Session bound to the configured engine."""
    return get_session_factory()()


engine: Engine = _EngineProxy()  # type: ignore[assignment]


def configure_database(database_url: str) -> Engine:
    """Reconfigure engine and session factory (used by tests or alternate environments)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = _build_engine(database_url)
    _SessionLocal = sessionmaker(
        bind=_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    return _engine


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session and closing it safely."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db_extensions_and_schema(target_engine: Engine | None = None) -> None:
    """Enable PostgreSQL `btree_gist` extension and create all ORM tables and constraints."""
    eng = target_engine or get_engine()
    if eng.dialect.name == "postgresql":
        with eng.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
    Base.metadata.create_all(bind=eng)
    logger.info("PostgreSQL extensions and schema initialized (dialect=%s)", eng.dialect.name)


def check_postgres_health(target_engine: Engine | None = None) -> dict[str, Any]:
    """Run a lightweight connectivity and constraint check against PostgreSQL."""
    eng = target_engine or get_engine()
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
            btree_gist_installed = False
            partial_index_present = False
            exclusion_constraint_present = False
            if eng.dialect.name == "postgresql":
                btree_gist_installed = bool(
                    conn.execute(
                        text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'btree_gist')")
                    ).scalar()
                )
                partial_index_present = bool(
                    conn.execute(
                        text(
                            "SELECT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'uq_final_schedule_active_slot')"
                        )
                    ).scalar()
                )
                exclusion_constraint_present = bool(
                    conn.execute(
                        text(
                            "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'excl_technician_slots_no_overlap')"
                        )
                    ).scalar()
                )
        return {
            "status": "healthy",
            "dialect": eng.dialect.name,
            "btree_gist_installed": btree_gist_installed,
            "partial_unique_index_present": partial_index_present,
            "exclusion_constraint_present": exclusion_constraint_present,
        }
    except Exception as exc:
        logger.warning("PostgreSQL health check failed: %s", exc)
        return {
            "status": "unhealthy",
            "dialect": eng.dialect.name,
            "error": str(exc),
        }
