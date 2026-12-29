# Shramii VoiceOps — Development Plan & Shared Contracts

> **Single Source of Truth** for all engineering workers building **Shramii VoiceOps — Intelligent Repair Scheduling Agent** based on `Shramii - AI-ML Interns Assignment (2).pdf`.

## 1. Mission & Evaluation Priorities

| Evaluation Area | Marks | Primary Owner(s) |
|---|---|---|
| Logic and handling of the 8 test cases | 30 | Worker 1, Worker 2, Worker 3, Worker 7 |
| Working agent flow | 25 | Worker 1, Worker 4, Worker 5 |
| Use of LangGraph, RAG and databases | 20 | Worker 1, Worker 2, Worker 3 |
| Integration design (one-page, no code) | 15 | Worker 8 |
| Code clarity and documentation | 10 | Worker 8, Principal Lead |

**Application Timezone**: `Asia/Kolkata` (IST, UTC+05:30). `tomorrow_date` is always computed dynamically from IST `date.today() + timedelta(days=1)`.

**Data Safety**: 100% fictional customers, phone numbers (`+91-90000-000xx`), addresses, and technician records. Zero real phone calls. Secrets live only in `.env` (gitignored).

**Model Mode**: Configurable via `LLM_MODE=gemini|mock` and `GEMINI_MODEL=<model>`.
- `gemini` mode uses genuine LangChain `ChatGoogleGenerativeAI` structured output calls against the live Gemini API key in `.env`.
- `mock` mode uses a deterministic local adapter implementing the exact same interface, LangGraph graph, Pydantic validation, RAG retrieval, and PostgreSQL/MongoDB persistence — never bypassing the workflow.

---

## 2. Repository Structure & File Ownership Boundaries

To allow parallel multi-agent execution without merge conflicts, each worker owns a strictly disjoint file set. Shared integration files (`backend/app/main.py`, `DEVELOPMENT_PLAN.md`, final fixes) are owned by the Principal Lead.

```text
voice agent/
├── backend/
│   ├── app/
│   │   ├── core/            [Worker 6 + Lead] config.py, logging.py, observability.py, timezone.py, security.py
│   │   ├── database/        [Worker 3] postgres.py, mongodb.py, seed.py, outbox.py, sql_queries.py
│   │   ├── models/          [Worker 3] orm.py (SQLAlchemy 2.x models)
│   │   ├── schemas/         [Lead/Shared] contracts.py (Pydantic API & agent schemas)
│   │   ├── repositories/    [Worker 3] scheduling_repo.py, visit_repo.py, review_repo.py, mongo_repo.py
│   │   ├── services/        [Worker 3 + Worker 4] scheduling_service.py [W3], campaign_service.py [W4], session_service.py [W4], test_lab_service.py [W4]
│   │   ├── rag/             [Worker 2] loader.py, vector_store.py, retriever.py, prompts.py, llm_factory.py, extractor.py, guardrails.py
│   │   ├── agents/          [Worker 1] calling_agent.py, detail_agent.py, decision_agent.py
│   │   ├── graph/           [Worker 1] state.py, workflow.py, checkpointer.py, diagram.py
│   │   ├── api/             [Worker 4] deps.py, router_*.py (health, dashboard, entities, calls, schedule, waitlist, reviews, rag, logs, test_lab, demo)
│   │   └── main.py          [Lead/Worker 4] FastAPI app factory, CORS, exception handlers, lifespan
│   ├── migrations/          [Worker 3] alembic.ini, env.py, versions/0001_initial_schema.py
│   ├── tests/               [Worker 7] conftest.py, test_*.py (unit, integration, concurrency, 8 cases, security, rag, graph)
│   ├── Dockerfile           [Worker 6]
│   └── requirements.txt     [Lead/Worker 6]
├── frontend/                [Worker 5]
│   ├── src/
│   │   ├── components/
│   │   ├── pages/           Dashboard, CallSimulator, Schedule, CustomersVisits, WaitingList, HumanReview, AgentWorkflow, KnowledgeBase, LogsObservability, TestLab
│   │   ├── hooks/
│   │   ├── services/api.ts
│   │   ├── types/api.ts
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── tests/               [Worker 5 / Worker 7] Vitest + Playwright e2e
│   ├── Dockerfile           [Worker 6]
│   └── package.json
├── data/
│   ├── faq/                 [Worker 2] markdown/json FAQ + mock inspection price list (NO fixed repair quotes!)
│   └── fine_tuning_samples.jsonl [Worker 2] exactly 10 validated EN/HI/Hinglish examples
├── scripts/                 [Worker 6] setup.ps1, start.ps1, test.ps1, seed.ps1, reset_demo.ps1, verify_langsmith.py, generate_diagrams.py
├── docs/                    [Worker 8]
│   ├── architecture.md
│   ├── agent-flow.md        (+ rendered PNG/SVG from real graph)
│   ├── integration-design.md
│   ├── integration-design.pdf (strictly 1 readable page!)
│   ├── database-schema.md
│   ├── test-results.md
│   ├── trace-links.md
│   ├── demo-script.md
│   ├── interview-guide.md   (30+ grounded Q&As)
│   └── requirements-checklist.md
├── .github/workflows/ci.yml [Worker 6]
├── docker-compose.yml       [Worker 6]
├── .env.example             [Worker 6]
├── .gitignore               [Lead]
├── README.md                [Worker 8]
└── DEVELOPMENT_PLAN.md      [Lead]
```

