"""Agreement status follows delivered quantities across all trading sides."""

from sqlalchemy import text

from backend.app.infrastructure import Store
from backend.app.simulation.engine import reconcile_agreements


def agreement_states(service, run):
    with service.app.state.engine.connect() as conn:
        return (
            conn.execute(
                text("""
            select a.id,a.qty,a.status,n.buyer from agreements a
            join negotiations n on n.id=a.negotiation_id
            where n.run_id=:run order by a.id
        """),
                {"run": run.split("/")[-1]},
            )
            .mappings()
            .all()
        )


def test_agreements_close_after_delivery(service, run):
    service.post(run + "/start").raise_for_status()
    assert {a["status"] for a in agreement_states(service, run)} == {"COMMITTED"}
    for _ in range(3):
        service.post(run + "/step").raise_for_status()
    assert any(a["status"] == "COMMITTED" for a in agreement_states(service, run))
    for _ in range(3):
        service.post(run + "/step").raise_for_status()
    assert service.get(run).json()["status"] == "COMPLETED"
    assert {a["status"] for a in agreement_states(service, run)} == {"FULFILLED"}


def test_partial_and_cancelled_reconciliation(service, run):
    service.post(run + "/start").raise_for_status()
    for _ in range(6):
        service.post(run + "/step").raise_for_status()
    with service.app.state.engine.begin() as conn:
        db = Store(conn, run.split("/")[-1])
        rows = agreement_states(service, run)
        partial, empty = [r for r in rows if r["buyer"].startswith("R")]
        db.query(
            "update agreements set status='COMMITTED',qty=qty+1 where id=:id",
            id=partial["id"],
        )
        db.query(
            "update agreements set status='COMMITTED' where id=:id", id=empty["id"]
        )
        db.query(
            "update shipments set status='CANCELLED' where bundle_id in (select id from bundles where retail_id=:id)",
            id=empty["id"],
        )
        reconcile_agreements(db)
    states = {a["id"]: a["status"] for a in agreement_states(service, run)}
    assert states[partial["id"]] == "PARTIALLY_FULFILLED"
    assert states[empty["id"]] == "CANCELLED"
