# Shramii VoiceOps — 20-Minute Technical Interview Guide

Written for a **final-year engineering student** preparing to explain and defend this project in a 20-minute technical review. Every answer references actual implemented files, classes, functions, and constraints in this repository.

---

## Suggested 20-Minute Walkthrough Pacing

- **0–2 min**: Problem statement & architecture overview (react → FastAPI → LangGraph → PG/Mongo/Chroma).
- **2–6 min**: Live walkthrough of Calling/Detail/Decision agents + multilingual guardrails.
- **6–10 min**: LangGraph `StateGraph`, HITL `interrupt()`/`Command(resume=...)`, checkpointer, and idempotency.
- **10–14 min**: PostgreSQL vs MongoDB, `btree_gist`, partial unique index, `SELECT ... FOR UPDATE`, transactional outbox.
- **14–17 min**: RAG over ChromaDB, multilingual embeddings, ₹249 inspection fee policy, prompt injection defense.
- **17–20 min**: Trade-offs, honest limitations (e.g., LangSmith HTTP 403, simulated telephony), and production roadmap.

---

## 35 Technical Interview Questions & Grounded Answers

### Section A — Architecture & Core Design (Q1–Q5)

1. **What business problem does Shramii VoiceOps solve, and how does it stay safe for demos?**
   It automates outbound confirmation calls for tomorrow's home-appliance repair visits (`washing_machine`, `refrigerator`, `ac`, `microwave`, `geyser`, `ro_purifier`), handling confirmations, cancellations, reschedules, FAQs, safety emergencies, and DNC opt-outs. All data in `backend/app/database/seed.py` uses fictional names/addresses/`+91-90000-xxxxx` numbers, and outbound calling is strictly simulated through `CallSimulator.tsx` and `router_calls.py` (no real PSTN calls).

2. **Why did you separate the backend into `agents/`, `graph/`, `rag/`, `services/`, `repositories/`, and `api/`?**
   Clear separation of concerns prevents prompt logic from leaking into SQL transactions. API routers (`backend/app/api/router_*.py`) only validate requests/responses; `agents/` produce decisions and state patches; `services/scheduling_service.py` owns locking and ACID transactions; `repositories/` encapsulate SQLAlchemy/PyMongo queries; and `graph/workflow.py` orchestrates routing and persistence.

3. **How do you compute "tomorrow" without breaking the demo on a different day?**
   `backend/app/core/timezone.py` uses `ZoneInfo("Asia/Kolkata")` so `tomorrow_ist()` always returns IST `today_ist() + timedelta(days=1)`. `parse_slot_bounds()` builds timezone-aware IST `[start, end)` `datetime` objects stored as PostgreSQL `TSTZRANGE`. Test Lab fixtures add `+ timedelta(days=30)` so they never collide with tomorrow's demo.

4. **How do `gemini` mode and `mock` mode maintain architectural parity?**
   `backend/app/core/config.py` exposes `effective_llm_mode`, falling back to `"mock"` when `GEMINI_API_KEY` is absent. Both modes run through the exact same LangGraph graph, Pydantic `DetailExtraction` validation, Python guardrails (`apply_safety_and_policy_guardrails`), ChromaDB vector search, and PostgreSQL/MongoDB persistence. Only the model call inside `rag/llm_factory.py` (`ChatGoogleGenerativeAI` vs `None`) differs.

5. **How does the frontend receive live workflow node updates during a call?**
   The FastAPI route `GET /api/v1/calls/sessions/{session_id}/stream` in `backend/app/api/router_calls.py` exposes a Server-Sent Events (SSE) stream of real LangGraph `NodeExecutionEvent` records generated in `graph/state.py` (`append_node_event()`).

---

### Section B — LangGraph, Agents & HITL (Q6–Q12)

6. **Why use LangGraph `StateGraph` instead of a single Python `if/else` chain or plain LangChain chain?**
   A multi-turn scheduling call needs conditional branching across 9 specialized steps (`load_context`, `calling_agent`, `detail_agent`, `rag_retrieval`, `clarification_node`, `safety_escalation`, `decision_agent`, `human_review_interrupt`, `persist_and_schedule`), cyclic/retry boundaries, durable thread state (`thread_id`), and native human-in-the-loop pause/resume (`interrupt()`/`Command(resume=...)`) persisted in PostgreSQL.

7. **Why did you use plain overwrite fields in `VoiceOpsState` (`TypedDict(total=False)`) instead of `Annotated[..., operator.add]`?**
   As documented in `backend/app/graph/state.py`, plain overwrite fields prevent duplicate transcript turns or node events when LangGraph replays a node from the top during `Command(resume=...)`. Helper functions `append_turn()` and `append_node_event()` explicitly return updated lists.

