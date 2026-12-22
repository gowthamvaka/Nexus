"""Acceptance, benchmark constraints and historical approval projections."""

from uuid import uuid4

from sqlalchemy import text

from backend.app.infrastructure import Conflict
from .test_api import cut


def test_failed_hold_rolls_back_acceptance(service, run, monkeypatch):
    def fail_hold(*args, **kwargs):
        raise Conflict("injected hold failure")

    monkeypatch.setattr("backend.app.simulation.engine.hold", fail_hold)
    assert service.post(run + "/start").status_code == 409
    assert service.get(run).json()["status"] == "CREATED"
    assert service.get(run + "/negotiations").json() == []
    with service.app.state.engine.connect() as conn:
        assert (
            conn.scalar(
                text("select count(*) from reservations where run_id=:run"),
                {"run": run.split("/")[-1]},
            )
            == 0
        )


def test_shortage_benchmarks(service):
    scenario = (
        service.post(
            "/api/v1/scenarios",
            json={
                "name": uuid4().hex,
                "s1": 40,
                "s2": 0,
            },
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
    result = service.post(url + "/baseline").raise_for_status().json()
    assert service.get(url + "/metrics").json()["filled"] == 0
    assert result["result"]["filled"] == 20
    assert result["constrained"]["filled"] == 0
    assert service.get(url + "/comparison").json()["constrained"]["filled"] == 0


def test_history_keeps_approved_reservations(service, run):
    service.post(run + "/start").raise_for_status()
    original = service.get(run + "/allocations?version=1").raise_for_status().json()
    assert {r["status"] for r in original["reservations"]} == {"COMMITTED"}
    cut(service, run).raise_for_status()
    for _ in range(6):
        service.post(run + "/step").raise_for_status()
    historical = service.get(run + "/allocations?version=1").raise_for_status().json()
    assert historical == original
    assert all(a["status"] == "COMMITTED" for a in historical["agreement_plan_states"])
    negotiations = service.get(run + "/negotiations?version=1").json()
    assert any(n["current_agreement_status"] != n["plan_status"] for n in negotiations)
