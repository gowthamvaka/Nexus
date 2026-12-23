"""Opt-in smoke test that makes real, potentially billable Gemini calls."""

import os
import secrets
from pathlib import Path

import pytest

from backend.app.negotiation import llm_client


@pytest.mark.skipif(
    os.getenv("NEXUS_RUN_GEMINI_SMOKE") != "1",
    reason="requires explicit live API opt-in",
)
def test_live_gemini_database_negotiation(service, monkeypatch):
    monkeypatch.setattr(
        llm_client, "KEY_FILE", Path(__file__).resolve().parents[2] / ".gemini-api-key"
    )
    monkeypatch.setenv("NEXUS_GEMINI_RPM", "10")
    monkeypatch.setattr(llm_client, "MAX_TRANSPORT_ATTEMPTS", 3)
    urlopen = llm_client.urllib.request.urlopen
    transport_calls = 0

    def budgeted_urlopen(*args, **kwargs):
        nonlocal transport_calls
        transport_calls += 1
        if transport_calls > 72:
            raise llm_client.ProviderError("Live transport request budget exhausted.")
        return urlopen(*args, **kwargs)

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", budgeted_urlopen)
    request_content = llm_client.request_content
    calls = 0

    def budgeted_request(payload):
        nonlocal calls
        calls += 1
        if calls > 48:
            raise llm_client.ProviderError("Live smoke request budget exhausted.")
        print(f"Live Gemini smoke request {calls}/48", flush=True)
        return request_content(payload)

    monkeypatch.setattr(llm_client, "request_content", budgeted_request)
    generate = llm_client.generate

    def traced_generate(system, prompt, schema, context, correction=""):
        result = generate(system, prompt, schema, context, correction)
        action = result.get("action", "RANK")
        if action not in {
            "REQUEST",
            "OFFER",
            "COUNTEROFFER",
            "ACCEPT",
            "REJECT",
            "WITHDRAW",
            "RANK",
        }:
            action = "INVALID"
        print(f"Agent {context.get('agent_id', '?')} returned {action}", flush=True)
        return result

    monkeypatch.setattr(llm_client, "generate", traced_generate)
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "gemini")
    scenario = service.post(
        "/api/v1/scenarios",
        json=dict(
            name=secrets.token_hex(8),
            s1=2,
            s2=0,
            casings=1,
            factory=1,
            road=1,
            express=0,
            r1=1,
            r2=0,
        ),
    )
    assert scenario.status_code == 201, scenario.text
    run = service.post("/api/v1/runs", json={"scenario_id": scenario.json()["id"]})
    assert run.status_code == 201, run.text
    path = "/api/v1/runs/" + run.json()["id"]
    started = service.post(path + "/start")
    assert started.status_code == 200, started.text
    threads = service.get(path + "/negotiations").json()
    assert any(thread["status"] == "AGREED" for thread in threads), threads
    decisions = [
        m["decision"]
        for thread in threads
        for m in service.get(
            "/api/v1/negotiations/" + thread["id"] + "/messages"
        ).json()
        if m["sender"] != "SYSTEM"
    ]
    assert decisions
    assert all(
        d["source"] == "GEMINI" and d["validation"] == "VALID" for d in decisions
    )
