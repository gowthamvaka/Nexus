import ast
import random
from pathlib import Path
from dataclasses import replace, asdict
import pytest
from backend.app.agents import Logistics, Manufacturer, Retailer, Supplier, Policy
from backend.app.domain import Bucket, Agreement, Kind, State, Terms
from backend.app.negotiation import Thread
from backend.app.replanning import Shock, allocate, impact, recover
from backend.app.replanning.orchestrator import plan, amend
from backend.demo import chips, orders, legs, controller


def hold(agreement):
    assert agreement.state == State.VALIDATED
    return True


def test_worked_thread():
    t = chips()
    calls = []
    a = t.run(lambda x: calls.append(x) is None)
    assert a.terms == Terms(180, 5560, 1)
    assert [m.terms.price for m in t.history] == [
        4600,
        6200,
        4688,
        6120,
        4989,
        5840,
        5332,
        5560,
        5560,
    ]
    assert len(calls) == 1
    for _ in range(10):
        assert t.submit(t.history[-1], 20, lambda _: pytest.fail()) == "AGREED"
    assert t.confirm_bundle(True).state == State.COMMITTED
    assert t.history[-1].type == Kind.COMMIT
    with pytest.raises(ValueError):
        a.transition(State.FULFILLED)


def test_replay_and_privacy():
    t, u = chips(), chips()
    t.run(hold)
    u.run(hold)
    assert t.history == u.history
    for m in t.history:
        assert set(asdict(m)["terms"]) == {"quantity", "price", "day"}
        assert set(asdict(m)) == {
            "sender",
            "recipient",
            "thread_id",
            "message_id",
            "seq",
            "type",
            "scenario_version",
            "terms",
        }
    for file in (Path(__file__).parents[1] / "app" / "agents").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert node.module in {"domain", "typing", "math", "dataclasses"}
            assert not isinstance(node, ast.Import)


def test_invalid_messages():
    t = chips()
    m = t.decide()
    for kwargs in [
        dict(seq=3),
        dict(sender="S1"),
        dict(scenario_version=2),
        dict(type=Kind.COMMIT),
        dict(type=Kind.ACCEPT),
        dict(terms=Terms(230, 6000, 1)),
    ]:
        with pytest.raises(ValueError):
            t.submit(replace(m, **kwargs), 0, hold)
        assert not t.history
    t.submit(m, 0, hold)
    with pytest.raises(ValueError):
        t.submit(replace(m, terms=None), 0, hold)
    t.advance(20, 1)
    assert t.status == "EXPIRED"
    u = chips()
    u.advance(1, 2)
    assert u.status == "STALE"


def test_request_and_rollback():
    t = chips()
    t.submit(replace(t.decide(), type=Kind.REQUEST), 0, hold)
    assert t.decide().type in (Kind.COUNTER, Kind.ACCEPT)
    t.run(hold)
    assert len(t.history) <= 13
    t = chips()
    assert t.run(lambda _: False) is None
    assert t.status == "RESERVATION_FAILED"
    t = chips()
    t.run(hold)
    assert t.confirm_bundle(False).state == State.EXPIRED


def test_termination_reasons_distinguish_limits_and_timeouts():
    t = chips()
    t.advance(20, 1)
    assert t.termination_reason == "TIMEOUT"
    stale = chips()
    stale.advance(1, 2)
    assert stale.termination_reason == "STALE_VERSION"
    failed = chips()
    failed.run(lambda _: False)
    assert failed.termination_reason == "RESERVATION_FAILED"
    committed = chips()
    committed.run(hold)
    committed.confirm_bundle(True)
    assert committed.termination_reason == "COMMITTED"


def test_round_limit_has_its_own_reason():
    t = chips()
    terms = Terms(180, 5560, 1)
    while t.active:
        kind = Kind.OFFER if not t.history else Kind.COUNTER
        t.submit(t._message(kind, terms), 0, hold)
    assert t.status == "REJECTED"
    assert t.termination_reason == "ROUND_LIMIT"


