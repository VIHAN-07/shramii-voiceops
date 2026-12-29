# Shramii VoiceOps — LangGraph Agent Flow

This document explains the **real compiled LangGraph `StateGraph`** defined in `backend/app/graph/workflow.py` and exported by `scripts/generate_diagrams.py` (never hand-drawn).

---

## 1. Rendered Graph Diagram (`docs/agent-flow.png`)

![Shramii VoiceOps Compiled LangGraph Flow](./agent-flow.png)

## 2. Exact Mermaid Source (`docs/agent-flow.mmd`)

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	load_context(load_context)
	calling_agent(calling_agent)
	detail_agent(detail_agent)
	rag_retrieval(rag_retrieval)
	clarification_node(clarification_node)
	safety_escalation(safety_escalation)
	decision_agent(decision_agent)
	human_review_interrupt(human_review_interrupt)
	persist_and_schedule(persist_and_schedule)
	__end__([<p>__end__</p>]):::last
	__start__ --> load_context;
	calling_agent -. &nbsp;await&nbsp; .-> __end__;
	calling_agent -.-> decision_agent;
	calling_agent -.-> detail_agent;
	calling_agent -.-> human_review_interrupt;
	calling_agent -.-> persist_and_schedule;
	calling_agent -.-> rag_retrieval;
	calling_agent -.-> safety_escalation;
	clarification_node --> persist_and_schedule;
	decision_agent -.-> clarification_node;
	decision_agent -.-> human_review_interrupt;
	decision_agent -.-> persist_and_schedule;
	detail_agent -.-> clarification_node;
	detail_agent -.-> decision_agent;
	detail_agent -.-> human_review_interrupt;
	detail_agent -.-> persist_and_schedule;
	detail_agent -.-> rag_retrieval;
	detail_agent -.-> safety_escalation;
	human_review_interrupt --> persist_and_schedule;
	load_context --> calling_agent;
	rag_retrieval -.-> human_review_interrupt;
	rag_retrieval -.-> persist_and_schedule;
	rag_retrieval -.-> safety_escalation;
	safety_escalation --> human_review_interrupt;
	persist_and_schedule --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

---

## 3. Node Responsibilities (9 Implemented Nodes)

| Node | Function & File | Core Responsibility |
|---|---|---|
| `load_context` | `load_context_node()` (`workflow.py`) | Loads fresh `Visit`, `Customer`, `Technician`, `TechnicianSlot`, `do_not_call`, and `prior_confirmation_status` from PostgreSQL; resets per-turn transient flags. |
| `calling_agent` | `calling_agent_node()` (`calling_agent.py`) | Enforces existing DNC block, delivers exact prompt `"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."`, handles `no_answer`, processes DTMF `1`/`2`/`3` and invalid-key retries, and pre-screens free text for safety/DNC/contradiction/pure-FAQ. |
| `detail_agent` | `detail_agent_node()` (`detail_agent.py`) | Calls `extract_customer_details()` (Gemini or mock + guardrails) to produce validated `DetailExtraction` JSON. Surfaces LLM errors honestly, prioritizes safety and DNC, clears prior confirmation immediately on contradiction, handles multi-turn follow-ups, and enforces bounded clarification retries. |
| `rag_retrieval` | `rag_retrieval_node()` (`workflow.py`) | Runs genuine ChromaDB cosine search via `query_knowledge_base()`. Checks safety hits inside queries, enforces INR 249 inspection-fee-only policy on repair-cost questions, and escalates low-confidence / unsupported / prompt-injection queries. |
| `clarification_node` | `clarification_node()` (`workflow.py`) | Emits focused EN/HI/Hinglish clarification prompt (listing valid fixed 2-hour slots or cancel-vs-reschedule after contradiction) and sets `session_status="awaiting_input"`. |
| `safety_escalation` | `safety_escalation_node()` (`workflow.py`) | Emits mandatory non-DIY emergency instructions (stop using, unplug only if safe, no DIY repair), elevates `urgency="critical"` and `decision_status="safety_escalated"`, and forwards to `human_review_interrupt`. |
| `decision_agent` | `decision_agent_node()` (`decision_agent.py`) | Deterministic evaluator (read-only DB checks). Computes `decision_status`, 1-line `decision_reason`, eligible waitlist candidates (never auto-booked!), available alternatives on slot conflict, and `proposed_action`. |
| `human_review_interrupt` | `human_review_interrupt_node()` (`workflow.py`) | Persists `HumanReviewCase` + visit hold status **idempotently before** calling `langgraph.types.interrupt(interrupt_payload)`. On `Command(resume=resolution)`, validates `action` (`approve`, `reject`, `confirm`, `cancel`, `reschedule`, `resolve`) and passes resolution to `persist_and_schedule`. |
| `persist_and_schedule` | `persist_and_schedule_node()` (`workflow.py`) | Single transactional DB boundary: applies human resolution, intermediate awaiting-turn patches (including immediate contradiction override to `unconfirmed`), or automated scheduling action via `scheduling_service.py`. Writes `call_responses` + PG→Mongo outbox rows, commits PG, then calls `_safe_flush_outbox()`. |

---

## 4. Conditional Edges & Bounded Retries

