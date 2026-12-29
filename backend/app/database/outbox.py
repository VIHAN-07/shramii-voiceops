"""Transactional PostgreSQL -> MongoDB outbox helpers for Shramii VoiceOps.

Events are written into `scheduling_events` inside the same PostgreSQL transaction
as domain mutations, then flushed asynchronously/after-commit to MongoDB so partial
MongoDB outages never silently lose audit transcripts, extractions, or decisions.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.timezone import now_ist
from app.database.mongodb import MongoUnavailableError, get_mongo_db
from app.models.orm import MONGO_COLLECTIONS, SchedulingEvent

logger = get_logger(__name__)


def _to_bson_safe(value: Any) -> Any:
    """Recursively convert date-only objects (unsupported by PyMongo BSON) to ISO strings."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _to_bson_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_bson_safe(v) for v in value]
    return value


def enqueue_outbox_event(
    session: Session,
    event_type: str,
    mongo_collection: str,
    payload: dict[str, Any],
    *,
    visit_id: str | None = None,
    customer_id: str | None = None,
    session_id: str | None = None,
    aggregate_type: str = "visit",
    aggregate_id: str | None = None,
    event_uuid: str | None = None,
    is_test_fixture: bool = False,
    flush: bool = True,
) -> SchedulingEvent:
    """Enqueue a PG -> Mongo outbox row in the caller's active SQLAlchemy transaction.

    Does NOT commit; caller commits to guarantee atomicity with domain writes.
    """
    if mongo_collection not in MONGO_COLLECTIONS:
        raise ValueError(
            f"Unsupported mongo_collection {mongo_collection!r}; expected one of {MONGO_COLLECTIONS}"
        )

    uid = event_uuid or str(uuid.uuid4())
    existing = session.execute(
        select(SchedulingEvent).where(SchedulingEvent.event_uuid == uid)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    resolved_aggregate_id = aggregate_id or visit_id or session_id or customer_id or uid
    enriched_payload = dict(payload)
    enriched_payload.setdefault("event_uuid", uid)
    enriched_payload.setdefault("event_type", event_type)
    enriched_payload.setdefault("visit_id", visit_id)
    enriched_payload.setdefault("customer_id", customer_id)
    enriched_payload.setdefault("session_id", session_id)
    enriched_payload.setdefault("is_test_fixture", is_test_fixture)
    enriched_payload.setdefault("created_at", now_ist().isoformat())

    event = SchedulingEvent(
        event_uuid=uid,
        event_type=event_type,
        mongo_collection=mongo_collection,
        visit_id=visit_id,
        customer_id=customer_id,
        session_id=session_id,
        aggregate_type=aggregate_type,
        aggregate_id=resolved_aggregate_id,
        payload_json=_json_safe(enriched_payload),
        mongo_sync_status="pending",
        retry_count=0,
        last_error=None,
        is_test_fixture=is_test_fixture,
    )
    session.add(event)
    if flush:
        session.flush()
    return event


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def flush_outbox_events(
    session: Session,
    mongo_db: Any = None,
    *,
    batch_size: int = 50,
    max_retries: int = 5,
    include_failed: bool = True,
    commit: bool = True,
) -> dict[str, Any]:
    """Flush pending/retryable outbox events to MongoDB with idempotent upserts.

    Gracefully marks events as `mongo_sync_status='failed'` with `retry_count` and
    `last_error` if MongoDB is unavailable or raises an error.
    """
    statuses = ["pending", "failed"] if include_failed else ["pending"]
    stmt = (
        select(SchedulingEvent)
        .where(
            SchedulingEvent.mongo_sync_status.in_(statuses),
            SchedulingEvent.retry_count < max_retries,
        )
        .order_by(SchedulingEvent.created_at.asc(), SchedulingEvent.event_id.asc())
        .limit(batch_size)
    )
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    events = list(session.execute(stmt).scalars().all())
    if not events:
        return {
            "processed": 0,
            "synced": 0,
            "failed": 0,
            "mongo_available": True,
            "errors": [],
        }

    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    synced = 0
    failed = 0
    errors: list[dict[str, Any]] = []

    if db is None:
        reason = "MongoDB unavailable during outbox flush"
        for event in events:
            event.mongo_sync_status = "failed"
            event.retry_count += 1
            event.last_error = reason
            event.updated_at = now_ist()
            failed += 1
            errors.append({"event_uuid": event.event_uuid, "error": reason})
        if commit:
            session.commit()
        else:
            session.flush()
        logger.warning("Outbox flush deferred: %d events marked failed (MongoDB unavailable)", failed)
        return {
            "processed": len(events),
            "synced": 0,
            "failed": failed,
            "mongo_available": False,
            "errors": errors,
        }

    for event in events:
        try:
            doc = _to_bson_safe(dict(event.payload_json or {}))
            doc.setdefault("event_uuid", event.event_uuid)
            doc.setdefault("event_type", event.event_type)
            doc.setdefault("visit_id", event.visit_id)
            doc.setdefault("customer_id", event.customer_id)
            doc.setdefault("session_id", event.session_id)
            doc.setdefault("aggregate_type", event.aggregate_type)
            doc.setdefault("aggregate_id", event.aggregate_id)
            doc["is_test_fixture"] = bool(event.is_test_fixture)
            doc.setdefault("created_at", event.created_at or now_ist())
            doc["synced_at"] = now_ist()

            collection = db[event.mongo_collection]
            collection.update_one(
                {"event_uuid": event.event_uuid},
                {"$setOnInsert": doc},
                upsert=True,
            )
            event.mongo_sync_status = "synced"
            event.synced_at = now_ist()
            event.last_error = None
            event.updated_at = now_ist()
            synced += 1
        except (MongoUnavailableError, Exception) as exc:
            err_msg = str(exc)[:1000]
            event.mongo_sync_status = "failed"
            event.retry_count += 1
            event.last_error = err_msg
            event.updated_at = now_ist()
            failed += 1
            errors.append({"event_uuid": event.event_uuid, "error": err_msg})
            logger.warning("Outbox event %s failed to sync to MongoDB: %s", event.event_uuid, err_msg)

    if commit:
        session.commit()
    else:
        session.flush()

    return {
        "processed": len(events),
        "synced": synced,
        "failed": failed,
        "mongo_available": True,
        "errors": errors,
    }


def get_outbox_summary(session: Session) -> dict[str, int]:
    """Return counts of outbox events grouped by `mongo_sync_status`."""
    rows = session.execute(
        select(SchedulingEvent.mongo_sync_status, func.count(SchedulingEvent.event_id)).group_by(
            SchedulingEvent.mongo_sync_status
        )
    ).all()
    counts = {"pending": 0, "synced": 0, "failed": 0}
    for status, count in rows:
        counts[str(status)] = int(count)
    counts["total"] = sum(counts.values())
    return counts
