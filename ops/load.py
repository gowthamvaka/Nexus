"""Measure authenticated dashboard reads against a test deployment."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import os
from statistics import median
from time import perf_counter
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url", help="API base, e.g. http://127.0.0.1:8000/api/v1")
    parser.add_argument("run")
    workload = parser.add_mutually_exclusive_group()
    workload.add_argument("--requests", type=int, default=100)
    workload.add_argument("--seconds", type=float, help="Run for a fixed duration")
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument(
        "--p95-ms", type=float, help="Fail if sampled p95 exceeds this limit"
    )
    parser.add_argument(
        "--max-error-rate", type=float, help="Fail above this fraction of requests"
    )
    args = parser.parse_args()
    if (
        not 1 <= args.concurrency <= 100
        or not 1 <= args.requests <= 100000
        or (args.seconds is not None and not 0 < args.seconds <= 86400)
        or (args.p95_ms is not None and args.p95_ms <= 0)
        or (args.max_error_rate is not None and not 0 <= args.max_error_rate <= 1)
    ):
        parser.error("invalid workload size or threshold")
    token = os.environ["OPERATOR_TOKEN"]
    start = perf_counter()
    deadline = start + args.seconds if args.seconds is not None else None

    def worker(index):
        latencies = deque(maxlen=100000)
        count = errors = 0
        while perf_counter() < deadline if deadline else index < args.requests:
            before = perf_counter()
            try:
                req = Request(
                    args.url.rstrip("/") + "/runs/" + args.run + "/dashboard",
                    headers={"Authorization": "Bearer " + token},
                )
                with urlopen(req, timeout=30) as response:
                    response.read()
                latencies.append(perf_counter() - before)
            except OSError:
                errors += 1
            count += 1
            index += args.concurrency
        return count, errors, latencies

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(worker, range(args.concurrency)))
    elapsed = perf_counter() - start
    count = sum(r[0] for r in results)
    errors = sum(r[1] for r in results)
    times = sorted(t for _, _, samples in results for t in samples)

    def percentile(p):
        return times[min(len(times) - 1, int((len(times) - 1) * p))] if times else None

    p95 = percentile(0.95)
    error_rate = errors / count if count else 1
    print(
        json.dumps(
            dict(
                requests=count,
                errors=errors,
                error_rate=error_rate,
                seconds=elapsed,
                throughput=count / elapsed,
                latency_samples=len(times),
                p50=median(times) if times else None,
                p95=p95,
                p99=percentile(0.99),
            ),
            indent=2,
        )
    )
    if (args.p95_ms is not None and (p95 is None or p95 * 1000 > args.p95_ms)) or (
        args.max_error_rate is not None and error_rate > args.max_error_rate
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
