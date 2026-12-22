from backend.app.optimization import solve
from backend.app.evaluation import evaluate
from backend.app.schemas import Scenario
from backend.experiments import experiments
import pytest


def snapshot(**kw):
    return dict(
        config=Scenario(**kw).model_dump(),
        frozen={},
        frozen_shipments=[],
        seed=42,
        tick=0,
    )


def test_seeded():
    a = experiments(13, 6)
    assert a == experiments(13, 6)
    assert a["summary"]["baseline"]["filled"]["stddev"] > 0
    for trial in a["trials"]:
        assert (
            trial["baseline"]["floor_shortfall"]
            <= trial["negotiated"]["floor_shortfall"]
        )


def test_empty():
    assert solve(snapshot(r1=0, r2=0))["fairness"] is None
    assert solve(snapshot(factory=0))["filled"] == 0
    assert solve(snapshot(s1=0, s2=0))["floor_shortfall"] == 55


def test_dispatch():
    inputs = snapshot(r1=10)
    fixed = dict(
        supplier="S1",
        retailer="R1",
        carrier="L1",
        qty=60,
        dispatch_day=2,
        arrive_day=4,
        status="DISPATCHED",
    )
    inputs.update(frozen={"R1": 60}, frozen_shipments=[fixed], tick=2)
    result = solve(inputs)
    assert result["shipments"][0] == fixed
    assert result["filled"] == 60
    with pytest.raises(ValueError):
        evaluate(inputs, [])
    with pytest.raises(ValueError):
        evaluate(snapshot(), [{**fixed, "status": "PLANNED", "qty": 1000}])
