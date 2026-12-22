"""Exercise the packaged API over loopback with locally generated credentials."""

import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx


def main(url="http://127.0.0.1:8000/api/v1/", token=None):
    token = token or os.getenv("OPERATOR_TOKEN")
    if not token:
        token = dict(
            line.split("=", 1)
            for line in Path(".env").read_text().splitlines()
            if "=" in line
        )["OPERATOR_TOKEN"]
    with httpx.Client(base_url=url, timeout=15, trust_env=False) as api:

        def add_command_key(request):
            if request.method == "POST" and "Idempotency-Key" not in request.headers:
                request.headers["Idempotency-Key"] = uuid4().hex

        api.event_hooks["request"].append(add_command_key)
        if api.get("health").status_code != 401:
            raise RuntimeError("unexpected unauthenticated health response")
        api.headers["Authorization"] = "Bearer " + token
        api.get("health").raise_for_status()
        scenario = (
            api.post("scenarios", json={"name": "Demo " + uuid4().hex[:10]})
            .raise_for_status()
            .json()
        )
        run = (
            api.post("runs", json={"scenario_id": scenario["id"]})
            .raise_for_status()
            .json()
        )
        path = "runs/" + run["id"]
        start = perf_counter()
        api.post(path + "/start").raise_for_status()
        before = api.get(path + "/metrics").raise_for_status().json()
        shock = (
            api.post(
                path + "/disruptions",
                headers={"Idempotency-Key": "chip-cut"},
                json={
                    "type": "SUPPLY_CUT",
                    "target": {"agent": "S1", "product": "CHIP"},
                    "new_value": 60,
                    "expected_version": 1,
                },
            )
            .raise_for_status()
            .json()
        )
        after = api.get(path + "/metrics").raise_for_status().json()
        events = (
            api.get(path + "/disruptions/" + shock["id"] + "/chain")
            .raise_for_status()
            .json()
        )
        if (
            before["filled"] != 110
            or after["allocations"] != {"R1": 50, "R2": 30}
            or not events
        ):
            raise RuntimeError("demo outcome mismatch")
        print(
            f"{path} | {before['filled']} -> {after['filled']} | {len(events)} recovery events | {perf_counter() - start:.2f}s"
        )


if __name__ == "__main__":
    main()
