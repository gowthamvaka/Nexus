"""Run paired disruption experiments against a disposable Nexus deployment."""

import argparse
import json
import os
from random import Random
from statistics import fmean
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url", help="API base, e.g. http://127.0.0.1:8000/api/v1")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--allow-write", action="store_true")
    args = parser.parse_args()
    if not args.allow_write:
        parser.error("use --allow-write with a disposable test deployment")
    if not 1 <= args.count <= 100 or not 0 <= args.seed < 2**63 - args.count:
        parser.error("invalid count or seed")
    token = os.environ["OPERATOR_TOKEN"]

    def call(path, body=None):
        headers = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        }
        if body is not None:
            headers["Idempotency-Key"] = uuid4().hex
        request = Request(
            args.url.rstrip("/") + "/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            with urlopen(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as error:
            raise RuntimeError(
                f"{path}: HTTP {error.code} {error.read().decode()}"
            ) from error

    trials = []
    for i in range(args.count):
        seed = args.seed + i
        rng = Random(seed)
        config = dict(
            name="Experiment " + uuid4().hex, seed=seed, s1=rng.randrange(170, 201)
        )
        scenario = call("scenarios", config)
        run = call("runs", dict(scenario_id=scenario["id"], seed=seed))
        path = "runs/" + run["id"]
        call(path + "/start", {})
        for _ in range(2):
            call(path + "/step", {})
        changes = [
            dict(
                type="SUPPLY_CUT",
                target=dict(agent="S1", product="CHIP"),
                new_value=150,
                expected_version=1,
            ),
            dict(
                type="DEMAND", target=dict(agent="R2"), new_value=30, expected_version=1
            ),
        ]
        result = call(path + "/disruptions/batch", dict(changes=changes))
        snapshot = call(path + "/dashboard")
        benchmark = call(path + "/baseline?version=" + str(result["version"]), {})
        trials.append(
            dict(
                seed=seed,
                config=config,
                changes=changes,
                version=result["version"],
                input_hash=benchmark["input_hash"],
                model_version=benchmark["model_version"],
                dependency_version=benchmark["dependency_version"],
                negotiated=snapshot["metrics"],
                relaxed=benchmark["result"],
                minimums=benchmark["constrained"],
            )
        )
    summary = {}
    rng = Random(args.seed)
    for metric in ("filled", "priority_units", "resource_cost", "floor_shortfall"):
        differences = [t["minimums"][metric] - t["negotiated"][metric] for t in trials]
        means = sorted(
            fmean(rng.choices(differences, k=len(differences))) for _ in range(1000)
        )
        summary[metric] = dict(
            mean_difference=fmean(differences),
            bootstrap_95=[means[24], means[974]],
            minimum_difference=min(differences),
            maximum_difference=max(differences),
            n=len(differences),
        )
    print(
        json.dumps(
            dict(
                seed=args.seed, trials=trials, paired_minimums_minus_negotiated=summary
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
