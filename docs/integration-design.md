# Shramii VoiceOps — One-Page Integration Design (No-Code)

> **Scope**: Shows how **Shramii VoiceOps** plugs into an existing repair booking platform via standard REST APIs and signed telephony webhooks. Every box and interface is explicitly tagged **[SIMULATED]** (implemented and runnable today in this repo) or **[PROPOSED PRODUCTION]** (target deployment wiring using live telephony/queues — no external telephony vendor is called in this demo).

## 1. End-to-End Integration Architecture

```mermaid
flowchart LR
  subgraph Ext["Existing Repair Booking Platform"]
    BP["Booking CRM & Dispatch DB\n[PROPOSED PRODUCTION]"]
  end

  subgraph Tel["Telephony & Voice Gateway"]
    TW["Twilio / Exotel Voice\nPSTN + DTMF + ASR\n[PROPOSED PRODUCTION]"]
    SIM["React Call Simulator UI\nfrontend/src/pages/CallSimulator.tsx\n[SIMULATED]"]
  end

  subgraph VoiceOps["Shramii VoiceOps Service (This Repo)"]
    API["FastAPI Service\n/api/v1/* + Webhook Adapter\n[SIMULATED] (live REST) / [PROPOSED PRODUCTION] (webhook ingress)"]
    LG["LangGraph StateGraph\nCalling -> Detail -> Decision / RAG / Safety\n[SIMULATED] (real compiled graph)"]
    PG[("PostgreSQL 16\n10 tables + btree_gist + Partial Unique Index\nCheckpointer + Outbox\n[SIMULATED] / Prod-ready")]
    MG[("MongoDB 7\ncall_transcripts · extracted_details\nagent_decision_logs\n[SIMULATED] / Prod-ready")]
    CH[("ChromaDB RAG\nFAQ + INR 249 Inspection Policy\n[SIMULATED] / Prod-ready")]
    HR["Human Review Queue\nHITL interrupt() / Command(resume=...)\n[SIMULATED] / Prod-ready"]
    LS["LangSmith Observability\nProject: shramii-voiceops\n[PROPOSED PRODUCTION]*"]
  end

  BP <-->|"REST: Booking Sync / Outbound Trigger\n& booking.updated Webhook\n[PROPOSED PRODUCTION]"| API
  TW <-->|"Outbound Call API + Signed Webhooks\ncall.initiated / call.dtmf / call.no_answer / call.transcript\n[PROPOSED PRODUCTION]"| API
  SIM <-->|"HTTPS JSON + SSE Stream\nPOST /api/v1/calls/sessions/*\n[SIMULATED]"| API
  API <--> LG
  LG <--> CH
  LG --> PG
  PG -.->|"Transactional Outbox\nscheduling_events -> upsert"| MG
  LG -.->|"interrupt() -> open case"| HR
  HR -->|"Command(resume=...)"| LG
  LG -.->|"Traces & Errors\n(*HTTP 403 key issue noted)"| LS
```

> `*` LangSmith tracing hooks are implemented in `backend/app/core/observability.py`; live cloud ingestion depends on a valid project-scoped API key (currently blocked by HTTP 403 in the dev workspace — see `docs/trace-links.md`).

---

## 2. REST API Contracts & Webhook Event Payloads

### A. Proposed Outbound & Platform Integration Endpoints

| Direction | Endpoint | Purpose | Status |
|---|---|---|---|
| Platform → VoiceOps | `POST /api/v1/campaigns/confirm-tomorrow` | Trigger tomorrow's IST confirmation run (skips `do_not_call=true`). | **[SIMULATED]** (live in repo) |
| Platform → VoiceOps | `POST /api/v1/calls/sessions` | Start one simulated outbound call session for a `visit_id`. | **[SIMULATED]** (live in repo) |
| VoiceOps → Telephony | `POST https://api.exotel.com/v1/...` or Twilio Calls API | Place real PSTN confirmation call with callback URL. | **[PROPOSED PRODUCTION]** |
| Telephony → VoiceOps | `POST /api/v1/webhooks/telephony` | Receive HMAC-signed `call.initiated`, `call.dtmf`, `call.no_answer`, `call.transcript`. | **[PROPOSED PRODUCTION]** |
| VoiceOps → Platform | `POST https://{platform}/webhooks/booking-updated` | Push final confirmed/rescheduled/cancelled/DNC/escalated booking state. | **[PROPOSED PRODUCTION]** |
| Operator → VoiceOps | `POST /api/v1/human-review/{case_id}/resolve` | Resolve escalated case and resume paused LangGraph thread. | **[SIMULATED]** (live in repo) |

### B. Canonical Webhook JSON Event Examples **[PROPOSED PRODUCTION]**

Common headers on every webhook: `X-VoiceOps-Signature: sha256=<hmac>`, `X-VoiceOps-Timestamp: <unix_epoch>`, `X-Idempotency-Key: <event_uuid>`, `X-Event-Sequence: <monotonic_int>`.

