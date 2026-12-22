"""One transaction per command, one locked run row per simulation."""

from collections import Counter
from dataclasses import asdict
import hashlib
import json
from ..schemas import Scenario
from ..infrastructure import Conflict
from ..reservations import capacity, hold, transition, expire
from .planner import Planner, limits, orders


def initialize(db, scenario, seed):
    db.run = db.query(
        """insert into runs(scenario_id,seed,config) values(:sid,:seed,:config) returning id""",
        sid=scenario["id"],
        seed=seed,
        config=scenario["config"],
    ).scalar_one()
    c = Scenario(**scenario["config"])
    capacity(db, limits(c))
    for key, role in (
        ("S1", "supplier"),
        ("S2", "supplier"),
        ("M1", "manufacturer"),
        ("L1", "logistics"),
        ("L2", "logistics"),
        ("R1", "retailer"),
        ("R2", "retailer"),
    ):
        agent = db.query(
            "insert into agents(run_id,code,role) values(:run,:code,:role) returning id",
            code=key,
            role=role,
        ).scalar_one()
        with db.scope(agent):
            db.query(
                "insert into agent_private values(:agent,:policy)",
                agent=agent,
                policy={},
            )
    db.event("run.created", {"seed": seed})


def audit(db, p, cause, previous):
    agents = {
        r["code"]: r["id"]
        for r in db.rows("select id,code from agents where run_id=:run")
    }
    ids = {
        k: v["agreement"]
        for k, v in previous.items()
        if k in p.prices and "agreement" in v
    }
    for key, t, buyer, seller in p.threads:
        active = p.deals.get(key) is t
        if active:
            t.confirm_bundle(True)
        nid = db.query(
            """insert into negotiations(run_id,version,code,buyer,seller,status)
            values(:run,:v,:code,:b,:s,:status) returning id""",
            v=p.version,
            code=t.key,
            b=buyer.id,
            s=seller.id,
            status=t.status,
        ).scalar_one()
        parent = db.event(
            "negotiation.started",
            dict(id=str(nid), buyer=buyer.id, seller=seller.id, subject=key),
            cause,
        )
        for m in t.history:
            terms = (
                None
                if not m.terms
                else dict(
                    quantity=m.terms.quantity, unit_price=m.terms.price, day=m.terms.day
                )
            )
            mid = db.query(
                """insert into messages(negotiation_id,seq,sender,recipient,type,terms,tick)
               values(:nid,:seq,:sender,:recipient,:kind,:terms,:tick) returning id""",
                nid=nid,
                seq=m.seq,
                sender=m.sender,
                recipient=m.recipient,
                kind=m.type.value,
                terms=terms,
                tick=p.tick,
            ).scalar_one()
            if m.sender != "SYSTEM":
                actor = buyer if m.sender == buyer.id else seller
                aid = agents[actor.id]
                with db.scope(aid):
                    db.query(
                        "update agent_private set policy=policy || :policy where agent_id=:aid",
                        policy={t.key: asdict(actor.policy)},
                        aid=aid,
                    )
                    db.query(
                        "insert into agent_decisions values(:aid,:mid,:utility,:reason)",
                        aid=aid,
                        mid=mid,
                        utility=actor.evaluate(m.terms) if terms else None,
                        reason=m.type.value,
                    )
            db.event(
                "message.sent",
                dict(
                    negotiation_id=str(nid),
                    seq=m.seq,
                    sender=m.sender,
                    recipient=m.recipient,
                    type=m.type.value,
                    terms=terms,
                ),
                parent,
            )
        if active:
            a = t.agreement.terms
            old = ids.get(key)
            if old and not p.prices[key].get("retained"):
                db.query(
                    "update agreements set status='SUPERSEDED' where id=:id", id=old
                )
            ids[key] = str(
                db.query(
                    """insert into agreements(negotiation_id,version,qty,price,day,status,supersedes_id)
                 values(:nid,:v,:q,:price,:day,'COMMITTED',:old) returning id""",
                    nid=nid,
                    v=p.version,
                    q=a.quantity,
                    price=a.price,
                    day=a.day,
                    old=old if not p.prices[key].get("retained") else None,
                ).scalar_one()
            )
        else:
            db.event("negotiation.closed", dict(status=t.status, subject=key), parent)
    for key, aid in ids.items():
        p.prices[key]["agreement"] = aid
    return ids


