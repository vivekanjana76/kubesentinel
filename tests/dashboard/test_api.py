"""End-to-end API tests via FastAPI TestClient (forced simulated, offline)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent.dashboard import api
from agent.dashboard.demo import SCENARIOS


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    # No artificial per-node delay so the SSE stream test stays fast.
    monkeypatch.setattr(api, "SIM_NODE_DELAY", 0.0)
    from agent.webhook import app  # imported here so the router is mounted

    return TestClient(app)


def test_metrics(client: TestClient):
    m = client.get("/api/metrics").json()
    assert m["mode"] == "simulated"
    assert m["scenarios"] == SCENARIOS
    assert len(m["node_order"]) == 8
    assert m["tests"] == 133


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_demo_run_completes(client: TestClient, scenario: str):
    run = client.post(f"/api/demo/{scenario}").json()
    assert run["status"] == "done"
    assert run["confidence"] >= 0.7  # high-confidence scenarios route to remediate
    assert run["mode"] == "simulated"
    assert run["proposed_fix"] is not None
    assert run["runbooks"], "expected RAG hits"
    assert run["final_report"]
    nodes = [e["node"] for e in run["events"]]
    assert nodes[:4] == ["receive_alert", "investigate", "search_history", "reason"]
    assert "remediate" in nodes and "report" in nodes


def test_unknown_scenario_404(client: TestClient):
    assert client.post("/api/demo/Nope").status_code == 404
    assert client.get("/api/demo/Nope/stream").status_code == 404


def test_runs_list_and_detail(client: TestClient):
    created = client.post("/api/demo/OOMKilled").json()
    runs = client.get("/api/runs").json()["runs"]
    assert any(r["id"] == created["id"] for r in runs)

    detail = client.get(f"/api/runs/{created['id']}").json()
    assert detail["id"] == created["id"]
    assert detail["scenario"] == "OOMKilled"

    assert client.get("/api/runs/deadbeef").status_code == 404


def test_sse_stream_emits_node_events(client: TestClient):
    seen: list[str] = []
    with client.stream("GET", "/api/demo/OOMKilled/stream") as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        for line in resp.iter_lines():
            if line.startswith("event:"):
                seen.append(line.split(":", 1)[1].strip())
    assert seen[0] == "start"
    assert seen[-1] == "done"
    assert seen.count("node") >= 5


def test_root_redirects_to_dashboard(client: TestClient):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code in (301, 302, 307)
    assert resp.headers["location"] == "/dashboard/"


def test_webhook_unchanged(client: TestClient):
    assert client.get("/health").json()["status"] == "ok"
