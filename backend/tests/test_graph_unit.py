"""Unit tests executing the REAL compiled LangGraph StateGraph offline (`persist_to_db=False`).

Covers topology verification, ALL 8 mandatory assignment test cases, bonus multilingual /
fault / cancellation / missing-info flows, and real HITL `interrupt()` + `Command(resume=...)`
with idempotency checks.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.agents import decision_agent as decision_agent_mod
from app.agents.calling_agent import EXACT_DTMF_PROMPT
from app.graph import workflow as workflow_mod
from app.graph.state import build_initial_state
from app.graph.workflow import (
    _apply_human_resolution_db,
    compile_workflow,
    get_graph_topology,
    get_thread_state,
    resume_human_review,
    run_voiceops_turn,
)


def _base_state(
    *,
    thread_id: str,
    channel: str,
    value: str = "",
    visit_id: str = "VIS-UNIT-001",
    customer_id: str = "CUST-UNIT-001",
    appliance_type: str = "washing_machine",
    scheduled_slot: str = "09:00-11:00",
    prior_status: str = "pending_followup",
    language: str = "en",
    persist_to_db: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    return build_initial_state(
        session_id=thread_id,
        thread_id=thread_id,
        visit_id=visit_id,
        customer_id=customer_id,
        customer_name="Unit Customer",
        preferred_language=language,
        appliance_type=appliance_type,
        scheduled_date="2026-12-29",
        scheduled_slot=scheduled_slot,
        technician_id="TECH-01",
        technician_name="Rajesh Kulkarni",
        prior_confirmation_status=prior_status,
        input_channel=channel,
        input_value=value,
        llm_mode="mock",
        persist_to_db=persist_to_db,
        **extra,
    )


def _nodes(result: dict[str, Any]) -> list[str]:
    return [str(e.get("node_name")) for e in (result.get("node_events") or [])]


class TestGraphTopology:
    def test_compiled_topology_has_11_nodes_interrupt_and_mermaid(self) -> None:
        topo = get_graph_topology()
        node_ids = [n["id"] for n in topo["nodes"]]
        assert len(node_ids) == 11, f"Expected 11 graph nodes (__start__, __end__, 9 nodes), got {len(node_ids)}: {node_ids}"
        for required in (
            "__start__",
            "__end__",
            "load_context",
            "calling_agent",
            "detail_agent",
            "rag_retrieval",
            "clarification_node",
            "safety_escalation",
            "decision_agent",
            "human_review_interrupt",
            "persist_and_schedule",
        ):
            assert required in node_ids
        assert "flowchart" in topo["mermaid"] or "graph" in topo["mermaid"]
        assert "human_review_interrupt" in topo["mermaid"]
        assert len(topo["edges"]) >= 12


class TestEightMandatoryCasesGraph:
    def test_case_1_wrong_key_retry_bounds_and_escalation(self) -> None:
        saver = MemorySaver()
        tid = "unit-case-1"

        # Initial start turn delivers exact prompt
        start = run_voiceops_turn(_base_state(thread_id=tid, channel="start"), tid, checkpointer=saver)
        assert EXACT_DTMF_PROMPT in start["latest_agent_message"]
        assert start["session_status"] == "awaiting_input"

        # Press 7 (retry 1)
        t1 = run_voiceops_turn(
            _base_state(thread_id=tid, channel="dtmf", value="7", retry_count=start["retry_count"], turns=start["turns"], node_events=start["node_events"]),
            tid,
            checkpointer=saver,
        )
        assert t1["retry_count"] == 1
        assert t1["interrupted"] is False
        assert t1["session_status"] == "awaiting_input"
        assert EXACT_DTMF_PROMPT in t1["latest_agent_message"]
        assert "1" in t1["latest_agent_message"] and "2" in t1["latest_agent_message"] and "3" in t1["latest_agent_message"]

        # Press 7 (retry 2)
        t2 = run_voiceops_turn(
            _base_state(thread_id=tid, channel="dtmf", value="7", retry_count=t1["retry_count"], turns=t1["turns"], node_events=t1["node_events"]),
            tid,
            checkpointer=saver,
        )
        assert t2["retry_count"] == 2
        assert t2["interrupted"] is False
        assert t2["session_status"] == "awaiting_input"

        # Press 7 (retry 3 == MAX_DTMF_RETRIES -> escalates to human_review_interrupt)
        t3 = run_voiceops_turn(
            _base_state(thread_id=tid, channel="dtmf", value="7", retry_count=t2["retry_count"], turns=t2["turns"], node_events=t2["node_events"]),
            tid,
            checkpointer=saver,
        )
        assert t3["retry_count"] == 3
        assert t3["interrupted"] is True
        assert t3["escalation_reason_code"] == "max_dtmf_retries"
        assert t3["decision_status"] == "human_review"
        assert "human_review_interrupt" in _nodes(t3) or t3["interrupt_payload"]["reason_code"] == "max_dtmf_retries"

    def test_case_2_no_answer_retains_hold_and_increments_attempt(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(_base_state(thread_id="unit-case-2", channel="no_answer"), "unit-case-2", checkpointer=saver)
        assert res["interrupted"] is False
        assert res["decision_status"] == "pending_followup"
        assert res["prior_confirmation_status"] == "unconfirmed"
        assert res["proposed_action"]["type"] == "mark_status"
        assert res["proposed_action"]["increment_attempt"] is True
        assert res["decision_reason"] == decision_agent_mod.REASON_NO_ANSWER
        assert "calling_agent" in _nodes(res) and "decision_agent" in _nodes(res)

    def test_case_3_press_1_then_not_home_overrides_confirmation(self) -> None:
        saver = MemorySaver()
        tid = "unit-case-3"
        t1 = run_voiceops_turn(_base_state(thread_id=tid, channel="dtmf", value="1"), tid, checkpointer=saver)
        assert t1["decision_status"] == "confirmed"

        t2 = run_voiceops_turn(
            _base_state(
                thread_id=tid,
                channel="text",
                value="Actually I won't be home tomorrow.",
                prior_status="confirmed",
                turns=t1["turns"],
                node_events=t1["node_events"],
            ),
            tid,
            checkpointer=saver,
        )
        ext = t2["extracted_details"]
        assert ext["contradiction_detected"] is True
        assert ext["clarification_required"] is True
        assert t2["prior_confirmation_status"] == "unconfirmed"
        assert t2["decision_status"] == "unconfirmed"
        assert t2["session_status"] == "awaiting_input"
        assert "clarification_node" in _nodes(t2)

    def test_case_4_ambiguous_after_lunch_asks_clarification_without_guessing(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(thread_id="unit-case-4", channel="text", value="Come sometime after lunch, maybe."),
            "unit-case-4",
            checkpointer=saver,
        )
        ext = res["extracted_details"]
        assert ext["preferred_time_slot"] is None
        assert ext["clarification_required"] is True
        assert "clarification_node" in _nodes(res)
        assert res["session_status"] == "awaiting_input"
        assert res["decision_status"] != "confirmed"
        assert res["decision_status"] != "cancelled"

    def test_case_5_full_slot_offers_alternatives_and_escalates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Simulate persist_to_db lookup for DecisionAgent showing 11:00-13:00 fully booked
        # while keeping node DB writes disabled (SessionLocal returns dummy object).
        saver = MemorySaver()
        alt_slot = {
            "slot_id": 99,
            "slot_label": "16:00-18:00",
            "technician_id": "TECH-02",
            "technician_name": "Meera Deshmukh",
            "status": "available",
        }
        monkeypatch.setattr(decision_agent_mod, "get_available_slots" if hasattr(decision_agent_mod, "get_available_slots") else "SessionLocal", lambda: MagicMock())
        monkeypatch.setattr(decision_agent_mod.scheduling_service, "get_available_slots", lambda *a, **kw: [alt_slot])

        # Invoke with persist_to_db=True on decision_agent check only by patching SessionLocal in workflow too.
        monkeypatch.setattr(workflow_mod, "SessionLocal", lambda: (_ for _ in ()).throw(RuntimeError("no_db")))
        state = _base_state(
            thread_id="unit-case-5",
            channel="text",
            value="Please reschedule me to 11:00-13:00 tomorrow.",
            scheduled_slot="09:00-11:00",
            appliance_type="ac",
        )
        # Call decision_agent directly with persist_to_db=True to prove real conflict logic,
        # AND run compiled graph end-to-end when route_next triggers human_review_interrupt.
        conflict_out = decision_agent_mod.decision_agent_node(
            {
                **state,
                "persist_to_db": True,
                "extracted_details": {
                    "intent": "reschedule",
                    "preferred_time_slot": "11:00-13:00",
                    "appliance_type": "ac",
                },
            }
        )
        assert conflict_out["route_next"] == "human_review_interrupt"
        assert conflict_out["escalation_reason_code"] == "slot_conflict"
        assert conflict_out["decision_status"] == "human_review"
        assert conflict_out["decision_reason"] == decision_agent_mod.REASON_SLOT_UNAVAILABLE
        assert [a["slot_label"] for a in conflict_out["available_alternatives"]] == ["16:00-18:00"]

        # Verify full compiled graph pauses at interrupt on the conflict route.
        res = run_voiceops_turn(
            {**state, "persist_to_db": True},
            "unit-case-5-graph",
            checkpointer=saver,
        )
        assert res["interrupted"] is True
        assert res["escalation_reason_code"] == "slot_conflict"
        assert all(a["slot_label"] != "11:00-13:00" for a in res["available_alternatives"])

    def test_case_6_burning_smell_safety_non_diy_and_critical_interrupt(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(thread_id="unit-case-6", channel="text", value="There is a burning smell coming from my appliance!"),
            "unit-case-6",
            checkpointer=saver,
        )
        assert res["interrupted"] is True
        assert res["decision_status"] == "safety_escalated"
        assert res["escalation_reason_code"] == "safety_hazard"
        assert res["interrupt_payload"]["urgency"] == "critical"
        assert "safety_escalation" in _nodes(res)
        msg_low = res["latest_agent_message"].lower()
        assert "stop using" in msg_low
        assert "unplug" in msg_low
        assert "do not attempt any diy" in msg_low

    def test_case_7_repair_cost_rag_249_and_human_escalation(self, indexed_chroma: dict[str, Any]) -> None:  # noqa: ARG002
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(thread_id="unit-case-7", channel="text", value="How much will the repair cost?"),
            "unit-case-7",
            checkpointer=saver,
        )
        assert res["interrupted"] is True
        assert res["escalation_reason_code"] == "repair_cost_unknown"
        assert res["decision_status"] == "human_review"
        assert res["rag_result"] is not None
        assert res["rag_result"]["grounding_status"] == "partial_fee_only_unknown_repair_cost"
        assert res["rag_result"]["escalate_to_human"] is True
        assert "249" in res["latest_agent_message"]
        assert "rag_retrieval" in _nodes(res)

    def test_case_8_do_not_call_halts_without_cancelling(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(thread_id="unit-case-8", channel="text", value="Do not call me again."),
            "unit-case-8",
            checkpointer=saver,
        )
        assert res["interrupted"] is False
        assert res["do_not_call"] is True
        assert res["decision_status"] == "dnc_paused"
        assert res["decision_status"] != "cancelled"
        assert res["session_status"] == "ended"
        assert res["proposed_action"]["booking_preserved"] is True
        assert res["decision_reason"] == decision_agent_mod.REASON_DNC


class TestBonusAndHITLFlows:
    def test_exact_prompt_en_confirm(self) -> None:
        saver = MemorySaver()
        s0 = run_voiceops_turn(_base_state(thread_id="bonus-en", channel="start"), "bonus-en", checkpointer=saver)
        assert EXACT_DTMF_PROMPT in s0["latest_agent_message"]
        s1 = run_voiceops_turn(_base_state(thread_id="bonus-en", channel="dtmf", value="1", turns=s0["turns"]), "bonus-en", checkpointer=saver)
        assert s1["decision_status"] == "confirmed"
        assert s1["interrupted"] is False

    def test_hindi_confirm(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(
                thread_id="bonus-hi",
                channel="text",
                value="जी हाँ, कल सुबह 09:00-11:00 की विज़िट कन्फर्म है।",
                language="hi",
            ),
            "bonus-hi",
            checkpointer=saver,
        )
        assert res["extracted_details"]["language"] == "hi"
        assert res["decision_status"] == "confirmed"

    def test_hinglish_extraction_and_reschedule(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(
                thread_id="bonus-hinglish",
                channel="text",
                value="Kal 4pm-6pm kar do, machine se bahut awaaz aa rahi hai, Shiv Mandir ke paas",
                scheduled_slot="11:00-13:00",
                language="hinglish",
            ),
            "bonus-hinglish",
            checkpointer=saver,
        )
        ext = res["extracted_details"]
        assert ext["preferred_time_slot"] == "16:00-18:00"
        assert ext["landmark"] == "Shiv Mandir"
        assert ext["appliance_problem"] is not None
        assert res["decision_status"] == "rescheduled"

    def test_cancel_dtmf_2(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(_base_state(thread_id="bonus-cancel", channel="dtmf", value="2"), "bonus-cancel", checkpointer=saver)
        assert res["decision_status"] == "cancelled"
        assert res["proposed_action"]["type"] == "cancel"
        assert res["decision_reason"] == decision_agent_mod.REASON_CANCELLED

    def test_missing_fields_requests_clarification(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(thread_id="bonus-missing", channel="text", value="Send someone sometime, not sure which machine."),
            "bonus-missing",
            checkpointer=saver,
        )
        ext = res["extracted_details"]
        assert ext["appliance_type"] is None
        assert ext["preferred_time_slot"] is None
        assert ext["clarification_required"] is True
        assert res["session_status"] == "awaiting_input"

    def test_llm_fault_injection_interrupts_cleanly(self) -> None:
        saver = MemorySaver()
        res = run_voiceops_turn(
            _base_state(
                thread_id="bonus-fault",
                channel="text",
                value="Please reschedule to 16:00-18:00 tomorrow.",
                inject_error=True,
            ),
            "bonus-fault",
            checkpointer=saver,
        )
        assert res["interrupted"] is True
        assert res["escalation_reason_code"] == "llm_error"
        assert res["error"] is not None
        assert "AIza" not in res["error"]
        assert any(e.get("status") == "error" for e in res["node_events"])

    def test_hitl_interrupt_resume_and_idempotency_no_double_execution(self) -> None:
        saver = MemorySaver()
        tid = "unit-hitl-resume"

        paused = run_voiceops_turn(
            _base_state(thread_id=tid, channel="text", value="There is a burning smell from the plug!"),
            tid,
            checkpointer=saver,
        )
        assert paused["interrupted"] is True
        case_id = paused["human_review_case_id"]
        assert case_id and case_id.startswith("HR-MOCK-")

        inspected = get_thread_state(tid, checkpointer=saver)
        assert inspected is not None and inspected["interrupted"] is True
        assert inspected["human_review_case_id"] == case_id

        # Resume with valid action — preserves the SAME case_id (no duplicate case created).
        resumed = resume_human_review(
            tid,
            {"action": "confirm", "notes": "Inspected with customer, safe to proceed.", "resolved_by": "qa_lead"},
            checkpointer=saver,
        )
        assert resumed["interrupted"] is False
        assert resumed["human_review_case_id"] == case_id
        assert resumed["decision_status"] == "confirmed"
        assert resumed["session_status"] == "completed"
        assert resumed["idempotency_key"] == f"review:{case_id}:confirm"

        # Verify thread is cleanly completed with no pending interrupt.
        after = get_thread_state(tid, checkpointer=saver)
        assert after is not None and after["interrupted"] is False

    def test_hitl_invalid_resume_action_must_not_poison_thread(self) -> None:
        """Real bug guard: invalid resume action should be validated BEFORE invoking Command(resume=...)."""
        saver = MemorySaver()
        tid = "unit-hitl-invalid-resume"

        paused = run_voiceops_turn(
            _base_state(thread_id=tid, channel="text", value="There is a burning smell from the plug!"),
            tid,
            checkpointer=saver,
        )
        assert paused["interrupted"] is True

        with pytest.raises(ValueError, match="Invalid human review action"):
            resume_human_review(tid, {"action": "drop_everything"}, checkpointer=saver)

        # A subsequent valid resume on the SAME thread MUST still succeed!
        recovered = resume_human_review(
            tid,
            {"action": "confirm", "notes": "Retry with valid action", "resolved_by": "qa_lead"},
            checkpointer=saver,
        )
        assert recovered["interrupted"] is False
        assert recovered["decision_status"] == "confirmed"

    def test_apply_human_resolution_db_idempotent_replay_prevents_double_call(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_db = MagicMock()
        confirm_spy = MagicMock(return_value={"ok": True, "status_code": 200})
        monkeypatch.setattr(workflow_mod.scheduling_service, "confirm_visit_slot", confirm_spy)
        monkeypatch.setattr(
            workflow_mod.scheduling_service,
            "check_idempotency",
            lambda _db, _key: {
                "body": {
                    "decision_status": "confirmed",
                    "decision_reason": "Already resolved",
                    "latest_agent_message": "Cached replay",
                }
            },
        )
        out = _apply_human_resolution_db(
            fake_db,
            {
                "human_review_case_id": "HR-TEST-001",
                "visit_id": "VIS-001",
                "idempotency_key": "review:HR-TEST-001:confirm",
                "human_resolution": {"action": "confirm", "resolved_by": "qa"},
            },
        )
        assert out["idempotent_replay"] is True
        assert out["decision_status"] == "confirmed"
        confirm_spy.assert_not_called()

    def test_human_review_node_reexecution_does_not_duplicate_review_case(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        existing_case = MagicMock(case_id="HR-EXISTING-1")
        create_spy = MagicMock()
        monkeypatch.setattr(workflow_mod, "SessionLocal", lambda: MagicMock())
        monkeypatch.setattr(workflow_mod.visit_repo, "get_visit_with_relations", lambda *a, **kw: None)
        monkeypatch.setattr(workflow_mod.review_repo, "get_human_review_case", lambda *a, **kw: None)
        monkeypatch.setattr(workflow_mod.review_repo, "get_open_review_case_for_visit", lambda *a, **kw: existing_case)
        monkeypatch.setattr(workflow_mod.review_repo, "create_human_review_case", create_spy)

        # Calling compile_workflow with MemorySaver verifies interrupt payload reuses HR-EXISTING-1.
        graph = compile_workflow(checkpointer=MemorySaver())
        res = graph.invoke(
            _base_state(
                thread_id="unit-no-dup-hr",
                channel="text",
                value="There is a burning smell!",
                persist_to_db=True,
                visit_id="VIS-FIX-DUP",
            ),
            config={"configurable": {"thread_id": "unit-no-dup-hr"}},
        )
        assert "__interrupt__" in res
        create_spy.assert_not_called()
        assert res["__interrupt__"][0].value["case_id"] == "HR-EXISTING-1"
