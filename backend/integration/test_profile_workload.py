"""Opt-in index experiment on the disposable integration database."""

import os
from statistics import median
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.skipif(
    os.getenv("NEXUS_PROFILE_WORKLOAD") != "1",
    reason="set NEXUS_PROFILE_WORKLOAD=1 on a disposable test cluster",
)


def test_profile_candidate_indexes(service):
    for _ in range(50):
        scenario = (
            service.post("/api/v1/scenarios", json={"name": "Profile " + uuid4().hex})
            .raise_for_status()
            .json()
        )
        run = (
            service.post("/api/v1/runs", json={"scenario_id": scenario["id"]})
            .raise_for_status()
            .json()
        )
        path = "/api/v1/runs/" + run["id"]
        service.post(path + "/start").raise_for_status()
        service.post(path + "/step").raise_for_status()

    admin = create_engine(os.environ["NEXUS_TEST_ADMIN"])
    try:
        with admin.connect() as conn:
            assert conn.scalar(text("select current_user")) == "postgres"
            shipment = conn.scalar(
                text("""
                select s.id from shipments s join bundles b on b.id=s.bundle_id
                where b.run_id=:run and s.status='PLANNED' limit 1
            """),
                {"run": run["id"]},
            )
            assert shipment
            # Remove the candidate indexes transactionally to measure the
            # previous schema. Rollback restores the installed indexes.
            conn.exec_driver_sql("""
                drop index if exists reservation_shipment_status, reservation_inventory, event_cause
            """)
            conn.exec_driver_sql("ANALYZE reservations, resource_buckets, events")
            params = {"run": run["id"], "shipment": shipment}
            queries = {
                "shipment_ledger": """select * from reservations
                    where shipment_id=:shipment and status='COMMITTED'""",
                "inventory": """select b.resource,b.held,b.committed,b.consumed,
                    coalesce(sum(r.qty) filter(where r.status='COMMITTED'),0)
                    from resource_buckets b left join reservations r
                    on r.run_id=b.run_id and r.resource=b.resource
                    where b.run_id=:run
                    group by b.resource,b.held,b.committed,b.consumed""",
                "causal_events": """select * from events
                    where run_id=:run and cause_seq=2""",
            }

            def measure():
                result = {}
                for name, sql in queries.items():
                    plans = [
                        conn.execute(
                            text("explain (analyze, buffers, format json) " + sql),
                            params,
                        ).scalar_one()[0]
                        for _ in range(5)
                    ]
                    result[name] = {
                        "median_ms": median(p["Execution Time"] for p in plans),
                        "shared_hits": plans[-1]["Plan"].get("Shared Hit Blocks", 0),
                        "rows": plans[-1]["Plan"]["Actual Rows"],
                    }
                return result

            before = measure()
            conn.exec_driver_sql(
                "create index profile_shipment_ledger on reservations(shipment_id,status)"
            )
            conn.exec_driver_sql(
                "create index profile_inventory on reservations(run_id,resource,status) include(qty)"
            )
            conn.exec_driver_sql(
                "create index profile_cause on events(run_id,cause_seq) where cause_seq is not null"
            )
            after = measure()
            assert {k: v["rows"] for k, v in before.items()} == {
                k: v["rows"] for k, v in after.items()
            }
            import json

            print("NEXUS_PROFILE=" + json.dumps({"before": before, "after": after}))
            conn.rollback()
    finally:
        admin.dispose()
