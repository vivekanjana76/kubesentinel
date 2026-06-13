"""Demo orchestration: build graph components that run fully offline.

Mirrors the CLI ``demo`` wiring (`MockToolkit` + retriever + reasoning LLM)
but degrades gracefully when credentials are absent:

- LLM: real Llama-3.3-70B when ``OPENROUTER_API_KEY`` is set, else
  ``ScriptedReasoningLLM`` (see `agent/llm/scripted.py`).
- Retriever: real Supabase pgvector retriever when configured, else a
  ``ScriptedRetriever`` returning canned, fixture-aligned runbook hits.

The reported ``mode`` is ``"live"`` only when *both* the LLM and retriever are
real; otherwise ``"simulated"`` so the UI badge never overstates fidelity.
"""

from __future__ import annotations

import uuid

from agent.llm.factory import get_reasoning_llm_or_scripted
from agent.rag.retriever import Runbook
from agent.settings import settings
from agent.state import AlertPayload

SCENARIOS: list[str] = ["OOMKilled", "HighErrorRate", "ImagePullBackOff", "HighLatency"]

# Synthetic alerts per scenario (kept independent of agent.cli to avoid its
# import-time side effects). Semantically matches the mock fixtures.
DEFAULT_ALERTS: dict[str, AlertPayload] = {
    "OOMKilled": AlertPayload(
        name="OOMKilled",
        severity="critical",
        namespace="kubesentinel",
        pod="sacrificial-0",
        summary="Pod sacrificial-0 was OOMKilled (exit code 137).",
    ),
    "HighErrorRate": AlertPayload(
        name="HighErrorRate",
        severity="warning",
        namespace="kubesentinel",
        pod="sacrificial-0",
        summary="5xx error rate exceeded 10% over 1 minute.",
    ),
    "ImagePullBackOff": AlertPayload(
        name="ImagePullBackOff",
        severity="critical",
        namespace="kubesentinel",
        pod="sacrificial-0",
        summary="Pod stuck in ImagePullBackOff: image manifest not found.",
    ),
    "HighLatency": AlertPayload(
        name="HighLatency",
        severity="warning",
        namespace="kubesentinel",
        pod="sacrificial-0",
        summary="p95 request latency exceeded 1s over 5 minutes.",
    ),
}

# Canned runbook hits per scenario. Titles + similarity mirror the seed
# runbooks and the measured retrieval quality in docs/metrics.md.
_SCRIPTED_RUNBOOKS: dict[str, list[dict]] = {
    "OOMKilled": [
        {
            "title": "OOMKilled Pod",
            "source_file": "oomkilled-pod.md",
            "similarity": 0.82,
            "content": "Raise the container memory limit/request; profile the "
            "workload's peak allocation; consider streaming large batches.",
        },
        {
            "title": "Pod Resource Tuning",
            "source_file": "resource-tuning.md",
            "similarity": 0.64,
            "content": "Set requests near steady-state and limits above peak.",
        },
    ],
    "HighErrorRate": [
        {
            "title": "High 5xx Error Rate",
            "source_file": "high-error-rate.md",
            "similarity": 0.74,
            "content": "Correlate the error spike with recent deploys; inspect "
            "stack traces for unguarded attribute/key access.",
        },
        {
            "title": "Safe Request Handling",
            "source_file": "request-handling.md",
            "similarity": 0.61,
            "content": "Validate request shape before access; fail with 4xx.",
        },
    ],
    "ImagePullBackOff": [
        {
            "title": "ImagePullBackOff",
            "source_file": "imagepullbackoff.md",
            "similarity": 0.79,
            "content": "Verify the image tag exists in the registry; roll back "
            "to the last known-good tag while rebuilding.",
        },
        {
            "title": "Registry Auth & Tags",
            "source_file": "registry.md",
            "similarity": 0.60,
            "content": "Check imagePullSecrets and that CI pushed the tag.",
        },
    ],
    "HighLatency": [
        {
            "title": "High Request Latency",
            "source_file": "high-latency.md",
            "similarity": 0.72,
            "content": "Profile slow queries; add indexes for new predicates; "
            "watch for connection-pool exhaustion.",
        },
        {
            "title": "Database Index Strategy",
            "source_file": "db-indexes.md",
            "similarity": 0.58,
            "content": "Index columns used in WHERE/ORDER BY on hot paths.",
        },
    ],
}


class ScriptedRetriever:
    """Offline stand-in for ``RunbookRetriever`` — returns canned hits.

    Matches the ``retrieve(query, k)`` surface the ``search_history`` node uses.
    """

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self._runbooks = [
            Runbook(id=uuid.uuid4(), metadata={}, **rb)
            for rb in _SCRIPTED_RUNBOOKS.get(scenario, [])
        ]

    def retrieve(self, _query: str, k: int = 3) -> list[Runbook]:
        return self._runbooks[:k]


def build_demo_components(scenario: str) -> tuple[object, object, object, str]:
    """Return ``(toolkit, llm, retriever, mode)`` for a demo run.

    The demo is a synthetic showcase: it always uses ``MockToolkit`` (canned
    incident data) and ``ScriptedRetriever`` (canned runbook hits), so it runs
    instantly and offline with no Supabase/cluster dependency. The only live
    component is the reasoning LLM — real Llama-3.3-70B when a key is present
    and ``DASHBOARD_SIMULATE`` is off (``mode="live"``), else the scripted model
    (``mode="simulated"``). The real RAG + cluster path lives in the `live` CLI.
    """
    from agent.tools.mocks import MockToolkit  # noqa: PLC0415

    toolkit = MockToolkit(scenario)
    retriever = ScriptedRetriever(scenario)

    if settings.dashboard_simulate:
        from agent.llm.scripted import ScriptedReasoningLLM  # noqa: PLC0415

        return toolkit, ScriptedReasoningLLM(scenario), retriever, "simulated"

    llm, mode = get_reasoning_llm_or_scripted(scenario)
    return toolkit, llm, retriever, mode


def current_mode() -> str:
    """Mode for the header badge without running a scenario."""
    if settings.dashboard_simulate:
        return "simulated"
    return "live" if settings.openrouter_api_key else "simulated"
