"""Optional Gemini negotiation decisions with deterministic safety checks."""

from dataclasses import replace
import json
import logging
import os
import urllib.request

from ..domain import Kind

log = logging.getLogger(__name__)

GOALS = {
    "Supplier": "Earn a viable margin while selling available material.",
    "Manufacturer": "Procure or sell controllers while preserving margin and capacity.",
    "Logistics": "Sell available transport capacity at a viable price.",
    "Retailer": "Fulfil demand within budget and delivery windows.",
}


def choose(agent, incoming, previous, turn, turns, baseline):
    key = os.getenv("GEMINI_API_KEY", "")
    if (
        not key
        or os.getenv("NEXUS_GEMINI_ENABLED", "").lower() != "true"
        or incoming is None
    ):
        return baseline, False
    counter = agent.propose(incoming, previous, turn, turns)
    if counter is None:
        return baseline, False
    p = agent.policy

    def describe(t):
        return (
            None if t is None else dict(price=t.price, quantity=t.quantity, day=t.day)
        )

    payload = dict(
        role=type(agent).__name__,
        agent=agent.id,
        buying=p.buying,
        goal=GOALS.get(type(agent).__name__, "Negotiate feasible terms."),
        private_policy=dict(
            price_limit=p.limit,
            target=p.target,
            quantity_min=p.minimum,
            quantity_max=p.maximum,
            earliest=p.earliest,
            latest=p.latest,
            weights=p.weights,
            budget=agent.budget,
        ),
        incoming=describe(incoming),
        suggested_counter=describe(counter),
        previous_offer=describe(previous),
        turn=turn,
        max_turns=turns,
        acceptance_allowed=baseline[0] == Kind.ACCEPT,
    )
    prompt = (
        "Act as this supply-chain agent. Decide whether to accept the incoming "
        "offer when acceptance_allowed is true, or counter with your own integer "
        "unit price in minor units. For a counter keep the suggested quantity "
        "and day. Respect price limits, budget and monotonic concessions relative "
        "to your previous offer. Balance your goal and private preferences. "
        "Return JSON with action ACCEPT or COUNTER and integer price. "
        "For ACCEPT use the incoming price.\n" + json.dumps(payload)
    )
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
    if not model.replace("-", "").replace(".", "").isalnum():
        return baseline, False
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "action": {"type": "STRING", "enum": ["ACCEPT", "COUNTER"]},
                        "price": {"type": "INTEGER"},
                    },
                    "required": ["action", "price"],
                },
            },
        }
    ).encode()
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        decision = json.loads(result["candidates"][0]["content"]["parts"][-1]["text"])
        price = decision["price"]
        if type(price) is not int or price < 0:
            raise ValueError("invalid price")
        if decision["action"] == "ACCEPT":
            if baseline[0] != Kind.ACCEPT or price != incoming.price:
                raise ValueError("acceptance not authorized")
            answer = baseline
        elif decision["action"] == "COUNTER":
            offer = replace(counter, price=price)
            if agent.evaluate(offer) is None:
                raise ValueError("infeasible offer")
            if previous and (price - previous.price) * (-1 if p.buying else 1) > 0:
                raise ValueError("backward concession")
            answer = (Kind.COUNTER, offer)
        else:
            raise ValueError("invalid action")
        log.info("Gemini decision agent=%s action=%s", agent.id, decision["action"])
        return answer, True
    except Exception:
        log.warning("Gemini unavailable or invalid response; using policy")
        return baseline, False
