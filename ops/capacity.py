"""Exercise synthetic runs, dashboard reads, disruptions and live sockets in staging."""

import argparse
import asyncio
from collections import defaultdict, deque
import json
import os
import random
import re
from statistics import median
from time import monotonic
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException


class Measurements:
    def __init__(self):
        self.counts = defaultdict(lambda: [0, 0])
        self.samples = defaultdict(lambda: deque(maxlen=100000))

    def record(self, operation, start, success):
        self.counts[operation][0] += 1
        self.counts[operation][1] += int(not success)
        if success:
            self.samples[operation].append((monotonic() - start) * 1000)

    def report(self):
        result = {}
        for operation, (count, errors) in self.counts.items():
            times = sorted(self.samples[operation])

            def percentile(p):
                return times[int((len(times) - 1) * p)] if times else None

            result[operation] = dict(
                count=count,
                errors=errors,
                error_rate=errors / count,
                p50_ms=median(times) if times else None,
                p95_ms=percentile(0.95),
                p99_ms=percentile(0.99),
            )
        return result


def parse_resources(text):
    """Parse the process metrics exposed by one API instance."""

    def value(name):
        match = re.search(r"^" + re.escape(name) + r" ([0-9.eE+-]+)$", text, re.M)
        return float(match.group(1)) if match else None

    cpu = value("nexus_process_cpu_seconds_total")
    if cpu is None:
        raise ValueError("CPU metric missing")
    return dict(cpu_seconds=cpu, resident_bytes=value("nexus_process_resident_bytes"))


def resource_summary(samples):
    if not samples:
        return dict(samples=0, cpu_cores_average=None, resident_bytes_peak=None)
    elapsed = samples[-1][0] - samples[0][0]
    counters = [sample["cpu_seconds"] for _, sample in samples]
    reset = any(b < a for a, b in zip(counters, counters[1:]))
    delta = counters[-1] - counters[0]
    rss = [
        sample["resident_bytes"]
        for _, sample in samples
        if sample["resident_bytes"] is not None
    ]
    return dict(
        samples=len(samples),
        cpu_cores_average=delta / elapsed if elapsed > 0 and not reset else None,
        resident_bytes_peak=max(rss) if rss else None,
    )


