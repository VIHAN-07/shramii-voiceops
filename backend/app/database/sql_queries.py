"""Readable SQL & MongoDB demo queries required by the assignment evaluation."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.timezone import tomorrow_ist
from app.database.mongodb import COLLECTION_AGENT_DECISION_LOGS, get_mongo_db

logger = get_logger(__name__)

TOMORROW_SCHEDULE_SQL = """
SELECT
    t.technician_id,
    t.full_name           AS technician_name,
    t.zone                AS technician_zone,
    t.skills              AS technician_skills,
    ts.slot_id,
    ts.service_date,
    ts.slot_label,
    ts.start_time,
    ts.end_time,
    ts.status             AS slot_status,
    fs.schedule_id,
    fs.status             AS schedule_status,
    fs.allocation_source,
    fs.reason             AS decision_reason,
    fs.visit_id,
    fs.waiting_list_id,
    v.appliance_type,
    v.issue_description,
    v.urgency,
    v.status              AS visit_status,
    c.customer_id,
    c.full_name           AS customer_name,
    c.phone_number        AS customer_phone,
    c.landmark            AS customer_landmark,
    c.do_not_call
FROM technicians t
JOIN technician_slots ts
    ON ts.technician_id = t.technician_id
LEFT JOIN final_schedule fs
    ON fs.technician_slot_id = ts.slot_id
   AND fs.status IN (
       'confirmed',
       'rescheduled',
       'allocated_from_waitlist',
       'pending_followup',
       'human_review'
   )
LEFT JOIN visits v
    ON v.visit_id = fs.visit_id
LEFT JOIN customers c
    ON c.customer_id = fs.customer_id
WHERE ts.service_date = :service_date
  AND ts.is_test_fixture = :include_fixtures
  AND t.is_test_fixture = :include_fixtures
ORDER BY t.technician_id ASC, ts.start_time ASC;
""".strip()

MONGO_HUMAN_REVIEW_QUERY_DOC: dict[str, Any] = {
    "collection": COLLECTION_AGENT_DECISION_LOGS,
    "filter": {
        "is_test_fixture": False,
        "$or": [
            {"escalated_to_human": True},
            {"needs_human_attention": True},
            {"urgency": {"$in": ["high", "critical"]}},
            {"confirmation_status": {"$in": ["human_review", "safety_escalated"]}},
            {
                "reason_code": {
                    "$in": [
                        "safety_hazard",
                        "repair_cost_unknown",
                        "unknown_repair_cost",
                        "slot_conflict",
                        "unresolved_ambiguity",
                        "ambiguous_intent",
                        "max_dtmf_retries",
                        "max_retries_exceeded",
                        "contradiction",
                        "contradiction_unresolved",
                        "low_confidence",
                        "rag_unsupported",
                        "unsupported_faq",
                        "prompt_injection",
                        "llm_error",
                        "rag_error",
                    ]
                }
            },
        ],
    },
    "projection": {"_id": 0},
    "sort": [("created_at", -1)],
    "limit": 50,
}


def execute_tomorrow_schedule_query(
    session: Session,
    service_date: date | None = None,
    *,
    include_fixtures: bool = False,
) -> dict[str, Any]:
    """Execute `TOMORROW_SCHEDULE_SQL` and return both flat rows and grouped-by-technician output."""
    target_date = service_date or tomorrow_ist()
    params = {
        "service_date": target_date,
        "include_fixtures": bool(include_fixtures),
    }
    result = session.execute(text(TOMORROW_SCHEDULE_SQL), params).mappings().all()

    rows: list[dict[str, Any]] = []
    by_technician: dict[str, dict[str, Any]] = {}

    for raw in result:
        row = {
            k: (v.isoformat() if hasattr(v, "isoformat") else v)
            for k, v in dict(raw).items()
        }
        rows.append(row)
        tech_id = str(row["technician_id"])
        if tech_id not in by_technician:
            by_technician[tech_id] = {
                "technician_id": tech_id,
                "technician_name": row["technician_name"],
                "technician_zone": row["technician_zone"],
                "technician_skills": row["technician_skills"],
                "slots": [],
            }
        by_technician[tech_id]["slots"].append(row)

    return {
        "service_date": target_date.isoformat(),
        "sql": TOMORROW_SCHEDULE_SQL,
        "params": {
            "service_date": target_date.isoformat(),
            "include_fixtures": bool(include_fixtures),
        },
        "row_count": len(rows),
        "rows": rows,
        "by_technician": list(by_technician.values()),
    }


def execute_mongo_human_review_query(
    mongo_db: Any = None,
    *,
    include_fixtures: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """Execute `MONGO_HUMAN_REVIEW_QUERY_DOC` against MongoDB `agent_decision_logs`."""
    query_filter = dict(MONGO_HUMAN_REVIEW_QUERY_DOC["filter"])
    if include_fixtures:
        query_filter.pop("is_test_fixture", None)

    safe_limit = max(1, min(int(limit), 200))
    display_query = {
        **MONGO_HUMAN_REVIEW_QUERY_DOC,
        "filter": query_filter,
        "limit": safe_limit,
    }

    db = mongo_db if mongo_db is not None else get_mongo_db(raise_on_error=False)
    if db is None:
        return {
            "available": False,
            "collection": COLLECTION_AGENT_DECISION_LOGS,
            "query": display_query,
            "count": 0,
            "documents": [],
            "error": "MongoDB is currently unavailable.",
        }

    try:
        cursor = (
            db[COLLECTION_AGENT_DECISION_LOGS]
            .find(query_filter, {"_id": 0})
            .sort([("created_at", -1)])
            .limit(safe_limit)
        )
        docs = list(cursor)
        for doc in docs:
            for k, v in list(doc.items()):
                if hasattr(v, "isoformat"):
                    doc[k] = v.isoformat()
        return {
            "available": True,
            "collection": COLLECTION_AGENT_DECISION_LOGS,
            "query": display_query,
            "count": len(docs),
            "documents": docs,
        }
    except Exception as exc:
        logger.warning("Mongo human-review demo query failed: %s", exc)
        return {
            "available": False,
            "collection": COLLECTION_AGENT_DECISION_LOGS,
            "query": display_query,
            "count": 0,
            "documents": [],
            "error": str(exc),
        }