---

## 3. Shared Data Model & Slot Constants

### Time Slots (Fixed 2-hour windows, IST)
- `09:00-11:00`
- `11:00-13:00`
- `14:00-16:00`
- `16:00-18:00`

### Seeded Entities (Exactly 10 visits, 3 technicians, 4 waiting-list customers)
**Technicians (3)**:
| ID | Name | Skills | Zone |
|---|---|---|---|
| `TECH-01` | Rajesh Kulkarni | `washing_machine`, `refrigerator`, `microwave` | Central |
| `TECH-02` | Meera Deshmukh | `ac`, `refrigerator`, `geyser` | West |
| `TECH-03` | Arjun Nair | `washing_machine`, `ac`, `ro_purifier`, `microwave` | South |

Total slots tomorrow: `3 * 4 = 12`.

**Initially Booked Visits (10)**:
| Visit ID | Customer ID | Customer Name | Lang | Appliance | Tech | Slot | Designed Demo Purpose |
|---|---|---|---|---|---|---|---|
| `VIS-001` | `CUST-001` | Aarav Sharma | `en` | `washing_machine` | `TECH-01` | `09:00-11:00` | Standard EN confirmation |
| `VIS-002` | `CUST-002` | Priya Verma | `hi` | `refrigerator` | `TECH-02` | `09:00-11:00` | Hindi / Hinglish confirmation |
| `VIS-003` | `CUST-003` | Rohan Joshi | `en` | `ac` | `TECH-03` | `09:00-11:00` | Cancellation → frees slot for `WL-001` |
| `VIS-004` | `CUST-004` | Sneha Iyer | `en` | `washing_machine` | `TECH-01` | `11:00-13:00` | Valid reschedule to `16:00-18:00` |
| `VIS-005` | `CUST-005` | Vikram Patel | `en` | `ac` | `TECH-02` | `11:00-13:00` | Case 1: Presses 7 (wrong key retry) |
| `VIS-006` | `CUST-006` | Ananya Gupta | `en` | `microwave` | `TECH-03` | `11:00-13:00` | Case 2: No answer |
| `VIS-007` | `CUST-007` | Kabir Mehta | `en` | `refrigerator` | `TECH-01` | `14:00-16:00` | Case 3: Presses 1, then not home |
| `VIS-008` | `CUST-008` | Deepa Reddy | `en` | `geyser` | `TECH-02` | `14:00-16:00` | Case 4: "Come sometime after lunch, maybe" |
| `VIS-009` | `CUST-009` | Siddharth Rao | `en` | `ro_purifier` | `TECH-03` | `14:00-16:00` | Case 6 (burning smell) / Case 7 (repair cost) |
| `VIS-010` | `CUST-010` | Neha Kapoor | `en` | `washing_machine` | `TECH-01` | `16:00-18:00` | Case 8: "Do not call me again" |

Notice: **`11:00-13:00` is 100% occupied across all 3 technicians** so Case 5 (requesting an already-full slot) triggers authentically!
Open slots initially: `TECH-02 16:00-18:00` and `TECH-03 16:00-18:00`.

**Waiting List (4)**:
| WL ID | Customer ID | Name | Priority | Appliance | Preferred Slots |
|---|---|---|---|---|---|
| `WL-001` | `CUST-011` | Manoj Tiwari | 1 | `ac` | `["09:00-11:00", "11:00-13:00"]` |
| `WL-002` | `CUST-012` | Kavita Singh | 2 | `washing_machine` | `["11:00-13:00", "14:00-16:00"]` |
| `WL-003` | `CUST-013` | Amit Kulkarni | 3 | `refrigerator` | `["09:00-11:00", "16:00-18:00"]` |
| `WL-004` | `CUST-014` | Pooja Menon | 4 | `microwave` | `["14:00-16:00", "16:00-18:00"]` |

