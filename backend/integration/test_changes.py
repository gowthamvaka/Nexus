import pytest
from concurrent.futures import ThreadPoolExecutor
from .test_api import cut


@pytest.mark.parametrize(
    "kind,agent,product,value",
    [
        ("COST", "L1", "CONTROLLER", 550),
        ("COST", "S2", "CASING", 3100),
        ("DEMAND", "R2", "CONTROLLER", 65),
        ("DEMAND", "R1", "CONTROLLER", 0),
        ("CAPACITY", "L1", "CONTROLLER", 20),
        ("CAPACITY", "M1", "CONTROLLER", 25),
        ("SUPPLY", "S2", "CASING", 0),
    ],
)
def test_change(service, run, kind, agent, product, value):
    service.post(run + "/start")
    r = service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": "change"},
        json=dict(
            type=kind,
            target=dict(agent=agent, product=product),
            new_value=value,
            expected_version=1,
        ),
    )
    assert r.status_code == 202, r.text
    data = service.get(run + "/metrics").json()
    assert data["version"] == 2
    assert data["filled"] <= data["demand"]
    if kind == "DEMAND":
        assert data["demand"] == value + (60 if agent == "R2" else 50)
    if not value and kind == "SUPPLY":
        assert data["filled"] == 0


def test_duplicate_delivery(service, run):
    service.post(run + "/start")
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: cut(service, run).json()["id"], range(10)))
    assert len(set(results)) == 1
    data = service.get(run + "/allocations").json()
    assert sum(r["qty"] for r in data["reservations"] if r["resource"] == "S2") == 100
    assert (
        len({r["agreement_id"] for r in data["reservations"] if r["resource"] == "S2"})
        == 2
    )


def test_websocket_live(service, run):
    path = run.replace("/api/v1", "/ws")
    with service.websocket_connect(path) as ws:
        assert ws.receive_json()["seq"] == 1
        service.post(run + "/start")
        assert ws.receive_json()["type"] == "run.negotiating"