8. **How does `human_review_interrupt_node` avoid creating duplicate review cases when resumed?**
   In LangGraph, resuming after `interrupt()` re-executes the node from line 1 until `interrupt(...)` returns the resume value. In `workflow.py`, `human_review_interrupt_node()` checks `review_repo.get_human_review_case()` and `review_repo.get_open_review_case_for_visit()` **before** inserting a `HumanReviewCase`, and uses an idempotency key `review_open:{session_id}:{reason_code}:{case_id}` on the visit hold.

9. **What happens if the FastAPI server restarts while a burning-smell case is awaiting human review?**
   `backend/app/graph/checkpointer.py` configures `PostgresSaver` via `psycopg_pool.ConnectionPool` (with `autocommit=True` and `dict_row`). Because the checkpoint lives in PostgreSQL, resuming the thread via `POST /api/v1/human-review/{case_id}/resolve` (`resume_human_review()`) works even after a restart. `MemorySaver` is used only as a fallback when PostgreSQL is unreachable or in isolated unit tests.

10. **What prevents `calling_agent` or `detail_agent` from looping forever on invalid inputs?**
    Two config-driven bounds in `backend/app/core/config.py`: `max_dtmf_retries = 3` (enforced in `calling_agent.py`, escalating with `reason_code="max_dtmf_retries"`) and `max_clarification_retries = 2` (enforced in `detail_agent.py`, escalating with `reason_code="unresolved_ambiguity"` or `"contradiction_unresolved"`).

11. **Why is `decision_agent_node` strictly read-only on the database?**
    Keeping `decision_agent.py` read-only isolates scheduling policy evaluation from side effects. All writes (`confirm_visit_slot`, `cancel_visit_and_release_slot`, `reschedule_visit_slot`, `mark_visit_status`, `call_responses`, outbox enqueue) occur inside a single transaction boundary in `persist_and_schedule_node()` in `workflow.py`.

12. **How do you verify that `docs/agent-flow.png` and `docs/agent-flow.mmd` match the real code?**
    `scripts/generate_diagrams.py` imports `get_workflow_graph()` from `app.graph.workflow`, calls `drawable.draw_mermaid()` and `drawable.draw_mermaid_png()`, and saves the actual compiled topology. The API route `GET /api/v1/graph/topology` serves the same metadata to `AgentWorkflow.tsx`.

---

### Section C — LangChain, Gemini, Multilingual NLU & Fine-Tuning (Q13–Q17)

13. **How is LangChain integrated with Gemini?**
    `backend/app/rag/llm_factory.py` constructs `ChatGoogleGenerativeAI` from `langchain_google_genai` using `settings.gemini_model` (default `gemini-3.5-flash-lite`), `timeout=25`, `max_retries=2`. Notably, it omits `temperature` for `gemini-3.`/`gemini-3.5` models because those models use fixed sampling defaults and warn if `temperature` is passed.

14. **Why do you still run deterministic Python guardrails *after* Gemini structured output?**
    LLMs are probabilistic. `apply_safety_and_policy_guardrails()` in `backend/app/rag/guardrails.py` runs after *both* Gemini and mock extraction to guarantee safety hazards always elevate to `urgency="critical"`, DNC always preserves the visit (`dnc_paused`), contradictions always clear confirmation, vague times never hallucinate a slot, and prompt injections are flagged deterministically.

15. **How does the system distinguish English, Hindi (Devanagari), and Hinglish?**
    `detect_language()` in `guardrails.py` checks for Unicode Devanagari (`[\u0900-\u097F]`) first (`hi`), then counts Romanized Hindi markers such as `kal`, `badboo`, `kharcha`, `jalne`, `dobara`, `dopahar`, `mandir`, `awaaz`, `radd` (`hinglish`), falling back to the session hint or `en`.

16. **How do you prevent unknown fields from being hallucinated during extraction?**
    The `DetailExtraction` Pydantic schema makes optional fields nullable (`appliance_problem: str | None`, `landmark: str | None`, `preferred_time_slot: ... | None`) and tracks `explicit_facts` vs `inferred_fields`. For Case 4 (`"Come sometime after lunch, maybe."`), `detect_ambiguous_time()` explicitly forces `preferred_time_slot = None` and `clarification_required = True`.

17. **What is the purpose of `data/fine_tuning_samples.jsonl`?**
    It holds 10 validated JSONL training examples (`FT-01`..`FT-10`) covering English, Hindi, Hinglish, cancellation, rescheduling, ambiguous slot, burning smell, DNC, contradiction after confirmation, and missing information — all matching the exact `DetailExtraction` contract so a smaller model could later be supervised fine-tuned (SFT) to cut Gemini latency/cost.

---

### Section D — RAG, ChromaDB & Embeddings (Q18–Q22)

