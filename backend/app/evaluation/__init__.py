"""Comparable physical costs. All monetary values are integer minor units."""

from collections import Counter
from ..schemas import Scenario
from ..simulation.planner import orders, limits, WINDOW_VERSION
from ..domain import CHIPS_PER_CONTROLLER, CASINGS_PER_CONTROLLER


def quantity_summary(config, shipments):
    result = {}
    for retailer, requested in (("R1", config.r1), ("R2", config.r2)):
        rows = [s for s in shipments if s["retailer"] == retailer]
        allocated = sum(s["qty"] for s in rows)
        dispatched = sum(
            s["qty"] for s in rows if s["status"] in ("DISPATCHED", "DELIVERED")
        )
        delivered = sum(s["qty"] for s in rows if s["status"] == "DELIVERED")
        credited = min(requested, delivered)
        result[retailer] = dict(
            requested=requested,
            allocated=allocated,
            dispatched=dispatched,
            delivered=delivered,
            credited=credited,
            excess=max(0, delivered - requested),
            unfilled=requested - credited,
            unallocated=max(0, requested - allocated),
        )
    return result


def evaluate(inputs, shipments):
    c = Scenario(**inputs["config"])
    active = {o.id: o for o in orders(c, inputs.get("window_version", WINDOW_VERSION))}
    frozen = inputs.get("frozen_shipments", [])
    quantities = Counter()
    used = Counter()
    costs = Counter(chips=0, casings=0, assembly=0, transport=0, late=0)
    delay = max_delay = 0
    for s in shipments:
        q = s["qty"]
        r = s["retailer"]
        source, carrier = s["supplier"], s["carrier"]
        dispatch = s["dispatch_day"]
        day = dispatch - 1
        arrival = s["arrive_day"]
        if (
            type(q) is not int
            or q <= 0
            or source not in {"S1", "S2"}
            or carrier not in {"L1", "L2"}
        ):
            raise ValueError("invalid shipment")
        if (
            r not in ("R1", "R2")
            or day < (1 if source == "S1" else 2)
            or arrival != dispatch + (2 if carrier == "L1" else 1)
        ):
            raise ValueError("invalid route")
        order = active.get(r)
        preferred = order.preferred if order else (4 if r == "R1" else 5)
        # Dispatched lots may predate a window change. Their exact records
        # are checked against frozen_shipments below.
        if s["status"] == "PLANNED" and (
            order is None or not order.accepts_arrival(arrival)
        ):
            raise ValueError("shipment outside retailer delivery window")
        if s["status"] == "PLANNED" and dispatch <= inputs["tick"]:
            raise ValueError("backdated shipment")
        quantities[r] += q
        used.update(
            {
                source: CHIPS_PER_CONTROLLER * q,
                "CASING": CASINGS_PER_CONTROLLER * q,
                f"M1/{day}": q,
                f"{carrier}/{dispatch}": q,
            }
        )
        late = max(0, arrival - preferred)
        delay += q * late
        max_delay = max(max_delay, late)
        costs.update(
            chips=q
            * CHIPS_PER_CONTROLLER
            * (c.chip1_cost if source == "S1" else c.chip2_cost),
            casings=q * CASINGS_PER_CONTROLLER * c.casing_cost,
            assembly=q * c.assembly,
            transport=q * (c.road_cost if carrier == "L1" else c.express_cost),
            late=q * c.late * late,
        )
    if [s for s in shipments if s["status"] != "PLANNED"] != frozen:
        raise ValueError("dispatched shipments changed")
    caps = limits(c)
    for key, qty in used.items():
        if (
            "/" in key
            and int(key.split("/")[1]) + int(key.startswith("M1/")) <= inputs["tick"]
        ):
            continue
        if qty > caps[key]:
            raise ValueError("resource limit exceeded")
    for r, q in quantities.items():
        if q > max(getattr(c, r.lower()), inputs["frozen"].get(r, 0)):
            raise ValueError("overdelivery")
    fill = {r: min(o.quantity, quantities[r]) for r, o in active.items()}
    fractions = [fill[r] / o.quantity for r, o in active.items()]
    denominator = len(fractions) * sum(v * v for v in fractions)
    demand = sum(o.quantity for o in active.values())
    units = sum(fill.values())
    return dict(
        allocations=fill,
        demand=demand,
        filled=units,
        fulfilment=units / demand if demand else 1,
        fairness=sum(fractions) ** 2 / denominator if denominator else None,
        resource_cost=sum(costs.values()),
        costs=dict(costs),
        delay=delay,
        preferred_delay=delay,
        quantities=quantity_summary(c, shipments),
        max_delay=max_delay,
        average_delay=delay / sum(quantities.values()) if quantities else 0,
        priority_units=sum(o.priority * fill[r] for r, o in active.items()),
        floor_shortfall=sum(max(0, o.floor - fill[r]) for r, o in active.items()),
        requested={r: o.quantity for r, o in active.items()},
    )


def churn(old, new):
    def routes(rows):
        count = Counter()
        for s in rows:
            count[(s["retailer"], s["supplier"], s["carrier"], s["dispatch_day"])] += s[
                "qty"
            ]
        return count

    before, after = routes(old), routes(new)
    return sum(
        min(
            sum(v for k, v in before.items() if k[0] == r),
            sum(v for k, v in after.items() if k[0] == r),
        )
        - sum(v for k, v in (before & after).items() if k[0] == r)
        for r in ("R1", "R2")
    )
