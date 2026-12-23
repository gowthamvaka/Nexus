"""Keep automated tests offline unless a test explicitly enables live agents."""

import pytest

from backend.app.negotiation import llm_client


@pytest.fixture(autouse=True)
def offline_agents(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "policy")
    monkeypatch.setenv("NEXUS_GEMINI_RPM", "0")
    monkeypatch.setattr(llm_client, "KEY_FILE", tmp_path / "absent-key-file")
    monkeypatch.setattr(llm_client, "MAX_TRANSPORT_ATTEMPTS", 1)
