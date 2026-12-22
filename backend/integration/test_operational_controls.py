from uuid import uuid4
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.websockets import WebSocketDisconnect
from sqlalchemy import text

from backend.app.infrastructure import Conflict, database
from backend.app.security import RequestBudget, token_hash


def test_websocket_rejects_untrusted_origin(service, run, monkeypatch):
    monkeypatch.setenv("NEXUS_ALLOWED_ORIGINS", "https://trusted.example")
    path = run.replace("/api/v1", "/ws")
    with pytest.raises(WebSocketDisconnect) as rejected:
        with service.websocket_connect(
            path, headers={"Origin": "https://untrusted.example"}
        ):
            pass
    assert rejected.value.code == 1008
    with service.websocket_connect(
        path, headers={"Origin": "https://trusted.example"}
    ) as socket:
        assert socket.receive_json()["type"] == "run.created"


def test_operational_metrics_include_solver_and_pool(service, run):
    service.post(run + "/start").raise_for_status()
    service.post(run + "/baseline").raise_for_status()
    metrics = service.get("/api/v1/ops/metrics").raise_for_status().text
    assert 'nexus_solver_seconds_count{kind="relaxed"}' in metrics
    assert 'nexus_database_pool_connections{state="checked_out"}' in metrics


def test_security_headers_and_health(service, monkeypatch):
    monkeypatch.setenv("NEXUS_REQUIRE_TLS", "true")
    for path in ("/live", "/ready"):
        response = service.get(path)
        assert response.status_code == 200
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert service.get("/api/v1/session").status_code == 403


def test_release_can_disable_public_api_documentation(monkeypatch):
    from backend.app.main import create_app

    monkeypatch.setenv("NEXUS_DISABLE_DOCS", "true")
    app = create_app()
    paths = {getattr(route, "path", None) for route in app.routes}
    assert not {"/docs", "/redoc", "/openapi.json"} & paths
    assert "/live" in paths and "/ready" in paths
    assert app.openapi_url is None


def test_command_receipts(service, run):
    parent = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
    traced = service.get("/api/v1/session", headers={"traceparent": parent})
    assert traced.headers["X-Trace-ID"] == "0af7651916cd43dd8448eb211c80319c"
    key = {"Idempotency-Key": uuid4().hex}
    service.post(run + "/start").raise_for_status()
    first = service.post(run + "/step", headers=key).raise_for_status().json()
    retry = service.post(run + "/step", headers=key).raise_for_status().json()
    assert first == retry
    assert service.get(run).json()["tick"] == first["tick"] == 1
    receipt = (
        service.get(
            "/api/v1/commands/" + key["Idempotency-Key"],
            params={"scope": run.removeprefix("/api/v1/") + "/step"},
        )
        .raise_for_status()
        .json()
    )
    assert receipt == first
    assert service.request("POST", run + "/step").status_code == 422


def test_shared_request_quotas_are_atomic(service):
    engine = service.app.state.engine
    first = RequestBudget(engine, read=5, write=2, stream=1)
    second = RequestBudget(engine, read=5, write=2, stream=1)
    identity = uuid4().hex
    assert first.allow(identity)
    # Keep the test window stable if the suite crosses a minute boundary.
    with engine.begin() as conn:
        conn.execute(
            text("""
            update request_budgets set window_start=clock_timestamp()+interval '2 minutes'
            where identity_hash=:identity and category='read'
        """),
            {"identity": token_hash(identity)},
        )
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(
            workers.map(
                lambda i: (first if i % 2 else second).allow(identity), range(20)
            )
        )
    assert sum(results) == 4
    assert first.allow(identity, "write")
    assert second.allow(identity, "write")
    assert not first.allow(identity, "write")
    assert second.allow(identity, "stream")
    assert not first.allow(identity, "stream")


def test_restart_after_interrupted_transaction(service, run):
    service.post(run + "/start").raise_for_status()
    before = service.get(run + "/allocations").raise_for_status().json()
    url = service.app.state.engine.url.render_as_string(hide_password=False)
    key = uuid4().hex
    child = """
import os
from sqlalchemy import create_engine, text
engine = create_engine(os.environ["CRASH_URL"])
conn = engine.connect()
conn.execute(text("insert into command_receipts(scope,key,fingerprint,response) "
                  "values ('crash-test',:key,'test','{}'::jsonb)"),
             {"key": os.environ["CRASH_KEY"]})
os._exit(17)
"""
    result = subprocess.run(
        [sys.executable, "-c", child],
        env={**os.environ, "CRASH_URL": url, "CRASH_KEY": key},
        check=False,
        timeout=30,
    )
    assert result.returncode == 17
    restarted = database(url)
    try:
        with restarted.connect() as conn:
            assert (
                conn.scalar(
                    text(
                        "select count(*) from command_receipts where scope='crash-test' and key=:key"
                    ),
                    {"key": key},
                )
                == 0
            )
        assert service.get(run + "/allocations").json() == before
    finally:
        restarted.dispose()


