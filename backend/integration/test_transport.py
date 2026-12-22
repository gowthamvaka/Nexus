"""A02: every booked unit belongs to a dated carrier agreement."""

from collections import Counter
from dataclasses import replace
from uuid import uuid4
import pytest
from backend.app.domain import Dispatch, TransportTerms
from backend.app.simulation.planner import Planner, limits
from backend.app.schemas import Scenario
from backend.app.infrastructure import Store, Conflict
from backend.app.reservations import hold, transition
from .test_api import cut
from .test_reservations import bundle


def coverage(service, run, version):
    plan = service.get(f"{run}/allocations?version={version}").raise_for_status().json()
    expected, actual = Counter(), Counter()
    for row in plan["shipments"]:
        expected[row["carrier"], row["dispatch_day"], row["arrive_day"]] += row["qty"]
    for slot in plan["transport_schedule"]:
        actual[slot["carrier"], slot["dispatch_day"], slot["arrive_day"]] += slot[
            "quantity"
        ]
    assert actual == expected
    return plan["transport_schedule"]


def test_immutable_terms():
    c = Scenario()
    t = Planner(c, 1, 0, limits(c), Counter(), {}).build().deals["L1"]
    terms = t.agreement.terms
    assert isinstance(terms, TransportTerms)
    assert terms.schedule == (Dispatch(2, 4, 60), Dispatch(3, 5, 50))
    with pytest.raises(ValueError):
        replace(terms, quantity=111)
    with pytest.raises(ValueError):
        replace(terms, schedule=(Dispatch(2, 4, 50), Dispatch(2, 4, 60)))
    assert all(m.terms.schedule == terms.schedule for m in t.history)


def test_multiday_and_replan(service, run):
    service.post(run + "/start").raise_for_status()
    road = next(
        t for t in service.get(run + "/negotiations").json() if t["seller"] == "L1"
    )
    slots = [
        dict(dispatch_day=2, arrive_day=4, quantity=60),
        dict(dispatch_day=3, arrive_day=5, quantity=50),
    ]
    assert road["schedule"] == slots and not road["schedule_reconstructed"]
    assert road["quantity"] == 110 and road["unit_price"] == 523
    messages = service.get("/api/v1/negotiations/" + road["id"] + "/messages").json()
    assert messages[-1]["type"] == "COMMIT"
    assert all(m["terms"]["schedule"] == slots for m in messages)
    original = coverage(service, run, 1)
    cut(service, run).raise_for_status()
    revised = coverage(service, run, 2)
    assert [(s["carrier"], s["dispatch_day"], s["quantity"]) for s in revised] == [
        ("L1", 2, 30),
        ("L1", 3, 30),
        ("L2", 3, 20),
    ]
    assert all(
        s["agreement_id"] == road["agreement_id"]
        for s in revised
        if s["carrier"] == "L1"
    )
    assert coverage(service, run, 1) == original


def test_day_shift_buys_only_uncovered_capacity(service, run):
    service.post(run + "/start").raise_for_status()
    old = coverage(service, run, 1)[0]["agreement_id"]
    # Only R2 needs five additional day 3 slots.
    service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": "shift"},
        json=dict(
            type="DEMAND", target={"agent": "R2"}, new_value=55, expected_version=1
        ),
    ).raise_for_status()
    changed = coverage(service, run, 2)
    assert {
        (r["dispatch_day"], r["quantity"], r["agreement_id"] == old) for r in changed
    } == {(2, 60, True), (3, 50, True), (3, 5, False)}
    for _ in range(2):
        service.post(run + "/step").raise_for_status()
    service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": "reduce"},
        json=dict(
            type="DEMAND", target={"agent": "R2"}, new_value=40, expected_version=2
        ),
    ).raise_for_status()
    assert any(
        r["dispatch_day"] == 2 and r["quantity"] == 60
        for r in coverage(service, run, 3)
    )


@pytest.mark.parametrize(
    "day,arrival,units,hold_qty",
    [(4, 6, 1, 1), (2, 5, 1, 1), (2, 4, 31, 31), (2, 4, 3, 2)],
)
def test_invalid_hold_rolls_back(service, run, day, arrival, units, hold_qty):
    service.post(run + "/start").raise_for_status()
    aid = coverage(service, run, 1)[0]["agreement_id"]
    # Release the old reservations via replanning, retaining a smaller quantity.
    cut(service, run).raise_for_status()
    with service.app.state.engine.begin() as conn:
        db = Store(conn, run.split("/")[-1])
        bid = bundle(db, uuid4().hex)
        ship = db.query(
            """insert into shipments(bundle_id,carrier,supplier,qty,dispatch_day,arrive_day,status)
            values(:bid,'L1','S1',:qty,:day,:arrival,'PLANNED') returning id""",
            bid=bid,
            qty=units,
            day=day,
            arrival=arrival,
        ).scalar_one()
        with pytest.raises(Conflict), conn.begin_nested():
            hold(db, bid, [(f"L1/{day}", hold_qty, aid)], 20, ship)
            transition(db, bid, "HELD", "COMMITTED")
        assert (
            db.query(
                "select count(*) from reservations where bundle_id=:bid", bid=bid
            ).scalar()
            == 0
        )
