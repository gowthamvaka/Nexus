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
        if agent == "R1" and value == 0:
            assert data["allocations"] == {"R2": 50}
            shipments = service.get(run + "/allocations").json()["shipments"]
            assert all(5 <= s["arrive_day"] <= 6 for s in shipments)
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


def change(service, run, kind, agent, value, version=1, product="CONTROLLER"):
    return service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": f"{agent}-{version}-{value}"},
        json=dict(
            type=kind,
            target=dict(agent=agent, product=product),
            new_value=value,
            expected_version=version,
        ),
    )


def commitments(service, run):
    from sqlalchemy import text

    with service.app.state.engine.connect() as conn:
        return conn.execute(
            text("""select b.id, b.retail_id, a.price, s.id, s.dispatch_day, s.arrive_day, r.id, r.agreement_id, r.qty, r.status
            from bundles b join shipments s on b.id=s.bundle_id join reservations r on s.id=r.shipment_id
            join agreements a on a.id=b.retail_id where b.run_id=:run and b.code='R1' and b.status='COMMITTED'
            order by r.id"""),
            dict(run=run.split("/")[-1]),
        ).all()


def test_no_change(service, run):
    service.post(run + "/start").raise_for_status()

    def state():
        return [
            service.get(run + path).raise_for_status().json()
            for path in ("", "/allocations", "/metrics", "/negotiations")
        ]

    before = state()
    for kind, agent, value, product in [
        ("DEMAND", "R1", 60, "CONTROLLER"),
        ("CAPACITY", "M1", 60, "CONTROLLER"),
        ("SUPPLY_CUT", "S1", 180, "CHIP"),
        ("COST", "S2", 2200, "CASING"),
    ]:
        result = change(
            service, run, kind, agent, value, product=product
        ).raise_for_status()
        assert result.json() == dict(id=None, version=1, unchanged=True)
    assert state() == before


def test_targeted_replanning(service, run):
    service.post(run + "/start").raise_for_status()
    before = commitments(service, run)
    assert before
    initial = service.get(run + "/metrics").json()
    change(service, run, "CAPACITY", "L2", 35).raise_for_status()
    assert service.get(run + "/metrics").json()["margin"] == initial["margin"]
    for v, q in [(2, 45), (3, 55)]:
        change(service, run, "DEMAND", "R2", q, v).raise_for_status()
        assert commitments(service, run) == before
        assert service.get(run + "/metrics").json()["filled"] == 60 + q
        rows = service.get(run + "/allocations").json()["reservations"]
        assert {r["id"] for r in rows if r["code"] == "R1"} == {str(before[0][0])}
    assert change(service, run, "DEMAND", "R1", 60, 3).status_code == 409
    change(service, run, "DEMAND", "R1", 40, 4).raise_for_status()
    assert commitments(service, run) != before
    assert service.get(run + "/metrics?version=2").json()["margin"] == initial["margin"]