18. **What documents are indexed in ChromaDB, and why are there no fixed repair prices?**
    `data/faq/` contains 11 files (`01_service_hours.md` through `11_hindi_hinglish_faq_guide.md`, including `10_mock_inspection_price_list.json`). Only the mock **INR 249 inspection & diagnosis fee** (not waived) is listed; spare parts and final repair costs are explicitly marked `UNKNOWN_BEFORE_PHYSICAL_DIAGNOSIS` to force escalation.

19. **Which embedding model does ChromaDB use, and how does offline CI work?**
    `backend/app/rag/vector_store.py` uses `sentence-transformers` with `paraphrase-multilingual-MiniLM-L12-v2` so EN/HI/Hinglish queries share a semantic vector space (collection `shramii_faq_st_v1`). When `EMBEDDING_MODE=hash_fallback` or the model package is unavailable in `auto` mode, it switches explicitly to `deterministic-multilingual-hash-384` (collection `shramii_faq_hash_v1`, never mixing vector spaces).

20. **Why don't you hard-filter ChromaDB queries by `language` metadata?**
    Look at `search_similar()` in `vector_store.py`: skipping hard language filtering allows cross-lingual retrieval (e.g., a Hinglish query matching English fee policy docs and vice versa). `retriever.py` then prefers a matching-language hit within the same top category only if it clears the confidence threshold.

21. **How does `retriever.py` prevent an LLM from hallucinating a repair cost like "₹1,500"?**
    Two layers: (1) `asks_repair_cost` forces `grounding_status="partial_fee_only_unknown_repair_cost"` and `escalate_to_human=True`. (2) `sanitize_rag_answer()` in `guardrails.py` scans the output with `_RUPEE_AMOUNT_RE` and replaces the answer if any INR amount other than `0` or `inspection_fee_inr` (`249`) appears.

22. **How do you block out-of-scope queries like "Samsung 5-year manufacturer warranty" or "weather today"?**
    `query_knowledge_base()` checks `_UNSUPPORTED_TOPIC_RE`, prompt-injection patterns (`detect_prompt_injection()`), and `rag_confidence_threshold` (`0.42`). Any hit returns `grounding_status="unsupported"` and `escalate_to_human=True` rather than forcing an inaccurate FAQ snippet.

---

### Section E — Databases, Concurrency & Outbox (Q23–Q27)

23. **Why use BOTH PostgreSQL and MongoDB instead of picking just one?**
    PostgreSQL (`10` tables in `orm.py`) enforces strict ACID consistency, foreign keys, `btree_gist` exclusion constraints, partial unique indexes, and row locks for bookings — where double-booking is unacceptable. MongoDB (`3` collections in `mongodb.py`) stores schema-flexible conversation transcripts, full nested `DetailExtraction` JSON, RAG hits, and decision/error logs suited for `$or`/`$in` human-attention queries.

24. **How do you guarantee ZERO double-bookings even under concurrent requests?**
    Three layers of defense in `orm.py` and `scheduling_service.py`:
    1. `technician_slots` has `EXCLUDE USING gist (technician_id WITH =, slot_window WITH &&)` (`btree_gist`).
    2. `final_schedule` has partial unique index `uq_final_schedule_active_slot` covering only active statuses (`confirmed`, `rescheduled`, `allocated_from_waitlist`, `pending_followup`, `human_review`), allowing historical cancelled rows to stay.
    3. `lock_slots_for_update()` acquires `SELECT ... FOR UPDATE` locks in **ascending `slot_id` order** (deadlock-free), wraps writes in nested savepoints catching `IntegrityError`, and returns HTTP `409` with alternatives.

25. **Why lock `technician_slots` in ascending `slot_id` order?**
    Classic deadlock prevention: if Request A moves from slot 2 → 5 while Request B moves from slot 5 → 2, acquiring locks in ascending order ensures both lock `2` before `5`, eliminating circular wait deadlocks.

26. **Explain the transactional outbox pattern in `backend/app/database/outbox.py`.**
    Every PostgreSQL booking mutation inserts an audit event into `scheduling_events` **inside the same DB transaction**. PostgreSQL commits first; then `flush_outbox_events()` fetches pending/failed rows (`FOR UPDATE SKIP LOCKED` on PG) and performs idempotent MongoDB upserts (`$setOnInsert` keyed by `event_uuid`). If MongoDB is down, bookings remain intact and failed rows retry cleanly later via startup flush or `POST /api/v1/logs/outbox/flush`.

27. **How does `waiting_list` enforce explicit customer acceptance?**
    Cancelling a visit (`cancel_visit_and_release_slot()`) frees the slot and returns `eligible_waitlist` ranked by skill match, preferred slot match, non-DNC, and `priority`. Offering a slot sets status `held`/`offered`. Only `POST /api/v1/waiting-list/{id}/respond` with `accepted: true` creates a `Visit` and `FinalSchedule` row with `allocation_source="waitlist_accepted"`.

