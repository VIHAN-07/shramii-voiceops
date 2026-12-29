# Shramii VoiceOps — System Architecture

Shramii VoiceOps is a full-stack, multi-agent repair scheduling automation system built to confirm, reschedule, cancel, and safely escalate tomorrow's appliance repair visits in English, Hindi, and Hinglish. All customer records, phone numbers (`+91-90000-xxxxx`), addresses, and outbound calls are **100% fictional and simulated**.

---

## 1. High-Level Architecture Diagram

```mermaid
flowchart TB
  subgraph UI["Presentation Layer — React 18 + Vite + TypeScript (frontend/)"]
    Pages["10 Pages: Dashboard · Call Simulator · Schedule · Customers & Visits\nWaiting List · Human Review · Agent Workflow · Knowledge Base · Logs · Test Lab"]
  end

  subgraph API["API & Streaming Layer — FastAPI (backend/app/api/)"]
    Routers["11 Routers under /api/v1\nhealth · dashboard · entities · calls · schedule · waitlist\nreviews · rag · logs · test-lab · demo"]
    SSE["SSE Stream\nGET /calls/sessions/{id}/stream"]
  end

  subgraph Orch["Orchestration Layer — LangGraph StateGraph (backend/app/graph/)"]
    WF["workflow.py\n9 Nodes · Conditional Edges · interrupt() / Command(resume=...)"]
    CP["checkpointer.py\nPostgresSaver (primary) / MemorySaver (fallback)"]
  end

  subgraph Agents["Agent & AI Layer (backend/app/agents/ & backend/app/rag/)"]
    CA["CallingAgent\ncalling_agent.py"]
    DA["DetailAgent\ndetail_agent.py"]
    DecA["DecisionAgent\ndecision_agent.py"]
    Ext["extractor.py + llm_factory.py\nChatGoogleGenerativeAI (gemini) | Deterministic Adapter (mock)"]
    GR["guardrails.py + security.py\nSafety · DNC · Contradiction · Prompt Injection · Cost Policy"]
    RET["retriever.py + vector_store.py\nChromaDB Cosine Search + Multilingual Embeddings"]
  end

  subgraph Data["Persistence Layer (backend/app/database/ & models/)"]
    PG[("PostgreSQL 16\n10 ORM tables · btree_gist · Partial Unique Index\nSELECT ... FOR UPDATE · idempotency_records · scheduling_events")]
    MG[("MongoDB 7\ncall_transcripts · extracted_details · agent_decision_logs")]
    CH[("ChromaDB Persistent Store\n11 FAQ & Mock Inspection Fee Files")]
  end

  subgraph Obs["Observability"]
    LS["LangSmith (observability.py)\nProject: shramii-voiceops"]
  end

  Pages <-->|"HTTPS JSON"| Routers
  SSE -->|"EventSource"| Pages
  Routers --> WF
  WF <--> CP
  CP --> PG
  WF --> CA & DA & DecA & RET
  DA --> Ext --> GR
  RET --> GR
  RET <--> CH
  WF -->|"Single TX via scheduling_service.py"| PG
  PG -.->|"Transactional Outbox (outbox.py)"| MG
  Ext -.->|"Tracing hooks"| LS
  WF -.->|"Tracing hooks"| LS
```

---

## 2. Layer-by-Layer Breakdown

