from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.app.infrastructure import Store, Conflict
from backend.app.reservations import hold, transition, expire


def bundle(db, index):
    key = f"B{index}"
    db.query("insert into orders values(:run,:key,1,20,1,1,1,2)", key=key)
    return db.query(
        "insert into bundles(run_id,version,code,status) values(:run,1,:key,'BUILDING') returning id",
        key=key,
    ).scalar_one()


def test_concurrent(service, run):
    engine = service.app.state.engine
    rid = run.split("/")[-1]

    def acquire(i):
        with engine.begin() as conn:
            db = Store(conn, rid)
            bid = bundle(db, i)
            try:
                hold(db, bid, [("S1", 10, None)], 10)
                transition(db, bid, "HELD", "COMMITTED")
                return True
            except Conflict:
                return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(acquire, range(50))) == 18
    with engine.connect() as conn:
        assert Store(conn, rid).one(
            "select held,committed from resource_buckets where run_id=:run and resource='S1'"
        ) == dict(held=0, committed=180)


def test_rollback_expiry(service, run):
    with service.app.state.engine.begin() as conn:
        db = Store(conn, run.split("/")[-1])
        bid = bundle(db, 1)
        for fail in ("CASING", "L1/2", "M1/1", "S1"):
            legs = [
                (k, 1000 if k == fail else 5, None)
                for k in ("CASING", "L1/2", "M1/1", "S1")
            ]
            with pytest.raises(Conflict):
                hold(db, bid, legs, 10)
            assert (
                db.query(
                    "select sum(held) from resource_buckets where run_id=:run"
                ).scalar()
                == 0
            )
        hold(db, bid, [("S1", 1, None)], 10)
        with pytest.raises(Conflict):
            transition(db, bid, "HELD", "COMMITTED", 10)
        expire(db, 10)
        assert (
            db.query(
                "select sum(held) from resource_buckets where run_id=:run"
            ).scalar()
            == 0
        )
