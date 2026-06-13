"""In-memory run registry for the dashboard.

A process-local ring buffer of recent agent runs and their per-node event
timeline. Intentionally non-persistent — this is a portfolio dashboard, not an
incident system of record. If the process restarts, history resets.

Thread-safety: a single lock guards mutations so the SSE-producing worker
thread and the request handlers don't race.
"""

from __future__ import annotations

import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

NODE_ORDER: list[str] = [
    "receive_alert",
    "investigate",
    "search_history",
    "reason",
    "prepare_retry",
    "remediate",
    "escalate",
    "report",
]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class NodeEvent(BaseModel):
    node: str
    status: str = "done"  # "running" | "done"
    summary: str = ""
    at: datetime = Field(default_factory=_utcnow)
    duration_ms: int | None = None


class RunbookHit(BaseModel):
    title: str
    source_file: str
    similarity: float


class DashboardRun(BaseModel):
    id: str
    scenario: str
    mode: str = "simulated"
    status: str = "investigating"
    confidence: float = 0.0
    alert: dict[str, Any] = Field(default_factory=dict)
    diagnosis: str | None = None
    proposed_fix: dict[str, Any] | None = None
    runbooks: list[RunbookHit] = Field(default_factory=list)
    final_report: str | None = None
    error: str | None = None
    events: list[NodeEvent] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=_utcnow)
    finished_at: datetime | None = None

    def summary(self) -> dict[str, Any]:
        """Compact form for the run-history list."""
        return {
            "id": self.id,
            "scenario": self.scenario,
            "mode": self.mode,
            "status": self.status,
            "confidence": self.confidence,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "node_count": len(self.events),
        }


class RunStore:
    """Bounded, thread-safe registry of recent runs (most-recent first)."""

    def __init__(self, maxlen: int = 50) -> None:
        self._runs: deque[DashboardRun] = deque(maxlen=maxlen)
        self._index: dict[str, DashboardRun] = {}
        self._lock = threading.Lock()

    def create(self, scenario: str, mode: str, alert: dict[str, Any]) -> DashboardRun:
        run = DashboardRun(
            id=uuid.uuid4().hex[:12],
            scenario=scenario,
            mode=mode,
            alert=alert,
        )
        with self._lock:
            if len(self._runs) == self._runs.maxlen and self._runs:
                evicted = self._runs[0]
                self._index.pop(evicted.id, None)
            self._runs.appendleft(run)
            self._index[run.id] = run
        return run

    def get(self, run_id: str) -> DashboardRun | None:
        with self._lock:
            return self._index.get(run_id)

    def list(self) -> list[DashboardRun]:
        with self._lock:
            return list(self._runs)

    def count(self) -> int:
        with self._lock:
            return len(self._runs)


# Process-wide singleton used by the API router.
store = RunStore()
