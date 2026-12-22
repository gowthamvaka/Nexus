from sqlalchemy import text
import pytest
from sqlalchemy.exc import DBAPIError


def cut(client, run, qty=60, key="cut"):
    return client.post(
        run + "/disruptions",
        headers={"Idempotency-Key": key},
        json=dict(
            type="SUPPLY_CUT",
            target=dict(agent="S1", product="CHIP"),
            new_value=qty,
            expected_version=1,
        ),
    )


def test_demo(service, run):
    assert service.get(run, headers={"Authorization": "bad"}).status_code == 401
    assert service.post(run + "/start").json()["status"] == "STABLE"
    assert service.get(run + "/metrics").json()["filled"] == 110
    threads = service.get(run + "/negotiations").json()
    assert len(threads) == 6
    assert {t["unit_price"] for t in threads} == {5560, 5640, 2940, 523, 21226, 20434}
    msg = service.get("/api/v1/negotiations/" + threads[0]["id"] + "/messages").json()
    assert msg[-1]["type"] == "COMMIT"
    assert "utility" not in str(msg)
    r = cut(service, run)
    assert r.status_code == 202, r.text
    for _ in range(9):
        assert cut(service, run).json() == r.json()
    assert cut(service, run, 50).status_code == 409
    assert cut(service, run, 50, "other").status_code == 409
    chain = service.get(run + "/disruptions/" + r.json()["id"] + "/chain").json()
    assert chain[0]["type"] == "disruption.received"
    assert chain[-1]["type"] == "disruption.partial"
    assert service.get(run + "/metrics").json()["allocations"] == {"R1": 50, "R2": 30}
    assert service.get(run + "/metrics?version=1").json()["filled"] == 110
    assert service.get(run + "/allocations").json()["unmet"] == {"R1": 10, "R2": 20}
    assert {
        t["unit_price"] for t in service.get(run + "/negotiations?version=2").json()
    } == {5795, 978, 19493, 18595}
    baseline = service.post(run + "/baseline").json()
    assert baseline["result"]["allocations"] == {"R1": 55, "R2": 25}
    assert baseline["input_hash"] == service.get(run + "/metrics").json()["input_hash"]
    comparison = service.get(run + "/comparison").json()
    assert comparison["negotiated"]["resource_cost"] == 1071000
    assert comparison["baseline"]["resource_cost"] == 1072750
    assert comparison["negotiated"]["margin"] == 179460
    assert service.get(run + "/metrics?version=1").json()["margin"] == 467930
    with service.websocket_connect(
        run.replace("/api/v1", "/ws") + "?after_seq=1"
    ) as ws:
        assert ws.receive_json()["seq"] == 2


def test_step(service, run):
    service.post(run + "/step")
    assert service.post(run + "/pause").json()["status"] == "PAUSED"
    assert service.post(run + "/start").json()["status"] == "STABLE"
    for _ in range(2):
        service.post(run + "/step")
    assert cut(service, run).status_code == 409
    assert service.get(run).json()["version"] == 1
    assert len(service.get(run + "/allocations").json()["shipments"]) == 3
    for _ in range(4):
        service.post(run + "/step")
    assert service.get(run).json()["status"] == "COMPLETED"


def test_privacy_and_audit(service, run):
    service.post(run + "/start")
    engine = service.app.state.engine
    with engine.begin() as conn:
        assert not conn.execute(text("select * from agent_private")).all()
        aid = conn.scalar(
            text("select id from agents where run_id=:run and code='M1'"),
            dict(run=run.split("/")[-1]),
        )
        conn.execute(
            text("select set_config('nexus.agent_id',:aid,true)"), dict(aid=str(aid))
        )
        assert len(conn.execute(text("select * from agent_private")).all()) == 1
        assert set(conn.scalars(text("select agent_id from agent_decisions"))) == {aid}
    for table in ("messages", "events"):
        with pytest.raises(DBAPIError), engine.begin() as conn:
            conn.exec_driver_sql(f"delete from {table} where false")


def test_run_pagination_and_selected_run_label(service, run):
    scenario = service.post(
        "/api/v1/scenarios", json={"name": "Pagination " + run.split("/")[-1]}
    ).json()
    assert (
        service.post("/api/v1/runs", json={"scenario_id": scenario["id"]}).status_code
        == 201
    )
    first = service.get("/api/v1/runs?limit=1").json()
    second = service.get("/api/v1/runs?limit=1&cursor=1").json()
    assert first and second and first[0]["id"] != second[0]["id"]
    selected = service.get(run).json()
    assert selected["name"]
    assert isinstance(selected["seq"], int)
