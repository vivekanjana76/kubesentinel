"""Dashboard API router: run history, metrics, and live SSE demo runs.

Mounted by `agent/webhook.py` under ``/api``. The demo endpoints drive the real
LangGraph state machine via ``graph.stream(stream_mode="updates")`` and emit one
Server-Sent Event per node so the UI can animate the pipeline. In simulated mode
a small per-node delay makes the animation legible; in live mode the real LLM
latency dominates and no artificial delay is added.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from agent.dashboard import demo
from agent.dashboard.runstore import (
    NODE_ORDER,
    DashboardRun,
    NodeEvent,
    RunbookHit,
    store,
)
from agent.state import AgentState

log = structlog.get_logger()

router = APIRouter(prefix="/api", tags=["dashboard"])

# Per-node delay (seconds) in simulated mode so the pipeline animates.
SIM_NODE_DELAY = 0.7

# Measured numbers sourced from docs/metrics.md (kept in sync manually).
_STATIC_METRICS: dict[str, Any] = {
    "mttr_median_s": 236.6,
    "mttr_min_s": 204.1,
    "mttr_max_s": 239.7,
    "tests": 133,
    "coverage_overall_pct": 64,
    "coverage_core_pct": 93,
    "rag_similarity_min": 0.69,
    "rag_similarity_max": 0.82,
    "graph_nodes": 8,
    "conditional_routes": 3,
}


def _node_summary(node: str, acc: dict[str, Any]) -> str:
    """Human-readable one-liner for a node, computed from accumulated state."""
    if node == "receive_alert":
        return f"Alert received: {acc.get('alert').name if acc.get('alert') else '?'}"
    if node == "investigate":
        return (
            f"Pulled {len(acc.get('pod_logs', []))} log lines, "
            f"{len(acc.get('pod_events', []))} events, "
            f"{len(acc.get('recent_commits', []))} recent commits"
        )
    if node == "search_history":
        rbs = acc.get("retrieved_runbooks", [])
        top = max((r.similarity for r in rbs), default=0.0)
        return f"Retrieved {len(rbs)} runbook(s), top similarity {top:.2f}"
    if node == "reason":
        return f"Diagnosis ready — confidence {acc.get('confidence', 0.0):.2f}"
    if node == "prepare_retry":
        return f"Confidence low — re-investigating (iteration {acc.get('iteration', 0)})"
    if node == "remediate":
        fix = acc.get("proposed_fix")
        return f"Remediation applied: {fix.type if fix else 'fix'} on {fix.target if fix else '?'}"
    if node == "escalate":
        return "Escalated to on-call — confidence below threshold"
    if node == "report":
        return "Root Cause Analysis report generated"
    return node


def _apply_acc_to_run(run: DashboardRun, acc: dict[str, Any]) -> None:
    """Project accumulated graph state onto the persisted run record."""
    run.status = acc.get("status", run.status)
    run.confidence = acc.get("confidence", run.confidence)
    run.diagnosis = acc.get("diagnosis", run.diagnosis)
    run.error = acc.get("error", run.error)
    fix = acc.get("proposed_fix")
    if fix is not None:
        run.proposed_fix = fix.model_dump(mode="json")
    rbs = acc.get("retrieved_runbooks", [])
    if rbs:
        run.runbooks = [
            RunbookHit(title=r.title, source_file=r.source_file, similarity=r.similarity)
            for r in rbs
        ]
    if acc.get("final_report"):
        run.final_report = acc["final_report"]


def _drive_run(run: DashboardRun, components: tuple, *, delay: float) -> Iterator[NodeEvent]:
    """Run the graph, mutating ``run`` and yielding one NodeEvent per node."""
    from agent.graph import build_graph  # noqa: PLC0415

    toolkit, llm, retriever = components
    graph = build_graph(toolkit=toolkit, llm=llm, retriever=retriever)
    initial = AgentState(alert=demo.DEFAULT_ALERTS[run.scenario])
    acc: dict[str, Any] = initial.model_dump()
    acc["alert"] = initial.alert  # keep the model, not the dump, for summaries

    try:
        for chunk in graph.stream(initial, stream_mode="updates"):
            for node, delta in chunk.items():
                if delta:
                    acc.update(delta)
                ts0 = time.monotonic()
                summary = _node_summary(node, acc)
                _apply_acc_to_run(run, acc)
                event = NodeEvent(
                    node=node,
                    status="done",
                    summary=summary,
                    duration_ms=int((time.monotonic() - ts0) * 1000),
                )
                run.events.append(event)
                yield event
                if delay:
                    time.sleep(delay)
    except Exception as exc:  # pragma: no cover - defensive
        log.error("dashboard.run.error", run_id=run.id, error=str(exc))
        run.status = "failed"
        run.error = str(exc)
        yield NodeEvent(node="error", status="done", summary=str(exc))

    if run.status not in ("done", "failed"):
        run.status = "done"
    run.finished_at = datetime.now(UTC)


def _sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


# ── Routes ───────────────────────────────────────────────────────────────────


@router.get("/metrics")
def metrics() -> dict[str, Any]:
    return {
        "mode": demo.current_mode(),
        "scenarios": demo.SCENARIOS,
        "node_order": NODE_ORDER,
        "runs_recorded": store.count(),
        **_STATIC_METRICS,
    }


@router.get("/runs")
def list_runs() -> dict[str, Any]:
    return {"runs": [r.summary() for r in store.list()]}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> DashboardRun:
    run = store.get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@router.post("/demo/{scenario}")
def run_demo(scenario: str) -> DashboardRun:
    """Run a scenario to completion synchronously and return the full run."""
    if scenario not in demo.SCENARIOS:
        raise HTTPException(status_code=404, detail=f"unknown scenario '{scenario}'")
    toolkit, llm, retriever, mode = demo.build_demo_components(scenario)
    run = store.create(scenario, mode, demo.DEFAULT_ALERTS[scenario].model_dump(mode="json"))
    for _ in _drive_run(run, (toolkit, llm, retriever), delay=0.0):
        pass
    return run


@router.get("/demo/{scenario}/stream")
def stream_demo(scenario: str) -> StreamingResponse:
    """Run a scenario and stream one SSE event per node as it completes."""
    if scenario not in demo.SCENARIOS:
        raise HTTPException(status_code=404, detail=f"unknown scenario '{scenario}'")
    toolkit, llm, retriever, mode = demo.build_demo_components(scenario)
    run = store.create(scenario, mode, demo.DEFAULT_ALERTS[scenario].model_dump(mode="json"))
    delay = 0.0 if mode == "live" else SIM_NODE_DELAY

    def gen() -> Iterator[str]:
        yield _sse(
            "start",
            {"run_id": run.id, "scenario": scenario, "mode": mode, "alert": run.alert},
        )
        for event in _drive_run(run, (toolkit, llm, retriever), delay=delay):
            yield _sse(
                "node",
                {
                    "run_id": run.id,
                    "node": event.node,
                    "status": event.status,
                    "summary": event.summary,
                    "confidence": run.confidence,
                },
            )
        yield _sse(
            "done",
            {
                "run_id": run.id,
                "status": run.status,
                "confidence": run.confidence,
                "diagnosis": run.diagnosis,
                "proposed_fix": run.proposed_fix,
                "runbooks": [rb.model_dump() for rb in run.runbooks],
                "final_report": run.final_report,
                "mode": run.mode,
            },
        )

    return StreamingResponse(gen(), media_type="text/event-stream")