| Layer | Key Files | Responsibilities |
|---|---|---|
| **Frontend UI** | `frontend/src/App.tsx`, `frontend/src/pages/*.tsx`, `frontend/src/services/api.ts`, `frontend/src/types/api.ts` | 10 interactive views for ops staff and reviewers: KPI dashboard, simulated IVR/text/speech call console, technician grid, waiting-list acceptance workflow, HITL review resolution, live LangGraph diagram, RAG tester, SQL/Mongo logs viewer, and isolated Test Lab. |
| **API Layer** | `backend/app/main.py`, `backend/app/api/router_*.py` | FastAPI factory with explicit CORS allowlist (`settings.cors_origin_list`), secret-redacting global exception handlers (`HTTPException`, `RequestValidationError`, unhandled `500`), OpenAPI tags, SSE event streaming, and startup lifespan initialization (Mongo indexes, PG extensions/schema, idempotent seed, outbox flush, checkpointer, Chroma indexing). |
| **Core & Policy** | `backend/app/core/config.py`, `timezone.py`, `security.py`, `observability.py`, `logging.py` | Typed Pydantic Settings from `.env`, dynamic `Asia/Kolkata` (IST) date math, prompt-injection & SQL-keyword checks, secret redaction (`lsv2_...`, `AIza...`, `AQ....`, `sk-...`), LangSmith env configuration. |
| **Orchestration** | `backend/app/graph/state.py`, `workflow.py`, `checkpointer.py`, `diagram.py` | Compiled `StateGraph(VoiceOpsState)` with 9 nodes, conditional routing, bounded DTMF/clarification retries, native LangGraph `interrupt()`/`Command(resume=...)` backed by `PostgresSaver` (fallback `MemorySaver`). |
| **Multi-Agent Layer** | `backend/app/agents/calling_agent.py`, `detail_agent.py`, `decision_agent.py` | Clear separation of concerns: CallingAgent owns IVR/DTMF/pre-checks; DetailAgent extracts validated `DetailExtraction` JSON; DecisionAgent evaluates slot availability, waitlist eligibility, and 1-line explanations without mutating DB directly. |
| **RAG & Guardrails** | `backend/app/rag/loader.py`, `vector_store.py`, `retriever.py`, `prompts.py`, `llm_factory.py`, `extractor.py`, `guardrails.py` | Loads 11 curated Markdown/JSON files from `data/faq/`, embeds into ChromaDB using `paraphrase-multilingual-MiniLM-L12-v2` (with explicit `hash_fallback` mode for offline CI), synthesizes grounded answers, enforces INR 249-only fee guardrails, and applies deterministic Python policy overrides after both `gemini` and `mock` modes. |
| **Services & Repos** | `backend/app/services/scheduling_service.py`, `campaign_service.py`, `session_service.py`, `test_lab_service.py`, `backend/app/repositories/*.py` | Atomic PostgreSQL scheduling (`SELECT ... FOR UPDATE` in ascending `slot_id` order, savepoints catching `IntegrityError`, idempotency keys), DNC-safe campaigns, isolated Test Lab fixtures (`is_test_fixture=True`), and clean repository abstraction. |
| **Persistence** | `backend/app/models/orm.py`, `database/postgres.py`, `mongodb.py`, `outbox.py`, `seed.py`, `sql_queries.py`, `migrations/` | Relational system of record (PostgreSQL 16), document audit logs (MongoDB 7), transactional PG→Mongo outbox (`scheduling_events`), idempotent demo seed (`3` techs, `12` slots, `10` visits, `4` waitlist). |

---

## 3. End-to-End Request Lifecycle (Single Customer Turn)

1. **User Action (React UI)**: Operator opens `CallSimulator` (`/simulator`), picks a visit (e.g., `VIS-007`), and submits DTMF, text, or simulated speech via `POST /api/v1/calls/sessions/{session_id}/input`.
2. **FastAPI Route (`router_calls.py`)**: Validates payload with Pydantic, delegates to `session_service`, and passes the turn state into `run_voiceops_turn(input_state, thread_id)` inside `workflow.py`.
3. **Graph Entry (`load_context`)**: Reads fresh `Visit`, `Customer`, `Technician`, and `TechnicianSlot` state from PostgreSQL and initializes defaults (`scheduled_date`, `do_not_call`, `prior_confirmation_status`, `llm_mode`).
4. **IVR & Priority Gating (`calling_agent`)**:
   - Blocks immediately if `do_not_call=true`.
   - Routes `start` → `await` (`END`), `no_answer` → `decision_agent`, DTMF `1`/`3` → `detail_agent`, DTMF `2` → `decision_agent`, invalid DTMF → retry or `human_review_interrupt`.
   - Pre-screens free text for safety hazards, DNC opt-outs, contradictions, and pure FAQ/cost questions.
