"""Pure planning over public offers and simulator-provided impact snapshots."""

from dataclasses import dataclass
from fractions import Fraction
from typing import Callable
from ..domain import Order, natural


def allocate(orders: list[Order], available: int) -> dict[str, int]:
    natural(available)
    ranked = sorted(orders, key=lambda o: (-o.priority, o.latest, o.id))
    result = {o.id: 0 for o in ranked}
    if len(result) != len(orders):
        raise ValueError("duplicate order")
    eligible = []
    for o in ranked:
        if available >= o.floor:
            result[o.id] = o.floor
            available -= o.floor
            eligible.append(o)
    while available:
        gaps = {
            o.id: o.quantity - result[o.id]
            for o in eligible
            if result[o.id] < o.quantity
        }
        if not gaps:
            break
        weights = {o.id: o.priority * gaps[o.id] for o in eligible if o.id in gaps}
        total = sum(weights.values())
        shares = {k: Fraction(available * w, total) for k, w in weights.items()}
        capped = [k for k in gaps if shares[k] >= gaps[k]]
        if capped:
            for k in capped:
                available -= gaps[k]
                result[k] += gaps[k]
            continue
        for k, share in shares.items():
            result[k] += int(share)
            available -= int(share)
        ties = sorted(
            (o for o in eligible if o.id in shares),
            key=lambda o: (-(shares[o.id] % 1), o.latest, o.id),
        )
        for o in ties[:available]:
            result[o.id] += 1
        break
    return result


@dataclass(frozen=True)
class Leg:
    id: str
    order: str
    resource: str
    units: int
    price: int
    dispatched: bool = False

    def __post_init__(self):
        natural(self.units, minimum=1)
        natural(self.price)


@dataclass(frozen=True)
class Shock:
    event: str
    kind: str
    target: str
    before: int
    after: int

    def __post_init__(self):
        natural(self.before, self.after)
        if (
            not self.event
            or not self.target
            or self.kind not in {"supply", "capacity", "cost", "demand"}
        ):
            raise ValueError("invalid shock")


@dataclass(frozen=True)
class Action:
    cause: str
    kind: str
    order: str
    leg: str | None
    units: int


def impact(shock: Shock, orders: list[Order], legs: list[Leg]) -> tuple[Action, ...]:
    lookup = {o.id: o for o in orders}
    if (
        len(lookup) != len(orders)
        or len({leg.id for leg in legs}) != len(legs)
        or any(leg.order not in lookup for leg in legs)
    ):
        raise ValueError("invalid snapshot")
    if shock.kind == "demand":
        if shock.target not in lookup or lookup[shock.target].quantity != shock.before:
            raise ValueError("stale demand")
        delta = shock.after - shock.before
        if not delta:
            return ()
        return (
            Action(
                shock.event,
                "source_extra" if delta > 0 else "trim_undispatched",
                shock.target,
                None,
                abs(delta),
            ),
        )
    affected = sorted(
        (leg for leg in legs if not leg.dispatched and leg.resource == shock.target),
        key=lambda leg: (
            lookup[leg.order].priority,
            -lookup[leg.order].latest,
            leg.order,
            leg.id,
        ),
    )
    if shock.after >= shock.before and shock.kind != "cost":
        return ()
    if shock.kind == "cost":
        return tuple(
            Action(shock.event, "request_amendment", leg.order, leg.id, leg.units)
            for leg in affected
            if shock.after > shock.before and leg.price < shock.after
        )
    excess = sum(leg.units for leg in affected) - shock.after
    actions = []
    for leg in affected:
        if excess <= 0:
            break
        units = min(leg.units, excess)
        actions.append(Action(shock.event, "release", leg.order, leg.id, units))
        excess -= units
    return tuple(actions)


RUNGS = ("alternate", "split", "later", "partial")


@dataclass(frozen=True)
class Recovery:
    order: str
    filled: int
    unmet: int
    attempts: tuple[str, ...]


def recover(order: Order, filled: int, attempt: Callable[[str, int], int]) -> Recovery:
    """Callback returns newly secured units after each bounded negotiation."""
    natural(filled)
    if filled > order.quantity:
        raise ValueError("overdelivery")
    attempts = []
    for rung in RUNGS:
        gap = order.quantity - filled
        if not gap:
            break
        attempts.append(rung)
        added = attempt(rung, gap)
        natural(added)
        if added > gap:
            raise ValueError("overdelivery")
        filled += added
    if filled < order.floor:
        filled = 0  # caller rolls back the tentative bundle
    return Recovery(order.id, filled, order.quantity - filled, tuple(attempts))
