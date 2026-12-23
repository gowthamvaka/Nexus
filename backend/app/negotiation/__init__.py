"""Single-writer protocol. Reservation callbacks must be atomic and idempotent."""

from typing import Callable
from ..domain import (
    Agreement,
    Dispatch,
    Kind,
    Message,
    State,
    Terms,
    TransportTerms,
    natural,
)
from ..agents import Agent
from .gemini import choose as gemini_choose, mode as agent_mode


class Thread:
    def __init__(
        self,
        key: str,
        buyer: Agent,
        seller: Agent,
        version: int,
        *,
        amendment=False,
        tick=0,
        seller_first=False,
        schedule: tuple[Dispatch, ...] = (),
        required_quantity=None,
        required_day=None,
        situation=None,
        memory=None,
    ):
        natural(version, minimum=1)
        natural(tick)
        if (
            not key
            or buyer.id == seller.id
            or not buyer.policy.buying
            or seller.policy.buying
        ):
            raise ValueError("invalid participants")
        self.key, self.version = key, version
        self._agents = (buyer, seller)
        self.schedule = tuple(schedule)
        self.required_quantity = required_quantity
        self.required_day = required_day
        self.situation = situation or {}
        self.memory = memory or {}
        self.limit = 3 if amendment else 6
        self.status = "OPEN"
        self.termination_reason = None
        self._history = []
        self._seen = {}
        self._side = int(seller_first)
        self._counts = [0, 0]
        self._previous = [None, None]
        self._tick = tick
        self._opened = tick
        self._clock = tick
        self._request = None
        self.agreement = None
        self._decision_cache = None
        self.decision_sources = {}
        self.decision_evidence = {}

    @property
    def history(self):
        return tuple(self._history)

    @property
    def active(self):
        return self.status in ("OPEN", "COUNTERING")

    def advance(self, tick, version):
        natural(tick, version)
        if tick < self._clock or version < self.version:
            raise ValueError("clock or version regression")
        self._clock = tick
        if self.active:
            if version != self.version:
                self.status = "STALE"
                self.termination_reason = "STALE_VERSION"
            elif tick - self._tick >= 20 or tick - self._opened >= 20:
                self.status = "EXPIRED"
                self.termination_reason = "TIMEOUT"

    def _message(self, kind, terms):
        seq = len(self._history) + 1
        sender, recipient = self._agents[self._side].id, self._agents[1 - self._side].id
        if kind == Kind.COMMIT:
            sender, recipient = "SYSTEM", self.key
        return Message(
            f"{self.key}:{self.version}:{seq}",
            self.key,
            seq,
            sender,
            recipient,
            kind,
            self.version,
            terms,
        )

    def _incoming(self, side):
        offer = self._previous[1 - side]
        return self._request if offer is None and side == 1 else offer

    def decide(self):
        if not self.active:
            raise ValueError("thread closed")
        if self._decision_cache and self._decision_cache[0] == len(self._history):
            return self._decision_cache[1]
        i = self._side
        incoming = self._incoming(i)
        if agent_mode() == "live":
            evidence = {}
            kind, terms = gemini_choose(
                self._agents[i],
                incoming,
                self._previous[i],
                self._counts[i] + 1,
                self.limit,
                self.history,
                self._request,
                self.schedule,
                self.required_quantity,
                self.required_day,
                context_extra=dict(
                    self.situation.get(self._agents[i].id, {}),
                    private_memory=self.memory.get(self._agents[i].id, [])[-8:],
                ),
                evidence=evidence,
            )
            seq = len(self._history) + 1
            self.decision_sources[seq] = evidence["source"]
            self.decision_evidence[seq] = evidence
        else:
            kind, terms = self._agents[i].respond(
                incoming, self._previous[i], self._counts[i] + 1, self.limit
            )
        if terms and self.schedule:
            terms = TransportTerms(
                terms.quantity, terms.price, terms.day, self.schedule
            )
        message = self._message(kind, terms)
        self._decision_cache = (len(self._history), message)
        return message

    def submit(self, msg: Message, tick: int, reserve: Callable[[Agreement], bool]):
        if msg.message_id in self._seen:
            original, result = self._seen[msg.message_id]
            if original != msg:
                raise ValueError("conflicting message id")
            return result
        natural(tick, msg.seq, msg.scenario_version)
        if (
            not msg.message_id
            or not isinstance(msg.type, Kind)
            or msg != self._message(msg.type, msg.terms)
            or tick < self._clock
            or tick - self._tick >= 20
            or tick - self._opened >= 20
            or not self.active
        ):
            raise ValueError("invalid envelope, turn or deadline")
        i, kind, terms = self._side, msg.type, msg.terms
        if terms is not None and getattr(terms, "schedule", ()) != self.schedule:
            raise ValueError("dispatch schedule cannot change during price negotiation")
        incoming = self._incoming(i)
        if kind in (Kind.REJECT, Kind.WITHDRAW):
            if terms is not None:
                raise ValueError("unexpected terms")
            self.status = "REJECTED" if kind == Kind.REJECT else "WITHDRAWN"
            self.termination_reason = "REJECTED" if kind == Kind.REJECT else "WITHDRAWN"
        elif kind == Kind.ACCEPT:
            if not incoming or terms != incoming or self.decide().type != Kind.ACCEPT:
                raise ValueError("cannot accept")
            validated = Agreement(self.key, self.version, terms).transition(
                State.VALIDATED
            )
            if reserve(validated):
                self.agreement = validated.transition(State.RESERVED)
                self.status = "AGREED"
            else:
                self.status = "RESERVATION_FAILED"
                self.termination_reason = "RESERVATION_FAILED"
        else:
            expected = Kind.COUNTER if incoming else Kind.OFFER
            if not (
                (kind == Kind.REQUEST and i == 0 and not self._history)
                or kind == expected
            ):
                raise ValueError("illegal action")
            if not isinstance(terms, Terms) or self._agents[i].evaluate(terms) is None:
                raise ValueError("infeasible terms")
            prior = self._previous[i]
            if prior and (terms.price - prior.price) * (1 if i else -1) > 0:
                raise ValueError("backward concession")
            if kind == Kind.REQUEST:
                self._request = terms
                self._previous[i] = terms
                self._counts[i] += 1
            else:
                self._previous[i] = terms
                self._counts[i] += 1
            self.status = (
                "REJECTED"
                if self._counts[i] >= self.limit and self._counts[1 - i] >= self.limit
                else "COUNTERING"
            )
            if self.status == "REJECTED":
                self.termination_reason = "ROUND_LIMIT"
        self._side = 1 - i
        self._clock = self._tick = tick
        self._history.append(msg)
        self._seen[msg.message_id] = (msg, self.status)
        return self.status

    def run(self, reserve: Callable[[Agreement], bool]):
        while self.active:
            self.submit(self.decide(), self._clock, reserve)
        return self.agreement

    def prepare(self):
        """Negotiate up to acceptance without accepting or reserving resources."""
        while self.active:
            message = self.decide()
            if message.type == Kind.ACCEPT:
                self._prepared = message
                self.agreement = Agreement(
                    self.key, self.version, message.terms
                ).transition(State.VALIDATED)
                self.status = "PREPARED"
                return self.agreement
            self.submit(message, self._clock, lambda _: False)
        return None

    def accept_prepared(self, reserve):
        """Accept only after the supplied resource hold succeeds."""
        if self.status != "PREPARED":
            raise ValueError("no prepared acceptance")
        self.status = "COUNTERING"
        self.agreement = None
        self.submit(self._prepared, self._clock, reserve)
        return self.agreement

    def confirm_bundle(self, committed: bool):
        """Apply the simulator's durable bundle outcome once."""
        if not self.agreement or self.agreement.state != State.RESERVED:
            raise ValueError("no live reservation")
        if committed:
            self.agreement = self.agreement.transition(State.COMMITTED)
            self._history.append(self._message(Kind.COMMIT, self.agreement.terms))
            self.termination_reason = "COMMITTED"
        else:
            self.agreement = self.agreement.transition(State.EXPIRED)
            self.status = "EXPIRED"
            self.termination_reason = "BUNDLE_EXPIRED"
        return self.agreement
