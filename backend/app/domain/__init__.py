"""Immutable, integer-day, minor-unit contracts shared with the simulator."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN
from enum import Enum
from typing import Optional

MONEY_RULE_VERSION = 1


def quote_minor_units(raw: float, buying: bool) -> int:
    """Round a quote in minor units toward the buyer's or seller's limit."""
    amount = Decimal(str(raw)).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
    return int(
        amount.to_integral_value(rounding=ROUND_FLOOR if buying else ROUND_CEILING)
    )


def markup_minor_units(cost: int, percent: int) -> int:
    """Apply a whole-percent markup, rounding the minimum price upward."""
    natural(cost, percent)
    return (cost * percent + 99) // 100


def natural(*values: int, minimum: int = 0):
    if any(type(v) is not int or v < minimum for v in values):
        raise ValueError(f"expected integers >= {minimum}")


@dataclass(frozen=True)
class Terms:
    quantity: int
    price: int
    day: int

    def __post_init__(self):
        natural(self.quantity, minimum=1)
        natural(self.price, self.day)


@dataclass(frozen=True)
class Dispatch:
    dispatch_day: int
    arrive_day: int
    quantity: int

    def __post_init__(self):
        natural(self.dispatch_day, self.arrive_day, self.quantity, minimum=1)
        if self.arrive_day <= self.dispatch_day:
            raise ValueError("arrival must follow dispatch")


@dataclass(frozen=True)
class TransportTerms(Terms):
    """The price applies to the entire schedule. Day denotes the first dispatch."""

    schedule: tuple[Dispatch, ...]

    def __post_init__(self):
        super().__post_init__()
        days = [slot.dispatch_day for slot in self.schedule]
        if (
            not days
            or days != sorted(set(days))
            or days[0] != self.day
            or sum(slot.quantity for slot in self.schedule) != self.quantity
        ):
            raise ValueError("inconsistent transport schedule")


@dataclass(frozen=True)
class Order:
    id: str
    retailer: str
    quantity: int
    floor: int
    priority: int
    preferred: int
    latest: int
    earliest: Optional[int] = None

    def __post_init__(self):
        natural(self.quantity, self.priority, minimum=1)
        natural(self.floor, self.preferred, self.latest)
        earliest = self.preferred if self.earliest is None else self.earliest
        object.__setattr__(self, "earliest", earliest)
        natural(earliest)
        if (
            not self.id
            or not self.retailer
            or self.floor > self.quantity
            or self.latest < self.preferred
            or earliest > self.preferred
        ):
            raise ValueError("invalid order")

    def accepts_arrival(self, day: int) -> bool:
        """Apply the inclusive receiving window to every lot, including split orders."""
        assert self.earliest is not None
        return self.earliest <= day <= self.latest


@dataclass(frozen=True)
class Product:
    sku: str
    bom: tuple[tuple[str, int], ...]

    def __post_init__(self):
        if not self.sku or len(dict(self.bom)) != len(self.bom):
            raise ValueError("invalid product")
        for part, units in self.bom:
            natural(units, minimum=1)
            if not part or part == self.sku:
                raise ValueError("invalid component")

    def capacity(self, stock: dict[str, int], factory: int) -> int:
        natural(factory, *stock.values())
        return min([factory] + [stock.get(k, 0) // n for k, n in self.bom])


CHIPS_PER_CONTROLLER = 2
CASINGS_PER_CONTROLLER = 1
CONTROLLER = Product(
    "CONTROLLER",
    (
        ("CHIP", CHIPS_PER_CONTROLLER),
        ("CASING", CASINGS_PER_CONTROLLER),
    ),
)


@dataclass(frozen=True)
class Bucket:
    capacity: int
    held: int = 0
    committed: int = 0

    def __post_init__(self):
        natural(self.capacity, self.held, self.committed)
        if self.available < 0:
            raise ValueError("overallocated")

    @property
    def available(self):
        return self.capacity - self.held - self.committed


class Kind(str, Enum):
    REQUEST = "REQUEST"
    OFFER = "OFFER"
    COUNTER = "COUNTEROFFER"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"
    COMMIT = "COMMIT"


@dataclass(frozen=True)
class Message:
    message_id: str
    thread_id: str
    seq: int
    sender: str
    recipient: str
    type: Kind
    scenario_version: int
    terms: Optional[Terms]


class State(str, Enum):
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    RESERVED = "RESERVED"
    COMMITTED = "COMMITTED"
    FULFILLED = "FULFILLED"
    PARTIALLY_FULFILLED = "PARTIALLY_FULFILLED"
    EXPIRED = "EXPIRED"
    REOPENED = "REOPENED"
    SUPERSEDED = "SUPERSEDED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class Agreement:
    thread: str
    version: int
    terms: Terms
    state: State = State.PROPOSED

    def transition(self, target: State):
        allowed = {
            State.PROPOSED: (State.VALIDATED,),
            State.VALIDATED: (State.RESERVED,),
            State.RESERVED: (State.COMMITTED, State.EXPIRED),
            State.COMMITTED: (
                State.FULFILLED,
                State.PARTIALLY_FULFILLED,
                State.CANCELLED,
                State.REOPENED,
            ),
            State.REOPENED: (State.SUPERSEDED, State.CANCELLED),
        }
        if not isinstance(target, State) or target not in allowed.get(self.state, ()):
            raise ValueError("illegal agreement transition")
        return Agreement(self.thread, self.version, self.terms, target)
