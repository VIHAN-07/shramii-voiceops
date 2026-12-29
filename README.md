# Shramii VoiceOps — Intelligent Repair Scheduling Agent

**Shramii VoiceOps** is a full-stack, multi-agent repair scheduling automation system built for the Shramii AI/ML Interns Assignment. It simulates outbound confirmation calls for tomorrow's home-appliance repair visits in **English, Hindi, and Hinglish**, extracts structured JSON using **LangChain + Gemini** (with full deterministic `mock` parity), grounds policy/pricing questions via **ChromaDB RAG**, enforces conflict-free scheduling with **PostgreSQL**, archives variable-shape conversation logs in **MongoDB** via a **transactional outbox**, and pauses risky or ambiguous cases for **Human-in-the-Loop (HITL)** resolution using native **LangGraph `interrupt()` / `Command(resume=...)`**.

> **Data Safety & Simulation Notice**: All customers, phone numbers (`+91-90000-xxxxx`), addresses, technicians, and outbound calls are **100% fictional and simulated**. Zero real phone calls are placed. All schedule dates are computed dynamically in **`Asia/Kolkata` (IST, UTC+05:30)** so "tomorrow" always stays accurate.

---

## Key Features

- **Multi-Agent LangGraph Workflow** (`backend/app/graph/workflow.py`): 9 compiled nodes (`load_context`, `calling_agent`, `detail_agent`, `rag_retrieval`, `clarification_node`, `safety_escalation`, `decision_agent`, `human_review_interrupt`, `persist_and_schedule`) with conditional routing and bounded retries (`max_dtmf_retries=3`, `max_clarification_retries=2`).
- **Exact IVR Prompt & Multilingual NLU**: Delivers `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."` across EN/HI/Hinglish, parsing free text into strict Pydantic `DetailExtraction` JSON (`null` for unknown fields — never guessed).
- **Grounded RAG (No Fixed Repair Quotes)**: Indexes 11 Markdown/JSON files in `data/faq/` into ChromaDB using `paraphrase-multilingual-MiniLM-L12-v2` (with explicit `hash_fallback` offline mode). Shares **only the mock INR 249 inspection & diagnosis fee**, blocks fabricated totals via `sanitize_rag_answer()`, and escalates repair-cost / out-of-scope / prompt-injection queries.
- **Deterministic Safety & Policy Guardrails**: Runs Python policy checks *after* both Gemini and mock extraction — burning smell/shock/gas hazards emit non-DIY safety guidance (`urgency="critical"`), contradictions immediately clear prior confirmation to `unconfirmed`, vague times stay `null`, and Do-Not-Call (`do_not_call=true`) halts outreach **without cancelling the visit**.
- **PostgreSQL Double-Booking Prevention**: Combines `btree_gist` exclusion constraint (`excl_technician_slots_no_overlap`), partial unique index `uq_final_schedule_active_slot`, deadlock-free `SELECT ... FOR UPDATE` locks in ascending `slot_id` order, and nested savepoints returning HTTP `409` with open alternatives.
- **Explicit Waiting-List Acceptance**: Cancelling a visit releases its slot and surfaces eligible waiting-list entries — allocation happens **only** after explicit acceptance (`POST /api/v1/waiting-list/{id}/respond` with `accepted=true`).
- **Transactional PG → MongoDB Outbox**: `scheduling_events` guarantees committed PostgreSQL bookings survive temporary MongoDB outages and sync idempotently (`event_uuid` + `$setOnInsert`).
- **10-Page React Operations Console** (`frontend/src/pages/`): Dashboard, Call Simulator (with SSE streaming), Schedule, Customers & Visits, Waiting List, Human Review, Agent Workflow, Knowledge Base, Logs & Observability, and isolated Test Lab.

---

## Business Scenario & Seeded Data

