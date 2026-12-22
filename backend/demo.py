"""Run from the repository root with python -m backend.demo."""

from .app.agents import Manufacturer, Supplier, Policy, Logistics, Retailer
from .app.domain import Order, Product, Bucket, Agreement, Terms, State
from .app.negotiation import Thread
from .app.replanning import Leg, Shock
from .app.replanning.orchestrator import amend, plan


def chips():
    buyer = Manufacturer(
        "M1", Policy(True, 6000, 4600, 40, 220, 1, 2, (0.6, 0.25, 0.15), 0.8)
    )
    seller = Supplier(
        "S1",
        Policy(False, 4800, 6200, 20, 180, 1, 2, (0.7, 0.2, 0.1), prefer_later=True),
    )
    return Thread("T1", buyer, seller, 1)


orders = [Order("R1", "R1", 60, 30, 3, 4, 5), Order("R2", "R2", 50, 25, 1, 5, 6)]
controller = Product("controller", (("chip", 2), ("casing", 1)))
legs = [
    Leg("a", "R1", "S1", 120, 5560),
    Leg("b", "R2", "S1", 60, 5560),
    Leg("c", "R2", "S2", 40, 5640),
]


def recovery():
    """Use the PDF's initial commitments as a snapshot, then negotiate replacements."""
    shock = Shock("cut-1", "supply", "S1", 180, 60)
    holds = {}

    def reserve(a):
        return holds.setdefault(a.thread, a) == a

    gap = shock.before - shock.after
    sourcing = Thread(
        "T7",
        Manufacturer(
            "M1", Policy(True, 6600, 4600, 20, gap, 2, 2, (0.6, 0.25, 0.15), 0.8 * 2)
        ),
        Supplier("S2", Policy(False, 5000, 6600, 20, 100, 2, 2, (0.7, 0.2, 0.1))).quote(
            Bucket(100, committed=40), 2
        ),
        2,
    )
    replacement = sourcing.run(reserve)
    stock = shock.after + 40 + (replacement.terms.quantity if replacement else 0)
    capacity = controller.capacity({"chip": stock, "casing": 150}, 120)
    revised = plan(
        shock, orders, legs, {o.id: o.quantity for o in orders}, {}, capacity
    )
    threads = [sourcing]
    urgent = revised.revisions[0].proposed - shock.after // 2
    if urgent > 0:
        express = Thread(
            "T8",
            Manufacturer(
                "M1", Policy(True, 1000, 700, 10, urgent, 4, 4, (0.6, 0.25, 0.15), 1)
            ),
            Logistics(
                "L2", Policy(False, 800, 1100, 10, 40, 4, 4, (0.7, 0.2, 0.1))
            ).shipment(Bucket(40), 3, 1),
            2,
        )
        express.run(reserve)
        threads.append(express)
    for order, rev, price, weights, beta in zip(
        orders,
        revised.revisions,
        [21226, 20434],
        [(0.4, 0.35, 0.25), (0.6, 0.25, 0.15)],
        [0.8, 0.7],
        strict=True,
    ):
        old = Agreement(
            order.id, 1, Terms(order.quantity, price, order.preferred), State.COMMITTED
        )
        buyer = Retailer(
            order.retailer,
            Policy(
                True,
                price,
                (price * 9 + 5) // 10,
                order.floor,
                order.quantity,
                order.preferred,
                order.latest,
                weights,
                beta,
            ),
        )
        seller = Manufacturer(
            "M1",
            Policy(
                False,
                17759,
                price,
                order.floor,
                order.quantity,
                order.preferred,
                order.preferred,
                (0.7, 0.2, 0.1),
            ),
        )
        threads.append(amend(old, rev, buyer, seller, 2, reserve))
    return revised, threads


if __name__ == "__main__":
    thread = chips()
    holds = []
    thread.run(lambda agreement: holds.append(agreement) is None)
    for msg in thread.history:
        print(msg.seq, msg.sender, msg.type.value, msg.terms)
    revised, threads = recovery()
    print(revised)
    for t in threads:
        print(t.key, t.status, len(t.history), t.agreement)