| Router Function | Possible Next Nodes |
|---|---|
| `route_after_calling` | `detail_agent`, `rag_retrieval`, `decision_agent`, `safety_escalation`, `human_review_interrupt`, `persist_and_schedule`, `await` (`END`) |
| `route_after_detail` | `safety_escalation`, `rag_retrieval`, `clarification_node`, `decision_agent`, `human_review_interrupt`, `persist_and_schedule` |
| `route_after_rag` | `safety_escalation`, `human_review_interrupt`, `persist_and_schedule` |
| `route_after_decision` | `persist_and_schedule`, `human_review_interrupt`, `clarification_node` |

**Fixed Edges**: `START → load_context → calling_agent`, `clarification_node → persist_and_schedule`, `safety_escalation → human_review_interrupt`, `human_review_interrupt → persist_and_schedule`, `persist_and_schedule → END`.

**Bounded Retry Limits** (`backend/app/core/config.py`):
- **`max_dtmf_retries = 3`**: Invalid keypad presses increment `retry_count`. Attempts `< 3` return valid options (`1/2/3`) via `persist_and_schedule` with booking unchanged. On attempt `3`, `calling_agent` routes to `human_review_interrupt` (`reason_code="max_dtmf_retries"`).
- **`max_clarification_retries = 2`**: Vague/contradictory replies increment `clarification_count`. Below the limit routes to `clarification_node`; reaching the limit routes to `human_review_interrupt` (`reason_code="unresolved_ambiguity"` or `"contradiction_unresolved"`). Note: initial DTMF `3` asks for a slot without consuming a retry.

---

## 5. Human-in-the-Loop (`interrupt()` / `Command(resume=...)`) & Idempotency

1. **Durable Pause**: `compile_workflow()` attaches `PostgresSaver` (`checkpointer.py`) when PostgreSQL is reachable (falling back to `MemorySaver` only for isolated unit tests/diagram generation). Interrupted threads survive backend restarts.
2. **Re-Execution Safety**: In LangGraph, resuming via `Command(resume=resolution)` re-runs `human_review_interrupt_node` from the top until `interrupt(...)` returns `resolution`. Therefore, `human_review_interrupt_node` checks `review_repo.get_human_review_case()` and `review_repo.get_open_review_case_for_visit()` **before** inserting — guaranteeing zero duplicate `HumanReviewCase` rows.
3. **Action Idempotency Keys** (`idempotency_records` table, 24 h TTL):
   - Human review open hold: `review_open:{session_id}:{reason_code}:{case_id}`
   - Human review resume: `review:{case_id}:{action}` (with sub-key `{idem_key}:op` inside `scheduling_service`)
   - Automated turn action: `turn:{session_id}:{len(turns)}:{action_type or decision_status}`
   - MongoDB outbox deduplication: deterministic `uuid.uuid5(uuid.NAMESPACE_URL, f"shramii:{kind}:{session_id}:{turn_marker}...")` paired with unique sparse index on `event_uuid` and `$setOnInsert` upsert.

---

## 6. How All 8 Mandatory Test Cases Traverse the Graph

| Case | Scenario | Exact Graph Path | Outcome |
|---|---|---|---|
| **Case 1** | Wrong keypad input (presses `7` on `VIS-005`) | `load_context → calling_agent → persist_and_schedule → END` (or `→ human_review_interrupt` on retry `3/3`) | Explains `1/2/3`, increments `retry_count`, booking unchanged. |
| **Case 2** | No answer (`VIS-006`) | `load_context → calling_agent → decision_agent → persist_and_schedule → END` | `pending_followup`, `call_attempts += 1`, slot held for 1 callback window. |
| **Case 3** | Presses `1`, then `"Actually I won't be home tomorrow"` (`VIS-007`) | Turn 1: `calling_agent → detail_agent → decision_agent → persist_and_schedule` (`confirmed`). Turn 2: `calling_agent → detail_agent → clarification_node → persist_and_schedule` | Contradiction overrides prior confirmation immediately to `unconfirmed` in PG. |
| **Case 4** | `"Come sometime after lunch, maybe."` (`VIS-008`) | `load_context → calling_agent → detail_agent → clarification_node → persist_and_schedule → END` | `preferred_time_slot = null`, `clarification_required = true`, asks exact 2-hour slot. |
| **Case 5** | Requests already-full `11:00-13:00` (`VIS-004`) | `load_context → calling_agent → detail_agent → decision_agent → human_review_interrupt` (pauses) → on resume: `persist_and_schedule → END` | 409/conflict avoided, alternatives offered, original booking preserved, HR case opened. |
| **Case 6** | Burning smell (`VIS-009`) | `load_context → calling_agent → safety_escalation → human_review_interrupt` (pauses) | Non-DIY safety advice, `urgency = critical`, `status = safety_escalated`, HR case opened. |
| **Case 7** | `"How much will the repair cost?"` (`VIS-009`) | `load_context → calling_agent → rag_retrieval → human_review_interrupt` (pauses) | Retrieves INR 249 inspection fee, refuses fixed repair quote, escalates to human specialist. |
| **Case 8** | `"Do not call me again."` (`VIS-010`) | `load_context → calling_agent → decision_agent → persist_and_schedule → END` | `customers.do_not_call = true`, automated outreach halted, visit preserved as `dnc_paused` (NOT cancelled). |

*(Bonus cases in `test_lab_service.py`: `bonus-en-confirm`, `bonus-hi-confirm`, `bonus-hinglish`, `bonus-cancel-waitlist`, `bonus-prompt-injection`, `bonus-llm-fault`.)*