`backend/app/database/seed.py` idempotently seeds **dynamic IST tomorrow**:
- **3 Technicians**: `TECH-01` (Rajesh Kulkarni, Central), `TECH-02` (Meera Deshmukh, West), `TECH-03` (Arjun Nair, South).
- **12 Slots** (`3 × 4` fixed 2-hour IST windows): `09:00-11:00`, `11:00-13:00`, `14:00-16:00`, `16:00-18:00`.
- **10 Initially Booked Visits** (`VIS-001`..`VIS-010`) — **`11:00-13:00` is 100% occupied (3/3 technicians)** so Case 5 triggers authentically. Open slots initially: `TECH-02 16:00-18:00` and `TECH-03 16:00-18:00`.
- **4 Waiting-List Entries** (`WL-001`..`WL-004`, priorities 1–4).

---

## Architecture Overview

```text
React 18 + Vite UI (10 pages, http://localhost:5173)
        │  HTTPS JSON + SSE stream
        ▼
FastAPI Service (11 routers under /api/v1, http://localhost:8000)
        │
        ▼
LangGraph StateGraph (9 nodes, PostgresSaver checkpointer / MemorySaver fallback)
   ├── CallingAgent        (DTMF 1/2/3, retries, DNC/no_answer, safety pre-screen)
   ├── DetailAgent         (LangChain Gemini / mock -> DetailExtraction + guardrails)
   ├── RAG Retrieval       (ChromaDB cosine search + INR 249 policy + escalation)
   ├── Safety Escalation   (non-DIY advice, urgency=critical)
   ├── DecisionAgent       (read-only slot & waitlist evaluation, 1-line reasons)
   ├── HumanReviewInterrupt(langgraph.types.interrupt() / Command(resume=...))
   └── Persist & Schedule  (single PG TX -> scheduling_events outbox -> MongoDB)
```

See [docs/architecture.md](docs/architecture.md) and [docs/agent-flow.md](docs/agent-flow.md) (embedding the compiled [docs/agent-flow.png](docs/agent-flow.png)) for full details.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x, Alembic, psycopg 3, PyMongo |
| **AI / Agentic** | LangGraph (`StateGraph`, `interrupt`/`Command`, `PostgresSaver`), LangChain, `langchain-google-genai` (`gemini-3.5-flash-lite`), LangSmith |
| **RAG / Embeddings** | ChromaDB (`PersistentClient`), `sentence-transformers` (`paraphrase-multilingual-MiniLM-L12-v2`) + explicit `hash_fallback` |
| **Databases** | PostgreSQL 16 (`btree_gist`, partial unique index), MongoDB 7 |
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, React Router v6, Recharts, Lucide React |
| **Testing & Tooling** | Vitest, Playwright, Pytest, ReportLab, Docker Compose, GitHub Actions |

---

## Prerequisites

- **Option A (Recommended)**: Docker Desktop (with Docker Compose v2).
- **Option B (Local non-Docker)**: Python 3.11+, Node.js 18+/20+, PostgreSQL 16 (with `btree_gist`), and MongoDB 7 running locally.
- Optional: Gemini API key (`GEMINI_API_KEY`) for live `LLM_MODE=gemini`; LangSmith key (`LANGSMITH_API_KEY`) for cloud trace uploads. *(Without keys, `LLM_MODE` cleanly resolves to `mock`.)*

---

## Quick Start — Docker Compose (Recommended)

```powershell
# 1. Copy environment template (NEVER commit .env!)
Copy-Item .env.example .env

# 2. (Optional) Edit .env to set LLM_MODE=gemini and GEMINI_API_KEY=<your_key>

# 3. Build and start PostgreSQL, MongoDB, FastAPI backend, and React/Nginx frontend
docker compose up --build
```

Once healthy:
- **Web UI**: `http://localhost:5173`
- **FastAPI Swagger Docs**: `http://localhost:8000/docs`
- **Health Check**: `http://localhost:8000/api/v1/health`

*(Note: `docker-compose.yml` defaults `LLM_MODE=mock` unless overridden in `.env`, and automatically routes backend DB traffic to `postgres:5432` and `mongodb:27017` inside the Compose network.)*

### Local Non-Docker Alternative

