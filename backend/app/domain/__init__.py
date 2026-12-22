"""Immutable, integer-day, minor-unit contracts shared with the simulator."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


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
class Order:
    id: str
    retailer: str
    quantity: int
    floor: int
    priority: int
    preferred: int
    latest: int

    def __post_init__(self):
        natural(self.quantity, self.priority, minimum=1)
        natural(self.floor, self.preferred, self.latest)
        if (
            not self.id
            or not self.retailer
            or self.floor > self.quantity
            or self.latest < self.preferred
        ):
            raise ValueError("invalid order")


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
            State.COMMITTED: (State.FULFILLED, State.REOPENED),
            State.REOPENED: (State.SUPERSEDED, State.CANCELLED),
        }
        if not isinstance(target, State) or target not in allowed.get(self.state, ()):
            raise ValueError("illegal agreement transition")
        return Agreement(self.thread, self.version, self.terms, target)
