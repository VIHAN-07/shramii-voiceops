# Shramii VoiceOps — Database Schema (PostgreSQL + MongoDB)

All table definitions, constraints, indexes, and queries below come directly from `backend/app/models/orm.py`, `backend/app/database/mongodb.py`, `backend/app/database/outbox.py`, and `backend/app/database/sql_queries.py`.

---

## 1. PostgreSQL Schema (10 Tables)

Extension required: **`btree_gist`** (`CREATE EXTENSION IF NOT EXISTS btree_gist`, initialized in `backend/app/database/postgres.py`).

### Enum-like CHECK Value Sets (`orm.py`)
- `FIXED_TIME_SLOTS`: `'09:00-11:00'`, `'11:00-13:00'`, `'14:00-16:00'`, `'16:00-18:00'`
- `SUPPORTED_APPLIANCES`: `'washing_machine'`, `'refrigerator'`, `'ac'`, `'microwave'`, `'geyser'`, `'ro_purifier'`
- `ACTIVE_SCHEDULE_STATUSES`: `'confirmed'`, `'rescheduled'`, `'allocated_from_waitlist'`, `'pending_followup'`, `'human_review'`
- `ALL_SCHEDULE_STATUSES`: active statuses + `'cancelled'`, `'released'`, `'superseded'`
- `VISIT_STATUSES`: `'scheduled'`, `'confirmed'`, `'cancelled'`, `'rescheduled'`, `'reschedule_requested'`, `'unconfirmed'`, `'pending_followup'`, `'human_review'`, `'safety_escalated'`, `'dnc_paused'`

### Complete Table Catalog

