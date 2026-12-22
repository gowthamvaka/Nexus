"""Reference implementation for the standalone Role 1 demo and its tests.

The application uses simulation.planner.Planner and simulation.engine.rebuild.
Both use the allocation policy in replanning.__init__.
"""

from dataclasses import dataclass, replace
from typing import Callable
from ..agents import Agent
from ..domain import Agreement, Order, State, natural
from ..negotiation import Thread
from . import Action, Leg, Shock, allocate, impact


@dataclass(frozen=True)
class Revision:
    cause: str
    order: str
    previous: int
    proposed: int


@dataclass(frozen=True)
class Plan:
    actions: tuple[Action, ...]
    revisions: tuple[Revision, ...]
    unmet: int


def plan(
    shock: Shock,
    orders: list[Order],
    legs: list[Leg],
    committed: dict[str, int],
    frozen: dict[str, int],
    capacity: int,
) -> Plan:
    """Capacity includes frozen units. Orders and commitments are in finished units."""
    natural(capacity, *committed.values(), *frozen.values())
    actions = impact(shock, orders, legs)
    if (
        set(committed) != {o.id for o in orders}
        or not frozen.keys() <= committed.keys()
    ):
        raise ValueError("missing or unknown order")
    if sum(frozen.values()) > capacity:
        raise ValueError("capacity below frozen deliveries")
    open_orders = []
    targets = {}
    for o in orders:
        locked = frozen.get(o.id, 0)
        if not locked <= committed[o.id] <= o.quantity:
            raise ValueError("inconsistent commitments")
        demand = (
            shock.after
            if shock.kind == "demand" and shock.target == o.id
            else o.quantity
        )
        targets[o.id] = max(demand, locked)
        if demand > locked:
            open_orders.append(
                replace(
                    o,
                    quantity=demand - locked,
                    floor=max(0, min(o.floor, demand) - locked),
                )
            )
    if shock.kind in {"supply", "capacity"} and actions:
        quotas = allocate(open_orders, capacity - sum(frozen.values()))
        proposed = {k: frozen.get(k, 0) + quotas.get(k, 0) for k in committed}
    else:
        proposed = committed.copy()
        if shock.kind == "demand":
            k = shock.target
            extra = max(0, shock.after - shock.before)
            proposed[k] = min(
                targets[k],
                committed[k] + min(extra, max(0, capacity - sum(committed.values()))),
            )
            proposed[k] = max(proposed[k], frozen.get(k, 0))
            floor = min(targets[k], next(o.floor for o in orders if o.id == k))
            if proposed[k] < floor:
                proposed[k] = frozen.get(k, 0)
            if shock.after < shock.before:
                trim = committed[k] - proposed[k]
                actions = (
                    (Action(shock.event, "trim_undispatched", k, None, trim),)
                    if trim
                    else ()
                )
    if sum(proposed.values()) > capacity:
        raise ValueError("unresolved capacity conflict")
    affected = {a.order for a in actions}
    revisions = tuple(
        Revision(shock.event, k, committed[k], proposed[k])
        for k in sorted(committed)
        if k in affected or proposed[k] != committed[k]
    )
    return Plan(actions, revisions, sum(targets.values()) - sum(proposed.values()))


def amend(
    old: Agreement,
    revision: Revision,
    buyer: Agent,
    seller: Agent,
    version: int,
    reserve: Callable[[Agreement], bool],
) -> Thread:
    """Keep old commitment intact until Role 2 atomically swaps the bundle."""
    natural(revision.proposed, minimum=1)
    if (
        old.state != State.COMMITTED
        or version <= old.version
        or old.terms.quantity != revision.previous
    ):
        raise ValueError("stale agreement")
    q = revision.proposed

    def fixed(agent):
        p = agent.policy
        if not p.minimum <= q <= p.maximum:
            raise ValueError("quantity outside policy")
        return replace(agent, policy=replace(p, minimum=q, maximum=q))

    thread = Thread(
        f"{old.thread}/amend/{revision.cause}",
        buyer,
        fixed(seller),
        version,
        amendment=True,
        seller_first=True,
    )
    if not buyer.policy.minimum <= q <= buyer.policy.maximum:
        raise ValueError("quantity outside buyer policy")
    opening = replace(old.terms, quantity=q)
    if seller.evaluate(opening) is not None:
        thread.submit(replace(thread.decide(), terms=opening), 0, reserve)
    thread.run(reserve)
    return thread
