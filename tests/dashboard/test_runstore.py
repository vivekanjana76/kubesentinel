"""Tests for the in-memory dashboard run store."""

from __future__ import annotations

from agent.dashboard.runstore import NODE_ORDER, NodeEvent, RunStore


def test_create_and_get():
    store = RunStore()
    run = store.create("OOMKilled", "simulated", {"name": "OOMKilled"})
    assert store.get(run.id) is run
    assert store.count() == 1
    assert run.scenario == "OOMKilled"
    assert run.mode == "simulated"


def test_list_is_most_recent_first():
    store = RunStore()
    a = store.create("OOMKilled", "simulated", {})
    b = store.create("HighLatency", "simulated", {})
    listed = store.list()
    assert listed[0].id == b.id
    assert listed[1].id == a.id


def test_ring_buffer_evicts_oldest():
    store = RunStore(maxlen=3)
    runs = [store.create(f"s{i}", "simulated", {}) for i in range(5)]
    assert store.count() == 3
    # First two should have been evicted from both deque and index.
    assert store.get(runs[0].id) is None
    assert store.get(runs[1].id) is None
    assert store.get(runs[4].id) is not None


def test_summary_shape():
    store = RunStore()
    run = store.create("OOMKilled", "simulated", {})
    run.events.append(NodeEvent(node="reason", summary="x"))
    run.confidence = 0.9
    summary = run.summary()
    assert summary["scenario"] == "OOMKilled"
    assert summary["node_count"] == 1
    assert summary["confidence"] == 0.9
    assert "started_at" in summary


def test_node_order_matches_graph():
    assert NODE_ORDER == [
        "receive_alert",
        "investigate",
        "search_history",
        "reason",
        "prepare_retry",
        "remediate",
        "escalate",
        "report",
    ]
