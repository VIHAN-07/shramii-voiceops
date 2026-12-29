"""Helpers to export the REAL compiled LangGraph topology as Mermaid and metadata JSON."""

from __future__ import annotations

from typing import Any

NODE_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "load_context": {
        "label": "Load Visit Context",
        "agent": "Orchestrator",
        "role": "Hydrates visit, customer, DNC flag, technician, and slot from PostgreSQL.",
    },
    "calling_agent": {
        "label": "Calling Agent",
        "agent": "CallingAgent",
        "role": "Delivers DTMF 1/2/3 prompt, handles retries, no-answer, DNC, and safety pre-checks.",
    },
    "detail_agent": {
        "label": "Detail Agent",
        "agent": "DetailAgent",
        "role": "Extracts validated EN/HI/Hinglish JSON (DetailExtraction) via Gemini or mock adapter.",
    },
    "rag_retrieval": {
        "label": "RAG Retrieval",
        "agent": "RAGAgent",
        "role": "Queries ChromaDB FAQ & inspection fee list (INR 249); escalates unknown repair costs.",
    },
    "clarification_node": {
        "label": "Clarification Prompt",
        "agent": "CallingAgent",
        "role": "Asks focused follow-up questions for vague timing, DTMF 3, or contradictions.",
    },
    "safety_escalation": {
        "label": "Safety Escalation",
        "agent": "SafetyGuard",
        "role": "Issues non-DIY safety alert and marks urgency=critical before human interrupt.",
    },
    "decision_agent": {
        "label": "Decision Agent",
        "agent": "DecisionAgent",
        "role": "Evaluates slot availability, waitlist eligibility, and produces a 1-line reason.",
    },
    "human_review_interrupt": {
        "label": "Human Review (HITL)",
        "agent": "HumanReview",
        "role": "Persists HumanReviewCase and pauses graph via real langgraph.types.interrupt().",
    },
    "persist_and_schedule": {
        "label": "Persist & Schedule",
        "agent": "PersistenceNode",
        "role": "Applies locked PG updates, idempotency keys, call logs, and Mongo outbox sync.",
    },
}


def _resolve_drawable_graph(graph: Any = None) -> Any:
    """Accept a compiled graph, StateGraph builder, drawable graph, or None."""
    if graph is None:
        from langgraph.checkpoint.memory import MemorySaver

        from app.graph.workflow import compile_workflow

        graph = compile_workflow(checkpointer=MemorySaver())
    elif hasattr(graph, "compile") and not hasattr(graph, "get_graph"):
        graph = graph.compile()

    return graph.get_graph() if hasattr(graph, "get_graph") else graph


def export_mermaid(graph: Any = None) -> str:
    """Export the exact Mermaid flowchart directly from the compiled LangGraph graph."""
    drawable = _resolve_drawable_graph(graph)
    if hasattr(drawable, "draw_mermaid"):
        return str(drawable.draw_mermaid())

    # Minimal fallback if a mock or future LangGraph object lacks draw_mermaid.
    meta = get_topology_metadata(drawable)
    lines = ["flowchart TD"]
    for node in meta["nodes"]:
        lines.append(f'    {node["id"]}["{node["label"]}"]')
    for edge in meta["edges"]:
        label = f"|{edge['label']}|" if edge.get("label") else ""
        arrow = "-.->" if edge.get("conditional") else "-->"
        lines.append(f"    {edge['source']} {arrow}{label} {edge['target']}")
    return "\n".join(lines)


def get_topology_metadata(graph: Any = None) -> dict[str, Any]:
    """Return structured `{nodes, edges, mermaid}` extracted from the real LangGraph object."""
    drawable = _resolve_drawable_graph(graph)

    nodes: list[dict[str, Any]] = []
    raw_nodes = getattr(drawable, "nodes", {}) or {}
    iterable_ids = raw_nodes.keys() if isinstance(raw_nodes, dict) else raw_nodes
    for node_id in iterable_ids:
        nid = str(node_id)
        info = NODE_DESCRIPTIONS.get(nid, {})
        nodes.append(
            {
                "id": nid,
                "label": info.get("label", nid),
                "agent": info.get("agent", "Graph"),
                "role": info.get("role", "LangGraph control node."),
                "is_terminal": nid in {"__start__", "__end__"},
            }
        )

    edges: list[dict[str, Any]] = []
    raw_edges = getattr(drawable, "edges", []) or []
    for edge in raw_edges:
        source = getattr(edge, "source", None)
        target = getattr(edge, "target", None)
        data = getattr(edge, "data", None)
        conditional = bool(getattr(edge, "conditional", False))
        if source is None and isinstance(edge, (tuple, list)) and len(edge) >= 2:
            source, target = edge[0], edge[1]
        edges.append(
            {
                "source": str(source),
                "target": str(target),
                "label": str(data) if data not in (None, "") else None,
                "conditional": conditional,
            }
        )

    mermaid = drawable.draw_mermaid() if hasattr(drawable, "draw_mermaid") else export_mermaid(drawable)
    return {
        "nodes": nodes,
        "edges": edges,
        "mermaid": str(mermaid),
    }