def freeze(db, tick):
    for s in db.rows(
        """select s.id from shipments s join bundles b on b.id=s.bundle_id
      where b.run_id=:run and s.status='PLANNED' and s.dispatch_day<=:tick order by s.id for update""",
        tick=tick,
    ):
        for leg in db.rows(
            """update reservations set status='CONSUMED' where shipment_id=:id and status='COMMITTED'
              returning resource,qty""",
            id=s["id"],
        ):
            db.query(
                """update resource_buckets set committed=committed-:q, consumed=consumed+:q
                  where run_id=:run and resource=:key""",
                q=leg["qty"],
                key=leg["resource"],
            )
        db.query("update shipments set status='DISPATCHED' where id=:id", id=s["id"])
        db.event("shipment.dispatched", {"id": str(s["id"])})
    db.query(
        """update shipments s set status='DELIVERED' from bundles b where b.id=s.bundle_id and b.run_id=:run
        and s.status='DISPATCHED' and arrive_day<=:day""",
        day=tick,
    )
    expire(db, tick)


def current(db):
    return db.rows("""select b.code as retailer,s.supplier,s.carrier,s.qty,s.dispatch_day,s.arrive_day,s.status
        from shipments s join bundles b on b.id=s.bundle_id where b.run_id=:run and s.status!='CANCELLED'
        order by b.code,s.dispatch_day,s.supplier,s.carrier""")


