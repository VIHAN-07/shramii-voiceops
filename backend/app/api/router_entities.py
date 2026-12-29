"""CRUD read endpoints for customers, technicians, visits, and real LangGraph topology."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    get_db,
    get_mongo,
    normalize_customer,
    normalize_technician,
    normalize_visit,
)
from app.graph.workflow import get_graph_topology
from app.repositories import mongo_repo, visit_repo

router = APIRouter(tags=["Entities & Graph"])


@router.get("/customers", summary="List fictional customers")
def list_customers(
    do_not_call: bool | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = visit_repo.list_customers(db, do_not_call=do_not_call, include_fixtures=include_fixtures)
    return [normalize_customer(visit_repo.customer_to_dict(c)) for c in rows]


@router.get("/customers/{customer_id}", summary="Get one customer with linked visits")
def get_customer(
    customer_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    customer = visit_repo.get_customer(db, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=f"Customer '{customer_id}' not found.")
    data = normalize_customer(visit_repo.customer_to_dict(customer))
    visits = visit_repo.list_visits(db, customer_id=customer_id, include_fixtures=bool(customer.is_test_fixture))
    data["visits"] = [normalize_visit(visit_repo.visit_to_dict(v)) for v in visits]
    return data


@router.get("/technicians", summary="List fictional technicians and appliance skills")
def list_technicians(
    appliance_type: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = visit_repo.list_technicians(
        db, active_only=True, appliance_type=appliance_type, include_fixtures=include_fixtures
    )
    return [normalize_technician(visit_repo.technician_to_dict(t)) for t in rows]


@router.get("/visits", summary="List scheduled visits")
def list_visits(
    service_date: str | None = Query(default=None, alias="date"),
    status: str | None = Query(default=None),
    customer_id: str | None = Query(default=None),
    technician_id: str | None = Query(default=None),
    include_fixtures: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    parsed_date: date | None = None
    if service_date:
        try:
            parsed_date = date.fromisoformat(service_date)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD.") from exc
    rows = visit_repo.list_visits(
        db,
        service_date=parsed_date,
        status=status,
        customer_id=customer_id,
        technician_id=technician_id,
        include_fixtures=include_fixtures,
    )
    return [normalize_visit(visit_repo.visit_to_dict(v)) for v in rows]


@router.get("/visits/{visit_id}", summary="Get one visit including call history, transcripts, and extractions")
def get_visit(
    visit_id: str,
    db: Session = Depends(get_db),
    mongo_db: Any = Depends(get_mongo),
) -> dict[str, Any]:
    visit = visit_repo.get_visit_with_relations(db, visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail=f"Visit '{visit_id}' not found.")

    data = normalize_visit(visit_repo.visit_to_dict(visit))
    responses = visit_repo.list_call_responses(
        db, visit_id=visit_id, include_fixtures=bool(visit.is_test_fixture), limit=50
    )
    attempts = [visit_repo.call_response_to_dict(r) for r in responses]
    transcripts = mongo_repo.list_transcripts(
        mongo_db, visit_id=visit_id, include_fixtures=bool(visit.is_test_fixture), limit=20
    )
    extractions = mongo_repo.list_extracted_details(
        mongo_db, visit_id=visit_id, include_fixtures=bool(visit.is_test_fixture), limit=20
    )
    data["attempt_count"] = int(visit.call_attempts or 0)
    data["call_attempts"] = attempts
    data["attempts"] = attempts
    data["transcripts"] = transcripts
    data["extractions"] = extractions
    if visit.customer is not None:
        data["customer"] = normalize_customer(visit_repo.customer_to_dict(visit.customer))
    if visit.technician is not None:
        data["technician"] = normalize_technician(visit_repo.technician_to_dict(visit.technician))
    return data


@router.get("/graph/topology", summary="Return real compiled LangGraph nodes, edges, and Mermaid diagram")
def graph_topology() -> dict[str, Any]:
    topo = get_graph_topology()
    # Add `name` / `type` / `description` / `is_interrupt` aliases expected by React Flow / AgentWorkflow UI
    enriched_nodes = []
    interrupt_nodes = []
    for node in topo.get("nodes") or []:
        nid = node["id"]
        is_interrupt = nid == "human_review_interrupt"
        if is_interrupt:
            interrupt_nodes.append(nid)
        enriched_nodes.append(
            {
                **node,
                "name": node.get("label", nid),
                "description": node.get("role", ""),
                "type": "interrupt" if is_interrupt else ("terminal" if node.get("is_terminal") else "node"),
                "is_interrupt": is_interrupt,
            }
        )
    return {
        "nodes": enriched_nodes,
        "edges": topo.get("edges") or [],
        "mermaid": topo.get("mermaid") or "",
        "entry_point": "load_context",
        "interrupt_nodes": interrupt_nodes,
    }
