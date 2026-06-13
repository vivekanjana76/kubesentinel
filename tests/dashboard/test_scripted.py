"""Tests for the scripted reasoning model and scripted retriever."""

from __future__ import annotations

import pytest

from agent.dashboard.demo import (
    SCENARIOS,
    ScriptedRetriever,
    build_demo_components,
    current_mode,
)
from agent.llm.scripted import ScriptedReasoningLLM, scripted_output_for
from agent.state import ReasoningOutput


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_scripted_llm_returns_valid_output(scenario: str):
    llm = ScriptedReasoningLLM(scenario)
    runnable = llm.with_structured_output(ReasoningOutput)
    out = runnable.invoke("ignored prompt")
    assert isinstance(out, ReasoningOutput)
    assert 0.0 <= out.confidence <= 1.0
    # Demo scenarios are tuned to clear the high-confidence remediate threshold.
    assert out.confidence >= 0.7
    assert out.proposed_fix.namespace == "kubesentinel"
    assert out.proposed_fix.command_or_diff.strip()


def test_scripted_output_unknown_scenario_falls_back():
    out = scripted_output_for("DoesNotExist")
    assert isinstance(out, ReasoningOutput)
    assert out.confidence >= 0.7


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_scripted_retriever_returns_hits(scenario: str):
    retriever = ScriptedRetriever(scenario)
    hits = retriever.retrieve("any query", k=3)
    assert hits, "expected at least one canned runbook"
    assert all(0.0 <= h.similarity <= 1.0 for h in hits)
    # Sorted/curated so the top hit is the most relevant.
    assert hits[0].similarity == max(h.similarity for h in hits)


def test_scripted_retriever_respects_k():
    retriever = ScriptedRetriever("OOMKilled")
    assert len(retriever.retrieve("q", k=1)) == 1


def test_build_demo_components_is_simulated_offline():
    toolkit, llm, retriever, mode = build_demo_components("OOMKilled")
    assert mode == "simulated"
    assert isinstance(llm, ScriptedReasoningLLM)
    assert isinstance(retriever, ScriptedRetriever)
    assert current_mode() == "simulated"
