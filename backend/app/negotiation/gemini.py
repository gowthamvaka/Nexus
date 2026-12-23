"""Prompt-driven decisions and independent protocol validation."""

import json
import logging
import os
import re
from dataclasses import asdict

from ..agent_profiles import profile_for
from ..domain import Kind, Terms
from . import llm_client

log = logging.getLogger(__name__)
PROMPT_VERSION = "nexus-negotiation-v2"

# The model selects a public explanation category. Fixed wording prevents
# private limits or other confidential prompt contents appearing in the UI.
REASONS = {
    "PRICE": "The proposed price needs adjustment.",
    "QUANTITY": "The proposed quantity needs adjustment.",
    "TIMING": "Delivery timing needs adjustment.",
    "CAPACITY": "Resource availability affects these terms.",
    "ALTERNATIVE": "An alternative may better meet the current objective.",
    "TERMS": "The terms support the agent's current objective.",
    "NO_DEAL": "The agent found no acceptable terms for this turn.",
    "WITHDRAW": "The agent chose to leave this negotiation.",
}

PUBLIC_WORDS = frozenset(
    """
the a an this that these those is are was were be been can could would should
needs need meets meet supports support offers offer proposed proposal terms
price quantity quantities delivery timing schedule availability resources
acceptable acceptance adjustment adjust adjusted revised revision counter
current alternative alternatives order requests request requested fits fit
does do not too high low better more less agrees accepted decline declined
reject rejected withdraw withdrawn continue proceed with and or for to of in
on at it its our their both parties negotiation
""".split()
)


def public_explanation(decision):
    """Allow public offer language only. Never publish raw private model text."""
    text = decision.get("explanation", "")
    if isinstance(text, str) and 0 < len(text) <= 160:
        words = re.findall(r"[A-Za-z]+", text)
        if (
            words
            and all(word.lower() in PUBLIC_WORDS for word in words)
            and re.fullmatch(r"[A-Za-z ,.'-]+", text)
        ):
            return text.strip(), "MODEL_PUBLIC"
    return REASONS[decision["reason"]], "MODEL_CATEGORY"


class AgentUnavailable(Exception):
    """A live agent could not produce a valid decision."""


def mode():
    value = os.getenv("NEXUS_AGENT_MODE", "live").lower()
    if value not in ("live", "policy"):
        raise AgentUnavailable("Invalid NEXUS_AGENT_MODE")
    return value


def describe(terms):
    if terms is None:
        return None
    return dict(quantity=terms.quantity, price=terms.price, day=terms.day)


def route_preferences(context):
    """Let M1 rank public sourcing alternatives before physical scheduling."""
    try:
        llm_client.validate_configuration()
    except llm_client.ProviderError as exc:
        raise AgentUnavailable(str(exc)) from None
    profile = profile_for("M1", "Manufacturer")
    schema = {
        "type": "OBJECT",
        "properties": {
            "suppliers": {"type": "ARRAY", "items": {"type": "STRING"}},
            "carriers": {"type": "ARRAY", "items": {"type": "STRING"}},
            "orders": {"type": "ARRAY", "items": {"type": "STRING"}},
            "reason": {"type": "STRING", "enum": list(REASONS)},
            "explanation": {"type": "STRING"},
        },
        "required": ["suppliers", "carriers", "orders", "reason", "explanation"],
    }
    prompt = (
        "Rank all supplier, carrier and customer order alternatives in preference "
        "order for the current production plan. Balance cost, timing, disruption "
        "risk, customer priority and delivery needs. Include every option exactly "
        "once in each list. Reconsider your rankings after failed or partial "
        "negotiations using the recorded offers, exclusions and revised caps. "
        "Excluded resources cannot be scheduled. "
        "Choose a public reason category and a short public explanation using "
        "only offer language without numbers or private limits.\n" + json.dumps(context)
    )
    for attempt in range(2):
        try:
            result = llm_client.generate(
                profile.system_prompt(),
                prompt,
                schema,
                context,
                correction="" if not attempt else "\nReturn complete, valid rankings.",
            )
            suppliers, carriers, orders = (
                result["suppliers"],
                result["carriers"],
                result["orders"],
            )
            if (
                sorted(suppliers) != sorted(context["supplier_options"])
                or sorted(carriers) != sorted(context["carrier_options"])
                or sorted(orders) != sorted(context["order_options"])
                or result["reason"] not in REASONS
            ):
                raise ValueError("invalid ranking")
            explanation, explanation_source = public_explanation(result)
            return dict(
                suppliers=suppliers,
                carriers=carriers,
                orders=orders,
                source=llm_client.provider_name().upper(),
                provider=llm_client.provider_name(),
                model=llm_client.model_name(),
                prompt_version=PROMPT_VERSION,
                explanation=explanation,
                explanation_source=explanation_source,
                validation="VALID",
                fallback=False,
                attempts=attempt + 1,
            )
        except llm_client.ProviderError as exc:
            raise AgentUnavailable(str(exc)) from None
        except Exception as exc:
            log.warning(
                "Manufacturer routing attempt %s failed (%s)",
                attempt + 1,
                type(exc).__name__,
            )
    raise AgentUnavailable("Live routing unavailable or invalid; retry")


