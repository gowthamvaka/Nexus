"""Deterministic, omniscient CP-SAT benchmark. Lock each optimum before progressing."""

from collections import Counter
from ortools.sat.python import cp_model as cp
from ..schemas import Scenario
from ..simulation.planner import orders, limits, Lot, WINDOW_VERSION
from ..evaluation import evaluate
from ..infrastructure import Conflict
from ..domain import CHIPS_PER_CONTROLLER, CASINGS_PER_CONTROLLER
import ortools

DEPENDENCY_VERSION = ortools.__version__

MODEL_VERSION = "controller-cpsat-3"


def solve(inputs, enforce_floors=False):
    c = Scenario(**inputs["config"])
    model = cp.CpModel()
    solver = cp.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = inputs["seed"] % 2147483647
    solver.parameters.max_time_in_seconds = 3
    fixed = inputs.get("frozen_shipments", [])
    consumed = Counter()
    for s in fixed:
        consumed.update(
            Lot(
                s["retailer"],
                s["supplier"],
                s["carrier"],
                s["dispatch_day"] - 1,
                s["qty"],
            ).resources()
        )
    paths = []
    shortfalls = []
    weighted = []
    costs = []
    for o in orders(c, inputs.get("window_version", WINDOW_VERSION)):
        remaining = max(0, o.quantity - inputs["frozen"].get(o.id, 0))
        terms = []
        for day in range(max(1, inputs["tick"]), o.latest - 1):
            for supplier, earliest, price in [
                ("S1", 1, c.chip1_cost),
                ("S2", 2, c.chip2_cost),
            ]:
                if day < earliest:
                    continue
                for carrier, freight in [("L1", c.road_cost), ("L2", c.express_cost)]:
                    lot = Lot(o.id, supplier, carrier, day, 1)
                    if not o.accepts_arrival(lot.arrival):
                        continue
                    x = model.new_int_var(0, remaining, f"route_{len(paths)}")
                    paths.append((lot, x))
                    terms.append(x)
                    costs.append(
                        x
                        * (
                            CHIPS_PER_CONTROLLER * price
                            + CASINGS_PER_CONTROLLER * c.casing_cost
                            + c.assembly
                            + freight
                            + c.late * max(0, lot.arrival - o.preferred)
                        )
                    )
        model.add(sum(terms) <= remaining)
        if enforce_floors:
            selected = model.new_bool_var(f"selected_{o.id}")
            model.add(sum(terms) <= remaining * selected)
            model.add(
                sum(terms) >= max(0, o.floor - inputs["frozen"].get(o.id, 0)) * selected
            )
        gap = model.new_int_var(0, o.floor, f"gap_{o.id}")
        model.add(gap >= o.floor - inputs["frozen"].get(o.id, 0) - sum(terms))
        shortfalls.append(gap)
        weighted.append(o.priority * sum(terms))
    for key, cap in limits(c).items():
        model.add(
            sum(lot.resources().get(key, 0) * x for lot, x in paths)
            <= max(0, cap - consumed[key])
        )
    for objective in (sum(shortfalls), -sum(weighted), sum(costs)):
        model.minimize(objective)
        if solver.solve(model) != cp.OPTIMAL:
            raise Conflict("benchmark did not prove optimality")
        model.add(objective == solver.value(objective))
    shipments = fixed + [
        dict(
            retailer=lot.order,
            supplier=lot.supplier,
            carrier=lot.carrier,
            dispatch_day=lot.day + 1,
            arrive_day=lot.arrival,
            qty=solver.value(x),
            status="PLANNED",
        )
        for lot, x in paths
        if solver.value(x)
    ]
    return dict(
        **evaluate(inputs, shipments),
        shipments=shipments,
        status="OPTIMAL",
        constraint="minimum_order_quantity" if enforce_floors else "relaxed",
    )


def solve_floor_constrained(inputs):
    return solve(inputs, enforce_floors=True)
