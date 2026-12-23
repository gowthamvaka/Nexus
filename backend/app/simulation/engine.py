"""One transaction per command, one locked run row per simulation."""

from collections import Counter
from dataclasses import asdict
import hashlib
import json
from ..schemas import Scenario
from ..domain import TransportTerms
from ..infrastructure import Conflict
from ..reservations import capacity, hold, transition, expire
from .planner import Planner, limits, orders, WINDOW_VERSION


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


def audit_messages(db, p, t, buyer, seller, agents, nid, parent, messages):
    for m in messages:
        terms = (
            None
            if not m.terms
            else dict(
                quantity=m.terms.quantity, unit_price=m.terms.price, day=m.terms.day
            )
        )
        if isinstance(m.terms, TransportTerms):
            terms["schedule"] = [asdict(slot) for slot in m.terms.schedule]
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
            previous = t.history[m.seq - 2].terms if m.seq > 1 else None
            reason = {
                "ACCEPT": "TERMS_ACCEPTED",
                "OFFER": "OPENING_OFFER",
                "COUNTEROFFER": "COUNTER_PROPOSED",
                "REQUEST": "REQUEST_SENT",
                "WITHDRAW": "WITHDRAWN",
            }.get(m.type.value)
            if m.type.value == "REJECT":
                if m.seq in t.decision_evidence:
                    reason = "AGENT_REJECTED"
                else:
                    reason = actor.constraint_reason(previous)
                    if reason == "TERMS_FEASIBLE":
                        reason = "ASPIRATION_NOT_MET"
            if t.decision_sources.get(m.seq) == "GEMINI":
                reason = "GEMINI_" + (reason or "OTHER")
            evidence = t.decision_evidence.get(m.seq)
            if evidence is None:
                evidence = dict(
                    source="POLICY",
                    provider="none",
                    model="none",
                    prompt_version="offline-policy",
                    round=m.seq,
                    explanation="The offline policy selected this action.",
                    validation="VALID",
                    fallback=False,
                    attempts=1,
                    context={"history_messages": m.seq - 1},
                )
            db.query(
                """insert into decision_evidence
                (message_id,source,provider,model,prompt_version,round,explanation,
                 validation,fallback,attempts,context)
                values(:mid,:source,:provider,:model,:prompt_version,:round,:explanation,
                       :validation,:fallback,:attempts,:context)""",
                mid=mid,
                **{
                    k: evidence[k]
                    for k in (
                        "source",
                        "provider",
                        "model",
                        "prompt_version",
                        "round",
                        "explanation",
                        "validation",
                        "fallback",
                        "attempts",
                        "context",
                    )
                },
            )
            db.query(
                "insert into decision_explanations values(:mid,:reason)",
                mid=mid,
                reason=reason or "OTHER",
            )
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
                    reason=reason or "OTHER",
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
        if not active and t.status == "PREPARED":
            t.status = "WITHDRAWN"
            t.termination_reason = "PLAN_WITHDRAWN"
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
        audit_messages(db, p, t, buyer, seller, agents, nid, parent, t.history)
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
                 values(:nid,:v,:q,:price,:day,'VALIDATED',:old) returning id""",
                    nid=nid,
                    v=p.version,
                    q=a.quantity,
                    price=a.price,
                    day=a.day,
                    old=old if not p.prices[key].get("retained") else None,
                ).scalar_one()
            )
            if isinstance(a, TransportTerms):
                for slot in a.schedule:
                    db.query(
                        """insert into agreement_dispatches(agreement_id,dispatch_day,arrive_day,quantity)
                        values(:aid,:dispatch_day,:arrive_day,:quantity)""",
                        aid=ids[key],
                        **asdict(slot),
                    )
        else:
            db.event("negotiation.closed", dict(status=t.status, subject=key), parent)
    for key, aid in ids.items():
        p.prices[key]["agreement"] = aid
    return ids


def accept_holds(db, p, ids):
    """Accept prepared terms only when their exact quantities are held."""
    agents = {
        r["code"]: r["id"]
        for r in db.rows("select id,code from agents where run_id=:run")
    }
    for key, t, buyer, seller in p.threads:
        if p.deals.get(key) is not t:
            continue
        aid = ids[key]
        nid = db.one(
            "select id from negotiations where run_id=:run and version=:v and code=:code",
            v=p.version,
            code=t.key,
        )["id"]

        def validate(agreement):
            terms = agreement.terms
            row = db.one("select * from agreements where id=:aid for update", aid=aid)
            if (row["status"], row["qty"], row["price"], row["day"]) != (
                "VALIDATED",
                terms.quantity,
                terms.price,
                terms.day,
            ):
                return False
            if key.startswith("R"):
                held = db.query(
                    """
                    select coalesce(sum(s.qty),0) from shipments s
                    join bundles b on b.id=s.bundle_id
                    where b.run_id=:run and b.retail_id=:aid and b.status='BUILDING'
                      and s.status='PLANNED' and exists (
                        select from reservations r where r.shipment_id=s.id and r.status='HELD')
                """,
                    aid=aid,
                ).scalar_one()
            else:
                held = db.query(
                    """
                    select coalesce(sum(qty),0) from reservations
                    where run_id=:run and agreement_id=:aid and status='HELD'
                """,
                    aid=aid,
                ).scalar_one()
            return held == terms.quantity

        count = len(t.history)
        if not t.accept_prepared(validate):
            raise Conflict("agreement resource hold failed")
        t.confirm_bundle(True)
        db.query("update agreements set status='COMMITTED' where id=:aid", aid=aid)
        db.query("update negotiations set status='AGREED' where id=:nid", nid=nid)
        audit_messages(db, p, t, buyer, seller, agents, nid, None, t.history[count:])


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
    reconcile_agreements(db)
    expire(db, tick)


def reconcile_agreements(db):
    """Close agreements once their linked shipments have reached a final state."""
    rows = db.rows("""
        select a.id, a.qty,
          case when n.buyer like 'R%' then coalesce((
            select sum(s.qty) from shipments s join bundles b on b.id=s.bundle_id
            where b.retail_id=a.id and s.status='DELIVERED'
          ),0) else coalesce((
            select sum(r.qty) from reservations r join shipments s on s.id=r.shipment_id
            where r.agreement_id=a.id and r.status='CONSUMED' and s.status='DELIVERED'
          ),0) end delivered,
          case when n.buyer like 'R%' then exists(
            select from shipments s join bundles b on b.id=s.bundle_id
            where b.retail_id=a.id and s.status in ('PLANNED','DISPATCHED')
          ) else exists(
            select from reservations r join shipments s on s.id=r.shipment_id
            where r.agreement_id=a.id and r.status in ('COMMITTED','CONSUMED')
              and s.status in ('PLANNED','DISPATCHED')
          ) end pending
        from agreements a join negotiations n on n.id=a.negotiation_id
        where n.run_id=:run and a.status='COMMITTED'
        order by a.id for update of a
    """)
    for row in rows:
        if row["delivered"] >= row["qty"]:
            status = "FULFILLED"
        elif row["pending"]:
            continue
        else:
            status = "PARTIALLY_FULFILLED" if row["delivered"] else "CANCELLED"
        db.query(
            "update agreements set status=:status where id=:id",
            status=status,
            id=row["id"],
        )
        db.event(
            "agreement.closed",
            dict(id=str(row["id"]), status=status, delivered=int(row["delivered"])),
        )


def inventory_audit(db):
    """Compare bucket balances with their underlying reservation ledger."""
    return db.rows("""
      select b.resource,b.held,b.committed,b.consumed,
        coalesce(sum(r.qty) filter(where r.status='HELD'),0) ledger_held,
        coalesce(sum(r.qty) filter(where r.status='COMMITTED'),0) ledger_committed,
        coalesce(sum(r.qty) filter(where r.status='CONSUMED'),0) ledger_consumed
      from resource_buckets b left join reservations r
        on r.run_id=b.run_id and r.resource=b.resource
      where b.run_id=:run group by b.resource,b.held,b.committed,b.consumed
      having b.held != coalesce(sum(r.qty) filter(where r.status='HELD'),0)
        or b.committed != coalesce(sum(r.qty) filter(where r.status='COMMITTED'),0)
        or b.consumed != coalesce(sum(r.qty) filter(where r.status='CONSUMED'),0)
      order by b.resource
    """)


def current(db):
    return db.rows("""select b.code as retailer,s.supplier,s.carrier,s.qty,s.dispatch_day,s.arrive_day,s.status
        from shipments s join bundles b on b.id=s.bundle_id where b.run_id=:run and s.status!='CANCELLED'
        order by b.code,s.dispatch_day,s.supplier,s.carrier""")


def remaining_contracts(db, previous, carried):
    """Recover still-live quantities per agreement, excluding consumed shipments."""
    groups = {}
    for r in db.rows(
        """select split_part(r.resource,'/',1) subject,a.id,a.price,sum(r.qty) qty,d.dispatch_day
         from reservations r join agreements a on r.agreement_id=a.id
         join negotiations n on n.id=a.negotiation_id
         left join agreement_dispatches d on d.agreement_id=a.id
             and r.resource=n.seller||'/'||d.dispatch_day and not d.reconstructed
         where r.run_id=:run and r.status='COMMITTED' and not (r.bundle_id=any(cast(:kept as uuid[])))
           and (r.resource not like 'L%' or d.dispatch_day is not null)
         group by 1,a.id,a.price,a.version,d.dispatch_day
         order by a.version,d.dispatch_day,a.id""",
        kept=carried,
    ):
        groups.setdefault(r["subject"], []).append(
            [str(r["id"]), r["qty"], r["price"], r["dispatch_day"]]
        )
    for key in set(previous) | groups.keys():
        if key.startswith("R"):
            continue
        parts = groups.get(key, [])
        if not parts:
            previous.pop(key)
            continue
        n = sum(part[1] for part in parts)
        previous.setdefault(key, {}).update(
            qty=n,
            price=(sum(q * price for _, q, price, _ in parts) + n // 2) // n,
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
        for part in contracts.get(resource, ()):
            qty = min(n, part[1])
            if qty:
                legs.append((resource, qty, part[0]))
                part[1] -= qty
                n -= qty
        if n:
            raise Conflict("uncovered resource commitment")
    return legs


def affected_orders(db, c, shock, snapshot):
    """Keep fulfilled orders unless their own demand, costs or capacity require repair."""
    affected = set()
    if shock.type == "DEMAND":
        affected.add(shock.target.agent)
    if shock.type == "COST":
        resource = "CASING" if shock.field == "casing_cost" else shock.target.agent
        affected.update(
            r["code"]
            for r in db.rows(
                """
            select distinct b.code from bundles b join reservations r on r.bundle_id=b.id
            where b.run_id=:run and r.status='COMMITTED'
            and split_part(r.resource,'/',1)=:resource""",
                resource=resource,
            )
        )
    # All consumers of an oversubscribed bucket compete for the reduced capacity.
    bounds = limits(c)
    for row in db.rows("""select distinct b.code,r.resource,k.consumed+k.committed+k.held as used
        from bundles b join reservations r on b.id=r.bundle_id
        join resource_buckets k on k.run_id=r.run_id and k.resource=r.resource
        where b.run_id=:run and r.status='COMMITTED'"""):
        if row["used"] > bounds[row["resource"]]:
            affected.add(row["code"])
    # Reconsider short orders when more stock or freed capacity might help.
    filled = Counter()
    for lot in snapshot["allocations"]:
        filled[lot["retailer"]] += lot["qty"]
    old = snapshot["inputs"]["config"][shock.field]
    frees_capacity = (
        shock.new_value < old
        if shock.type in ("DEMAND", "COST")
        else shock.new_value > old
    )
    if frees_capacity:
        affected.update(o.id for o in orders(c) if filled[o.id] < o.quantity)
    return affected


def retailer_spending(db):
    return {
        r["buyer"]: int(r["spent"])
        for r in db.rows("""
            select n.buyer,sum(s.qty*a.price) spent from shipments s
            join bundles b on b.id=s.bundle_id
            join agreements a on a.id=b.retail_id
            join negotiations n on n.id=a.negotiation_id
            where b.run_id=:run and s.status in ('PLANNED','DISPATCHED','DELIVERED')
            group by n.buyer
        """)
    }


def rebuild(db, run, c, cause=None, shock=None):
    version, tick = run["version"], run["tick"]
    previous = {}
    carried = []
    affected = set()
    if version > 1:
        snapshot = db.one(
            "select snapshot from metrics where run_id=:run and version=:v",
            v=version - 1,
        )["snapshot"]
        previous = snapshot["prices"]
        shocks = shock if isinstance(shock, list) else [shock]
        affected = set().union(*(affected_orders(db, c, s, snapshot) for s in shocks))
        carried = [
            str(b["id"])
            for b in db.rows("""
            select id,code from bundles where run_id=:run and status='COMMITTED'""")
            if b["code"] not in affected
        ]
    remaining_contracts(db, previous, carried)
    for b in db.rows("""select b.id,b.code from bundles b join orders o using(run_id,version,code)
       where run_id=:run and status='COMMITTED' order by o.priority,o.latest desc,b.code"""):
        if b["code"] not in affected:
            continue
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
    prior_limits = limits(Scenario(**run["config"]))
    new_limits = {
        k: v
        for k, v in limits(c).items()
        if prior_limits[k] != v
        and ("/" not in k or int(k.split("/")[1]) > tick - int(k.startswith("M1/")))
    }
    capacity(db, new_limits)
    available = {
        r["resource"]: r["remaining"]
        for r in db.rows("""select resource,capacity-consumed-committed-held as remaining
                from resource_buckets where run_id=:run""")
    }
    frozen = Counter()
    fixed = Counter()
    for s in current(db):
        fixed[s["retailer"]] += s["qty"]
        if s["status"] != "PLANNED":
            frozen[s["retailer"]] += s["qty"]
    procurement_spend = db.query("""
      select coalesce(sum(r.qty*a.price),0) from reservations r
      join agreements a on a.id=r.agreement_id join negotiations n on n.id=a.negotiation_id
      where r.run_id=:run and n.buyer='M1' and r.status in ('COMMITTED','CONSUMED')
    """).scalar_one()
    budget = (
        None
        if c.procurement_budget is None
        else max(0, c.procurement_budget - int(procurement_spend))
    )
    retailer_limits = {"R1": c.retailer1_budget, "R2": c.retailer2_budget}
    retained_spend = retailer_spending(db)
    retailer_budgets = {
        key: None if limit is None else max(0, limit - retained_spend.get(key, 0))
        for key, limit in retailer_limits.items()
    }
    shocks = shock if isinstance(shock, list) else ([shock] if shock else [])
    memory = {}
    if version > 1:
        for agent in db.rows("select id,code from agents where run_id=:run"):
            with db.scope(agent["id"]):
                rows = db.rows(
                    """select n.code,n.version,m.type,m.terms,
                    (select coalesce(jsonb_agg(jsonb_build_object(
                        'action',x.type,'terms',case when x.terms is null then null else
                        jsonb_build_object('quantity',x.terms->'quantity',
                          'price',x.terms->'unit_price','day',x.terms->'day') end
                      ) order by x.seq), '[]'::jsonb)
                     from (select other.seq,other.type,other.terms from messages other
                           where other.negotiation_id=n.id and other.sender<>:actor
                             and other.sender<>'SYSTEM' order by other.seq desc limit 4) x
                    ) as received from agent_decisions d
                    join messages m on m.id=d.message_id
                    join negotiations n on n.id=m.negotiation_id
                    where d.agent_id=:aid and n.run_id=:run
                    order by n.version desc,m.seq desc limit 8""",
                    aid=agent["id"],
                    actor=agent["code"],
                )
            memory[agent["code"]] = [
                dict(
                    subject=r["code"],
                    version=r["version"],
                    actions=[dict(action=r["type"], terms=r["terms"])],
                    received=r["received"],
                )
                for r in reversed(rows)
            ]
    p = Planner(
        c,
        version,
        tick,
        available,
        fixed,
        previous,
        budget_available=budget,
        retailer_budgets=retailer_budgets,
        disruptions=shocks,
        memory=memory,
    )
    if shock:
        p.demand = [o for o in p.demand if o.id in affected]
    p.build()
    for decision in p.routing_decisions:
        db.event(
            "planning.routing_decision",
            dict(agent="M1", version=version, **decision),
            cause,
        )
    if any(s.type == "COST" for s in shocks) and p.blocked:
        raise Conflict("cost amendment failed; previous commitments retained")
    ids = audit(db, p, cause, previous)
    for key, item in previous.items():
        if key.startswith("R") and key not in affected:
            p.prices[key] = item
    contracts = {}
    for key, item in p.prices.items():
        if key.startswith("R"):
            continue
        for aid, qty, _, dispatch in item["parts"]:
            resource = key if dispatch is None else f"{key}/{dispatch}"
            contracts.setdefault(resource, []).append([aid, qty])
        if item["qty"] > item["retained"]:
            terms = p.deals[key].agreement.terms
            if isinstance(terms, TransportTerms):
                for slot in terms.schedule:
                    contracts.setdefault(f"{key}/{slot.dispatch_day}", []).append(
                        [ids[key], slot.quantity]
                    )
            else:
                contracts.setdefault(key, []).append(
                    [ids[key], item["qty"] - item["retained"]]
                )
    bundles = []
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
        bundles.append((bundle, o.id, sum(lot.qty for lot in lots)))
    accept_holds(db, p, ids)
    for bundle, code, quantity in bundles:
        transition(db, bundle, "HELD", "COMMITTED", tick)
        db.query("update bundles set status='COMMITTED' where id=:id", id=bundle)
        db.event(
            "bundle.committed",
            dict(order=code, quantity=quantity),
            cause,
        )
    if c.procurement_budget is not None:
        spent = int(
            db.query("""
          select coalesce(sum(r.qty*a.price),0) from reservations r
          join agreements a on a.id=r.agreement_id join negotiations n on n.id=a.negotiation_id
          where r.run_id=:run and n.buyer='M1' and r.status in ('COMMITTED','CONSUMED')
        """).scalar_one()
        )
        if spent > c.procurement_budget:
            raise Conflict("procurement budget exceeded")
        agent = db.one("select id from agents where run_id=:run and code='M1'")["id"]
        with db.scope(agent):
            db.query(
                "update agent_private set policy=policy || :state where agent_id=:agent",
                state={
                    "budget_spent": spent,
                    "budget_remaining": c.procurement_budget - spent,
                },
                agent=agent,
            )
    if any(limit is not None for limit in retailer_limits.values()):
        spend = retailer_spending(db)
        for code, limit in retailer_limits.items():
            if limit is None:
                continue
            amount = spend.get(code, 0)
            if amount > limit:
                raise Conflict("retailer budget exceeded")
            agent = db.one(
                "select id from agents where run_id=:run and code=:code", code=code
            )["id"]
            with db.scope(agent):
                db.query(
                    "update agent_private set policy=policy || :state where agent_id=:agent",
                    state={"budget_spent": amount, "budget_remaining": limit - amount},
                    agent=agent,
                )
    if any(part[1] for parts in contracts.values() for part in parts):
        raise Conflict("unallocated contract quantity")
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
    attempts = []
    thread_states = {t.key: t.status for _, t, _, _ in p.threads}
    for attempt in p.attempts:
        state = thread_states[attempt["thread"]]
        entry = dict(
            attempt, outcome="committed" if state == "AGREED" else state.lower()
        )
        attempts.append(entry)
        db.event("planning.attempt", entry, cause)
    failures = [a for a in attempts if a["outcome"] == "rejected"]
    fallbacks = {}
    route_features = {}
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
            route_features[order.id] = rungs
        order_failures = [a for a in failures if order.id in a["orders"]]
        if order_failures and (order.id in affected or version == 1):
            fallbacks[order.id] = [
                f"{a['subject']}: {a['reason']}" for a in order_failures
            ]
            db.event(
                "order.fallback",
                dict(order=order.id, reasons=fallbacks[order.id]),
                cause,
            )
    result = dict(
        filled=filled,
        demand=demand,
        fulfilment=filled / demand if demand else 1,
        unmet=unmet,
        allocations=dict(fills),
        fallbacks=fallbacks,
        route_features=route_features,
        attempts=attempts,
        fallback_rate=len(fallbacks) / len(unmet) if unmet else 0,
        threads=len(p.threads),
        failed=sum(t.status != "AGREED" for _, t, _, _ in p.threads),
        messages=sum(len(t.history) for _, t, _, _ in p.threads),
        termination_counts=dict(
            Counter(t.termination_reason or t.status for _, t, _, _ in p.threads)
        ),
        round_limit_rate=(
            sum(t.termination_reason == "ROUND_LIMIT" for _, t, _, _ in p.threads)
            / len(p.threads)
            if p.threads
            else 0
        ),
    )
    config = c.model_dump()
    inputs = dict(
        window_version=WINDOW_VERSION,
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
        snapshot=dict(
            inputs=inputs, prices=p.prices, allocations=allocations, carried=carried
        ),
        result=result,
    )
    db.query(
        """insert into plan_projections(run_id,version,projection)
           values(:run,:v,build_plan_projection(:run,:v))""",
        v=version,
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
        if status == "COMPLETED" and inventory_audit(db):
            raise Conflict("inventory ledger does not reconcile")
        db.query(
            "update runs set tick=:tick,status=:status where id=:run",
            tick=tick,
            status=status,
        )
        db.event("run.stepped", dict(tick=tick, status=status))


def disrupt(db, shock, key):
    return apply_disruptions(db, [shock], key, shock.model_dump())


def apply_disruptions(db, shocks, key, body):
    run = db.lock()
    prior = db.rows(
        "select id,request,version from disruptions where run_id=:run and key=:key",
        key=key,
    )
    if prior:
        old = prior[0]
        if old.pop("request") != body:
            raise Conflict("key reused with different input")
        return old
    if run["status"] != "STABLE" or any(
        run["version"] != s.expected_version for s in shocks
    ):
        raise Conflict("stale version or inactive run")
    fields = [s.field for s in shocks]
    if len(set(fields)) != len(fields):
        raise Conflict("duplicate target in disruption batch")
    config = run["config"].copy()
    changed = []
    for shock in shocks:
        if shock.type == "SUPPLY_CUT" and shock.new_value > config[shock.field]:
            raise Conflict("expected a decrease")
        if shock.new_value != config[shock.field]:
            config[shock.field] = shock.new_value
            changed.append(shock)
    if not changed:
        return dict(id=None, version=run["version"], unchanged=True)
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
    payload = dict(
        id=str(did), type=changed[0].type, target=changed[0].model_dump()["target"]
    )
    if len(shocks) > 1:
        payload = dict(
            id=str(did), type="BATCH", changes=[s.model_dump() for s in changed]
        )
    cause = db.event("disruption.received", payload)
    outcome = rebuild(db, run, c, cause, shock=changed)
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
