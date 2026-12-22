"""Regression coverage for A01 at policy, scheduling, solver and storage boundaries."""

from collections import Counter
from dataclasses import replace
from uuid import uuid4

import pytest

from backend.app.agents import Retailer
from backend.app.domain import Kind
from backend.app.evaluation import evaluate
from backend.app.optimization import solve
from backend.app.schemas import Scenario
from backend.app.simulation.planner import Planner, limits, orders, quantities


def build(c):
    return Planner(c, 1, 0, limits(c), Counter(), {}).build()


def snapshot(c):
    return dict(
        config=c.model_dump(), seed=c.seed, tick=0, frozen={}, frozen_shipments=[]
    )


@pytest.mark.parametrize("capacity", [49, 50, 60])
def test_r2_capacity_regression(service, capacity):
    scenario = (
        service.post(
            "/api/v1/scenarios",
            json={"name": str(uuid4()), "r1": 0, "factory": capacity},
        )
        .raise_for_status()
        .json()
    )
    run = (
        service.post("/api/v1/runs", json={"scenario_id": scenario["id"]})
        .raise_for_status()
        .json()
    )
    url = "/api/v1/runs/" + run["id"]
    service.post(url + "/start").raise_for_status()
    assert service.get(url + "/metrics").json()["allocations"] == {"R2": 50}
    shipments = service.get(url + "/allocations").json()["shipments"]
    assert sum(s["qty"] for s in shipments) == 50
    assert all(5 <= s["arrive_day"] <= 6 for s in shipments)
    deals = service.get(url + "/negotiations").json()
    retail = [
        d for d in deals if d["buyer"] == "R2" and d["agreement_status"] == "COMMITTED"
    ]
    assert len(retail) == 1 and retail[0]["day"] == max(
        s["arrive_day"] for s in shipments
    )
    baseline = service.post(url + "/baseline").raise_for_status().json()["result"]
    assert baseline["filled"] == 50
    assert all(5 <= s["arrive_day"] <= 6 for s in baseline["shipments"])


def test_demand_sweep():
    for n in range(61):
        c = Scenario(r1=n)
        plan = build(c)
        windows = {o.id: o for o in orders(c)}
        assert quantities(plan.lots)["R2"] == 50, n
        assert quantities(plan.lots)["R1"] == n, n
        assert all(
            windows[lot.order].accepts_arrival(lot.arrival) for lot in plan.lots
        ), n


def test_mixed_carriers_and_later_road_split():
    c = Scenario(r1=0, factory=49)
    assert [(lot.carrier, lot.arrival, lot.qty) for lot in build(c).lots] == [
        ("L1", 5, 49),
        ("L2", 5, 1),
    ]
    late = build(Scenario(r1=0, factory=49, express=0))
    assert [(lot.arrival, lot.qty) for lot in late.lots] == [(5, 49), (6, 1)]
    assert late.prices["R2"]["day"] == 6


@pytest.mark.parametrize("reject_all", [False, True])
def test_rejected_date_reschedules_or_terminates(monkeypatch, reject_all):
    respond = Retailer.respond
    attempted = []

    def reject(self, incoming, previous, turn, turns):
        if incoming and (reject_all or incoming.day == 5):
            attempted.append(incoming.day)
            return Kind.REJECT, None
        return respond(self, incoming, previous, turn, turns)

    monkeypatch.setattr(Retailer, "respond", reject)
    plan = build(Scenario(r1=0, express=0))
    assert attempted == ([5, 6] if reject_all else [5])
    if reject_all:
        assert not plan.lots and not plan.deals and "R2" in plan.blocked
    else:
        assert [(lot.arrival, lot.qty) for lot in plan.lots] == [(6, 50)]
        assert plan.prices["R2"]["day"] == 6
        assert quantities(plan.lots)["S1"] == 100
    assert all(
        t.status in {"REJECTED", "EXPIRED"}
        for k, t, _, _ in plan.threads
        if plan.deals.get(k) is not t
    )


def test_validate_each_lot_and_keep_legacy_snapshot_readable():
    c = Scenario(r1=0)
    inputs = snapshot(c)
    early = dict(
        retailer="R2",
        supplier="S1",
        carrier="L1",
        qty=49,
        dispatch_day=2,
        arrive_day=4,
        status="PLANNED",
    )
    valid = {**early, "qty": 1, "dispatch_day": 3, "arrive_day": 5}
    with pytest.raises(ValueError, match="window"):
        evaluate(inputs, [early, valid])
    assert evaluate(dict(inputs, window_version=1), [early, valid])["filled"] == 50
    with pytest.raises(ValueError, match="window"):
        evaluate(inputs, [{**early, "dispatch_day": 5, "arrive_day": 7}])
    order = orders(c)[0]
    assert not order.accepts_arrival(4) and replace(order, earliest=4).accepts_arrival(
        4
    )
    with pytest.raises(ValueError):
        replace(order, earliest=6)


def test_benchmark_cannot_use_only_early_service():
    c = Scenario(r1=0, road=0, express=50, factory=50)
    benchmark = solve(snapshot(c))
    assert benchmark["filled"] == 50
    assert all(s["arrive_day"] in (5, 6) for s in benchmark["shipments"])


def test_replanning_at_end_of_window():
    c = Scenario(r1=0, express=50)
    last = Planner(c, 2, 4, limits(c), Counter(), {}).build()
    assert [(lot.arrival, lot.qty) for lot in last.lots] == [(6, 50)]
    assert last.prices["R2"]["day"] == 6
    closed = Planner(c, 2, 5, limits(c), Counter(), {}).build()
    assert not closed.lots and not closed.deals
