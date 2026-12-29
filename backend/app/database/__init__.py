"""Database package for Shramii VoiceOps.

Uses lazy imports so narrow unit tests without optional drivers (e.g. pymongo)
can still import PostgreSQL modules cleanly.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "SessionLocal",
    "check_mongo_health",
    "check_postgres_health",
    "cleanup_test_fixtures",
    "create_test_fixture_visit",
    "enqueue_outbox_event",
    "ensure_mongo_indexes",
    "flush_outbox_events",
    "get_db",
    "get_mongo_db",
    "init_db_extensions_and_schema",
    "reset_demo_data",
    "seed_demo_data",
]


def __getattr__(name: str) -> Any:
    if name in {"SessionLocal", "check_postgres_health", "get_db", "init_db_extensions_and_schema"}:
        from app.database import postgres

        return getattr(postgres, name)
    if name in {"check_mongo_health", "ensure_mongo_indexes", "get_mongo_db"}:
        from app.database import mongodb

        return getattr(mongodb, name)
    if name in {"enqueue_outbox_event", "flush_outbox_events"}:
        from app.database import outbox

        return getattr(outbox, name)
    if name in {
        "cleanup_test_fixtures",
        "create_test_fixture_visit",
        "reset_demo_data",
        "seed_demo_data",
    }:
        from app.database import seed

        return getattr(seed, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
