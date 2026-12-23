import pytest
from starlette.websockets import WebSocketDisconnect
from .test_api import cut


def test_failed_reopening(service, run):
    service.post(run + "/start")
    original = service.get(run + "/allocations").json()
    r = service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": "cost"},
        json=dict(
            type="COST",
            target=dict(agent="S1", product="CHIP"),
            new_value=90000,
            expected_version=1,
        ),
    )
    assert r.status_code == 409
    assert service.get(run + "/allocations").json() == original
    assert service.get(run).json()["version"] == 1


def test_frozen(service, run):
    service.post(run + "/start")
    for _ in range(2):
        service.post(run + "/step")
    before = service.get(run + "/allocations").json()["shipments"][0]
    assert before["status"] == "DISPATCHED"
    result = service.post(
        run + "/disruptions",
        headers={"Idempotency-Key": "demand"},
        json=dict(
            type="DEMAND", target=dict(agent="R1"), new_value=20, expected_version=1
        ),
    )
    assert result.status_code == 202
    assert before in service.get(run + "/allocations").json()["shipments"]


def test_unauthorized_socket(service, run):
    with (
        pytest.raises(WebSocketDisconnect),
        service.websocket_connect(
            run.replace("/api/v1", "/ws"), headers={"authorization": "Bearer invalid"}
        ),
    ):
        pytest.fail("unauthorized connection")


def test_replay(service, run):
    service.post(run + "/start")
    original = service.get(run).json()
    created = service.post(
        "/api/v1/runs", json={"scenario_id": original["scenario_id"]}
    ).json()
    other = "/api/v1/runs/" + created["id"]
    service.post(other + "/start")

    def history(path):
        cut(service, path)
        rows = []
        for n in service.get(path + "/negotiations").json():
            for m in service.get(
                "/api/v1/negotiations/" + n["id"] + "/messages"
            ).json():
                # Wall-clock audit timestamps differ between independent runs.
                if m.get("decision"):
                    m["decision"].pop("created_at", None)
                rows.append(
                    {k: v for k, v in m.items() if k not in {"negotiation_id", "id"}}
                )
        return rows

    assert history(run) == history(other)
    assert (
        service.get(run + "/metrics").json() == service.get(other + "/metrics").json()
    )
