"""Bucket locks and all-or-nothing holds. Caller owns the outer transaction."""

from ..infrastructure import Conflict, Store
from ..domain import natural


def capacity(db: Store, limits):
    for key, value in sorted(limits.items()):
        natural(value)
        ok = db.query(
            """insert into resource_buckets(run_id,resource,capacity) values(:run,:key,:value)
          on conflict(run_id,resource) do update set capacity=excluded.capacity
          where resource_buckets.held+resource_buckets.committed+resource_buckets.consumed<=excluded.capacity""",
            key=key,
            value=value,
        )
        if not ok.rowcount:
            raise Conflict("capacity below protected allocations")


def check_transport(db, bundle, shipment, resource, agreement, qty):
    """The caller has locked this run's dated carrier bucket via UPDATE."""
    covered = db.query(
        """
        select d.quantity >= :qty + (
            select coalesce(sum(r.qty),0) from reservations r
            where r.agreement_id=a.id and r.resource=:resource
            and r.status in ('HELD','COMMITTED','CONSUMED')
        )
        from shipments s
        join agreement_dispatches d on d.dispatch_day=s.dispatch_day and d.arrive_day=s.arrive_day
        join agreements a on a.id=d.agreement_id
        join negotiations n on n.id=a.negotiation_id
        where s.id=:shipment and s.bundle_id=:bundle and s.status='PLANNED'
          and n.run_id=:run and n.seller=s.carrier and :resource=s.carrier||'/'||s.dispatch_day
          and a.id=:agreement and a.status in ('VALIDATED','COMMITTED') and not d.reconstructed
    """,
        bundle=bundle,
        shipment=shipment,
        resource=resource,
        agreement=agreement,
        qty=qty,
    ).scalar()
    if not covered:
        raise Conflict("transport schedule does not cover this dispatch")


def hold(db: Store, bundle, legs, expires, shipment=None):
    natural(expires)
    with db.conn.begin_nested():
        if not db.query(
            """select id from bundles where run_id=:run and id=:id and status='BUILDING' for update""",
            id=bundle,
        ).scalar():
            raise Conflict("bundle is not open")
        for resource, qty, agreement in sorted(legs, key=lambda leg: leg[0]):
            natural(qty, minimum=1)
            if not db.query(
                """update resource_buckets set held=held+:qty where run_id=:run and resource=:key
             and held+committed+consumed+:qty<=capacity""",
                key=resource,
                qty=qty,
            ).rowcount:
                raise Conflict("insufficient capacity")
            if resource.startswith("L"):
                check_transport(db, bundle, shipment, resource, agreement, qty)
            db.query(
                """insert into reservations(run_id,bundle_id,resource,qty,agreement_id,status,expires_tick,shipment_id)
            values(:run,:bundle,:key,:qty,:agreement,'HELD',:expires,:shipment)""",
                bundle=bundle,
                key=resource,
                shipment=shipment,
                qty=qty,
                agreement=agreement,
                expires=expires,
            )


def transition(db, bundle, source, target, tick=0):
    allowed = {
        ("HELD", "COMMITTED"),
        ("HELD", "RELEASED"),
        ("COMMITTED", "RELEASED"),
        ("COMMITTED", "CONSUMED"),
    }
    if (source, target) not in allowed:
        raise Conflict("illegal reservation transition")
    with db.conn.begin_nested():
        db.one(
            "select id from bundles where run_id=:run and id=:id for update", id=bundle
        )
        rows = db.rows(
            """select * from reservations where run_id=:run and bundle_id=:bundle and status=:source
         order by resource,id for update""",
            bundle=bundle,
            source=source,
        )
        if not rows:
            raise Conflict("no matching reservations")
        if (
            target == "COMMITTED"
            and db.query(
                """
            select 1 from shipments s where s.bundle_id=:bundle and s.status='PLANNED'
            and s.qty != (select coalesce(sum(r.qty),0) from reservations r
               where r.shipment_id=s.id and r.bundle_id=s.bundle_id and r.status='HELD'
               and r.resource=s.carrier||'/'||s.dispatch_day) limit 1
        """,
                bundle=bundle,
            ).scalar()
        ):
            raise Conflict("shipment quantity does not match carrier holds")
        for r in rows:
            if target == "COMMITTED" and r["expires_tick"] <= tick:
                raise Conflict("expired hold")
            move = "" if target == "RELEASED" else f", {target}={target}+:qty"
            db.query(
                f"""update resource_buckets set {source}={source}-:qty {move}
              where run_id=:run and resource=:key""",
                qty=r["qty"],
                key=r["resource"],
            )
        db.query(
            """update reservations set status=:target where bundle_id=:bundle and status=:source""",
            bundle=bundle,
            target=target,
            source=source,
        )


def expire(db, tick):
    for row in db.rows(
        """select distinct bundle_id from reservations where run_id=:run and status='HELD'
       and expires_tick<=:tick order by bundle_id""",
        tick=tick,
    ):
        transition(db, row["bundle_id"], "HELD", "RELEASED")
        db.query("update bundles set status='FAILED' where id=:id", id=row["bundle_id"])