async def exercise(args):
    token = os.environ["OPERATOR_TOKEN"]
    base = args.url.rstrip("/")
    metrics = Measurements()
    slots = [None] * args.active_runs
    deadline = monotonic() + args.seconds
    burst_at = deadline - args.seconds / 2
    headers = {"Authorization": "Bearer " + token}
    rng = random.Random(args.seed)
    resource_samples = []

    async with httpx.AsyncClient(
        headers=headers,
        timeout=15,
        limits=httpx.Limits(
            max_connections=min(
                250, args.operators + args.burst_operators + args.active_runs * 2 + 10
            )
        ),
        trust_env=False,
    ) as client:

        async def request(operation, method, path, body=None):
            start = monotonic()
            try:
                response = await client.request(
                    method,
                    base + path,
                    json=body,
                    headers={"Idempotency-Key": uuid4().hex}
                    if method == "POST"
                    else None,
                )
                response.raise_for_status()
                value = response.json()
            except (httpx.HTTPError, ValueError):
                metrics.record(operation, start, False)
                return None
            metrics.record(operation, start, True)
            return value

        scenario = await request(
            "scenario",
            "POST",
            "/scenarios",
            {
                "name": "Capacity " + uuid4().hex,
                "seed": args.seed,
            },
        )
        if not scenario:
            results = metrics.report()
            if args.sample_resources:
                return dict(
                    operations=results,
                    resources=resource_summary(resource_samples),
                    successful_operations_per_second=0,
                )
            return results

        async def run_slot(index):
            while monotonic() < deadline:
                run = await request(
                    "create_run", "POST", "/runs", {"scenario_id": scenario["id"]}
                )
                if run:
                    run = await request(
                        "start", "POST", "/runs/" + run["id"] + "/start", {}
                    )
                if not run:
                    await asyncio.sleep(1)
                    continue
                slots[index] = run
                next_step = monotonic() + args.step_interval
                next_shock = monotonic() + args.shock_interval
                alternate = False
                while monotonic() < deadline and run["status"] != "COMPLETED":
                    now = monotonic()
                    if now >= next_shock:
                        alternate = not alternate
                        updated = await request(
                            "disruption",
                            "POST",
                            "/runs/" + run["id"] + "/disruptions",
                            {
                                "type": "DEMAND",
                                "target": {"agent": "R2"},
                                "new_value": 45 if alternate else 50,
                                "expected_version": run["version"],
                            },
                        )
                        if updated:
                            run["version"] = updated["version"]
                        next_shock = now + args.shock_interval
                    if now >= next_step:
                        updated = await request(
                            "step", "POST", "/runs/" + run["id"] + "/step", {}
                        )
                        if updated:
                            run = updated
                        next_step = now + args.step_interval
                    slots[index] = run
                    await asyncio.sleep(0.05)
                slots[index] = None

        async def reader(burst=False):
            if burst:
                await asyncio.sleep(max(0, burst_at - monotonic()))
            while monotonic() < deadline:
                available = [run for run in slots if run]
                if available:
                    run = rng.choice(available)
                    await request(
                        "dashboard", "GET", "/runs/" + run["id"] + "/dashboard"
                    )
                await asyncio.sleep(args.read_interval)

        async def socket_worker():
            ws_base = (
                base.replace("https://", "wss://", 1)
                .replace("http://", "ws://", 1)
                .removesuffix("/api/v1")
            )
            while monotonic() < deadline:
                available = [run for run in slots if run]
                if not available:
                    await asyncio.sleep(0.1)
                    continue
                run = rng.choice(available)
                start = monotonic()
                try:
                    async with connect(
                        ws_base
                        + "/ws/runs/"
                        + run["id"]
                        + "?after_seq="
                        + str(run["seq"]),
                        additional_headers=headers,
                        open_timeout=10,
                        proxy=None,
                    ) as socket:
                        metrics.record("socket_connect", start, True)
                        while monotonic() < deadline and any(
                            r and r["id"] == run["id"] for r in slots
                        ):
                            try:
                                await asyncio.wait_for(socket.recv(), timeout=1)
                            except asyncio.TimeoutError:
                                pass
                except (OSError, TimeoutError, WebSocketException):
                    metrics.record("socket_error", start, False)
                    await asyncio.sleep(0.2)

        async def resource_worker():
            while monotonic() < deadline:
                start = monotonic()
                try:
                    response = await client.get(base + "/ops/metrics")
                    response.raise_for_status()
                    resource_samples.append(
                        (monotonic(), parse_resources(response.text))
                    )
                    metrics.record("resource_sample", start, True)
                except (httpx.HTTPError, ValueError):
                    metrics.record("resource_sample", start, False)
                await asyncio.sleep(1)

        tasks = [run_slot(i) for i in range(args.active_runs)]
        tasks += [reader() for _ in range(args.operators)]
        tasks += [reader(True) for _ in range(args.burst_operators)]
        tasks += [socket_worker() for _ in range(args.sockets)]
        if args.sample_resources:
            tasks.append(resource_worker())
        await asyncio.gather(*tasks)
    results = metrics.report()
    if args.sample_resources:
        return dict(
            operations=results,
            resources=resource_summary(resource_samples),
            successful_operations_per_second=sum(
                r["count"] - r["errors"]
                for operation, r in results.items()
                if operation != "resource_sample"
            )
            / args.seconds,
        )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Staging API base ending in /api/v1")
    parser.add_argument("--allow-write", action="store_true")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--operators", type=int, default=5)
    parser.add_argument("--burst-operators", type=int, default=5)
    parser.add_argument("--active-runs", type=int, default=2)
    parser.add_argument("--sockets", type=int, default=2)
    parser.add_argument("--read-interval", type=float, default=0.5)
    parser.add_argument("--step-interval", type=float, default=3)
    parser.add_argument("--shock-interval", type=float, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--p95-ms", type=float)
    parser.add_argument("--max-error-rate", type=float, default=0)
    parser.add_argument(
        "--sample-resources",
        action="store_true",
        help="Sample one API process; requires an administrator token",
    )
    args = parser.parse_args()
    if not args.allow_write:
        parser.error("synthetic scenarios and runs are created; pass --allow-write")
    if (
        not args.url.endswith("/api/v1")
        or not 0 < args.seconds <= 86400
        or not 1 <= args.operators <= 100
        or not 0 <= args.burst_operators <= 100
        or not 1 <= args.active_runs <= 50
        or not 0 <= args.sockets <= 100
        or min(args.read_interval, args.step_interval, args.shock_interval) <= 0
        or not 0 <= args.seed < 2**63
        or not 0 <= args.max_error_rate <= 1
        or (args.p95_ms is not None and args.p95_ms <= 0)
    ):
        parser.error("invalid workload settings")
    results = asyncio.run(exercise(args))
    print(json.dumps(results, indent=2))
    checks = results.get("operations", {}) if args.sample_resources else results
    if not checks or any(
        r["error_rate"] > args.max_error_rate
        or (
            args.p95_ms is not None
            and r["p95_ms"] is not None
            and r["p95_ms"] > args.p95_ms
        )
        for r in checks.values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