def test_constraints():
    p = Policy(False, 100, 200, 1, 100, 1, 6, (0.7, 0.2, 0.1))
    assert (
        Logistics("L", p).shipment(Bucket(40, 10), 2, 2).evaluate(Terms(31, 200, 4))
        is None
    )
    assert Supplier("S", p).quote(Bucket(50), 3).evaluate(Terms(10, 150, 2)) is None
    assert Manufacturer("M", p).sale(101, 50).evaluate(Terms(10, 106, 2)) is None
    r = Retailer("R1", replace(p, buying=True, limit=300, beta=0.8), 6000).demand(
        orders[0]
    )
    assert r.evaluate(Terms(30, 201, 4)) is None
    assert r.update_state(Terms(30, 200, 4)).budget == 0
    assert r.evaluate(Terms(30, 100, 6)) is None
    assert replace(p, minimum=100, earliest=6, limit=200).aspiration(
        6, 6
    ) == pytest.approx(0.3)
    assert Supplier("S", p).evaluate(Terms(100, 150, 1)) == pytest.approx(0.65)
    with pytest.raises(ValueError):
        Bucket(5, 4, 2)


def test_random_negotiations():
    rng = random.Random(321)
    outcomes = set()
    for i in range(1000):
        b = Manufacturer(
            "M",
            Policy(
                True,
                rng.randint(100, 300),
                80,
                1,
                100,
                1,
                5,
                (0.6, 0.25, 0.15),
                rng.uniform(0.2, 2),
            ),
        )
        s = Supplier(
            "S",
            Policy(
                False,
                rng.randint(50, 290),
                300,
                1,
                rng.randint(1, 100),
                rng.randint(1, 6),
                6,
                (0.7, 0.2, 0.1),
            ),
        )
        t = Thread(str(i), b, s, 1)
        a = t.run(hold)
        outcomes.add(t.status)
        assert len(t.history) <= 12
        if a:
            assert all(agent.evaluate(a.terms) is not None for agent in (b, s))
    assert outcomes == {"AGREED", "REJECTED"}


cut = Shock("E1", "supply", "S1", 180, 60)
initial = {"R1": 60, "R2": 50}


def test_recovery():
    capacity = controller.capacity({"chip": 160, "casing": 150}, 120)
    p = plan(cut, orders, legs, initial, {}, capacity)
    assert [(a.order, a.units) for a in p.actions] == [("R2", 60), ("R1", 60)]
    assert [r.proposed for r in p.revisions] == [50, 30]
    assert p.unmet == 30
    assert allocate([replace(orders[0], priority=1), orders[1]], 80) != allocate(
        orders, 80
    )
    assert allocate(orders, 24) == {"R1": 0, "R2": 0}
    assert allocate(orders, 1000) == initial
    assert allocate(orders, 40) == {"R1": 40, "R2": 0}
    assert plan(cut, orders, legs, initial, {"R1": 55}, 80).revisions[0].proposed >= 55


def test_shocks():
    assert not impact(Shock("E", "cost", "S1", 5000, 4000), orders, legs)
    assert len(impact(Shock("E", "cost", "S1", 5000, 5600), orders, legs)) == 2
    assert not impact(
        replace(cut, kind="capacity"),
        orders,
        [replace(leg, dispatched=True) for leg in legs],
    )
    assert impact(replace(cut, kind="capacity"), orders, legs) == impact(
        cut, orders, legs
    )
    for demand in (20, 80):
        p = plan(Shock("E", "demand", "R1", 60, demand), orders, legs, initial, {}, 140)
        assert p.revisions[0].proposed == demand


def test_amendment():
    old = Agreement("T5", 1, Terms(60, 21226, 4), State.COMMITTED)
    rev = plan(cut, orders, legs, initial, {}, 80).revisions[0]
    buyer = Retailer(
        "R1", Policy(True, 21226, 19103, 30, 60, 4, 5, (0.4, 0.35, 0.25), 0.8)
    )
    seller = Manufacturer(
        "M1", Policy(False, 17759, 21226, 30, 60, 4, 5, (0.7, 0.2, 0.1))
    )
    t = amend(old, rev, buyer, seller, 2, hold)
    assert t.history[0].terms == Terms(50, 21226, 4)
    assert t.agreement.terms.quantity == 50 and len(t.history) <= 6
    assert old.state == State.COMMITTED


def test_fallback():
    r = recover(orders[0], 0, lambda rung, gap: 35 if rung == "partial" else 0)
    assert r.unmet == 25 and len(r.attempts) == 4
    assert recover(orders[0], 0, lambda rung, gap: gap).attempts == ("alternate",)
