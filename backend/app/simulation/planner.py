"""Pure planning. The writer validates tentative deals against locked buckets."""

from collections import Counter
from dataclasses import dataclass, replace
from ..agents import Manufacturer, Supplier, Logistics, Retailer, Policy
from ..domain import Dispatch, Order, CHIPS_PER_CONTROLLER, CASINGS_PER_CONTROLLER
from ..negotiation import Thread
from ..replanning import allocate

SELL = (0.7, 0.2, 0.1)
BUY = (0.6, 0.25, 0.15)


WINDOW_VERSION = 2
TRANSIT = {"L1": 2, "L2": 1}


def orders(c, window_version=WINDOW_VERSION):
    """Version 1 snapshots enforced only the deadline on individual lots."""
    if window_version not in (1, WINDOW_VERSION):
        raise ValueError("unsupported delivery-window version")
    return [
        Order(
            k, k, q, (q + 1) // 2, w, d, d + 1, earliest=0 if window_version == 1 else d
        )
        for k, q, w, d in [("R1", c.r1, c.priority1, 4), ("R2", c.r2, c.priority2, 5)]
        if q
    ]


def limits(c):
    result = {"S1": c.s1, "S2": c.s2, "CASING": c.casings}
    for day in range(1, 5):
        result[f"M1/{day}"] = c.factory
        result[f"L1/{day + 1}"] = c.road
        result[f"L2/{day + 1}"] = c.express
    return result


@dataclass(frozen=True)
class Lot:
    order: str
    supplier: str
    carrier: str
    day: int
    qty: int

    @property
    def arrival(self):
        return self.day + 1 + TRANSIT[self.carrier]

    def resources(self):
        return {
            self.supplier: CHIPS_PER_CONTROLLER * self.qty,
            "CASING": CASINGS_PER_CONTROLLER * self.qty,
            f"M1/{self.day}": self.qty,
            f"{self.carrier}/{self.day + 1}": self.qty,
        }


