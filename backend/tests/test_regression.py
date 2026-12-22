from dataclasses import replace
import random
import pytest
from backend.demo import recovery, chips, orders, legs
from backend.app.domain import Kind, State, Terms, Agreement
from backend.app.replanning import allocate, Shock
from backend.app.replanning.orchestrator import plan, amend
from backend.app.agents import Manufacturer, Retailer, Policy


def test_full_recovery_snapshot():
    result, threads = recovery()
    assert result.unmet == 30
    assert [(len(t.history), t.agreement.terms) for t in threads] == [
        (8, Terms(60, 5795, 2)),
        (9, Terms(20, 978, 4)),
        (4, Terms(50, 19493, 4)),
        (5, Terms(30, 18595, 5)),
    ]
    assert all(t.agreement.state == State.RESERVED for t in threads)


def test_failed_amendment_keeps_commitment():
    old = Agreement("T5", 1, Terms(60, 21226, 4), State.COMMITTED)
    shock = Shock("event", "supply", "S1", 180, 60)
    rev = plan(shock, orders, legs, {"R1": 60, "R2": 50}, {}, 80).revisions[0]
    buyer = Retailer(
        "R1", Policy(True, 21226, 19103, 30, 60, 4, 5, (0.4, 0.35, 0.25), 0.8)
    )
    seller = Manufacturer(
        "M1", Policy(False, 24000, 25000, 30, 60, 4, 5, (0.7, 0.2, 0.1))
    )
    thread = amend(old, rev, buyer, seller, 2, lambda _: pytest.fail())
    assert thread.status == "REJECTED"
    assert old.state == State.COMMITTED and old.terms.quantity == 60


def test_frozen_demand():
    p = plan(
        Shock("E", "demand", "R1", 60, 10),
        orders,
        legs,
        {"R1": 60, "R2": 50},
        {"R1": 40},
        110,
    )
    assert p.revisions[0].proposed == 40
    assert p.actions[0].units == 20


def test_random_allocations():
    rng = random.Random(47)
    for _ in range(1000):
        batch = []
        for i in range(rng.randint(1, 10)):
            q = rng.randint(1, 100)
            batch.append(
                replace(
                    orders[0],
                    id=str(i),
                    quantity=q,
                    floor=rng.randint(0, q),
                    priority=rng.randint(1, 100),
                )
            )
        capacity = rng.randrange(500)
        out = allocate(batch, capacity)
        assert out == allocate(batch[::-1], capacity)
        assert sum(out.values()) <= capacity
        assert all(out[o.id] == 0 or o.floor <= out[o.id] <= o.quantity for o in batch)


@pytest.mark.parametrize("kind", [Kind.WITHDRAW, Kind.REJECT])
def test_manual_end(kind):
    thread = chips()
    thread.submit(
        replace(thread.decide(), type=kind, terms=None), 1, lambda _: pytest.fail()
    )
    assert not thread.active and not thread.agreement


def test_non_scripted_policy():
    buyer = Manufacturer(
        "M", Policy(True, 6000, 4600, 40, 220, 1, 2, (0.6, 0.25, 0.15), 0.8)
    )
    other = replace(buyer, policy=replace(buyer.policy, weights=(0.7, 0.15, 0.15)))
    incoming = Terms(180, 6200, 1)
    assert buyer.propose(incoming, None, 2, 6) != other.propose(incoming, None, 2, 6)