def remaining_contracts(db, previous):
    """Recover still-live quantities per agreement, excluding consumed shipments."""
    groups = {}
    for r in db.rows("""select split_part(r.resource,'/',1) subject,a.id,a.price,sum(r.qty) qty
         from reservations r join agreements a on r.agreement_id=a.id
         where r.run_id=:run and r.status='COMMITTED'
         group by 1,a.id,a.price,a.version order by a.version,a.id"""):
        groups.setdefault(r["subject"], []).append([str(r["id"]), r["qty"], r["price"]])
    for key in list(previous):
        if key.startswith("R"):
            continue
        parts = groups.get(key, [])
        if not parts:
            previous.pop(key)
            continue
        n = sum(part[1] for part in parts)
        previous[key].update(
            qty=n,
            price=(sum(q * price for _, q, price in parts) + n // 2) // n,
            parts=parts,
        )
    return groups


def allocate_legs(lot, contracts):
    legs = []
    for resource, n in lot.resources().items():
        key = resource.split("/")[0]
        if key == "M1":
            legs.append((resource, n, None))
            continue
        for part in contracts[key]:
            qty = min(n, part[1])
            if qty:
                legs.append((resource, qty, part[0]))
                part[1] -= qty
                n -= qty
        if n:
            raise Conflict("uncovered resource commitment")
    return legs


def rebuild(db, run, c, cause=None, protect_cost=False):
    version, tick = run["version"], run["tick"]
    previous = {}
    if version > 1:
        previous = db.one(
            "select snapshot from metrics where run_id=:run and version=:v",
            v=version - 1,
        )["snapshot"]["prices"]
    remaining_contracts(db, previous)
    for b in db.rows("""select b.id,b.code from bundles b join orders o using(run_id,version,code)
       where run_id=:run and status='COMMITTED' order by o.priority,o.latest desc,b.code"""):
        if db.query(
            "select 1 from reservations where bundle_id=:id and status='COMMITTED' limit 1",
            id=b["id"],
        ).scalar():
            transition(db, b["id"], "COMMITTED", "RELEASED")
            db.event("reservation.released", {"order": b["code"]}, cause)
        db.query(
            "update shipments set status='CANCELLED' where bundle_id=:id and status='PLANNED'",
            id=b["id"],
        )
        db.query("update bundles set status='SUPERSEDED' where id=:id", id=b["id"])
    # Capacity changes are forward-looking for dated factory and delivery slots.
    new_limits = {
        k: v
        for k, v in limits(c).items()
        if "/" not in k or int(k.split("/")[1]) > tick - int(k.startswith("M1/"))
    }
    capacity(db, new_limits)
    available = {
        r["resource"]: r["remaining"]
        for r in db.rows("""select resource,capacity-consumed as remaining
                from resource_buckets where run_id=:run""")
    }
    frozen = Counter()
    for s in current(db):
        frozen[s["retailer"]] += s["qty"]
    p = Planner(c, version, tick, available, frozen, previous).build()
    if protect_cost and p.blocked:
        raise Conflict("cost amendment failed; previous commitments retained")
    ids = audit(db, p, cause, previous)
    contracts = {}
    for key, item in p.prices.items():
        if key.startswith("R"):
            continue
        contracts[key] = [part.copy() for part in item["parts"]]
        if item["qty"] > item["retained"]:
            contracts[key].append([ids[key], item["qty"] - item["retained"]])
    for o in orders(c):
        db.query(
            "insert into orders values(:run,:code,:v,:q,:floor,:priority,:preferred,:latest)",
            code=o.id,
            v=version,
            q=o.quantity,
            floor=o.floor,
            priority=o.priority,
            preferred=o.preferred,
            latest=o.latest,
        )
        lots = [lot for lot in p.lots if lot.order == o.id]
        if not lots:
            continue
        bundle = db.query(
            """insert into bundles(run_id,version,code,status,retail_id)
            values(:run,:v,:code,'BUILDING',:aid) returning id""",
            v=version,
            code=o.id,
            aid=ids[o.id],
        ).scalar_one()
        for lot in lots:
            ship = db.query(
                """insert into shipments(bundle_id,carrier,supplier,qty,dispatch_day,arrive_day,status)
                values(:bundle,:carrier,:supplier,:q,:day,:arrival,'PLANNED') returning id""",
                bundle=bundle,
                carrier=lot.carrier,
                supplier=lot.supplier,
                q=lot.qty,
                day=lot.day + 1,
                arrival=lot.arrival,
            ).scalar_one()
            legs = allocate_legs(lot, contracts)
            hold(db, bundle, legs, tick + 20, ship)
        transition(db, bundle, "HELD", "COMMITTED", tick)
        db.query("update bundles set status='COMMITTED' where id=:id", id=bundle)
        db.event(
            "bundle.committed",
            dict(order=o.id, quantity=sum(lot.qty for lot in lots)),
            cause,
        )
    allocations = current(db)
    db.query("""update agreements a set status='CANCELLED' from negotiations n
       where n.id=a.negotiation_id and n.run_id=:run and a.status='COMMITTED'
       and not exists (select from reservations r where r.agreement_id=a.id and r.status in ('COMMITTED','CONSUMED'))
       and not exists (select from bundles b join shipments s on s.bundle_id=b.id
           where b.retail_id=a.id and s.status!='CANCELLED')""")
    fills = Counter()
    for row in allocations:
        fills[row["retailer"]] += row["qty"]
    unmet = {o.id: max(0, o.quantity - fills[o.id]) for o in orders(c)}
    demand = c.r1 + c.r2
    filled = demand - sum(unmet.values())
    fallbacks = {}
    for order in orders(c):
        rows = [s for s in allocations if s["retailer"] == order.id]
        rungs = []
        if any(s["carrier"] == "L2" or s["supplier"] == "S2" for s in rows):
            rungs.append("alternate")
        if len(rows) > 1:
            rungs.append("split")
        if any(s["arrive_day"] > order.preferred for s in rows):
            rungs.append("later")
        if unmet[order.id]:
            rungs.append("partial" if rows else "unmet")
        if rungs:
            fallbacks[order.id] = rungs
            db.event("order.fallback", dict(order=order.id, rungs=rungs), cause)
    result = dict(
        filled=filled,
        demand=demand,
        fulfilment=filled / demand if demand else 1,
        unmet=unmet,
        allocations=dict(fills),
        fallbacks=fallbacks,
        fallback_rate=len(fallbacks) / len(unmet) if unmet else 0,
        threads=len(p.threads),
        failed=sum(t.status != "AGREED" for _, t, _, _ in p.threads),
        messages=sum(len(t.history) for _, t, _, _ in p.threads),
    )
    config = c.model_dump()
    inputs = dict(
        config=config,
        seed=run["seed"],
        tick=tick,
        frozen=dict(frozen),
        frozen_shipments=[s for s in allocations if s["status"] != "PLANNED"],
    )
    digest = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    db.query(
        "insert into metrics values(:run,:v,:digest,:snapshot,:result)",
        v=version,
        digest=digest,
        snapshot=dict(inputs=inputs, prices=p.prices, allocations=allocations),
        result=result,
    )
    db.query(
        "update runs set status='STABLE',config=:config where id=:run", config=config
    )
    db.event("run.stable", result, cause)
    return result


def command(db, action):
    run = db.lock()
    if run["status"] == "COMPLETED":
        raise Conflict("run is complete")
    if action == "pause":
        if run["status"] != "STABLE":
            raise Conflict("only a stable run can pause")
        db.query("update runs set status='PAUSED' where id=:run")
        db.event("run.paused", {})
    elif run["status"] == "CREATED":
        rebuild(db, run, Scenario(**run["config"]), db.event("run.negotiating", {}))
    elif action == "start":
        if run["status"] != "PAUSED":
            raise Conflict("run already started")
        db.query("update runs set status='STABLE' where id=:run")
        db.event("run.resumed", {})
    else:
        tick = run["tick"] + 1
        freeze(db, tick)
        status = "COMPLETED" if tick >= 6 else run["status"]
        db.query(
            "update runs set tick=:tick,status=:status where id=:run",
            tick=tick,
            status=status,
        )
        db.event("run.stepped", dict(tick=tick, status=status))


def disrupt(db, shock, key):
    run = db.lock()
    body = shock.model_dump()
    prior = db.rows(
        "select id,request,version from disruptions where run_id=:run and key=:key",
        key=key,
    )
    if prior:
        old = prior[0]
        if old.pop("request") != body:
            raise Conflict("key reused with different input")
        return old
    if run["status"] != "STABLE" or run["version"] != shock.expected_version:
        raise Conflict("stale version or inactive run")
    config = run["config"]
    if shock.type == "SUPPLY_CUT" and shock.new_value >= config[shock.field]:
        raise Conflict("expected a decrease")
    config[shock.field] = shock.new_value
    c = Scenario(**config)
    run = db.one(
        "update runs set version=version+1,status='REPLANNING' where id=:run returning *"
    )
    did = db.query(
        "insert into disruptions(run_id,key,request,version) values(:run,:key,:body,:v) returning id",
        key=key,
        body=body,
        v=run["version"],
    ).scalar_one()
    cause = db.event(
        "disruption.received", dict(id=str(did), type=shock.type, target=body["target"])
    )
    outcome = rebuild(db, run, c, cause, protect_cost=shock.type == "COST")
    db.query(
        "insert into replanning_runs values(:did,:result)", did=did, result=outcome
    )
    db.event(
        "disruption.partial"
        if sum(outcome["unmet"].values())
        else "disruption.resolved",
        dict(id=str(did)),
        cause,
    )
    return dict(id=did, version=run["version"])