@pytest.mark.parametrize("boundary", ["audit", "hold", "accept_holds", "transition"])
def test_failed_write_boundaries_leave_run_retryable(
    service, run, monkeypatch, boundary
):
    import backend.app.simulation.engine as engine

    original = getattr(engine, boundary)

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise Conflict("injected interruption")

    key = {"Idempotency-Key": uuid4().hex}
    with monkeypatch.context() as patch:
        patch.setattr(engine, boundary, interrupt)
        assert service.post(run + "/start", headers=key).status_code == 409
    assert service.get(run).json()["status"] == "CREATED"
    assert service.get(run + "/negotiations").json() == []
    assert service.get(run + "/inventory").json()["reconciled"]
    assert service.post(run + "/start", headers=key).status_code == 200


def test_individual_roles_and_rotation(service, run):
    headers = {"Idempotency-Key": uuid4().hex}
    created = (
        service.post(
            "/api/v1/operators",
            headers=headers,
            json={
                "name": uuid4().hex,
                "role": "viewer",
            },
        )
        .raise_for_status()
        .json()
    )
    viewer = {"Authorization": "Bearer " + created["token"]}
    assert service.get("/api/v1/session", headers=viewer).json()["role"] == "viewer"
    assert service.get(run + "/events", headers=viewer).status_code == 403
    assert service.get(run + "/inventory", headers=viewer).status_code == 403
    service.post(run + "/start").raise_for_status()
    assert service.get(run + "/dashboard", headers=viewer).status_code == 403
    assert service.get(run + "/metrics", headers=viewer).status_code == 403
    assert service.get(run + "/allocations", headers=viewer).status_code == 403
    overview = service.get(run + "/overview", headers=viewer).raise_for_status().json()
    assert set(overview) == {"run", "quantities"}
    assert set(overview["run"]) == {"id", "status", "tick", "version", "seq"}
    assert overview["quantities"]["R1"]["requested"] == 60
    with service.websocket_connect(
        run.replace("/api/v1", "/ws"), headers={**viewer}
    ) as socket:
        event = socket.receive_json()
        assert event["type"] == "run.stable"
        assert event["cause_seq"] is None
        assert set(event["payload"]) <= {"tick", "status", "filled", "version"}
    assert (
        service.post(
            run + "/start",
            headers={
                **viewer,
                "Idempotency-Key": uuid4().hex,
            },
        ).status_code
        == 403
    )
    rotated = (
        service.post(f"/api/v1/operators/{created['id']}/rotate")
        .raise_for_status()
        .json()
    )
    assert service.get("/api/v1/session", headers=viewer).status_code == 401
    assert (
        service.get(
            "/api/v1/session", headers={"Authorization": "Bearer " + rotated["token"]}
        ).status_code
        == 200
    )


def test_command_audit_attributes_success_once_and_restricts_readers(service, run):
    def operator(role):
        created = (
            service.post("/api/v1/operators", json={"name": uuid4().hex, "role": role})
            .raise_for_status()
            .json()
        )
        return created["name"], {"Authorization": "Bearer " + created["token"]}

    name, credentials = operator("operator")
    _, auditor = operator("auditor")
    with service.app.state.engine.connect() as conn:
        cursor = conn.scalar(text("select coalesce(max(id),0) from access_audit"))
    key = {**credentials, "Idempotency-Key": uuid4().hex}
    service.post(run + "/start", headers=key).raise_for_status()
    service.post(run + "/start", headers=key).raise_for_status()
    assert service.post(run + "/start", headers=credentials).status_code == 409
    assert service.get("/api/v1/audit", headers=credentials).status_code == 403
    entries = (
        service.get(f"/api/v1/audit?after={cursor}", headers=auditor)
        .raise_for_status()
        .json()
    )
    matches = [e for e in entries if e["subject"] == f"runs/{run.split('/')[-1]}/start"]
    assert len(matches) == 1, entries
    assert matches[0]["actor"] == name and matches[0]["action"] == "command"
    assert (
        service.get(f"/api/v1/audit?after={matches[0]['id']}", headers=auditor)
        .raise_for_status()
        .json()
        == []
    )