def choose(
    agent,
    incoming,
    previous,
    turn,
    turns,
    history,
    request=None,
    schedule=(),
    required_quantity=None,
    required_day=None,
    *,
    context_extra=None,
    evidence=None,
):
    try:
        llm_client.validate_configuration()
    except llm_client.ProviderError as exc:
        raise AgentUnavailable(str(exc)) from None
    try:
        profile = profile_for(agent.id, type(agent).__name__)
    except ValueError:
        raise AgentUnavailable("Unknown agent identity or mismatched role") from None
    p = agent.policy
    allowed_actions = ["REJECT", "WITHDRAW"]
    if incoming is None:
        allowed_actions.append("OFFER")
        if p.buying and not history:
            allowed_actions.append("REQUEST")
    else:
        allowed_actions.append("COUNTEROFFER")
        if (
            agent.evaluate(incoming) is not None
            and (required_quantity is None or incoming.quantity == required_quantity)
            and (required_day is None or incoming.day == required_day)
            and (
                not schedule
                or (
                    incoming.quantity == sum(s.quantity for s in schedule)
                    and incoming.day == schedule[0].dispatch_day
                )
            )
        ):
            allowed_actions.append("ACCEPT")
    context = dict(
        role=profile.role,
        agent_id=profile.id,
        goal=profile.goal,
        instructions=profile.instructions,
        side="buyer" if p.buying else "seller",
        allowed_actions=allowed_actions,
        private_constraints=dict(
            price_limit=p.limit,
            target_price=p.target,
            quantity_min=p.minimum,
            quantity_max=p.maximum,
            earliest=p.earliest,
            latest=p.latest,
            utility_weights=p.weights,
            budget=agent.budget,
        ),
        incoming=describe(incoming),
        own_previous_offer=describe(previous),
        initial_request=describe(request),
        fixed_dispatch_schedule=[asdict(slot) for slot in schedule],
        required_quantity=required_quantity,
        required_day=required_day,
        public_history=[
            dict(sender=m.sender, action=m.type.value, terms=describe(m.terms))
            for m in history
        ],
        turn=turn,
        turn_limit=turns,
        remaining_rounds=max(0, turns - turn),
        situation=context_extra or {},
    )
    prompt = (
        "Make your own decision using the current situation, your goal and the "
        "actual offers in the conversation. REQUEST is an opening buyer request. "
        "OFFER opens a sale, COUNTEROFFER revises an offer, ACCEPT copies the "
        "incoming terms exactly, REJECT declines, and WITHDRAW exits. Choose "
        "quantity, integer unit price in minor currency units, and day for terms. "
        "For REJECT or WITHDRAW use zero for numeric fields. Respect private "
        "limits, budget, delivery windows and monotonic concessions. A buyer "
        "cannot lower its own previous price; a seller cannot raise it. "
        "Seek a timely agreement. If the incoming terms meet your objectives, "
        "accept promptly. When countering, consider a meaningful concession "
        "toward mutually acceptable terms. "
        "Fixed dispatch schedules require their total quantity and first dispatch day. "
        "Use required_quantity and required_day when provided. Select a public "
        "reason category that explains the decision without revealing private "
        "limits. Include a short public explanation using only public offer "
        "language without numbers or private strategy. Return the requested JSON.\n"
        + json.dumps(context)
    )
    schema = {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": allowed_actions,
            },
            "quantity": {"type": "INTEGER"},
            "price": {"type": "INTEGER"},
            "day": {"type": "INTEGER"},
            "reason": {"type": "STRING", "enum": list(REASONS)},
            "explanation": {"type": "STRING"},
        },
        "required": ["action", "quantity", "price", "day", "reason", "explanation"],
    }
    correction = ""
    for attempt in range(2):
        try:
            decision = llm_client.generate(
                profile.system_prompt(),
                prompt,
                schema,
                context,
                correction=correction,
            )
            action = decision["action"]
            if action not in allowed_actions:
                raise ValueError("invalid action")
            reason = decision["reason"]
            if reason not in REASONS:
                raise ValueError("invalid public reason")
            if action in ("REJECT", "WITHDRAW"):
                kind, terms = (
                    (Kind.REJECT if action == "REJECT" else Kind.WITHDRAW),
                    None,
                )
            else:
                values = [decision[k] for k in ("quantity", "price", "day")]
                if any(type(v) is not int for v in values):
                    raise ValueError("invalid terms")
                terms = Terms(*values)
                if (
                    required_quantity is not None
                    and terms.quantity != required_quantity
                ):
                    raise ValueError("incorrect quantity")
                if required_day is not None and terms.day != required_day:
                    raise ValueError("incorrect day")
                if schedule and (
                    terms.quantity != sum(s.quantity for s in schedule)
                    or terms.day != schedule[0].dispatch_day
                ):
                    raise ValueError("invalid dispatch terms")
                if agent.evaluate(terms) is None:
                    raise ValueError("infeasible terms")
                if action == "ACCEPT":
                    if incoming is None or describe(incoming) != describe(terms):
                        raise ValueError("invalid acceptance")
                    kind, terms = Kind.ACCEPT, incoming
                else:
                    if action == "REQUEST" and p.buying and not history:
                        kind = Kind.REQUEST
                    elif action == "OFFER" and incoming is None:
                        kind = Kind.OFFER
                    elif action in ("COUNTEROFFER", "COUNTER") and incoming is not None:
                        kind = Kind.COUNTER
                    else:
                        raise ValueError("invalid action")
                    if (
                        previous
                        and (terms.price - previous.price) * (1 if p.buying else -1) < 0
                    ):
                        raise ValueError("backward concession")
            if evidence is not None:
                explanation, explanation_source = public_explanation(decision)
                evidence.update(
                    source=llm_client.provider_name().upper(),
                    provider=llm_client.provider_name(),
                    model=llm_client.model_name(),
                    prompt_version=PROMPT_VERSION,
                    explanation=explanation,
                    reason=reason,
                    round=turn,
                    validation="VALID",
                    fallback=False,
                    attempts=attempt + 1,
                    context=dict(
                        explanation_source=explanation_source,
                        history_messages=len(history),
                        remaining_rounds=max(0, turns - turn),
                        disruption_types=[
                            x["type"]
                            for x in (context_extra or {}).get("disruptions", [])
                        ],
                    ),
                )
            return kind, terms
        except llm_client.ProviderError as exc:
            raise AgentUnavailable(str(exc)) from None
        except Exception as exc:
            feedback = {
                "incorrect quantity": "Use the required quantity exactly.",
                "incorrect day": "Use the required delivery day exactly.",
                "invalid dispatch terms": "Use the fixed dispatch schedule total and first day.",
                "infeasible terms": "Check your private quantity, price, budget and delivery limits.",
                "invalid acceptance": "ACCEPT must copy the incoming quantity, price and day exactly.",
                "invalid action": "Use REQUEST or OFFER to open, COUNTEROFFER to revise an incoming offer.",
                "backward concession": "Keep your price concession monotonic.",
                "invalid terms": "Return integer quantity, price and day.",
            }.get(
                str(exc),
                "Return a valid action with integer terms matching your constraints.",
            )
            correction = "\nYour previous response failed validation. " + feedback
            log.warning(
                "Agent %s decision attempt %s failed (%s). %s",
                agent.id,
                attempt + 1,
                type(exc).__name__,
                feedback,
            )
    raise AgentUnavailable(
        "Live agent unavailable or returned invalid terms; retry"
    ) from None