### PostgreSQL Double-Booking Prevention
1. `technician_slots` uses `EXCLUDE USING gist (technician_id WITH =, slot_window WITH &&)` (`btree_gist`) to make overlapping technician shifts impossible.
2. `final_schedule` uses a **partial unique index**:
   ```sql
   CREATE UNIQUE INDEX uq_final_schedule_active_slot
   ON final_schedule (technician_slot_id)
   WHERE status IN ('confirmed', 'rescheduled', 'allocated_from_waitlist', 'pending_followup', 'human_review');
   ```
3. Application scheduling executes inside a single PostgreSQL transaction using `SELECT ... FOR UPDATE` on `technician_slots` rows in deterministic ID order (deadlock-free), catching `IntegrityError` and returning structured conflict responses with alternative available slots.

---

## 4. Shared Detail Agent Structured JSON Schema (`DetailExtraction`)

```json
{
  "customer_id": "CUST-001",
  "visit_id": "VIS-001",
  "intent": "confirm | cancel | reschedule | ask_question | safety_emergency | do_not_call | ambiguous | unknown",
  "confirmation_status": "confirmed | cancelled | reschedule_requested | unconfirmed | human_review | safety_escalated | dnc_paused",
  "appliance_type": "washing_machine | refrigerator | ac | microwave | geyser | ro_purifier | null",
  "appliance_problem": "string | null",
  "landmark": "string | null",
  "preferred_date": "YYYY-MM-DD | null",
  "preferred_time_slot": "09:00-11:00 | 11:00-13:00 | 14:00-16:00 | 16:00-18:00 | null",
  "urgency": "low | normal | high | critical",
  "language": "en | hi | hinglish",
  "clarification_required": true,
  "clarification_question": "string | null",
  "confidence": 0.0,
  "do_not_call": false,
  "safety_hazard_detected": false,
  "contradiction_detected": false,
  "explicit_facts": ["..."],
  "inferred_fields": ["..."],
  "additional_notes": "string | null"
}
```
Unknown fields MUST be `null` (never hallucinated).

---

## 5. LangGraph State & Routing

`VoiceOpsState` flows through:
`START → load_context → calling_agent → (route_after_calling) → [rag_retrieval | detail_agent | decision_agent | safety_escalation | human_review_interrupt | persist_and_schedule]`

- `detail_agent → (route_after_detail) → [safety_escalation | rag_retrieval | clarification_node | decision_agent | human_review_interrupt | persist_and_schedule]`
- `rag_retrieval → [human_review_interrupt | persist_and_schedule]` (cost uncertainty & low-confidence/unsupported queries ALWAYS escalate to human!)
- `decision_agent → [human_review_interrupt | persist_and_schedule]`
- `human_review_interrupt` uses `langgraph.types.interrupt(...)` backed by a persistent PostgreSQL checkpointer (or fallback SQLite/Memory checkpointer only in isolated unit tests). Resuming with `Command(resume=...)` checks idempotency keys before applying side effects.
- **No answer**: marks visit `unconfirmed` / `pending_followup`, records attempt, retains slot hold according to follow-up policy (does NOT confirm or silently cancel).
- **Wrong key**: explains valid options (`1 confirm, 2 cancel, 3 reschedule`), bounded retry (`MAX_DTMF_RETRIES = 3`), escalates if exceeded.
- **Do not call**: persists `customers.do_not_call = true`, stops automated comms, excludes from future campaigns, preserves visit record (does NOT assume visit cancelled!).
- **Burning smell**: immediate safety advice (stop using, unplug only if safe, no DIY repair steps), escalates immediately to human review (`urgency = critical`).
- **Repair cost question**: RAG retrieves inspection fee (`₹249` mock fee), explicitly states final repair cost cannot be determined before diagnosis, escalates to human review.
- **Waiting list allocation**: only allocates after explicit acceptance simulation (`accept_waitlist_offer` action).

---

## 6. REST API Contract (`/api/v1`)