5. **Extraction (`detail_agent`) or Grounding (`rag_retrieval`)**:
   - `detail_agent` calls `extract_customer_details()` (Gemini via LangChain `ChatGoogleGenerativeAI` structured output OR deterministic local adapter) followed by `apply_safety_and_policy_guardrails()`.
   - `rag_retrieval` executes genuine ChromaDB cosine search (`search_similar()`), checks `_UNSUPPORTED_TOPIC_RE`, prompt-injection guard, and `rag_confidence_threshold` (`0.42`), and enforces `sanitize_rag_answer()`.
6. **Deterministic Evaluation (`decision_agent`)**: Reads available slots / eligible waiting-list candidates (read-only), produces `decision_status`, concise 1-line `decision_reason`, and `proposed_action` — never mutating PostgreSQL directly.
7. **HITL Pause (when required)**: `human_review_interrupt` creates a `HumanReviewCase` idempotently **before** calling `langgraph.types.interrupt(...)`, commits visit hold status, and pauses execution cleanly. Resuming via `POST /api/v1/human-review/{case_id}/resolve` invokes `Command(resume=resolution)` against the checkpointed `thread_id`.
8. **Single Persistence Boundary (`persist_and_schedule`)**: Executes the scheduling mutation inside one PostgreSQL transaction (`scheduling_service.py`), writes `call_responses` audit row + `scheduling_events` outbox rows (`call_transcripts`, `extracted_details`, optional `agent_decision_logs`), commits PostgreSQL, then calls `flush_outbox_events()` to upsert idempotently into MongoDB.
9. **UI & SSE Update**: FastAPI returns normalized turn state (plus `interrupted`, `human_review_case_id`, `node_events`, `db_changes`) and streams live execution updates over `GET /api/v1/calls/sessions/{session_id}/stream`.

---

## 4. Dynamic `Asia/Kolkata` Tomorrow Date Handling

Hardcoded dates break demos the next morning. `backend/app/core/timezone.py` computes every schedule date dynamically in `Asia/Kolkata` (IST, UTC+05:30):

- `get_tz()` → `ZoneInfo("Asia/Kolkata")`
- `today_ist()` → `now_ist().date()`
- `tomorrow_ist()` → `today_ist() + timedelta(days=1)`
- `parse_slot_bounds(service_date, slot_label)` → converts labels (`09:00-11:00`, `11:00-13:00`, `14:00-16:00`, `16:00-18:00`) into timezone-aware IST `datetime` bounds stored in PostgreSQL as half-open `TSTZRANGE '[start, end)'`.

Isolated Test Lab fixtures (`create_test_fixture_visit()` in `seed.py`) default to `tomorrow_ist() + timedelta(days=30)` with `is_test_fixture=True` so tests never collide with tomorrow's live demo schedule.

---

## 5. `gemini` Mode vs `mock` Mode Parity

Configured via `LLM_MODE=gemini|mock` and `GEMINI_MODEL` (default `gemini-3.5-flash-lite` in `config.py`, `docker-compose.yml`, and `.env.example`).

- `settings.effective_llm_mode` automatically resolves to `"mock"` if `GEMINI_API_KEY` is blank, avoiding crashes during offline grading or CI.
- **Exact same pipeline in both modes**: `load_context` → `calling_agent` → `detail_agent` / `rag_retrieval` → `decision_agent` → `human_review_interrupt` → `persist_and_schedule`.
- Both modes produce the same Pydantic `DetailExtraction` schema, run identical Python guardrails (`apply_safety_and_policy_guardrails`, `sanitize_rag_answer`), execute real ChromaDB similarity searches, persist to PostgreSQL/MongoDB, and honor LangGraph `interrupt()`/`Command(resume=...)`.
- **Difference**: In `gemini` mode, `llm_factory.get_llm()` builds `ChatGoogleGenerativeAI` (omitting `temperature` for `gemini-3.`/`gemini-3.5` models, which use fixed sampling defaults) for structured extraction and RAG synthesis. In `mock` mode, `extractor.py` uses deterministic EN/HI/Hinglish regex extractors and `retriever.py` uses extractive summaries pulled strictly from retrieved ChromaDB hits.
