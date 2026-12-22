"""Run independent, paired planning experiments from the command line."""

from collections import Counter
import argparse
import json
from random import Random
from statistics import fmean, pstdev
from .app.evaluation import evaluate
from .app.optimization import (
    solve,
    solve_floor_constrained,
    MODEL_VERSION,
    DEPENDENCY_VERSION,
)
from .app.schemas import Scenario
from .app.simulation.planner import Planner, limits


def experiments(seed=42, count=10):
    if not 1 <= count <= 500 or not 0 <= seed < 2**63 - count:
        raise ValueError("choose 1–500 runs and a nonnegative 63-bit seed")
    trials = []
    for index in range(count):
        rng = Random(seed + index)
        c = Scenario(
            seed=seed + index,
            s1=rng.randrange(40, 201, 2),
            s2=rng.randrange(60, 141, 2),
            road=rng.randint(30, 90),
            factory=rng.randint(30, 80),
        )
        inputs = dict(
            config=c.model_dump(), tick=0, seed=c.seed, frozen={}, frozen_shipments=[]
        )
        plan = Planner(c, 1, 0, limits(c), Counter(), {}).build()
        shipments = [
            dict(
                retailer=lot.order,
                supplier=lot.supplier,
                carrier=lot.carrier,
                qty=lot.qty,
                dispatch_day=lot.day + 1,
                arrive_day=lot.arrival,
                status="PLANNED",
            )
            for lot in plan.lots
        ]
        trials.append(
            dict(
                seed=c.seed,
                negotiated=evaluate(inputs, shipments),
                baseline=solve(inputs),
            )
        )
    summary = {}
    for method in ("negotiated", "baseline"):
        summary[method] = {}
        for metric in (
            "filled",
            "priority_units",
            "fairness",
            "resource_cost",
            "delay",
            "floor_shortfall",
        ):
            values = [
                trial[method][metric]
                for trial in trials
                if trial[method][metric] is not None
            ]
            summary[method][metric] = dict(
                mean=fmean(values) if values else None,
                stddev=pstdev(values) if values else None,
                n=len(values),
            )
    return dict(seed=seed, trials=trials, summary=summary)


def scenario_suite(seed=42, repeats=10):
    """Paired initial plans, including scenarios with multiple changed inputs."""
    if not 1 <= repeats <= 100:
        raise ValueError("choose 1–100 repeats")
    cases = {
        "shortage": dict(s1=40, s2=0),
        "factory_bottleneck": dict(factory=20),
        "transport_bottleneck": dict(road=10, express=5),
        "demand_shift": dict(r1=20, r2=90),
        "cost_increase": dict(chip2_cost=7500, express_cost=1300),
        "combined_shortage": dict(s1=50, s2=40, factory=25, r1=80, r2=70),
        "no_supply": dict(s1=0, s2=0, casings=0),
    }
    trials = []
    for name, changes in cases.items():
        for i in range(repeats):
            rng = Random(seed + i)
            c = Scenario(
                seed=seed + i,
                **{
                    "factory": rng.randint(35, 75),
                    **changes,
                },
            )
            inputs = dict(
                config=c.model_dump(),
                tick=0,
                seed=c.seed,
                frozen={},
                frozen_shipments=[],
            )
            plan = Planner(c, 1, 0, limits(c), Counter(), {}).build()
            shipments = [
                dict(
                    retailer=lot.order,
                    supplier=lot.supplier,
                    carrier=lot.carrier,
                    qty=lot.qty,
                    dispatch_day=lot.day + 1,
                    arrive_day=lot.arrival,
                    status="PLANNED",
                )
                for lot in plan.lots
            ]
            negotiated = evaluate(inputs, shipments)
            relaxed = solve(inputs)
            minimums = solve_floor_constrained(inputs)
            trials.append(
                dict(
                    case=name,
                    seed=c.seed,
                    inputs=inputs,
                    negotiated=negotiated,
                    relaxed=relaxed,
                    minimums=minimums,
                )
            )
    summary = {}
    for name in cases:
        group = [t for t in trials if t["case"] == name]
        summary[name] = {}
        for metric in ("filled", "priority_units", "resource_cost", "floor_shortfall"):
            differences = [
                t["minimums"][metric] - t["negotiated"][metric] for t in group
            ]
            rng = Random(seed)
            means = sorted(
                fmean(rng.choices(differences, k=len(differences))) for _ in range(1000)
            )
            summary[name][metric] = dict(
                mean_difference=fmean(differences),
                bootstrap_95=[means[24], means[974]],
                worst_difference=max(differences),
                n=len(differences),
            )
    return dict(
        seed=seed,
        model_version=MODEL_VERSION,
        dependency_version=DEPENDENCY_VERSION,
        trials=trials,
        summary=summary,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--suite", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            scenario_suite(args.seed, args.count)
            if args.suite
            else experiments(args.seed, args.count),
            indent=2,
        )
    )
