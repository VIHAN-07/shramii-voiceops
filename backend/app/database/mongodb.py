"""PyMongo client wrapper with short timeout and graceful unavailability handling."""

from __future__ import annotations

from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

COLLECTION_CALL_TRANSCRIPTS = "call_transcripts"
COLLECTION_EXTRACTED_DETAILS = "extracted_details"
COLLECTION_AGENT_DECISION_LOGS = "agent_decision_logs"

MONGO_REQUIRED_COLLECTIONS: tuple[str, ...] = (
    COLLECTION_CALL_TRANSCRIPTS,
    COLLECTION_EXTRACTED_DETAILS,
    COLLECTION_AGENT_DECISION_LOGS,
)

_mongo_client: MongoClient[dict[str, Any]] | None = None


class MongoUnavailableError(RuntimeError):
    """Raised when MongoDB cannot be reached or an operation fails due to connectivity."""


def get_mongo_client() -> MongoClient[dict[str, Any]]:
    """Return a lazily initialized PyMongo client using `settings.mongo_timeout_ms`."""
    global _mongo_client
    if _mongo_client is None:
        settings = get_settings()
        timeout_ms = max(500, int(settings.mongo_timeout_ms))
        _mongo_client = MongoClient(
            settings.mongodb_url,
            serverSelectionTimeoutMS=timeout_ms,
            connectTimeoutMS=timeout_ms,
            socketTimeoutMS=timeout_ms,
            tz_aware=True,
        )
    return _mongo_client


def reset_mongo_client() -> None:
    """Close and clear the cached MongoClient (useful after config changes or tests)."""
    global _mongo_client
    if _mongo_client is not None:
        try:
            _mongo_client.close()
        except Exception:
            pass
    _mongo_client = None


def get_mongo_db(raise_on_error: bool = False) -> Database[dict[str, Any]] | None:
    """Return the configured MongoDB Database instance, or None if unavailable.

    Set `raise_on_error=True` to raise `MongoUnavailableError` instead of returning None.
    """
    settings = get_settings()
    try:
        client = get_mongo_client()
        client.admin.command("ping")
        return client[settings.mongodb_db_name]
    except PyMongoError as exc:
        logger.warning("MongoDB unavailable: %s", exc)
        if raise_on_error:
            raise MongoUnavailableError(f"MongoDB is unavailable: {exc}") from exc
        return None
    except Exception as exc:
        logger.warning("Unexpected MongoDB connection error: %s", exc)
        if raise_on_error:
            raise MongoUnavailableError(f"MongoDB connection error: {exc}") from exc
        return None


def ensure_mongo_indexes(mongo_db: Database[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Create indexes on call_transcripts, extracted_details, and agent_decision_logs."""
    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    if db is None:
        return {"status": "skipped", "reason": "mongodb_unavailable"}

    try:
        transcripts = db[COLLECTION_CALL_TRANSCRIPTS]
        transcripts.create_index([("event_uuid", ASCENDING)], unique=True, sparse=True, name="uq_transcripts_event_uuid")
        transcripts.create_index([("session_id", ASCENDING), ("created_at", DESCENDING)], name="ix_transcripts_session_created")
        transcripts.create_index([("visit_id", ASCENDING), ("created_at", DESCENDING)], name="ix_transcripts_visit_created")
        transcripts.create_index([("customer_id", ASCENDING)], name="ix_transcripts_customer")
        transcripts.create_index([("is_test_fixture", ASCENDING), ("created_at", DESCENDING)], name="ix_transcripts_fixture_created")

        extractions = db[COLLECTION_EXTRACTED_DETAILS]
        extractions.create_index([("event_uuid", ASCENDING)], unique=True, sparse=True, name="uq_extractions_event_uuid")
        extractions.create_index([("session_id", ASCENDING), ("created_at", DESCENDING)], name="ix_extractions_session_created")
        extractions.create_index([("visit_id", ASCENDING), ("created_at", DESCENDING)], name="ix_extractions_visit_created")
        extractions.create_index([("intent", ASCENDING), ("confirmation_status", ASCENDING)], name="ix_extractions_intent_status")
        extractions.create_index([("safety_hazard_detected", ASCENDING)], name="ix_extractions_safety")
        extractions.create_index([("is_test_fixture", ASCENDING), ("created_at", DESCENDING)], name="ix_extractions_fixture_created")

        decisions = db[COLLECTION_AGENT_DECISION_LOGS]
        decisions.create_index([("event_uuid", ASCENDING)], unique=True, sparse=True, name="uq_decisions_event_uuid")
        decisions.create_index([("session_id", ASCENDING), ("created_at", DESCENDING)], name="ix_decisions_session_created")
        decisions.create_index([("visit_id", ASCENDING), ("created_at", DESCENDING)], name="ix_decisions_visit_created")
        decisions.create_index(
            [("escalated_to_human", ASCENDING), ("created_at", DESCENDING)],
            name="ix_decisions_escalated_created",
        )
        decisions.create_index(
            [("needs_human_attention", ASCENDING), ("created_at", DESCENDING)],
            name="ix_decisions_attention_created",
        )
        decisions.create_index([("is_test_fixture", ASCENDING), ("created_at", DESCENDING)], name="ix_decisions_fixture_created")

        logger.info("MongoDB indexes ensured on database '%s'", db.name)
        return {"status": "ok", "collections": list(MONGO_REQUIRED_COLLECTIONS)}
    except PyMongoError as exc:
        logger.warning("Failed to ensure MongoDB indexes: %s", exc)
        return {"status": "error", "error": str(exc)}


def check_mongo_health() -> dict[str, Any]:
    """Check MongoDB reachability without raising or blocking long."""
    settings = get_settings()
    try:
        client = get_mongo_client()
        client.admin.command("ping")
        db = client[settings.mongodb_db_name]
        existing = sorted(db.list_collection_names())
        return {
            "status": "healthy",
            "database": settings.mongodb_db_name,
            "collections": existing,
            "required_collections": list(MONGO_REQUIRED_COLLECTIONS),
        }
    except Exception as exc:
        logger.warning("MongoDB health check failed: %s", exc)
        return {
            "status": "unhealthy",
            "database": settings.mongodb_db_name,
            "error": str(exc),
        }
