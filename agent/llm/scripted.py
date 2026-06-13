"""Scripted reasoning model — deterministic, offline stand-in for the LLM.

The `reason` node hard-requires `OPENROUTER_API_KEY` (see
`agent/llm/factory.py`). To make the dashboard fully demoable *before* a key is
configured, `ScriptedReasoningLLM` mirrors the minimal surface the agent uses
(`with_structured_output(schema)` → a runnable with `.invoke(prompt)`) and
returns a canned, high-confidence `ReasoningOutput` per scenario.

This is NOT a substitute for the locked production model. It powers an explicit,
clearly-labelled "SIMULATED" mode. When `OPENROUTER_API_KEY` is present,
`get_reasoning_llm_or_scripted()` returns the real Llama-3.3-70B model instead
and the UI badge flips to "LIVE" — no other code changes.

Canned outputs are aligned with `agent/tools/fixtures/scenarios.yaml` and the
seed runbooks so the diagnosis, findings, and RAG hits all corroborate.
"""

from __future__ import annotations

from typing import Any

from agent.state import ProposedFix, ReasoningOutput

# Canned diagnosis + fix per scenario, grounded in the mock fixtures so the
# pipeline tells one coherent story. All confidences are >= 0.7 so the router
# sends them to `remediate` (the happy path most worth showing in a demo).
_SCRIPTED: dict[str, ReasoningOutput] = {
    "OOMKilled": ReasoningOutput(
        diagnosis=(
            "The pod was OOMKilled (exit 137): the cgroup memory limit was "
            "exceeded while allocating a 256 MiB array during image batch "
            "processing. This traces to commit abc1234 ('add high-res image "
            "processing pipeline'), which raised per-request memory well above "
            "the current 128Mi limit. Matches the OOMKilled runbook."
        ),
        proposed_fix=ProposedFix(
            type="kubectl_patch",
            namespace="kubesentinel",
            target="deployment/sacrificial",
            description=(
                "Raise the container memory limit to 512Mi to accommodate the "
                "new image pipeline's peak allocation, restoring headroom."
            ),
            command_or_diff=(
                "kubectl -n kubesentinel set resources deployment/sacrificial "
                "--limits=memory=512Mi --requests=memory=256Mi"
            ),
        ),
        confidence=0.92,
    ),
    "HighErrorRate": ReasoningOutput(
        diagnosis=(
            "5xx rate spiked due to a TypeError: 'NoneType' object is not "
            "subscriptable at handler.py:42 (`request.user['email']`). Commit "
            "def5678 ('change user object shape') altered the user payload so "
            "`user` can be None for unauthenticated requests. Matches the "
            "high-error-rate runbook."
        ),
        proposed_fix=ProposedFix(
            type="code_change",
            namespace="kubesentinel",
            target="deployment/sacrificial",
            description=(
                "Guard the user lookup before subscripting so missing users "
                "return a 401 instead of raising, eliminating the 5xx spike."
            ),
            command_or_diff=(
                "--- a/src/handler.py\n+++ b/src/handler.py\n"
                "@@ def process_request(request):\n"
                "-    user_email = request.user['email']\n"
                "+    if not request.user:\n"
                "+        raise Unauthorized()\n"
                "+    user_email = request.user['email']"
            ),
        ),
        confidence=0.88,
    ),
    "ImagePullBackOff": ReasoningOutput(
        diagnosis=(
            "The pod is stuck in ImagePullBackOff: the registry returned "
            "'manifest for myregistry.io/myapp:v2.3.1 not found'. Commit "
            "ghi9012 ('bump image to v2.3.1') referenced a tag that was never "
            "pushed. Matches the imagepullbackoff runbook."
        ),
        proposed_fix=ProposedFix(
            type="config_update",
            namespace="kubesentinel",
            target="deployment/sacrificial",
            description=(
                "Roll the image tag back to the last known-good v2.3.0 until "
                "v2.3.1 is built and pushed to the registry."
            ),
            command_or_diff=(
                "kubectl -n kubesentinel set image deployment/sacrificial "
                "app=myregistry.io/myapp:v2.3.0"
            ),
        ),
        confidence=0.90,
    ),
    "HighLatency": ReasoningOutput(
        diagnosis=(
            "p95 latency breached 1s because of slow full-table scans: "
            "'SELECT * FROM users WHERE last_login > $1' takes 4-5s and "
            "exhausts the connection pool. Commit jkl3456 ('add last_login "
            "filter to users endpoint') added an unindexed predicate. Matches "
            "the high-latency runbook."
        ),
        proposed_fix=ProposedFix(
            type="code_change",
            namespace="kubesentinel",
            target="deployment/sacrificial",
            description=(
                "Add a B-tree index on users.last_login so the filter uses an "
                "index scan instead of a sequential scan, restoring p95."
            ),
            command_or_diff=(
                "-- migration\nCREATE INDEX CONCURRENTLY idx_users_last_login "
                "ON users (last_login);"
            ),
        ),
        confidence=0.83,
    ),
}

# A generic fallback for any unknown scenario, so the demo never hard-fails.
_FALLBACK = ReasoningOutput(
    diagnosis=(
        "Findings are suggestive but no single root cause dominates. Proposing "
        "a conservative restart while gathering more diagnostics."
    ),
    proposed_fix=ProposedFix(
        type="kubectl_patch",
        namespace="kubesentinel",
        target="deployment/sacrificial",
        description="Restart the deployment to clear transient state.",
        command_or_diff="kubectl -n kubesentinel rollout restart deployment/sacrificial",
    ),
    confidence=0.72,
)


class _ScriptedRunnable:
    """Mimics a structured-output runnable: ignores the prompt, returns canned."""

    def __init__(self, output: ReasoningOutput) -> None:
        self._output = output

    def invoke(self, _prompt: Any) -> ReasoningOutput:
        return self._output


class ScriptedReasoningLLM:
    """Drop-in stand-in for a LangChain ``BaseChatModel``.

    Only ``with_structured_output`` is wired — that is the entire surface the
    ``reason`` node uses via ``get_structured_llm``. Constructed per-scenario,
    just like ``MockToolkit``.
    """

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self._output = _SCRIPTED.get(scenario, _FALLBACK)

    def with_structured_output(self, _schema: Any, **_kwargs: Any) -> _ScriptedRunnable:
        return _ScriptedRunnable(self._output)


def scripted_output_for(scenario: str) -> ReasoningOutput:
    """Return the canned reasoning output for a scenario (used by tests)."""
    return _SCRIPTED.get(scenario, _FALLBACK)
