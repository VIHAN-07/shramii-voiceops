"""MongoDB repository helpers for transcripts, extracted JSON, and agent decision logs.

Handles MongoDB unavailability gracefully and strips internal `_id` fields for API responses.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from app.core.logging import get_logger
from app.core.timezone import now_ist
from app.database.mongodb import (
    COLLECTION_AGENT_DECISION_LOGS,
    COLLECTION_CALL_TRANSCRIPTS,
    COLLECTION_EXTRACTED_DETAILS,
    get_mongo_db,
)

logger = get_logger(__name__)


def _serialize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in doc.items():
        if key == "_id":
            continue
        if isinstance(value, (datetime, date)):
            out[key] = value.isoformat()
        elif isinstance(value, dict):
            out[key] = _serialize_doc(value)
        elif isinstance(value, list):
            out[key] = [
                _serialize_doc(item)
                if isinstance(item, dict)
                else (item.isoformat() if isinstance(item, (datetime, date)) else item)
                for item in value
            ]
        else:
            out[key] = value
    return out


def _bson_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _bson_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_bson_safe(v) for v in value]
    return value


def _insert_idempotent(
    mongo_db: Any,
    collection_name: str,
    doc: dict[str, Any],
) -> dict[str, Any]:
    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    if db is None:
        return {"stored": False, "reason": "mongodb_unavailable", "collection": collection_name}

    payload = _bson_safe(dict(doc))
    event_uuid = payload.setdefault("event_uuid", str(uuid.uuid4()))
    payload.setdefault("created_at", now_ist())
    payload.setdefault("is_test_fixture", False)

    try:
        db[collection_name].update_one(
            {"event_uuid": event_uuid},
            {"$setOnInsert": payload},
            upsert=True,
        )
        return {"stored": True, "collection": collection_name, "event_uuid": event_uuid}
    except Exception as exc:
        logger.warning("Mongo insert failed for '%s': %s", collection_name, exc)
        return {
            "stored": False,
            "collection": collection_name,
            "event_uuid": event_uuid,
            "error": str(exc),
        }


def insert_transcript_doc(mongo_db: Any, doc: dict[str, Any]) -> dict[str, Any]:
    return _insert_idempotent(mongo_db, COLLECTION_CALL_TRANSCRIPTS, doc)


def insert_extracted_details_doc(mongo_db: Any, doc: dict[str, Any]) -> dict[str, Any]:
    return _insert_idempotent(mongo_db, COLLECTION_EXTRACTED_DETAILS, doc)


def insert_agent_decision_log(mongo_db: Any, doc: dict[str, Any]) -> dict[str, Any]:
    return _insert_idempotent(mongo_db, COLLECTION_AGENT_DECISION_LOGS, doc)


def _find_docs(
    mongo_db: Any,
    collection_name: str,
    query: dict[str, Any],
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    if db is None:
        return []
    safe_limit = max(1, min(int(limit), 500))
    try:
        cursor = (
            db[collection_name]
            .find(query, {"_id": 0})
            .sort([("created_at", -1)])
            .limit(safe_limit)
        )
        return [_serialize_doc(d) for d in cursor]
    except Exception as exc:
        logger.warning("Mongo query failed for '%s': %s", collection_name, exc)
        return []


def list_transcripts(
    mongo_db: Any = None,
    *,
    session_id: str | None = None,
    visit_id: str | None = None,
    customer_id: str | None = None,
    include_fixtures: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if not include_fixtures:
        query["is_test_fixture"] = {"$ne": True}
    if session_id:
        query["session_id"] = session_id
    if visit_id:
        query["visit_id"] = visit_id
    if customer_id:
        query["customer_id"] = customer_id
    return _find_docs(mongo_db, COLLECTION_CALL_TRANSCRIPTS, query, limit=limit)


def list_extracted_details(
    mongo_db: Any = None,
    *,
    session_id: str | None = None,
    visit_id: str | None = None,
    intent: str | None = None,
    include_fixtures: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if not include_fixtures:
        query["is_test_fixture"] = {"$ne": True}
    if session_id:
        query["session_id"] = session_id
    if visit_id:
        query["visit_id"] = visit_id
    if intent:
        query["intent"] = intent
    return _find_docs(mongo_db, COLLECTION_EXTRACTED_DETAILS, query, limit=limit)


def list_decision_logs(
    mongo_db: Any = None,
    *,
    session_id: str | None = None,
    visit_id: str | None = None,
    escalated_only: bool = False,
    include_fixtures: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if not include_fixtures:
        query["is_test_fixture"] = {"$ne": True}
    if session_id:
        query["session_id"] = session_id
    if visit_id:
        query["visit_id"] = visit_id
    if escalated_only:
        query["$or"] = [
            {"escalated_to_human": True},
            {"needs_human_attention": True},
        ]
    return _find_docs(mongo_db, COLLECTION_AGENT_DECISION_LOGS, query, limit=limit)


def list_error_logs(
    mongo_db: Any = None,
    *,
    include_fixtures: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {
        "$or": [
            {"error": {"$exists": True, "$ne": None}},
            {"status": "error"},
            {"event_type": {"$in": ["error", "sync_failed", "conflict", "safety_escalation"]}},
        ]
    }
    if not include_fixtures:
        query["is_test_fixture"] = {"$ne": True}
    return _find_docs(mongo_db, COLLECTION_AGENT_DECISION_LOGS, query, limit=limit)


def get_transcript_for_session(
    mongo_db: Any = None,
    session_id: str = "",
) -> dict[str, Any] | None:
    if not session_id:
        return None
    docs = list_transcripts(mongo_db, session_id=session_id, include_fixtures=True, limit=1)
    return docs[0] if docs else None


def get_mongo_counts(
    mongo_db: Any = None,
    *,
    include_fixtures: bool = False,
) -> dict[str, int]:
    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    if db is None:
        return {
            COLLECTION_CALL_TRANSCRIPTS: 0,
            COLLECTION_EXTRACTED_DETAILS: 0,
            COLLECTION_AGENT_DECISION_LOGS: 0,
        }
    query: dict[str, Any] = {} if include_fixtures else {"is_test_fixture": {"$ne": True}}
    counts: dict[str, int] = {}
    for coll in (
        COLLECTION_CALL_TRANSCRIPTS,
        COLLECTION_EXTRACTED_DETAILS,
        COLLECTION_AGENT_DECISION_LOGS,
    ):
        try:
            counts[coll] = int(db[coll].count_documents(query))
        except Exception as exc:
            logger.warning("Mongo count failed for '%s': %s", coll, exc)
            counts[coll] = 0
    return counts
