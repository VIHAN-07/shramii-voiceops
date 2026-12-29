# Shramii VoiceOps — Test Results (Verified Live)

> Every figure, query output, case duration, and screenshot below comes verbatim from actual executions in this workspace on **2026-12-29** (`Asia/Kolkata`, dynamic tomorrow = `2026-12-30`). Zero fabricated results or trace links.

---

## 1. Verification Status Summary

| Check / Suite | Scope | Status | Verified Details |
|---|---|---|---|
| **Docker Compose Stack** | `postgres:16-alpine`, `mongo:7`, `backend`, `frontend` | **PASS (Neural)** | All 4 containers rebuilt & healthy (`:5432`, `:27018->27017`, `:8000`, `:5173`) with `INSTALL_SENTENCE_TRANSFORMERS=true`. `GET /api/v1/health` reports `healthy`, `btree_gist_installed: true`, `partial_unique_index_present: true`, `exclusion_constraint_present: true`, `checkpointer_backend: "postgres"`, `llm_mode: "gemini"`, `gemini_model: "gemini-3.5-flash-lite"`, `chromadb.collection_name: "shramii_faq_st_v1"`, `chromadb.embedding_backend: "sentence_transformers"`, `chromadb.embedding_model: "paraphrase-multilingual-MiniLM-L12-v2"`, `chromadb.fallback_active: false`, `chromadb.indexed_documents: 20`, `langsmith.endpoint: "https://aws.api.smith.langchain.com"`. |
| **Alembic Migration & Seed** | `0001_initial_schema`, `app.database.seed` | **PASS** | `alembic upgrade head` exit `0`; seed created exact `3` technicians, `12` slots (`11:00-13:00` 3/3 occupied), `10` booked visits, `4` waiting-list entries. |
| **Backend Pytest Suite** | Unit, graph, HITL, RAG, guardrails, JSONL, API, security, static AST, live PG+Mongo, concurrency | **122 Passed / 0 Failed / 0 Skipped** | Executed `.venv\Scripts\pytest.exe backend/tests -v` (`34.38s`, exit `0`) against live PostgreSQL 16 + MongoDB 7 + ChromaDB + LangGraph `PostgresSaver`. Covers `uq_final_schedule_active_slot`, `excl_technician_slots_no_overlap`, 4-thread `Barrier` reschedule race, PG->Mongo outbox failure/recovery, DNC campaign exclusion, waitlist explicit acceptance, all 8 mandatory + 6 bonus cases. |
| **Live Gemini Extraction** | `gemini-3.5-flash-lite` via `ChatGoogleGenerativeAI` | **PASS** | Verified live EN, Hindi Devanagari, exact Hinglish example, contradiction override, and burning-smell safety emergency (`ok=True`). |
| **ChromaDB RAG Grounding** | `data/faq/` (11 files, 20 docs, ₹249 inspection fee only) | **PASS** | Fixed `langchain-google-genai 4.6.1` list-block `response.content` via `_content_to_text()`. Verified clean plain-text Gemini answer citing INR 249 + unknown final repair cost + escalation (`top_score=0.621`), off-domain Tesla `unsupported` (`0.233`), and prompt-injection blocking. |
| **Fine-Tuning Dataset** | `data/fine_tuning_samples.jsonl` | **PASS (10/10)** | Exactly 10 valid JSONL lines (`FT-01`..`FT-10`) validated against `DetailExtraction`. |
| **Frontend Checks & Build** | `frontend/` (`typecheck`, `build`, `vitest`) | **PASS** | `typecheck`: `0` errors; `build`: passed; `vitest`: `6/6` passed. |
| **Live Browser Verification** | All 10 pages at `1440x900` + `/` mobile `390x844` | **PASS** | Zero console errors, zero 4xx/5xx HTTP errors (only expected SSE abort on navigation). Fixed two visual issues (`/workflow` responsive SVG scaling & `/` mobile `390px` campaign bar overflow) and re-verified both in browser. |
| **Agent Flow Diagram** | `docs/agent-flow.mmd` & `docs/agent-flow.png` | **PASS** | Rendered directly from compiled LangGraph (`11` nodes incl. `__start__`/`__end__`, `25` edges). |
| **Integration Design PDF** | `docs/integration-design.pdf` | **PASS** | ReportLab A4 landscape, verified **1 page**, visually inspected (zero overlap/clipping). |
| **LangSmith Cloud Verification** | `shramii-voiceops` on **AWS US** (`https://aws.api.smith.langchain.com`) | **PASS (Ingested)** | Switched endpoint to `aws.api.smith.langchain.com` & patched `observability.py` UI host derivation. Flushed real live-Gemini success trace (`436929c7-7ead-4e6a-bf21-fc125c6d5554`), graph fault-injection trace (`4e9bf566-eab1-43e1-8462-bbc87da1ca72`), and root error trace (`e4d4c159-38c8-493c-9ee1-51dc38fa3f08`). Manual UI share links pending click in `aws.smith.langchain.com` (write-only `lsv2_tr_` key). See `docs/trace-links.md`. |

