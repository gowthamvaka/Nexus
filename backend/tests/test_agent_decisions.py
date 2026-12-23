import json
from collections import Counter

import pytest

from backend.demo import chips
from backend.app.domain import Kind
from backend.app.negotiation import gemini
from backend.app.schemas import Scenario
from backend.app.simulation.planner import Planner, limits


def test_request_counter_withdraw_and_evidence(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    actions = iter(
        [
            dict(action="REQUEST", quantity=100, price=5500, day=1, reason="TERMS"),
            dict(
                action="COUNTEROFFER", quantity=100, price=5700, day=1, reason="PRICE"
            ),
            dict(
                action="COUNTEROFFER", quantity=100, price=5600, day=1, reason="PRICE"
            ),
            dict(action="WITHDRAW", quantity=0, price=0, day=0, reason="WITHDRAW"),
        ]
    )
    contexts = []

    def generate(system, prompt, schema, context, correction=""):
        contexts.append(context)
        return next(actions)

    monkeypatch.setattr(gemini.llm_client, "generate", generate)
    thread = chips()
    thread.run(lambda _: True)
    assert [m.type for m in thread.history] == [
        Kind.REQUEST,
        Kind.COUNTER,
        Kind.COUNTER,
        Kind.WITHDRAW,
    ]
    assert contexts[1]["initial_request"]["quantity"] == 100
    assert contexts[2]["incoming"]["price"] == 5700
    assert all(d["source"] == "MOCK" for d in thread.decision_evidence.values())
    assert thread.status == "WITHDRAWN"


def test_retry_invalid_without_policy_fallback(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    calls = []

    def generate(*args, **kwargs):
        calls.append(kwargs.get("correction"))
        return dict(action="OFFER", quantity=100, price=999999, day=1, reason="PRICE")

    monkeypatch.setattr(gemini.llm_client, "generate", generate)
    with pytest.raises(gemini.AgentUnavailable):
        chips().decide()
    assert len(calls) == 2 and calls[1]


def test_disruption_and_private_memory_are_scoped_to_actor(monkeypatch):
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    seen = []

    def generate(system, prompt, schema, context, correction=""):
        seen.append(json.loads(prompt.split("\n", 1)[1]))
        return dict(action="REJECT", quantity=0, price=0, day=0, reason="NO_DEAL")

    monkeypatch.setattr(gemini.llm_client, "generate", generate)
    agent = chips()._agents[0]
    evidence = {}
    gemini.choose(
        agent,
        None,
        None,
        1,
        6,
        (),
        context_extra={
            "disruptions": [{"type": "SUPPLY_CUT", "target": "S1"}],
            "private_memory": [{"subject": "S1"}],
        },
        evidence=evidence,
    )
    assert seen[0]["situation"]["disruptions"][0]["type"] == "SUPPLY_CUT"
    assert evidence["context"]["disruption_types"] == ["SUPPLY_CUT"]
    assert "private_memory" not in json.dumps(evidence)


def test_partial_supplier_offer_replans_resources(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    original = gemini.llm_client.generate
    routing_contexts = []

    def generate(system, prompt, schema, context, correction=""):
        if "suppliers" in schema["properties"]:
            routing_contexts.append(context)
        if (
            context.get("agent_id") == "S1"
            and context.get("incoming")
            and context["private_constraints"]["quantity_max"] > 80
        ):
            p = context["private_constraints"]
            return dict(
                action="COUNTEROFFER",
                quantity=p["quantity_max"] // 2,
                price=p["price_limit"],
                day=p["earliest"],
                reason="QUANTITY",
            )
        return original(system, prompt, schema, context, correction)

    monkeypatch.setattr(gemini.llm_client, "generate", generate)
    c = Scenario()
    planner = Planner(c, 1, 0, limits(c), Counter(), {})
    planner.build()
    assert planner.resource_caps.get("S1", c.s1) < c.s1
    assert planner.routing_decisions[0]["source"] == "MOCK"
    assert len(routing_contexts) >= 2
    assert routing_contexts[1]["negotiated_resource_caps"]["S1"] < c.s1
    assert any(
        n["subject"] == "S1" and n["messages"]
        for n in routing_contexts[1]["prior_negotiations"]
    )


def test_later_supplier_delivery_replans_production(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_MODE", "live")
    monkeypatch.setenv("NEXUS_LLM_PROVIDER", "mock")
    original = gemini.llm_client.generate
    arrivals = []

    def generate(system, prompt, schema, context, correction=""):
        if "suppliers" in schema["properties"]:
            arrivals.append(context["supplier_arrival_days"].copy())
        result = original(system, prompt, schema, context, correction)
        if (
            context.get("agent_id") == "S1"
            and context.get("incoming")
            and context["incoming"]["day"] == 1
        ):
            result = dict(action="COUNTEROFFER", **context["incoming"], reason="TIMING")
            result["day"] = 2
        return result

    monkeypatch.setattr(gemini.llm_client, "generate", generate)
    c = Scenario()
    planner = Planner(c, 1, 0, limits(c), Counter(), {}).build()
    assert arrivals[0]["S1"] == 1
    assert any(a["S1"] == 2 for a in arrivals[1:])
    assert any(lot.supplier == "S1" for lot in planner.lots)
    assert all(lot.day >= 2 for lot in planner.lots if lot.supplier == "S1")