def test_command_receipts_are_bound_to_operator(service, run):
    def operator():
        created = (
            service.post(
                "/api/v1/operators", json={"name": uuid4().hex, "role": "operator"}
            )
            .raise_for_status()
            .json()
        )
        return {"Authorization": "Bearer " + created["token"]}

    first, second = operator(), operator()
    service.post(run + "/start").raise_for_status()
    key = uuid4().hex
    headers = {**first, "Idempotency-Key": key}
    result = service.post(run + "/step", headers=headers).raise_for_status().json()
    assert service.post(run + "/step", headers=headers).json() == result
    assert (
        service.post(
            run + "/step", headers={**second, "Idempotency-Key": key}
        ).status_code
        == 409
    )
    scope = run.removeprefix("/api/v1/") + "/step"
    receipt = "/api/v1/commands/" + key
    assert service.get(receipt, params={"scope": scope}, headers=first).json() == result
    assert (
        service.get(receipt, params={"scope": scope}, headers=second).status_code == 404
    )
    assert service.get(run).json()["tick"] == 1
    # Receipts from before ownership was recorded cannot be replayed.
    legacy = uuid4().hex
    with service.app.state.engine.begin() as conn:
        conn.execute(
            text(
                "insert into command_receipts(scope,key,fingerprint,response) "
                "values(:scope,:key,'legacy','{}')"
            ),
            {"scope": scope, "key": legacy},
        )
    assert (
        service.get(
            "/api/v1/commands/" + legacy, params={"scope": scope}, headers=first
        ).status_code
        == 404
    )
    assert (
        service.post(
            run + "/step", headers={**first, "Idempotency-Key": legacy}
        ).status_code
        == 409
    )
    assert service.get(run).json()["tick"] == 1


def test_dashboard_snapshot_and_replay(service, run):
    service.post(run + "/start").raise_for_status()
    data = service.get(run + "/dashboard").raise_for_status().json()
    assert (
        data["run"]["version"]
        == data["metrics"]["version"]
        == data["allocations"]["version"]
    )
    events = service.get(run + "/events?after_seq=1&limit=2").raise_for_status().json()
    assert len(events) == 2 and [e["seq"] for e in events] == [2, 3]


def test_combined_disruptions(service, run):
    service.post(run + "/start").raise_for_status()
    changes = [
        dict(
            type="SUPPLY_CUT",
            target=dict(agent="S1", product="CHIP"),
            new_value=60,
            expected_version=1,
        ),
        dict(type="DEMAND", target=dict(agent="R2"), new_value=30, expected_version=1),
    ]
    key = {"Idempotency-Key": uuid4().hex}
    first = (
        service.post(run + "/disruptions/batch", headers=key, json={"changes": changes})
        .raise_for_status()
        .json()
    )
    second = (
        service.post(run + "/disruptions/batch", headers=key, json={"changes": changes})
        .raise_for_status()
        .json()
    )
    assert first == second and first["version"] == 2
    assert service.get(run + "/metrics").json()["demand"] == 90
    assert service.get(run + "/inventory").json()["reconciled"]
    chain = (
        service.get(run + "/disruptions/" + first["id"] + "/chain")
        .raise_for_status()
        .json()
    )
    assert chain[0]["type"] == "disruption.received"
    assert chain[0]["payload"]["type"] == "BATCH"
    assert len(chain[0]["payload"]["changes"]) == 2
    assert any(e["type"] == "negotiation.started" for e in chain)
    assert any(e["type"] == "message.sent" for e in chain)
    assert chain[-1]["type"] in ("disruption.partial", "disruption.resolved")
    seen = set()
    for event in chain:
        if event["cause_seq"] is not None:
            assert event["cause_seq"] in seen
        seen.add(event["seq"])
    stats = service.get(run + "/metrics").raise_for_status().json()
    assert sum(stats["termination_counts"].values()) == stats["threads"]
    assert (
        stats["round_limit_rate"]
        == stats["termination_counts"].get("ROUND_LIMIT", 0) / stats["threads"]
    )


def test_procurement_budget(service):
    scenario = (
        service.post(
            "/api/v1/scenarios",
            json={
                "name": uuid4().hex,
                "procurement_budget": 0,
            },
        )
        .raise_for_status()
        .json()
    )
    run = (
        service.post(
            "/api/v1/runs",
            json={
                "scenario_id": scenario["id"],
            },
        )
        .raise_for_status()
        .json()
    )
    url = "/api/v1/runs/" + run["id"]
    service.post(url + "/start").raise_for_status()
    assert service.get(url + "/metrics").json()["filled"] == 0


def test_retailer_budget_is_enforced_across_replanning(service):
    scenario = (
        service.post(
            "/api/v1/scenarios",
            json={"name": uuid4().hex, "retailer1_budget": 0},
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
    assert service.get(url + "/metrics").json()["allocations"]["R1"] == 0
    service.post(
        url + "/disruptions",
        json={
            "type": "DEMAND",
            "target": {"agent": "R2"},
            "new_value": 30,
            "expected_version": 1,
        },
    ).raise_for_status()
    assert service.get(url + "/metrics").json()["allocations"]["R1"] == 0
