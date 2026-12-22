"""Pure planning. The writer validates tentative deals against locked buckets."""

from collections import Counter
from dataclasses import dataclass
from ..agents import Manufacturer, Supplier, Logistics, Retailer, Policy
from ..domain import Order
from ..negotiation import Thread
from ..replanning import allocate

SELL = (0.7, 0.2, 0.1)
BUY = (0.6, 0.25, 0.15)


def orders(c):
    return [
        Order(k, k, q, (q + 1) // 2, w, d, d + 1)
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
        return self.day + (3 if self.carrier == "L1" else 2)

    def resources(self):
        return {
            self.supplier: 2 * self.qty,
            "CASING": self.qty,
            f"M1/{self.day}": self.qty,
            f"{self.carrier}/{self.day + 1}": self.qty,
        }


def schedule(c, available, tick, demand, blocked):
    """Earliest production first, cheapest feasible transport including lateness."""
    lots = []
    for o in sorted(demand, key=lambda o: (-o.priority, o.latest, o.id)):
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
                        ("L1", 3, c.road_cost),
                        ("L2", 2, c.express_cost),
                    )
                    if day + delay <= o.latest and name not in blocked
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
    def __init__(self, c, version, tick, available, frozen, previous):
        self.c, self.version, self.tick = c, version, tick
        self.available, self.frozen, self.previous = available, frozen, previous
        self.threads = []
        self.deals = {}
        self.lots = []
        self.prices = {}
        self.blocked = set()
        self.demand = []
        for o in orders(c):
            fixed = frozen[o.id]
            if fixed < o.quantity:
                self.demand.append(
                    Order(
                        o.id,
                        o.id,
                        o.quantity - fixed,
                        max(0, o.floor - fixed),
                        o.priority,
                        o.preferred,
                        o.latest,
                    )
                )

    def negotiate(self, key, buyer, seller, amend=False):
        t = Thread(
            f"{key}-{len(self.threads) + 1}",
            buyer,
            seller,
            self.version,
            amendment=amend,
            seller_first=amend,
        )
        self.threads.append((key, t, buyer, seller))
        # Candidate only. The writer confirms the hold in the same transaction as the audit log.
        a = t.run(lambda _: True)
        if a:
            self.deals[key] = t
            return a.terms
        return None

    def purchase(self, key, n, request, day):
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
        return self.negotiate(key, buyer, seller)

    def build(self):
        c = self.c
        for _ in range(8):
            self.deals = {}
            self.prices = {}
            stock = self.available.copy()
            for key in self.blocked:
                if key in stock:
                    stock[key] = 0
            demand = [o for o in self.demand if o.id not in self.blocked]
            total = sum(o.quantity for o in demand)
            cap = min(
                stock["S1"] // 2 + stock["S2"] // 2,
                stock["CASING"],
                sum(v for k, v in stock.items() if k.startswith("M1/")),
            )
            quotas = allocate(demand, cap)
            selected = [
                Order(
                    o.id, o.id, quotas[o.id], o.floor, o.priority, o.preferred, o.latest
                )
                for o in demand
                if quotas[o.id]
            ]
            self.lots = schedule(c, stock, self.tick, selected, self.blocked)
            counts = quantities(self.lots)
            units = sum(lot.qty for lot in self.lots)
            if not units:
                return self
            expense = units * c.assembly
            for key, day, cost in [
                ("S1", 1, c.chip1_cost),
                ("S2", 2, c.chip2_cost),
                ("CASING", 1, c.casing_cost),
                ("L1", 2, c.road_cost),
                ("L2", 4, c.express_cost),
            ]:
                n = counts[key]
                if not n:
                    continue
                old = self.previous.get(key, {})
                parts = []
                keep = 0
                for aid, qty, unit in old.get("parts", []):
                    if unit >= cost and keep < n:
                        used = min(n - keep, qty)
                        parts.append([aid, used, unit])
                        keep += used
                subtotal = sum(q * unit for _, q, unit in parts)
                if n > keep:
                    request = n - keep
                    if key == "S1" and not self.previous:
                        request = max(request, 2 * total)
                    if key == "S2" and self.previous:
                        request = max(request, 2 * total - counts["S1"] - keep)
                    terms = self.purchase(key, n - keep, request, day)
                    if not terms or terms.quantity != n - keep:
                        self.blocked.add(key)
                        break
                    subtotal += terms.price * (n - keep)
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
                            o.preferred,
                            o.latest,
                            weights,
                            beta,
                        ),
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
                    if not terms or terms.quantity != q:
                        self.blocked.add(o.id)
                        break
                    self.prices[o.id] = dict(qty=q, price=terms.price, day=terms.day)
                else:
                    return self
            for thread in self.deals.values():
                thread.confirm_bundle(False)
        raise RuntimeError("planning did not converge")
