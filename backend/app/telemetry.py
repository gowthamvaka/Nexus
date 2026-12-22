"""Bounded HTTP measurements for local operational monitoring."""

from collections import defaultdict
from threading import Lock
from time import process_time

_lock_metrics_guard = Lock()
_lock_metrics = [0, 0.0]


def observe_database_lock(seconds):
    """Measure elapsed time acquiring the run row lock, including timeouts."""
    with _lock_metrics_guard:
        _lock_metrics[0] += 1
        _lock_metrics[1] += seconds


def process_resident_bytes():
    """Return current Linux RSS when available."""
    try:
        with open("/proc/self/statm", encoding="ascii") as stat:
            import os

            return int(stat.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return None


class Telemetry:
    def __init__(self):
        self.lock = Lock()
        self.routes = defaultdict(lambda: [0, 0, [0] * 6])
        self.solver = defaultdict(lambda: [0, 0.0])
        self.bounds = (0.05, 0.2, 1, 3, 10, float("inf"))

    def observe(self, route, method, status, seconds):
        with self.lock:
            row = self.routes[(route, method, status)]
            row[0] += 1
            row[1] += seconds
            for i, bound in enumerate(self.bounds):
                if seconds <= bound:
                    row[2][i] += 1

    def observe_solver(self, kind, seconds):
        with self.lock:
            self.solver[kind][0] += 1
            self.solver[kind][1] += seconds

    def render(self, pool=None):
        import json

        with self.lock:
            lines = [
                "# TYPE nexus_http_requests_total counter",
                "# TYPE nexus_http_duration_seconds histogram",
            ]
            for (route, method, status), (count, total, buckets) in self.routes.items():
                labels = f'route={json.dumps(route)},method={json.dumps(method)},status="{status}"'
                lines.append(f"nexus_http_requests_total{{{labels}}} {count}")
                for bound, n in zip(self.bounds, buckets):
                    le = "+Inf" if bound == float("inf") else str(bound)
                    lines.append(
                        f'nexus_http_duration_seconds_bucket{{{labels},le="{le}"}} {n}'
                    )
                lines.append(f"nexus_http_duration_seconds_count{{{labels}}} {count}")
                lines.append(f"nexus_http_duration_seconds_sum{{{labels}}} {total}")
            lines.append("# TYPE nexus_solver_seconds summary")
            for kind, (count, seconds) in self.solver.items():
                label = f"kind={json.dumps(kind)}"
                lines.append(f"nexus_solver_seconds_count{{{label}}} {count}")
                lines.append(f"nexus_solver_seconds_sum{{{label}}} {seconds}")
            with _lock_metrics_guard:
                lock_count, lock_seconds = _lock_metrics
            lines.extend(
                [
                    "# TYPE nexus_process_cpu_seconds_total counter",
                    f"nexus_process_cpu_seconds_total {process_time()}",
                    "# TYPE nexus_run_lock_seconds summary",
                    f"nexus_run_lock_seconds_count {lock_count}",
                    f"nexus_run_lock_seconds_sum {lock_seconds}",
                ]
            )
            rss = process_resident_bytes()
            if rss is not None:
                lines.extend(
                    [
                        "# TYPE nexus_process_resident_bytes gauge",
                        f"nexus_process_resident_bytes {rss}",
                    ]
                )
            if pool is not None:
                lines.extend(
                    [
                        "# TYPE nexus_database_pool_connections gauge",
                        f'nexus_database_pool_connections{{state="checked_out"}} {pool.checkedout()}',
                        f'nexus_database_pool_connections{{state="idle"}} {pool.checkedin()}',
                        f'nexus_database_pool_connections{{state="size"}} {pool.size()}',
                    ]
                )
            return "\n".join(lines) + "\n"
