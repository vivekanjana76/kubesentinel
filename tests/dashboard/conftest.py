"""Shared fixtures for dashboard tests.

Every dashboard test runs in forced-simulated mode so the suite is fully
deterministic and offline regardless of what credentials sit in the developer's
``.env`` — no OpenRouter, Supabase, or cluster access is ever attempted.
"""

from __future__ import annotations

import pytest

from agent.settings import settings


@pytest.fixture(autouse=True)
def force_simulated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "dashboard_simulate", True, raising=False)
    monkeypatch.setattr(settings, "openrouter_api_key", "", raising=False)