| # | Table | PK | Key FKs | Notable Columns, Checks & Indexes |
|---|---|---|---|---|
| 1 | `customers` | `customer_id` (`VARCHAR(64)`) | — | `full_name`, `phone_number`, `address`, `landmark?`, `zone`, `preferred_language` (`CHECK IN ('en','hi','hinglish')`), `do_not_call` (`BOOL`, indexed), `dnc_reason?`, `dnc_updated_at?`, `is_test_fixture` (indexed), timestamps. |
| 2 | `technicians` | `technician_id` (`VARCHAR(64)`) | — | `full_name`, `phone_number`, `skills` (`JSONB` list), `zone`, `active`, `is_test_fixture` (indexed), timestamps. |
| 3 | `technician_slots` | `slot_id` (`SERIAL`) | `technician_id → technicians` (`CASCADE`) | `service_date`, `slot_label`, `start_time`, `end_time`, `slot_window` (`TSTZRANGE` `[start, end)`), `status` (`CHECK IN ('available','booked','held','blocked')`). **Unique**: `uq_technician_slots_tech_date_label (technician_id, service_date, slot_label)`. **Exclusion**: `excl_technician_slots_no_overlap` (`USING gist (technician_id WITH =, slot_window WITH &&)`). **Checks**: `slot_label`, `status`, `end_time > start_time`. **Index**: `ix_technician_slots_date_label_status`. |
| 4 | `visits` | `visit_id` (`VARCHAR(64)`) | `customer_id → customers` (`CASCADE`), `technician_id → technicians` (`SET NULL`), `technician_slot_id → technician_slots` (`SET NULL`) | `appliance_type`, `issue_description?`, `landmark?`, `scheduled_date`, `preferred_time_slot?`, `status`, `urgency` (`low/normal/high/critical`), `call_attempts` (`>= 0`), `last_call_outcome?`, `decision_reason?`, `demo_purpose?`, `is_test_fixture`. **Index**: `ix_visits_date_status`. |
| 5 | `waiting_list` | `waiting_list_id` (`VARCHAR(64)`) | `customer_id → customers` (`CASCADE`), `offered_slot_id → technician_slots` (`SET NULL`), `allocated_visit_id → visits` (`SET NULL`) | `appliance_type`, `issue_description?`, `preferred_slots` (`JSONB`), `preferred_date`, `priority` (`>= 1`, indexed), `status` (`waiting/offered/accepted/declined/allocated/expired/cancelled`), `offered_at?`, `responded_at?`, `response_note?`, `decision_reason?`, `is_test_fixture`. **Index**: `ix_waiting_list_status_priority`. |
| 6 | `call_responses` | `response_id` (`SERIAL`) | `visit_id → visits` (`CASCADE`), `customer_id → customers` (`CASCADE`) | `session_id`, `thread_id?`, `channel` (`dtmf/text/speech/system/no_answer`), `language`, `raw_input?`, `agent_message?`, `detected_intent?`, `confirmation_status?`, `call_outcome?`, `retry_count` (`>= 0`), `confidence` (`0.0–1.0`), `extracted_json` (`JSONB`), `decision_reason?`, `trace_id?`, `llm_mode`, `is_test_fixture`. |
| 7 | `final_schedule` | `schedule_id` (`SERIAL`) | `technician_slot_id → technician_slots` (`RESTRICT`), `visit_id → visits` (`SET NULL`), `waiting_list_id → waiting_list` (`SET NULL`), `customer_id → customers` (`CASCADE`), `technician_id → technicians` (`CASCADE`) | `service_date`, `slot_label`, `status` (`ALL_SCHEDULE_STATUSES`), `allocation_source` (`initial_seed`, `customer_confirmed`, `rescheduled`, `waitlist_accepted`, `manual_dispatch`, `human_review`, `test_fixture`, `campaign`), `reason`, `is_test_fixture`. **Partial Unique Index**: `uq_final_schedule_active_slot`. **Index**: `ix_final_schedule_date_tech_status`. |
| 8 | `human_review_cases` | `case_id` (`VARCHAR(64)`) | `visit_id → visits` (`SET NULL`), `customer_id → customers` (`SET NULL`), `waiting_list_id → waiting_list` (`SET NULL`) | `session_id?`, `thread_id?`, `reason_code` (indexed), `summary`, `urgency`, `status` (`open/in_progress/resolved/dismissed`), `payload_json` (`JSONB`), `resolution_action?`, `resolution_notes?`, `resolved_by?`, `resolved_at?`, `is_test_fixture`. **Index**: `ix_human_review_status_urgency`. |
| 9 | `scheduling_events` | `event_id` (`SERIAL`) | — (outbox table) | `event_uuid` (`UNIQUE`), `event_type`, `mongo_collection` (`CHECK IN ('call_transcripts','extracted_details','agent_decision_logs')`), `visit_id?`, `customer_id?`, `session_id?`, `aggregate_type`, `aggregate_id`, `payload_json` (`JSONB`), `mongo_sync_status` (`pending/synced/failed`), `retry_count` (`>= 0`), `last_error?`, `synced_at?`, `is_test_fixture`. **Index**: `ix_scheduling_events_pending_created`. |
| 10 | `idempotency_records` | `idempotency_key` (`VARCHAR(128)`) | — | `scope` (indexed), `status_code`, `response_body` (`JSONB`), `created_at`, `expires_at?`. |

*(In addition, LangGraph `PostgresSaver.setup()` creates its own checkpoint tables inside PostgreSQL.)*

### Double-Booking Prevention Constraints

1. **`btree_gist` Exclusion Constraint on `technician_slots`** — makes overlapping shifts for the same technician physically impossible at the DB level:
   ```sql
   EXCLUDE USING gist (technician_id WITH =, slot_window WITH &&)
   ```
2. **Partial Unique Index on `final_schedule`** — prevents two active bookings from ever claiming the same `technician_slot_id`, while still keeping historical `cancelled`, `released`, and `superseded` rows for auditability:
   ```sql
   CREATE UNIQUE INDEX uq_final_schedule_active_slot
   ON final_schedule (technician_slot_id)
   WHERE status IN (
       'confirmed',
       'rescheduled',
       'allocated_from_waitlist',
       'pending_followup',
       'human_review'
   );
   ```
3. **Application-Level Locking (`scheduling_service.py`)**: Locks current + candidate `technician_slots` rows with `SELECT ... FOR UPDATE` in ascending `slot_id` order (deadlock-free), wraps mutations in nested savepoints catching `IntegrityError`, and returns HTTP `409` with available alternatives instead of corrupting bookings.

---

## 2. MongoDB Schema (3 Collections + Indexes)

Database name: `shramii_voiceops` (configured via `MONGODB_DB_NAME`, defined in `backend/app/database/mongodb.py`).

