import io
import json

from backend.demo import chips
from backend.app.domain import Kind
from backend.app.negotiation import gemini


def test_gemini_selects_validated_action(monkeypatch):
    thread = chips()
    buyer = thread._agents[0]
    incoming = buyer.propose(None, None, 1, 6)
    baseline = buyer.respond(incoming, None, 1, 6)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("NEXUS_GEMINI_ENABLED", "true")

    def response(request, timeout):
        assert "test-key" not in request.full_url
        data = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps({"action": "COUNTER", "price": 5000})}
                        ]
                    }
                }
            ]
        }
        return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(gemini.urllib.request, "urlopen", response)
    (kind, terms), used = gemini.choose(buyer, incoming, None, 1, 6, baseline)
    assert used and kind == Kind.COUNTER
    assert buyer.evaluate(terms) is not None


def test_gemini_failure_falls_back(monkeypatch):
    thread = chips()
    agent = thread._agents[0]
    incoming = agent.propose(None, None, 1, 6)
    baseline = agent.respond(incoming, None, 1, 6)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("NEXUS_GEMINI_ENABLED", "true")

    def fail(*args, **kwargs):
        raise TimeoutError()

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fail)
    decision, used = gemini.choose(agent, incoming, None, 1, 6, baseline)
    assert decision == baseline and not used