```powershell
# Terminal 1 — Backend (with PG & Mongo running on localhost)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000

# Terminal 2 — Frontend
Set-Location frontend
npm install
npm run dev
```

Helper PowerShell scripts are available in `scripts/`: `setup.ps1`, `start.ps1`, `seed.ps1`, `reset_demo.ps1`, `test.ps1`, `generate_diagrams.py`, and `verify_langsmith.py`.

---

## Environment Variables (from `.env.example`)

| Variable | Default (`.env.example`) | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Application environment label |
| `API_PORT` / `FRONTEND_PORT` | `8000` / `5173` | Exposed service ports |
| `CORS_ORIGINS` | `http://localhost:5173,...` | Explicit CORS allowlist (never `*` with credentials) |
| `LLM_MODE` | `mock` | `gemini` or `mock` (auto-falls back to `mock` if key missing) |
| `GEMINI_API_KEY` | placeholder | Google Gemini API key (**only in `.env`**) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | LangChain `ChatGoogleGenerativeAI` model name |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `25` / `2` | LLM timeout and retry bounds |
| `LANGSMITH_TRACING` | `false` | Enable LangSmith trace uploads (`true`/`false`) |
| `LANGSMITH_API_KEY` | placeholder | LangSmith key (**only in `.env`**) |
| `LANGSMITH_PROJECT` | `shramii-voiceops` | Target LangSmith project |
| `DATABASE_URL` | `postgresql+psycopg://...` | PostgreSQL DSN (overridden to `@postgres:5432` in Compose) |
| `MONGODB_URL` / `MONGODB_DB_NAME` | `mongodb://localhost:27017` / `shramii_voiceops` | MongoDB connection (overridden to `mongodb://mongodb:27017` in Compose) |
| `EMBEDDING_MODE` | `auto` | `auto` \| `sentence_transformers` \| `hash_fallback` |
| `EMBEDDING_MODEL` | `paraphrase-multilingual-MiniLM-L12-v2` | Multilingual SentenceTransformer model |
| `RAG_CONFIDENCE_THRESHOLD` | `0.42` | Minimum cosine similarity for grounded FAQ answers |
| `INSPECTION_FEE_INR` | `249` | Mock inspection & diagnosis fee (no fixed repair totals) |
| `MAX_DTMF_RETRIES` / `MAX_CLARIFICATION_RETRIES` | `3` / `2` | Bounded agent retry limits before HITL escalation |

---

## Core Technical Explanations

- **Why LangGraph?** Durable multi-turn branching across 9 nodes, bounded retries, and true HITL pause/resume (`interrupt()` + `Command(resume=...)`) persisted via `PostgresSaver`.
- **Why LangChain?** Standardizes `ChatGoogleGenerativeAI` invocation, prompt templates, structured output parsing, fault-injection testing (`RunnableLambda`), and LangSmith tracing hooks.
- **Why RAG + Guardrails?** Answers FAQs strictly from `data/faq/` in ChromaDB, retrieves only the INR 249 inspection fee for repair-cost questions, blocks hallucinated rupee totals via regex sanitization, and escalates low-confidence or unsupported queries.
- **Why PostgreSQL + MongoDB?** PostgreSQL enforces ACID bookings, `btree_gist` exclusion constraints, partial unique indexes, and row locks; MongoDB stores flexible transcripts, full nested `DetailExtraction` JSON, and decision/error logs fed via the transactional outbox (`scheduling_events`).
- **Scheduling Constraint Highlight**:
  ```sql
  CREATE UNIQUE INDEX uq_final_schedule_active_slot
  ON final_schedule (technician_slot_id)
  WHERE status IN ('confirmed', 'rescheduled', 'allocated_from_waitlist', 'pending_followup', 'human_review');
  ```
  Paired with `EXCLUDE USING gist (technician_id WITH =, slot_window WITH &&)` on `technician_slots` and ascending-ID `SELECT ... FOR UPDATE` locks inside `scheduling_service.py`.

---

## Demo Workflow & SQL / Mongo Queries