def schedule(c, available, tick, demand, blocked, rejected_dates=None):
    """Earliest production first, cheapest feasible transport including lateness."""
    lots = []
    rejected_dates = rejected_dates or {}
    for o in sorted(demand, key=lambda o: (-o.priority, o.latest, o.id)):
        excluded = rejected_dates.get(o.id, ())
        remaining = o.quantity
        tentative = []
        stock = available.copy()
        for day in range(max(1, tick), o.latest - 1):
            for supplier, arrival in (("S1", 1), ("S2", 2)):
                if supplier in blocked or day < arrival:
                    continue
                choices = sorted(
                    (cost + c.late * max(0, day + delay - o.preferred), name)
                    for name, delay, cost in (
                        ("L1", 1 + TRANSIT["L1"], c.road_cost),
                        ("L2", 1 + TRANSIT["L2"], c.express_cost),
                    )
                    if o.accepts_arrival(day + delay)
                    and day + delay not in excluded
                    and name not in blocked
                )
                for _, carrier in choices:
                    unit = Lot(o.id, supplier, carrier, day, 1)
                    qty = min(
                        [remaining]
                        + [stock[k] // n for k, n in unit.resources().items()]
                    )
                    if qty:
                        lot = Lot(o.id, supplier, carrier, day, qty)
                        tentative.append(lot)
                        for key, n in lot.resources().items():
                            stock[key] -= n
                        remaining -= qty
        if o.quantity - remaining >= o.floor:
            available = stock
            lots.extend(tentative)
    return lots


def quantities(lots):
    counts = Counter()
    for lot in lots:
        counts.update(lot.resources())
        counts[lot.order] += lot.qty
        counts[lot.carrier] += lot.qty
    return counts


class Planner:
    def __init__(
        self,
        c,
        version,
        tick,
        available,
        frozen,
        previous,
        budget_available=None,
        retailer_budgets=None,
    ):
        self.c, self.version, self.tick = c, version, tick
        self.available, self.frozen, self.previous = available, frozen, previous
        self.budget_available = (
            c.procurement_budget if budget_available is None else budget_available
        )
        self.retailer_budgets = retailer_budgets or {
            "R1": c.retailer1_budget,
            "R2": c.retailer2_budget,
        }
        self.threads = []
        self.deals = {}
        self.lots = []
        self.prices = {}
        self.blocked = set()
        self.attempts = []
        self.demand = []
        for o in orders(c):
            fixed = frozen[o.id]
            if fixed < o.quantity:
                self.demand.append(
                    replace(
                        o, quantity=o.quantity - fixed, floor=max(0, o.floor - fixed)
                    )
                )

    def negotiate(self, key, buyer, seller, amend=False, schedule=()):
        t = Thread(
            f"{key}-{len(self.threads) + 1}",
            buyer,
            seller,
            self.version,
            amendment=amend,
            tick=self.tick,
            seller_first=amend,
            schedule=schedule,
        )
        self.threads.append((key, t, buyer, seller))
        # Planning stops before acceptance. The writer supplies the durable hold.
        a = t.prepare()
        reason = "TERMS_AVAILABLE"
        if not a:
            last = t.history[-1] if t.history else None
            incoming = next((m.terms for m in reversed(t.history) if m.terms), None)
            actor = buyer if last and last.sender == buyer.id else seller
            reason = actor.constraint_reason(incoming)
            if reason == "TERMS_FEASIBLE":
                reason = "ASPIRATION_NOT_MET"
        affected_orders = sorted(
            {
                lot.order
                for lot in self.lots
                if key in (lot.order, lot.supplier, lot.carrier) or (key == "CASING")
            }
        )
        self.attempts.append(
            dict(
                subject=key,
                thread=t.key,
                outcome="prepared" if a else "rejected",
                reason=reason,
                orders=affected_orders,
                requested_quantity=buyer.policy.maximum,
                quantity=a.terms.quantity if a else 0,
                day=a.terms.day if a else None,
            )
        )
        if a:
            self.deals[key] = t
            return a.terms
        return None

    def purchase(self, key, n, request, day, schedule=(), budget=None):
        c = self.c
        emergency = self.version > 1 and key in ("S1", "S2")
        ceiling, target, minimum, floor, ask, cost, maximum = {
            "S1": (6000, 4600, 40, 4800, 6200, c.chip1_cost, self.available["S1"]),
            "S2": (6000, 4600, 20, 5000, 6600, c.chip2_cost, n),
            "CASING": (
                3200,
                2400,
                55,
                2500,
                3400,
                c.casing_cost,
                self.available["CASING"],
            ),
            "L1": (600, 400, 30, 400, 600, c.road_cost, c.road * 2),
            "L2": (1000, 700, 10, 800, 1100, c.express_cost, c.express),
        }[key]
        if emergency:
            ceiling = 6600
        beta = 1.6 if emergency else (1 if key == "L2" else 0.8)
        buyer = Manufacturer(
            "M1",
            Policy(
                True,
                ceiling,
                target,
                min(minimum, n),
                request,
                day,
                day + int(key == "S1"),
                BUY,
                beta,
            ),
            budget=budget,
        )
        seller_cls = Logistics if key.startswith("L") else Supplier
        seller = seller_cls(
            "S2" if key == "CASING" else key,
            Policy(
                False,
                max(floor, cost),
                max(ask, cost),
                min(n, 10 if key.startswith("L") else 20),
                max(n, maximum) if key != "S1" else n,
                day,
                day + int(key == "S1"),
                SELL,
                prefer_later=key == "S1",
            ),
        )
        return self.negotiate(key, buyer, seller, schedule=schedule)

    def build(self):
        c = self.c
        # Every failed attempt eliminates a resource or an order/date pair.
        # Rebuild from unmodified stock before negotiating the next feasible date.
        rejected_dates = {o.id: set() for o in self.demand}
        purchases = [
            ("S1", 1, c.chip1_cost),
            ("S2", 2, c.chip2_cost),
            ("CASING", 1, c.casing_cost),
            ("L1", None, c.road_cost),
            ("L2", None, c.express_cost),
        ]
        # One pass per resource, receiving date and final order block, plus success.
        attempts = (
            1 + len(purchases) + sum(o.latest - o.earliest + 2 for o in self.demand)
        )
        for _ in range(attempts):
            for thread in self.deals.values():
                thread.status = "EXPIRED"
                thread.agreement = None
            self.deals = {}
            self.prices = {}
            stock = self.available.copy()
            for key in self.blocked:
                if key in stock:
                    stock[key] = 0
            demand = [o for o in self.demand if o.id not in self.blocked]
            total = sum(o.quantity for o in demand)
            cap = min(
                stock["S1"] // CHIPS_PER_CONTROLLER
                + stock["S2"] // CHIPS_PER_CONTROLLER,
                stock["CASING"] // CASINGS_PER_CONTROLLER,
                sum(v for k, v in stock.items() if k.startswith("M1/")),
            )
            quotas = allocate(demand, cap)
            selected = [
                replace(o, quantity=quotas[o.id]) for o in demand if quotas[o.id]
            ]
            self.lots = schedule(
                c, stock, self.tick, selected, self.blocked, rejected_dates
            )
            counts = quantities(self.lots)
            unavailable = {
                o.id for o in selected if rejected_dates[o.id] and not counts[o.id]
            }
            if unavailable:
                self.blocked.update(unavailable)
                continue
            units = sum(lot.qty for lot in self.lots)
            if not units:
                return self
            expense = units * c.assembly
            budget = self.budget_available
            for key, day, cost in purchases:
                n = counts[key]
                if not n:
                    continue
                old = self.previous.get(key, {})
                parts = []
                keep = 0
                # Components are fungible. A carrier commitment is usable
                # only for the same dispatch bucket, even if totals match.
                needed = Counter()
                if key in TRANSIT:
                    for lot in self.lots:
                        if lot.carrier == key:
                            needed[lot.day + 1] += lot.qty
                else:
                    needed[None] = n
                for aid, qty, unit, dispatch in old.get("parts", []):
                    if unit >= cost and needed[dispatch]:
                        used = min(needed[dispatch], qty)
                        parts.append([aid, used, unit, dispatch])
                        needed[dispatch] -= used
                        keep += used
                subtotal = sum(q * unit for _, q, unit, _ in parts)
                if budget is not None:
                    budget -= subtotal
                    if budget < 0:
                        self.blocked.add(key)
                        break
                if n > keep:
                    request = n - keep
                    if key == "S1" and not self.previous:
                        request = max(request, CHIPS_PER_CONTROLLER * total)
                    if key == "S2" and self.previous:
                        request = max(
                            request, CHIPS_PER_CONTROLLER * total - counts["S1"] - keep
                        )
                    slots = ()
                    if key in TRANSIT:
                        slots = tuple(
                            Dispatch(d, d + TRANSIT[key], q)
                            for d, q in sorted(needed.items())
                            if q
                        )
                        day = slots[0].dispatch_day
                    terms = self.purchase(key, n - keep, request, day, slots, budget)
                    if not terms or terms.quantity != n - keep:
                        self.blocked.add(key)
                        break
                    subtotal += terms.price * (n - keep)
                    if budget is not None:
                        budget -= terms.price * (n - keep)
                        if budget < 0:
                            self.blocked.add(key)
                            break
                self.prices[key] = dict(
                    price=(subtotal + n // 2) // n, qty=n, retained=keep, parts=parts
                )
                expense += subtotal
            else:
                floor = (105 * expense + 100 * units - 1) // (100 * units)
                target = (135 * expense + 100 * units - 1) // (100 * units)
                for o in demand:
                    q = counts[o.id]
                    if not q:
                        continue
                    day = max(lot.arrival for lot in self.lots if lot.order == o.id)
                    old = self.previous.get(o.id, {})
                    if (
                        old.get("qty") == q
                        and old.get("day") == day
                        and old["price"] >= floor
                        and (
                            self.retailer_budgets[o.id] is None
                            or q * old["price"] <= self.retailer_budgets[o.id]
                        )
                    ):
                        self.prices[o.id] = old
                        continue
                    ceiling, want, weights, beta = (
                        (23000, 19000, (0.4, 0.35, 0.25), 0.8)
                        if o.id == "R1"
                        else (22000, 18500, BUY, 0.7)
                    )
                    amend = bool(old and old["qty"] > q)
                    if amend:
                        ceiling = old["price"]
                        want = (ceiling * 9 + 5) // 10
                    buyer = Retailer(
                        o.id,
                        Policy(
                            True,
                            ceiling,
                            want,
                            max(1, o.floor),
                            o.quantity,
                            o.earliest,
                            o.latest,
                            weights,
                            beta,
                        ),
                        budget=self.retailer_budgets[o.id],
                    )
                    seller = Manufacturer(
                        "M1",
                        Policy(
                            False,
                            floor,
                            max(floor, ceiling if amend else target),
                            q if amend else max(1, o.floor),
                            q,
                            day,
                            day,
                            SELL,
                        ),
                    )
                    terms = self.negotiate(o.id, buyer, seller, amend)
                    if not terms or terms.quantity != q or terms.day != day:
                        rejected_dates[o.id].add(day)
                        if len(rejected_dates[o.id]) == o.latest - o.earliest + 1:
                            self.blocked.add(o.id)
                        break
                    self.prices[o.id] = dict(qty=q, price=terms.price, day=terms.day)
                else:
                    return self
            # Discard unaccepted proposals when the candidate plan changes.
        raise RuntimeError("planning did not converge")