```json
// 1) call.initiated  (Telephony -> VoiceOps)
{ "event_id": "evt-1001", "event_type": "call.initiated", "seq": 1, "timestamp": "2026-12-28T18:00:05+05:30",
  "session_id": "sess-9a1f", "visit_id": "VIS-001", "customer_id": "CUST-001",
  "data": { "direction": "outbound", "language": "en", "provider_call_sid": "CA_MOCK_001" } }

// 2) call.dtmf  (Telephony -> VoiceOps)
{ "event_id": "evt-1002", "event_type": "call.dtmf", "seq": 2, "timestamp": "2026-12-28T18:00:18+05:30",
  "session_id": "sess-9a1f", "visit_id": "VIS-001", "customer_id": "CUST-001",
  "data": { "digit": "1", "retry_attempt": 0 } }

// 3) call.no_answer  (Telephony -> VoiceOps)
{ "event_id": "evt-1003", "event_type": "call.no_answer", "seq": 2, "timestamp": "2026-12-28T18:00:40+05:30",
  "session_id": "sess-9b2c", "visit_id": "VIS-006", "customer_id": "CUST-006",
  "data": { "ring_duration_sec": 30, "provider_status": "no-answer", "slot_hold_policy": "retain_1_callback_window" } }

// 4) call.transcript  (Telephony ASR -> VoiceOps)
{ "event_id": "evt-1004", "event_type": "call.transcript", "seq": 3, "timestamp": "2026-12-28T18:00:29+05:30",
  "session_id": "sess-9a1f", "visit_id": "VIS-007", "customer_id": "CUST-007",
  "data": { "language": "en", "utterance": "I pressed 1 earlier, actually I won't be home tomorrow.", "confidence": 0.94 } }

// 5) booking.updated  (VoiceOps -> Existing Repair Booking Platform)
{ "event_id": "evt-2001", "event_type": "booking.updated", "seq": 4, "timestamp": "2026-12-28T18:00:31+05:30",
  "session_id": "sess-9a1f", "visit_id": "VIS-007", "customer_id": "CUST-007",
  "data": { "previous_status": "confirmed", "new_status": "unconfirmed", "slot_label": "14:00-16:00",
            "do_not_call": false, "escalated_to_human": false, "reason": "Contradiction cleared prior confirmation." } }
```

---

## 3. Security, Reliability, Consistency & SLO Matrix

| Concern | Design Control | Status |
|---|---|---|
| **Authentication & Webhook Signing** | Platform REST calls use OAuth2 / rotated Bearer API keys + TLS 1.3; every webhook verified with **HMAC-SHA256** over `timestamp + "." + raw_body` using constant-time comparison and 5-minute replay window. | **[PROPOSED PRODUCTION]** (secret redaction & CORS allowlist live in `security.py` / `main.py`) |
| **Idempotency Keys** | `X-Idempotency-Key` stored in PostgreSQL `idempotency_records` (24 h TTL) for scheduling mutations & HITL resume; deterministic UUIDv5 `event_uuid` deduplicates Mongo outbox documents. | **[SIMULATED]** (live in repo) |
| **Duplicate & Out-of-Order Webhooks** | Reject/replay cached response when `event_id` already processed; compare monotonic `seq` / `timestamp` per `session_id` before mutating state — stale DTMF never overwrites a newer contradiction or cancel. | **[PROPOSED PRODUCTION]** (idempotency live; `seq` guard proposed for telephony ingress) |
| **Retry & Exponential Backoff** | Inbound/outbound HTTP retries use exponential backoff with jitter (`1s → 2s → 4s → 8s → 16s`, max 5 attempts); permanent `4xx` errors go straight to Dead-Letter Queue (DLQ) for alert/replay. | **[PROPOSED PRODUCTION]** (LLM timeout/retry live in `llm_factory.py`) |
| **PG ↔ Mongo Outbox Consistency** | Every committed PostgreSQL booking change writes an audit row into `scheduling_events` inside the **same DB transaction**, then `flush_outbox_events()` upserts idempotently to MongoDB (`$setOnInsert` keyed by `event_uuid`). Mongo outages mark rows `failed` for later retry without rolling back bookings. | **[SIMULATED]** (live in repo) |
| **Failed-Call & LLM Timeout Recovery** | `no_answer` sets `pending_followup` and retains slot hold (1 callback window); LLM timeout/error (`llm_timeout_seconds=25`, `llm_max_retries=2`) never drops or cancels a booking — opens a `HumanReviewCase` with `reason_code="llm_error"`. | **[SIMULATED]** (live in repo) |
| **Human Escalation & Compliance** | Burning smell (`urgency=critical`), unknown repair cost (INR 249 fee only), slot conflict, unresolved ambiguity, max DTMF retries (3), and LLM errors pause LangGraph via `interrupt()`. `do_not_call=true` halts outreach while preserving the visit record. | **[SIMULATED]** (live in repo) |
| **Monitoring & Target SLOs** | `/api/v1/health` checks PG (`btree_gist` + partial index), Mongo, ChromaDB, LLM mode, LangSmith. Target prod SLOs: **99.9%** webhook ingress availability, **< 2.5 s** p95 non-LLM turn latency, **< 8 s** p95 LLM turn latency, **0** double-booked active slots, **< 60 s** outbox sync lag. | **[PROPOSED PRODUCTION]** targets (`/health` live) |
