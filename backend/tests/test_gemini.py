import io
import json
import urllib.error

import pytest

from backend.demo import chips
from backend.app.agents import Agent
from backend.app.domain import Kind
from backend.app.negotiation import gemini


def reply(action, quantity=0, price=0, day=0):
    body = {
        "action": action,
        "quantity": quantity,
        "price": price,
        "day": day,
        "reason": "TERMS",
    }
    result = {"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]}
    return io.BytesIO(json.dumps(result).encode())


def live(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-for-unit-tests-only")


def test_model_decides_every_turn_without_policy_decisions(monkeypatch):
    live(monkeypatch)
    decisions = iter([reply("OFFER", 100, 5500, 1), reply("ACCEPT", 100, 5500, 1)])
    prompts = []

    def request(req, timeout):
        assert "test-key" not in req.full_url
        prompts.append(json.loads(req.data)["contents"][0]["parts"][0]["text"])
        return next(decisions)

    def no_policy(*args, **kwargs):
        raise AssertionError("policy decision called")

    monkeypatch.setattr(gemini.llm_client.urllib.request, "urlopen", request)
    monkeypatch.setattr(Agent, "respond", no_policy)
    monkeypatch.setattr(Agent, "propose", no_policy)
    thread = chips()
    agreement = thread.run(lambda _: True)
    assert agreement is not None
    assert [m.type for m in thread.history] == [Kind.OFFER, Kind.ACCEPT]
    assert thread.decision_sources == {1: "GEMINI", 2: "GEMINI"}
    assert len(prompts) == 2 and "public_history" in prompts[1]


def test_invalid_or_unavailable_model_never_falls_back(monkeypatch):
    live(monkeypatch)
    monkeypatch.setattr(
        gemini.llm_client.urllib.request,
        "urlopen",
        lambda *a, **k: reply("OFFER", 100, 999999, 1),
    )
    with pytest.raises(gemini.AgentUnavailable):
        chips().decide()

    def fail(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(gemini.llm_client.urllib.request, "urlopen", fail)
    with pytest.raises(gemini.AgentUnavailable):
        chips().decide()


def test_live_requires_key(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(gemini.AgentUnavailable, match="GEMINI_API_KEY"):
        chips().decide()


def test_placeholder_key_is_rejected_locally(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "myapi")
    with pytest.raises(gemini.llm_client.ProviderError, match="incomplete"):
        gemini.llm_client.validate_configuration()


def test_private_key_file_takes_precedence(monkeypatch, tmp_path):
    key_file = tmp_path / ".gemini-api-key"
    key_file.write_text("test-file-key-for-unit-tests-only\n", encoding="utf-8-sig")
    monkeypatch.setattr(gemini.llm_client, "KEY_FILE", key_file)
    monkeypatch.setenv("GEMINI_API_KEY", "old-environment-key-for-tests")
    assert gemini.llm_client.gemini_key() == "test-file-key-for-unit-tests-only"
    key_file.write_text("", encoding="utf-8")
    with pytest.raises(gemini.llm_client.ProviderError, match="full key"):
        gemini.llm_client.gemini_key()


def test_html_gateway_error_is_identified():
    import io

    error = urllib.error.HTTPError(
        "https://example.invalid",
        400,
        "Bad Request",
        {},
        io.BytesIO(b"<html>Bad Request</html>"),
    )
    assert "gateway" in str(gemini.llm_client.http_error(error))


def test_http_error_is_actionable_without_exposing_credentials(monkeypatch):
    live(monkeypatch)
    calls = []

    def fail(req, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 403, "secret details", {}, None)

    monkeypatch.setattr(gemini.llm_client.urllib.request, "urlopen", fail)
    with pytest.raises(gemini.AgentUnavailable, match="Gemini HTTP 403") as error:
        chips().decide()
    assert "secret details" not in str(error.value)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"error": {"message": "API key not valid. secret-key"}}, "API key rejected"),
        (
            {"error": {"message": "Invalid response_schema secret-key"}},
            "Structured request",
        ),
        ({"error": {"status": "FAILED_PRECONDITION"}}, "Project configuration"),
    ],
)
def test_bad_request_diagnostics_never_print_raw_response(payload, expected):
    import io

    error = urllib.error.HTTPError(
        "https://example.invalid",
        400,
        "Bad Request",
        {},
        io.BytesIO(json.dumps(payload).encode()),
    )
    message = str(gemini.llm_client.http_error(error))
    assert expected in message
    assert "secret-key" not in message


def test_live_counter_is_validated_and_can_be_accepted(monkeypatch):
    live(monkeypatch)
    decisions = iter(
        [
            reply("OFFER", 100, 5500, 1),
            reply("COUNTEROFFER", 100, 5400, 1),
            reply("ACCEPT", 100, 5400, 1),
        ]
    )
    monkeypatch.setattr(
        gemini.llm_client.urllib.request, "urlopen", lambda *a, **k: next(decisions)
    )
    thread = chips()
    agreement = thread.run(lambda _: True)
    assert agreement.terms.price == 5400
    assert [m.type for m in thread.history] == [Kind.OFFER, Kind.COUNTER, Kind.ACCEPT]
    assert set(thread.decision_sources.values()) == {"GEMINI"}
