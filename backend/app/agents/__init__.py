"""Policies receive only their own limits and the public terms."""

from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Optional

from ..domain import (
    Terms,
    Kind,
    Bucket,
    Order,
    natural,
    quote_minor_units,
    markup_minor_units,
)


@dataclass(frozen=True, repr=False)
class Policy:
    buying: bool
    limit: int
    target: int
    minimum: int
    maximum: int
    earliest: int
    latest: int
    weights: tuple[float, float, float]
    beta: float = 1
    minimum_utility: float = 0.3
    prefer_later: bool = False

    def __post_init__(self):
        natural(self.limit, self.target, self.earliest, self.latest)
        if type(self.buying) is not bool or type(self.prefer_later) is not bool:
            raise ValueError("expected boolean policy flags")
        object.__setattr__(self, "weights", tuple(self.weights))
        natural(self.minimum, self.maximum, minimum=1)
        if self.minimum > self.maximum or self.latest < self.earliest:
            raise ValueError("empty feasible range")
        if (self.limit - self.target) * (1 if self.buying else -1) < 0:
            raise ValueError("inverted price range")
        if (
            len(self.weights) != 3
            or self.weights[0] <= 0
            or any(not isfinite(w) or w < 0 for w in self.weights)
            or abs(sum(self.weights) - 1) > 1e-10
            or not isfinite(self.beta)
            or self.beta <= 0
            or not 0 <= self.minimum_utility <= 1
        ):
            raise ValueError("invalid policy")

    def aspiration(self, turn: int, turns: int):
        if not 1 <= turn <= turns or turns < 2:
            raise ValueError("invalid turn")
        return 1 - (1 - self.minimum_utility) * ((turn - 1) / (turns - 1)) ** (
            1 / self.beta
        )


def score(value, worst, best):
    return 1 if best == worst else max(0, min(1, (value - worst) / (best - worst)))


@dataclass(frozen=True)
class Agent:
    id: str
    policy: Policy = field(repr=False)
    budget: Optional[int] = field(default=None, repr=False)

    def __post_init__(self):
        if not self.id or self.id == "SYSTEM":
            raise ValueError("invalid agent")
        if self.budget is not None:
            natural(self.budget)
            if not self.policy.buying:
                raise ValueError("only buyers have purchasing budgets")

    def perceive(self, bucket: Bucket):
        return replace(
            self,
            policy=replace(
                self.policy, maximum=min(bucket.available, self.policy.maximum)
            ),
        )

    def update_state(self, committed: Terms):
        if self.evaluate(committed) is None:
            raise ValueError("invalid commitment")
        if self.budget is None:
            return self
        return replace(self, budget=self.budget - committed.quantity * committed.price)

    def evaluate(self, terms: Terms):
        p = self.policy
        q, price, day = terms.quantity, terms.price, terms.day
        if not (p.minimum <= q <= p.maximum and p.earliest <= day <= p.latest):
            return None
        if price > p.limit if p.buying else price < p.limit:
            return None
        if self.budget is not None and q * price > self.budget:
            return None
        return self._nonprice(q, day) + p.weights[0] * score(price, p.limit, p.target)

    def constraint_reason(self, terms):
        """Return a reason code without disclosing private limits or balances."""
        if terms is None:
            return "NO_FEASIBLE_TERMS"
        p = self.policy
        if not p.minimum <= terms.quantity <= p.maximum:
            return "QUANTITY_RANGE"
        if not p.earliest <= terms.day <= p.latest:
            return "DELIVERY_WINDOW"
        if terms.price > p.limit if p.buying else terms.price < p.limit:
            return "PRICE_LIMIT"
        if self.budget is not None and terms.quantity * terms.price > self.budget:
            return "BUDGET_LIMIT"
        return "TERMS_FEASIBLE"

    def _nonprice(self, q, day):
        p = self.policy
        worst, best = (
            (p.earliest, p.latest) if p.prefer_later else (p.latest, p.earliest)
        )
        return p.weights[1] * score(q, p.minimum, p.maximum) + p.weights[2] * score(
            day, worst, best
        )

    def propose(self, incoming, previous, turn, turns):
        p = self.policy
        day = p.latest if p.prefer_later else p.earliest
        q = p.maximum
        if incoming:
            q = max(p.minimum, min(q, incoming.quantity))
            day = max(p.earliest, min(p.latest, incoming.day))
        required = (p.aspiration(turn, turns) - self._nonprice(q, day)) / p.weights[0]
        raw = p.limit + (p.target - p.limit) * max(0, min(1, required))
        price = quote_minor_units(raw, p.buying)
        if self.budget is not None:
            price = min(price, self.budget // q)
        if previous:
            price = (max if p.buying else min)(price, previous.price)
        candidate = Terms(q, price, day)
        return candidate if self.evaluate(candidate) is not None else None

    def respond(self, incoming, previous, turn, turns):
        counter = self.propose(incoming, previous, turn, turns)
        threshold = self.policy.aspiration(turn, turns)
        if counter:
            threshold = min(threshold, self.evaluate(counter))
        if incoming:
            utility = self.evaluate(incoming)
            if utility is not None and utility + 1e-12 >= threshold:
                return Kind.ACCEPT, incoming
        if not counter:
            return Kind.REJECT, None
        return (Kind.COUNTER if incoming else Kind.OFFER), counter


class Supplier(Agent):
    def __post_init__(self):
        super().__post_init__()
        if self.policy.buying:
            raise ValueError("supplier sells only")

    def quote(self, stock: Bucket, arrival: int):
        natural(arrival)
        return self.perceive(stock).after(arrival)

    def after(self, day):
        return replace(
            self, policy=replace(self.policy, earliest=max(day, self.policy.earliest))
        )


class Logistics(Supplier):
    def shipment(self, daily: Bucket, dispatch: int, transit: int):
        natural(dispatch, transit)
        return self.quote(daily, dispatch + transit)


class Manufacturer(Agent):
    def sale(self, landed_cost: int, available: int):
        natural(landed_cost, available)
        if self.policy.buying:
            raise ValueError("requires selling policy")
        limit = max(self.policy.limit, markup_minor_units(landed_cost, 105))
        return replace(
            self,
            policy=replace(
                self.policy,
                limit=limit,
                target=max(limit, self.policy.target),
                maximum=min(available, self.policy.maximum),
            ),
        )


class Retailer(Agent):
    def __post_init__(self):
        super().__post_init__()
        if not self.policy.buying:
            raise ValueError("retailer buys only")

    def demand(self, order: Order):
        if order.retailer != self.id:
            raise ValueError("wrong retailer")
        p = self.policy
        return replace(
            self,
            policy=replace(
                p,
                minimum=max(order.floor, p.minimum),
                maximum=min(order.quantity, p.maximum),
                earliest=max(p.earliest, order.earliest),
                latest=min(p.latest, order.latest),
            ),
        )