---

## 2. Live Campaign Run (`realistic_mix` for `2026-12-30`)

`POST /api/v1/campaigns/confirm-tomorrow` (`scenario: "realistic_mix"`):
- **Summary**: `10 processed, 2 confirmed, 2 cancelled, 1 rescheduled, 1 escalated, 3 unconfirmed, 1 DNC recorded, 0 skipped (DNC).`
- **Dashboard Metrics**: `total_scheduled=10`, `confirmed=2`, `cancelled=2`, `pending=3`, `rescheduled=1`, `available_slots=4/12`, `waiting_list=4`, `human_review=1`, `do_not_call=1`.
- **Technician Utilization**: `TECH-01 Rajesh Kulkarni 50.0% (2/4)`, `TECH-02 Meera Deshmukh 75.0% (3/4)`, `TECH-03 Arjun Nair 75.0% (3/4)`.

---

## 3. All 8 Mandatory Assignment Test Cases (Live Test Lab UI Run)

Executed live via **Test Lab → Run All 8 Mandatory Tests** on `http://localhost:5173/test-lab` (`Loaded Cases: 14`, `Executed: 8`, `Passed: 8`, `Failed: 0`):

| Case | Scenario | Result | Duration | Observed Output |
|---|---|---|---|---|
| `case-1` | Wrong Keypad Input (Presses `7`) | **PASS** | `389ms` | `Retry count=1, visit status=pending_followup, options explained.` |
| `case-2` | No Answer | **PASS** | `241ms` | `Visit status=pending_followup, attempts=1, slot_hold=1.` |
| `case-3` | Presses `1`, Then Not Home (Contradiction) | **PASS** | `6341ms` | `Turn 1 status=confirmed -> Turn 2 status=unconfirmed, contradiction_detected=True.` |
| `case-4` | Ambiguous Time (`"Come sometime after lunch, maybe."`) | **PASS** | `2176ms` | `preferred_time_slot=None, clarification_required=True, visit status=pending_followup.` |
| `case-5` | Requests Already-Full Slot (`11:00-13:00`) | **PASS** | `1514ms` | `Slot kept=09:00-11:00, alternatives=['09:00-11:00', '14:00-16:00', '14:00-16:00'], review_case=HR-1248AD74.` |
| `case-6` | Burning Smell (Safety Emergency) | **PASS** | `363ms` | `Status=safety_escalated, urgency=critical, HR case=HR-62EC782F.` |
| `case-7` | Repair Cost Question (RAG + Escalation) | **PASS** | `1275ms` | `RAG grounding=partial_fee_only_unknown_repair_cost, mentions_249=True, HR case=HR-EE41922C.` |
| `case-8` | Do Not Call Request | **PASS** | `442ms` | `do_not_call=True, visit status=dnc_paused (preserved, not cancelled).` |

### Post-Audit Live Gemini + Neural `paraphrase-multilingual-MiniLM-L12-v2` Re-Run (`2026-12-29`)

Executed all 8 mandatory cases directly through the compiled LangGraph `StateGraph` + live **`gemini-3.5-flash-lite`** + neural **`paraphrase-multilingual-MiniLM-L12-v2`** (`shramii_faq_st_v1`, `fallback_active: false`, `persist_to_db=False` while Docker Desktop is stopped):

- **`case-1`** (`176ms`): **PASS** — `retry=1, status=scheduled` (options `1/2/3` explained)
- **`case-2`** (`259ms`): **PASS** — `status=pending_followup` (slot held for callback window)
- **`case-3`** (`18602ms`): **PASS** — `t1=confirmed -> t2=unconfirmed, contradict=True` (post-audit `_EXPLICIT_CANCEL_RE` guard confirmed working on live Gemini!)
- **`case-4`** (`2635ms`): **PASS** — `slot=None, clarify=True`
- **`case-5`** (`9970ms`): **PASS** — `gemini_parsed intent=reschedule, slot=11:00-13:00` (DB `409` + alternatives verified in live `122/122` pytest & Test Lab UI)
- **`case-6`** (`363ms`): **PASS** — `status=safety_escalated, session=interrupted_human_review`
- **`case-7`** (`18480ms`): **PASS** — `emb=paraphrase-multilingual-MiniLM-L12-v2, score=0.5183, status=partial_fee_only_unknown_repair_cost, session=interrupted_human_review`
- **`case-8`** (`650ms`): **PASS** — `dnc=True, status=dnc_paused`
- **Summary**: **`8/8 PASSED`**