1. Open `http://localhost:5173/simulator` and test `VIS-001` (EN confirm), `VIS-002` (HI/Hinglish), `VIS-007` (Case 3 contradiction), `VIS-008` (Case 4 ambiguous time), `VIS-009` (Case 6 burning smell / Case 7 repair cost), `VIS-010` (Case 8 DNC).
2. Check `/schedule` (confirm `11:00-13:00` is full and conflicts return HTTP `409` + alternatives), `/waiting-list` (explicit acceptance required), `/human-review` (resume paused LangGraph threads), and `/test-lab` (isolated runner for all 8 mandatory + 6 bonus cases).
3. Inspect required assignment queries live on `/logs` or via:
   - `GET /api/v1/logs/sql-demo` → executes `TOMORROW_SCHEDULE_SQL` (`backend/app/database/sql_queries.py`)
   - `GET /api/v1/logs/mongo-demo` → executes `MONGO_HUMAN_REVIEW_QUERY_DOC` on `agent_decision_logs`
4. Reset demo data safely anytime via UI or `POST /api/v1/demo/reset` with `{"confirm": "RESET_DEMO_DATA"}`.

Full SQL and Mongo query listings are in [docs/database-schema.md](docs/database-schema.md).

---

## LangSmith Observability

Tracing hooks live in `backend/app/core/observability.py`, targeting project `shramii-voiceops`. Once a valid project-scoped `LANGSMITH_API_KEY` is placed in `.env`, run:

```powershell
.\.venv\Scripts\python.exe scripts\verify_langsmith.py --project shramii-voiceops
```

> **Current Status**: **Verified live on AWS US** (`https://aws.api.smith.langchain.com`). Real live-Gemini success trace (`436929c7-7ead-4e6a-bf21-fc125c6d5554`) and controlled failure traces (`e4d4c159-38c8-493c-9ee1-51dc38fa3f08` / `4e9bf566-eab1-43e1-8462-bbc87da1ca72`) are recorded in [docs/trace-links.md](docs/trace-links.md). Public share links can be clicked directly inside `https://aws.smith.langchain.com`.

---

## Fine-Tuning Dataset (`data/fine_tuning_samples.jsonl`)

Contains **10 validated EN/HI/Hinglish JSONL samples** (`FT-01`..`FT-10`) matching the `DetailExtraction` contract: English confirmation, Hindi confirmation, Hinglish appliance problem + landmark, cancellation, rescheduling, ambiguous slot, burning smell (critical), Do Not Call, contradiction after confirmation, and missing information.

---

## Verification Status & Screenshots

> **GitHub Repository Description**: *Multi-agent AI repair scheduling assistant built with LangGraph, LangChain (Gemini), multilingual ChromaDB RAG (`paraphrase-multilingual-MiniLM-L12-v2`), PostgreSQL (`btree_gist` double-booking guard), MongoDB, FastAPI, and React.*

