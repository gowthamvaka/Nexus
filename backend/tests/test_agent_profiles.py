import io
import json

import pytest

from backend.app.agents import Logistics, Manufacturer, Policy, Retailer, Supplier
from backend.app.agent_profiles import PROFILES, profile_for
from backend.app.negotiation import gemini
from backend.app.domain import Kind


def test_all_seven_profiles_are_used_in_live_prompts(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-for-unit-tests-only")
    prompts = []

    def request(req, timeout):
        payload = json.loads(req.data)
        prompt = payload["contents"][0]["parts"][0]["text"]
        prompts.append(json.loads(prompt.split("\n", 1)[1]))
        prompts[-1]["system_prompt"] = payload["systemInstruction"]["parts"][0]["text"]
        result = {
            "action": "REJECT",
            "quantity": 0,
            "price": 0,
            "day": 0,
            "reason": "NO_DEAL",
        }
        return io.BytesIO(
            json.dumps(
                {"candidates": [{"content": {"parts": [{"text": json.dumps(result)}]}}]}
            ).encode()
        )

    monkeypatch.setattr(gemini.llm_client.urllib.request, "urlopen", request)
    classes = {
        "Supplier": Supplier,
        "Manufacturer": Manufacturer,
        "Logistics": Logistics,
        "Retailer": Retailer,
    }
    assert set(PROFILES) == {"S1", "S2", "M1", "L1", "L2", "R1", "R2"}
    for profile in PROFILES.values():
        buying = profile.role in ("Manufacturer", "Retailer")
        policy = Policy(
            buying,
            6000 if buying else 4800,
            4600 if buying else 6200,
            20,
            100,
            1,
            2,
            (0.6, 0.25, 0.15),
        )
        agent = classes[profile.role](profile.id, policy)
        assert gemini.choose(agent, None, None, 1, 6, ()) == (Kind.REJECT, None)
        assert prompts[-1]["agent_id"] == profile.id
        assert prompts[-1]["goal"] == profile.goal
        assert prompts[-1]["instructions"] == profile.instructions
        assert f"You are {profile.id}," in prompts[-1]["system_prompt"]
        assert profile.instructions in prompts[-1]["system_prompt"]
        assert "private_constraints" in prompts[-1]
    assert len(prompts) == 7


def test_profile_rejects_wrong_role():
    with pytest.raises(ValueError):
        profile_for("S1", "Retailer")
