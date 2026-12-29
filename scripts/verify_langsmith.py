"""Verify live LangSmith tracing for Shramii VoiceOps.

Runs:
  1. ONE real successful end-to-end LangGraph confirmation flow.
  2. ONE controlled intentionally-failed execution trace (inject_error=True
     in the LangChain extractor when supported, otherwise a failing
     LangChain RunnableLambda trace inside the same LangSmith project).

Flushes tracers, queries LangSmith API to confirm server-side persistence,
and prints ONLY real run UUIDs, statuses, and trace URLs. Never fabricates
links or prints API keys.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

PLACEHOLDER_KEYS = {
    "",
    "your_langsmith_api_key_here",
    "your-langsmith-api-key",
    "replace_me",
    "changeme",
}


def _configure_env(project_name: str) -> tuple[bool, str]:
    """Load settings and ensure LangSmith env vars are configured safely."""
    from app.core.config import get_settings
    from app.core.observability import configure_langsmith

    settings = get_settings()
    api_key = settings.langsmith_api_key.strip() or os.environ.get("LANGSMITH_API_KEY", "").strip()
    if api_key in PLACEHOLDER_KEYS:
        return False, (
            "LANGSMITH_API_KEY is missing or still set to a placeholder in .env. "
            "No traces were uploaded and no trace URLs were fabricated."
        )

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGSMITH_API_KEY"] = api_key
    os.environ["LANGCHAIN_API_KEY"] = api_key
    os.environ["LANGSMITH_PROJECT"] = project_name
    os.environ["LANGCHAIN_PROJECT"] = project_name
    os.environ["LANGSMITH_ENDPOINT"] = settings.langsmith_endpoint
    os.environ["LANGCHAIN_ENDPOINT"] = settings.langsmith_endpoint

    # Refresh cached settings if project_name differs from env
    get_settings.cache_clear()
    configure_langsmith()
    return True, "ok"


def _build_confirmation_input() -> dict[str, Any]:
    """Build a minimal isolated fictional confirmation state for VIS-001."""
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    session_id = f"ls-verify-{uuid.uuid4().hex[:10]}"
    return {
        "session_id": session_id,
        "thread_id": session_id,
        "visit_id": "VIS-001",
        "customer_id": "CUST-001",
        "customer_name": "Aarav Sharma",
        "appliance_type": "washing_machine",
        "appliance_problem": "Drum not spinning during wash cycle",
        "scheduled_date": tomorrow,
        "scheduled_slot": "09:00-11:00",
        "technician_id": "TECH-01",
        "technician_name": "Rajesh Kulkarni",
        "language": "en",
        "channel": "dtmf",
        "user_input": "1",
        "raw_input": "1",
        "is_test_fixture": True,
        "is_simulation": True,
        "do_not_call": False,
        "retry_count": 0,
        "clarification_count": 0,
        "turns": [],
        "node_events": [],
        "available_slots": [
            {"technician_slot_id": 1, "technician_id": "TECH-01", "slot_label": "09:00-11:00", "status": "booked"},
            {"technician_slot_id": 8, "technician_id": "TECH-02", "slot_label": "16:00-18:00", "status": "available"},
        ],
    }


def _compile_isolated_graph() -> Any:
    """Compile the real LangGraph workflow with an in-memory checkpointer for safe verification."""
    from langgraph.checkpoint.memory import MemorySaver
    import app.graph.workflow as wf

    memory = MemorySaver()
    for fn_name in ("build_workflow_graph", "compile_workflow", "create_workflow_graph", "get_workflow_graph"):
        fn = getattr(wf, fn_name, None)
        if not callable(fn):
            continue
        sig = inspect.signature(fn)
        if "checkpointer" in sig.parameters:
            compiled = fn(checkpointer=memory)
        else:
            compiled = fn()
        # Handle StateGraph (uncompiled) vs CompiledStateGraph
        if hasattr(compiled, "compile") and not hasattr(compiled, "invoke"):
            return compiled.compile(checkpointer=memory)
        if hasattr(compiled, "invoke"):
            return compiled

    raise RuntimeError(
        "Could not locate a callable graph factory in app.graph.workflow "
        "(expected build_workflow_graph / compile_workflow / get_workflow_graph)."
    )


def _run_success_trace(project_name: str) -> dict[str, Any]:
    """Execute one real successful LangGraph confirmation run under LangSmith tracing."""
    from langchain_core.tracers.context import tracing_v2_enabled

    run_id = uuid.uuid4()
    payload = _build_confirmation_input()
    graph = _compile_isolated_graph()

    config = {
        "run_id": run_id,
        "run_name": "voiceops_confirmation_e2e_success",
        "tags": ["shramii-voiceops", "verify-langsmith", "success"],
        "metadata": {
            "verification_kind": "success",
            "visit_id": "VIS-001",
            "is_test_fixture": True,
        },
        "configurable": {
            "thread_id": payload["thread_id"],
        },
    }

    with tracing_v2_enabled(project_name=project_name):
        result = graph.invoke(payload, config=config)

    # Confirm the graph completed without unhandled error
    outcome = None
    if isinstance(result, dict):
        outcome = result.get("confirmation_status") or result.get("call_outcome") or "completed"

    return {
        "label": "success_confirmation_flow",
        "run_id": str(run_id),
        "client_status": "success",
        "outcome": str(outcome),
        "error": None,
    }


def _invoke_real_extractor_failure() -> None:
    """Call app.rag.extractor with inject_error=True if supported; else raise via RunnableLambda."""
    try:
        import app.rag.extractor as ext_mod
    except Exception:
        ext_mod = None

    if ext_mod is not None:
        # Check module-level helper functions first
        for fn_name in ("extract_details", "run_extraction", "extract_detail"):
            fn = getattr(ext_mod, fn_name, None)
            if callable(fn) and "inject_error" in inspect.signature(fn).parameters:
                fn("Press 1 to confirm tomorrow's visit", inject_error=True)
                return

        # Check extractor classes exposing an extract(...) method with inject_error
        for attr_name in dir(ext_mod):
            attr = getattr(ext_mod, attr_name, None)
            if inspect.isclass(attr) and attr.__module__ == ext_mod.__name__:
                extract_method = getattr(attr, "extract", None)
                if callable(extract_method) and "inject_error" in inspect.signature(extract_method).parameters:
                    instance = attr()
                    instance.extract("Press 1 to confirm tomorrow's visit", inject_error=True)
                    return

    # Fallback: real failing LangChain runnable executed inside the LangSmith trace
    from langchain_core.runnables import RunnableLambda

    def _boom(_: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("Controlled verification failure: inject_error=True inside DetailExtractor")

    chain = RunnableLambda(_boom).with_config(run_name="detail_extractor_inject_error")
    chain.invoke({"utterance": "Press 1 to confirm", "inject_error": True})


def _run_controlled_failure_trace(project_name: str) -> dict[str, Any]:
    """Execute one controlled intentionally-failed trace under LangSmith tracing."""
    from langsmith import traceable

    run_id = uuid.uuid4()

    @traceable(
        name="voiceops_extractor_controlled_failure",
        run_type="chain",
        project_name=project_name,
        tags=["shramii-voiceops", "verify-langsmith", "controlled-failure"],
        metadata={
            "verification_kind": "controlled_failure",
            "inject_error": True,
            "visit_id": "VIS-001",
        },
    )
    def _traced_failure() -> None:
        _invoke_real_extractor_failure()

    captured_error: str | None = None
    try:
        _traced_failure(langsmith_extra={"run_id": run_id})
    except Exception as exc:
        captured_error = f"{type(exc).__name__}: {exc}"

    if captured_error is None:
        return {
            "label": "controlled_failure_trace",
            "run_id": str(run_id),
            "client_status": "unexpected_success",
            "outcome": "expected_error_not_raised",
            "error": "Expected controlled failure was not raised.",
        }

    return {
        "label": "controlled_failure_trace",
        "run_id": str(run_id),
        "client_status": "error",
        "outcome": "expected_controlled_failure",
        "error": captured_error,
    }


def _flush_and_verify(client: Any, records: list[dict[str, Any]], project_name: str) -> list[dict[str, Any]]:
    """Flush all pending tracers and verify each real run UUID via LangSmith API."""
    from langchain_core.tracers.langchain import wait_for_all_tracers

    wait_for_all_tracers()
    if hasattr(client, "flush"):
        client.flush()

    verified_records: list[dict[str, Any]] = []
    for rec in records:
        run_id = rec["run_id"]
        server_run = None
        last_err = None
        for attempt in range(1, 9):
            try:
                server_run = client.read_run(run_id)
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                time.sleep(min(2.0 * attempt, 5.0))

        updated = dict(rec)
        if server_run is not None:
            server_status = getattr(server_run, "status", None)
            server_error = getattr(server_run, "error", None)
            server_url = getattr(server_run, "url", None)
            if not server_url:
                try:
                    server_url = client.get_run_url(run=server_run)
                except Exception:
                    server_url = None
            updated["verified_in_langsmith"] = True
            updated["server_status"] = server_status
            updated["server_error"] = str(server_error)[:300] if server_error else None
            updated["trace_url"] = server_url
            updated["project"] = project_name
        else:
            updated["verified_in_langsmith"] = False
            updated["server_status"] = None
            updated["trace_url"] = None
            updated["project"] = project_name
            updated["verification_error"] = last_err or "Run not found after flush/retries"

        verified_records.append(updated)
    return verified_records


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify real LangSmith traces for Shramii VoiceOps.")
    parser.add_argument("--project", default="shramii-voiceops", help="LangSmith project name (default: shramii-voiceops)")
    parser.add_argument("--output-json", default="", help="Optional path to save verification summary JSON")
    args = parser.parse_args()

    configured, reason = _configure_env(args.project)
    if not configured:
        print(f"[LANGSMITH UNAVAILABLE] {reason}")
        return 2

    try:
        from langsmith import Client

        client = Client()
        # Probe credentials against LangSmith before running workflows
        list(client.list_projects(limit=1))
    except Exception as exc:
        print(
            "[LANGSMITH AUTH/CONNECT ERROR] Failed to authenticate with LangSmith API: "
            f"{type(exc).__name__}: {exc}\n"
            "No trace URLs were fabricated."
        )
        return 2

    print(f"LangSmith authenticated. Running verification traces in project '{args.project}'...")

    records: list[dict[str, Any]] = []
    try:
        success_rec = _run_success_trace(args.project)
        records.append(success_rec)
    except Exception as exc:
        print(f"[ERROR] Failed to execute real LangGraph confirmation flow: {type(exc).__name__}: {exc}")
        return 1

    failure_rec = _run_controlled_failure_trace(args.project)
    records.append(failure_rec)

    verified = _flush_and_verify(client, records, args.project)

    print("\n=== LangSmith Verification Results ===")
    all_ok = True
    for item in verified:
        print(f"\n[{item['label']}]")
        print(f"  project:               {item['project']}")
        print(f"  run_id:                {item['run_id']}")
        print(f"  client_status:         {item['client_status']}")
        print(f"  server_status:         {item.get('server_status')}")
        print(f"  verified_in_langsmith: {item['verified_in_langsmith']}")
        print(f"  trace_url:             {item.get('trace_url') or 'N/A (not verified)'}")
        if item.get("error"):
            print(f"  captured_error:        {item['error']}")
        if item.get("verification_error"):
            print(f"  verification_error:    {item['verification_error']}")
        if not item["verified_in_langsmith"]:
            all_ok = False

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"project": args.project, "runs": verified}, indent=2), encoding="utf-8")
        print(f"\nSaved verification summary to {out_path}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