- **Docker Compose Stack**: All 4 services verified healthy (`postgres:16-alpine`, `mongo:7`, `backend` on `:8000`, `frontend` on `:5173`) with `INSTALL_SENTENCE_TRANSFORMERS=true` and `checkpointer_backend: "postgres"`.
- **Backend Pytest Suite**: **`122 passed, 0 failed, 0 skipped`** (`31.24s`) live against PostgreSQL 16 + MongoDB 7 + ChromaDB + LangGraph `PostgresSaver` (includes double-booking `IntegrityError`, `btree_gist` overlap exclusion, 4-thread `Barrier` concurrency race, outbox recovery, DNC exclusion, waitlist explicit acceptance, HITL interrupt/resume).
- **Frontend**: `npm run typecheck` (`0` errors), `vitest` (`6/6` passed), `vite build` (`dist/` cleanly built), zero console or HTTP 4xx/5xx errors in live browser check.
- **RAG Neural Multilingual Embeddings**: Active in Docker via `paraphrase-multilingual-MiniLM-L12-v2` in isolated collection **`shramii_faq_st_v1`** (`fallback_active: false`, `20` docs indexed) — EN service hours `0.764`, HI service hours `0.724`, inspection fee `0.640`, repair cost `0.518` (escalates), Tesla `0.319` (`unsupported`), burning smell `0.415` (escalates with non-DIY safety guidance). Active embedding backend/model is surfaced in `/api/v1/health`, `/api/v1/rag/query`, `/knowledge-base`, and the sidebar.
- **Test Lab (8 Mandatory Cases)**: **`8 / 8 PASSED`** (`0` failed) live in Docker against isolated fixtures + live **`gemini-3.5-flash-lite`** + neural RAG + PostgreSQL + MongoDB (`case-1` 377ms, `case-2` 365ms, `case-3` 12153ms, `case-4` 3782ms, `case-5` 9810ms, `case-6` 302ms, `case-7` 7644ms, `case-8` 315ms).
- **Fine-Tuning JSONL**: `10/10` valid examples in `data/fine_tuning_samples.jsonl`.
- **Integration Design**: 1-page A4 landscape PDF (`docs/integration-design.pdf`).
- **Git & Secret Hygiene**: `171` tracked files, `0` secret/PII hits across full `git log -p --all`, `0` broken Markdown/image links, `.env` and `chroma_data/` ignored.
- **Known Limitations**: Telephony/ASR/TTS are simulated (no live Twilio/Exotel calls); local demo endpoints are unauthenticated; LangSmith public share links require clicking Share in `aws.smith.langchain.com` (write-only `lsv2_tr_` key); demo video recording is manual (`docs/demo-script.md`).

### Live Interface Screenshots (`docs/screenshots/`)

| Operations Dashboard | Call Simulator (DTMF `7`) |
|---|---|
| ![Dashboard](docs/screenshots/01-dashboard.png) | ![Call Simulator](docs/screenshots/02-call-simulator.png) |

| Technician Schedule | LangGraph Topology (`/workflow`) |
|---|---|
| ![Schedule](docs/screenshots/03-schedule.png) | ![Workflow](docs/screenshots/05-agent-workflow.png) |

| Knowledge Base & RAG | Test Lab (`8/8 Passed`) |
|---|---|
| ![RAG](docs/screenshots/06-knowledge-base-rag.png) | ![Test Lab](docs/screenshots/09-test-lab-8-of-8.png) |

| SQL Demo Query | MongoDB Human Review |
|---|---|
| ![SQL Demo](docs/screenshots/07-logs-sql-demo.png) | ![Mongo Demo](docs/screenshots/08-logs-mongo-demo.png) |

---

## Documentation Index (`docs/`)

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Full system architecture, Mermaid diagram, request lifecycle, IST dates, `gemini` vs `mock` parity |
| [docs/agent-flow.md](docs/agent-flow.md) | Compiled `agent-flow.png` + `agent-flow.mmd`, 9 nodes, retries, HITL interrupt/resume, 8 case paths |
| [docs/integration-design.md](docs/integration-design.md) | One-page no-code integration design (`[SIMULATED]` vs `[PROPOSED PRODUCTION]`), webhooks, auth, SLOs |
| [docs/integration-design.pdf](docs/integration-design.pdf) | Strictly 1-page crisp landscape PDF version of the integration design |
| [docs/database-schema.md](docs/database-schema.md) | All 10 PG tables, constraints, 3 Mongo collections + indexes, outbox, exact SQL/Mongo demo queries |
| [docs/demo-script.md](docs/demo-script.md) | Timed 3-minute demo video script + OBS / Win+G manual recording steps |
| [docs/interview-guide.md](docs/interview-guide.md) | 20-minute technical review guide with 35 grounded Q&As |
| [docs/test-results.md](docs/test-results.md) | Honest snapshot of verified checks vs pending live Docker/DB/Pytest/Playwright runs |
| [docs/trace-links.md](docs/trace-links.md) | LangSmith tracing setup, HTTP 403 note, and verification instructions |
| [docs/requirements-checklist.md](docs/requirements-checklist.md) | Assignment requirements traceability checklist |