| Collection | Purpose | Indexes Created by `ensure_mongo_indexes()` |
|---|---|---|
| `call_transcripts` | Full multi-turn EN/HI/Hinglish call transcripts, channels, latest agent reply, trace links. | `uq_transcripts_event_uuid` (unique, sparse), `ix_transcripts_session_created`, `ix_transcripts_visit_created`, `ix_transcripts_customer`, `ix_transcripts_fixture_created` |
| `extracted_details` | Full validated `DetailExtraction` JSON payloads produced by DetailAgent (`intent`, `explicit_facts`, `inferred_fields`, `safety_hazard_detected`, `contradiction_detected`, `llm_mode`). | `uq_extractions_event_uuid` (unique, sparse), `ix_extractions_session_created`, `ix_extractions_visit_created`, `ix_extractions_intent_status`, `ix_extractions_safety`, `ix_extractions_fixture_created` |
| `agent_decision_logs` | Every scheduling decision, conflict, error, escalation flag (`escalated_to_human`, `needs_human_attention`), `reason_code`, and 1-line explanation. | `uq_decisions_event_uuid` (unique, sparse), `ix_decisions_session_created`, `ix_decisions_visit_created`, `ix_decisions_escalated_created`, `ix_decisions_attention_created`, `ix_decisions_fixture_created` |

---

## 3. Why PostgreSQL vs MongoDB?

| Data Type | Store | Rationale |
|---|---|---|
| Technician shifts, slots, visits, bookings, waitlist priority, DNC flags, human-review status, idempotency keys | **PostgreSQL** | Strong ACID transactions, relational foreign keys, `btree_gist` exclusion constraints, partial unique indexes, and `SELECT ... FOR UPDATE` row locking guarantee **zero double-bookings**. |
| Variable-shape multilingual transcripts, full nested LLM `DetailExtraction` JSON, RAG hit metadata, error traces, decision logs | **MongoDB** | Schema-flexible documents evolve easily as new extraction fields or turn metadata are added, and rich `$or`/`$in` queries power audit logs and human-attention dashboards cleanly without polluting relational hot tables. |

---

## 4. Transactional Outbox & Partial-Failure Handling (`outbox.py`)

When MongoDB is temporarily unreachable or slow, a naive dual-write would either lose transcripts or roll back valid customer bookings. Instead:
1. Domain mutations and `enqueue_outbox_event()` write to `scheduling_events` inside the **same PostgreSQL transaction**.
2. PostgreSQL commits first — bookings are never rolled back by a MongoDB outage.
3. After commit, `flush_outbox_events()` claims pending/failed rows (`FOR UPDATE SKIP LOCKED` on PostgreSQL, `batch_size=50`, `max_retries=5`), converts Python `date` values to BSON-safe ISO strings, and runs idempotent `update_one({"event_uuid": ...}, {"$setOnInsert": doc}, upsert=True)`.
4. Failures increment `retry_count`, record `last_error`, and leave `mongo_sync_status='failed'` so `/api/v1/logs/outbox/flush` or app startup replays them cleanly with **zero duplicate documents**.

---

## 5. Required Demo Queries (`backend/app/database/sql_queries.py`)

### `TOMORROW_SCHEDULE_SQL`
```sql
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
```

### `MONGO_HUMAN_REVIEW_QUERY_DOC`
```json
{
  "collection": "agent_decision_logs",
  "filter": {
    "is_test_fixture": false,
    "$or": [
      { "escalated_to_human": true },
      { "needs_human_attention": true },
      { "urgency": { "$in": ["high", "critical"] } },
      { "confirmation_status": { "$in": ["human_review", "safety_escalated"] } },
      {
        "reason_code": {
          "$in": [
            "safety_hazard",
            "unknown_repair_cost",
            "slot_conflict",
            "ambiguous_intent",
            "max_retries_exceeded",
            "contradiction",
            "low_confidence",
            "unsupported_faq",
            "prompt_injection"
          ]
        }
      }
    ]
  },
  "projection": { "_id": 0 },
  "sort": [["created_at", -1]],
  "limit": 50
}
```

> **Live Executed Output**: **Pending live verification.** Both queries are wired into `GET /api/v1/logs/sql-demo` and `GET /api/v1/logs/mongo-demo` (and displayed in the `Logs & Observability` UI page). Actual captured query output will be appended once Docker Compose starts PostgreSQL 16 and MongoDB 7.