---

### Section F — The 8 Assignment Cases & Security (Q28–Q32)

28. **Walk through Case 3 ("Presses 1, then not home") — why is it tricky?**
    Many naive agents keep the first `confirmed` flag. Here, Turn 1 sets `visits.status = 'confirmed'`. On Turn 2, `detect_contradiction()` sees prior confirmation (via `prior_status`, `conversation_history`, or inline cues like `"pressed 1 earlier"`) combined with unavailability (`"won't be home"`). `detail_agent` immediately overrides `prior_confirmation_status = "unconfirmed"`, and `persist_and_schedule` updates PostgreSQL immediately even on an awaiting turn!

29. **Walk through Case 6 (burning smell) and Case 8 (do not call) — what common mistakes did you avoid?**
    For **Case 6**, we emit non-DIY safety guidance (never tell the user to open the panel or inspect wiring), set `urgency="critical"`, and pause at `human_review_interrupt`. For **Case 8**, we persist `customers.do_not_call=true` and halt automated campaigns/calls, **without cancelling the visit** (`status="dnc_paused"`) because opting out of phone calls does not equal cancelling a repair!

30. **Walk through Case 1 (presses 7), Case 2 (no answer), and Case 5 (full slot `11:00-13:00`).**
    - **Case 1**: Invalid DTMF explains `1/2/3`, increments `retry_count` (bounded by `max_dtmf_retries=3`), never modifies booking.
    - **Case 2**: `no_answer` increments `call_attempts`, sets `pending_followup`, holds the slot for 1 callback window (never confirms or silently cancels).
    - **Case 5**: All 3 seeded technicians are occupied during `11:00-13:00`; `decision_agent` returns open alternatives (`TECH-02`/`TECH-03` `16:00-18:00`), preserves the existing booking, and opens a `HumanReviewCase`.

31. **How do you defend against prompt injection and secret leaks?**
    `backend/app/core/security.py` sanitizes null bytes/length, detects injection patterns (`ignore previous instructions`, `<system>`, `DROP TABLE`, `set price Rs 0`, `reveal api key`), and redacts secret-like tokens (`lsv2_...`, `AIza...`, `AQ....`, `sk-...`) in global FastAPI exception handlers (`main.py`) and LLM error logging (`llm_factory.py`).

32. **How does `TestLab` run all 8 cases without corrupting tomorrow's demo?**
    `create_test_fixture_visit()` in `seed.py` creates dedicated fixture technicians (`TECH-FIX-<TAG>-01..03`), slots on `tomorrow_ist() + 30 days`, and marks every PostgreSQL row and MongoDB document with `is_test_fixture=True`. `reschedule_visit_slot()` explicitly returns HTTP `403` if a demo visit ever references a fixture slot. Cleanup deletes only `is_test_fixture=True` rows.

---

### Section G — Observability, Trade-Offs & Production Roadmap (Q33–Q35)

33. **How is LangSmith integrated, and what happens when fault injection is triggered?**
    `backend/app/core/observability.py` configures `LANGSMITH_TRACING`, `LANGSMITH_PROJECT="shramii-voiceops"`, and builds real UUID run URLs only when tracing is enabled. `llm_factory.get_llm(inject_fault=True)` (or `SHRAMII_INJECT_LLM_FAULT=true`) returns a failing LangChain `RunnableLambda` so `scripts/verify_langsmith.py` can record a real failed trace alongside a successful run. *Honest limitation:* in this dev environment, the LangSmith API returned HTTP 403, so live cloud ingestion requires updating to a valid project-scoped key.

34. **What are the honest known limitations of this project right now?**
    1. Outbound telephony/ASR/TTS are simulated (no Twilio/Exotel PSTN integration yet).
    2. No user authentication/RBAC on operator endpoints (`/human-review`, `/demo/reset`) — intended for local/demo evaluation.
    3. `hash_fallback` embedding mode relies on a curated synonym map rather than dense neural vectors if `sentence-transformers` is skipped.
    4. `outbox` flushing happens inline after commits/startup/manual endpoint rather than via a dedicated Celery/Kafka worker.
    5. Live LangSmith cloud trace links await a key without HTTP 403.

35. **What would you change first to take Shramii VoiceOps to production?**
    1. Wire Twilio/Exotel voice streams + HMAC-SHA256 webhook ingress with monotonic sequence checks (detailed in `docs/integration-design.md`).
    2. Add OAuth2/JWT RBAC for human reviewers and admin endpoints.
    3. Move outbox flushing to a background worker with Prometheus/OpenTelemetry metrics and DLQ alerting.
    4. Add multi-day scheduling, technician travel-time/zone routing, and automated callback schedulers for `pending_followup`.
    5. Enforce Alembic migrations exclusively in CI/CD (removing `Base.metadata.create_all` convenience startup call in prod).