> **Note (Final Docker Neural Verification)**: Completed! `backend` rebuilt with `INSTALL_SENTENCE_TRANSFORMERS=true` (`paraphrase-multilingual-MiniLM-L12-v2`, `shramii_faq_st_v1`, `fallback_active: false`). Live Docker `POST /api/v1/test-lab/run-all` passed **`8/8`** (`case-1` 377ms, `case-2` 365ms, `case-3` 12153ms, `case-4` 3782ms, `case-5` 9810ms, `case-6` 302ms, `case-7` 7644ms, `case-8` 315ms). Fresh `KnowledgeBase` screenshot captured with green `"Neural Multilingual Embeddings"` badge (`docs/screenshots/06-knowledge-base-rag.png`). Demo dataset reset cleanly to `10 visits / 3 technicians / 4 waiting-list` for 3-minute recording.

---

## 4. Verified Live SQL & MongoDB Demo Query Outputs

### `TOMORROW_SCHEDULE_SQL` (`GET /api/v1/logs/sql-demo`, `service_date=2026-12-30`, 12 rows)

```text
TECH-01 | Rajesh Kulkarni | 09:00-11:00 | confirmed        | VIS-001 | Aarav Sharma  | washing_machine
TECH-01 | Rajesh Kulkarni | 11:00-13:00 | (available)      | -       | -             | -
TECH-01 | Rajesh Kulkarni | 14:00-16:00 | (available)      | -       | -             | -
TECH-01 | Rajesh Kulkarni | 16:00-18:00 | pending_followup | VIS-010 | Neha Kapoor   | washing_machine
TECH-02 | Meera Deshmukh  | 09:00-11:00 | confirmed        | VIS-002 | Priya Verma   | refrigerator
TECH-02 | Meera Deshmukh  | 11:00-13:00 | pending_followup | VIS-005 | Vikram Patel  | ac
TECH-02 | Meera Deshmukh  | 14:00-16:00 | pending_followup | VIS-008 | Deepa Reddy   | geyser
TECH-02 | Meera Deshmukh  | 16:00-18:00 | (available)      | -       | -             | -
TECH-03 | Arjun Nair      | 09:00-11:00 | (available)      | -       | -             | -
TECH-03 | Arjun Nair      | 11:00-13:00 | pending_followup | VIS-006 | Ananya Gupta  | microwave
TECH-03 | Arjun Nair      | 14:00-16:00 | human_review     | VIS-009 | Siddharth Rao | ro_purifier
TECH-03 | Arjun Nair      | 16:00-18:00 | rescheduled      | VIS-004 | Sneha Iyer    | washing_machine
```

### `MONGO_HUMAN_REVIEW_QUERY_DOC` (`GET /api/v1/logs/mongo-demo`, 2 documents matched)

```json
{
  "event_uuid": "589208da-124c-57a6-a249-721f1d027e35",
  "aggregate_id": "VIS-009",
  "aggregate_type": "visit",
  "booking_preserved": true,
  "calling_outcome": "faq_or_cost_question",
  "confirmation_status": "human_review",
  "created_at": "2026-12-29T09:09:11.119206+05:30",
  "customer_id": "CUST-009",
  "decision_reason": "Final repair cost unknown before diagnosis; escalated for human specialist quote.",
  "error": null,
  "escalated_to_human": true,
  "event_type": "agent_decision",
  "human_review_case_id": "HR-0A8077A8",
  "is_test_fixture": false,
  "needs_human_attention": true,
  "rag_result": {
    "query": "How much will the repair cost?",
    "answer": "The standard inspection and diagnosis fee is INR 249, which is not waived. The final repair cost cannot be determined before a physical technician inspection and diagnosis. A human specialist will follow up with an accurate quote after the inspection."
  }
}
```

---

## 5. Captured Live Screenshots (`docs/screenshots/`)

- [01-dashboard.png](screenshots/01-dashboard.png) — Desktop Operations Dashboard (`/`)
- [02-call-simulator.png](screenshots/02-call-simulator.png) — Call Simulator with DTMF `7` retry (`/simulator`)
- [03-schedule.png](screenshots/03-schedule.png) — 3-Technician Schedule Grid (`/schedule`)
- [04-human-review.png](screenshots/04-human-review.png) — Human Review Center (`/human-review`)
- [05-agent-workflow.png](screenshots/05-agent-workflow.png) — Responsive LangGraph Topology (`/workflow`)
- [06-knowledge-base-rag.png](screenshots/06-knowledge-base-rag.png) — Knowledge Base & Live RAG Tester (`/knowledge-base`)
- [07-logs-sql-demo.png](screenshots/07-logs-sql-demo.png) — Live SQL Demo Tab (`/logs`)
- [08-logs-mongo-demo.png](screenshots/08-logs-mongo-demo.png) — Live MongoDB Human-Review Tab (`/logs`)
- [09-test-lab-8-of-8.png](screenshots/09-test-lab-8-of-8.png) — Test Lab showing `8/8 Passed` (`/test-lab`)
- [10-mobile-dashboard.png](screenshots/10-mobile-dashboard.png) — Mobile `390x844` Dashboard (`/`)