- `GET  /health` — PG, Mongo, ChromaDB, LLM mode, LangSmith status
- `GET  /dashboard/metrics` — real DB metrics, utilization, call distribution, recent events
- `POST /campaigns/confirm-tomorrow` — runs campaign skipping `do_not_call` customers
- `GET  /customers`, `GET /customers/{id}`, `GET /technicians`, `GET /visits`, `GET /visits/{id}`
- `POST /calls/sessions` — start simulated outbound call (returns session + initial prompt + LangGraph node trace)
- `GET  /calls/sessions/{session_id}` — session state, transcript, extraction, decision, events
- `POST /calls/sessions/{session_id}/input` — `{ channel: "dtmf"|"text"|"speech", value: string, language?: "en"|"hi"|"hinglish" }`
- `POST /calls/sessions/{session_id}/no-answer` — simulate unanswered call
- `POST /calls/sessions/{session_id}/end` — finalize/archive session
- `GET  /calls/sessions/{session_id}/stream` — Server-Sent Events (SSE) for real LangGraph node events
- `GET  /schedule` — tomorrow's schedule grouped by technician (`?date=YYYY-MM-DD`)
- `GET  /schedule/slots` — all slots with status (`available`, `booked`, etc.)
- `POST /schedule/assign` — validated manual move/reschedule (enforces DB constraints, returns 409 on conflict + alternatives)
- `GET  /waiting-list` — all waiting-list entries + eligibility
- `POST /waiting-list/{id}/offer` — offer freed slot to eligible waiting-list customer
- `POST /waiting-list/{id}/respond` — `{ accepted: bool, response_note?: string }` (explicit acceptance required!)
- `GET  /human-review` — list cases (`?status=open`)
- `GET  /human-review/{case_id}` — case detail + transcript + extracted JSON + graph state
- `POST /human-review/{case_id}/resolve` — `{ action: "approve"|"reject"|"reschedule"|"cancel"|"confirm"|"resolve", preferred_slot?: string, notes?: string, override_fields?: object }` (resumes interrupted LangGraph!)
- `GET  /rag/documents` — FAQ + mock inspection price list entries
- `POST /rag/query` — `{ query: string, language?: string }` returns answer, sources, retrieval score, grounding status, escalated flag
- `GET  /logs/calls`, `GET /logs/transcripts`, `GET /logs/extractions`, `GET /logs/decisions`, `GET /logs/errors`, `GET /logs/sql-demo`, `GET /logs/mongo-demo`
- `GET  /graph/topology` — actual LangGraph nodes, edges, Mermaid definition
- `GET  /test-lab/cases` — metadata for all 8 mandatory + bonus cases
- `POST /test-lab/run/{case_id}` — runs isolated test fixture (does NOT corrupt main demo schedule!)
- `POST /test-lab/run-all` — runs all 8 mandatory test cases in isolation and stores report
- `POST /demo/reset` — `{ confirm: "RESET_DEMO_DATA" }` resets only fictional demo records

---

## 7. Requirements Traceability Matrix

| Assignment Requirement | Component / File | Verified By |
|---|---|---|
| 10 visits, 3 technicians, 4 waiting list (mock only) | `backend/app/database/seed.py` | DB count query + API |
| Calling agent: exact prompt "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule." | `backend/app/agents/calling_agent.py` | Case 1, 2, EN/HI calls |
| Detail agent: HI/EN/Hinglish → structured JSON | `backend/app/agents/detail_agent.py`, `backend/app/rag/extractor.py` | Case 3, 4, 6, 8 + JSONL |
| Decision agent: schedule + waitlist + human escalation + 1-line reason | `backend/app/agents/decision_agent.py`, `backend/app/services/scheduling_service.py` | Case 5 + waitlist tests |
| LangGraph: StateGraph, conditional routing, HITL interrupt/resume | `backend/app/graph/workflow.py`, `checkpointer.py` | Graph & HITL tests |
| LangChain: model calls, prompts, structured output | `backend/app/rag/llm_factory.py`, `extractor.py` | Live Gemini test |
| RAG: original FAQ + price list, escalate unknown | `data/faq/`, `backend/app/rag/` | Case 7 + RAG tests |
| LangSmith: `shramii-voiceops`, 1 success + 1 real failed trace | `backend/app/core/observability.py`, `scripts/verify_langsmith.py` | `docs/trace-links.md` |
| PostgreSQL schema + double-booking constraint + SQL query | `backend/app/models/orm.py`, `migrations/`, `sql_queries.py` | Concurrency test + SQL demo |
| MongoDB transcripts, extracted JSON, decision logs + human query | `backend/app/database/mongodb.py`, `repositories/mongo_repo.py` | Mongo demo query |
| 8 mandatory test cases | `backend/tests/test_assignment_cases.py`, Test Lab UI | Pytest + Playwright |
| 10 fine-tuning JSONL samples | `data/fine_tuning_samples.jsonl` | Schema validator test |
| 1-page integration design (MD + PDF) | `docs/integration-design.md`, `docs/integration-design.pdf` | Visual PDF check |
| Flow diagram from actual graph | `docs/agent-flow.md`, `docs/agent-flow.png` | Script + visual check |
| 3-minute demo video script (recording if available) | `docs/demo-script.md` | Manual review |
| 20-min interview prep (30+ Q&As) | `docs/interview-guide.md` | Doc review |
