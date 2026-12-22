"""Verify HTTPS and WebSocket replay using an explicitly authorized test deployment."""

import argparse
import asyncio
import os
import ssl
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from websockets.asyncio.client import connect


def origin_url(value):
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Use an HTTPS origin without credentials, path or query")
    return "https://" + url.netloc


async def verify(origin, ca_file, token):
    context = ssl.create_default_context(cafile=ca_file)
    headers = {"Authorization": "Bearer " + token}
    async with httpx.AsyncClient(verify=context, trust_env=False, timeout=30) as client:

        async def post(path, body):
            response = await client.post(
                origin + "/api/v1/" + path,
                json=body,
                headers={**headers, "Idempotency-Key": uuid4().hex},
            )
            response.raise_for_status()
            return response.json()

        response = await client.get(origin + "/api/v1/health", headers=headers)
        response.raise_for_status()
        if not response.headers.get("strict-transport-security"):
            raise RuntimeError("HSTS header missing")
        scenario = await post("scenarios", {"name": "TLS " + uuid4().hex})
        run = await post("runs", {"scenario_id": scenario["id"]})
        await post("runs/" + run["id"] + "/start", {})
    async with connect(
        "wss://" + urlsplit(origin).netloc + "/ws/runs/" + run["id"],
        ssl=context,
        origin=origin,
        additional_headers=headers,
        proxy=None,
        open_timeout=15,
    ) as socket:
        await asyncio.wait_for(socket.recv(), timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="HTTPS origin of the test deployment")
    parser.add_argument("--ca-file", help="Optional trusted CA certificate")
    parser.add_argument("--allow-write", action="store_true")
    args = parser.parse_args()
    if not args.allow_write:
        parser.error("synthetic scenarios and runs require --allow-write")
    try:
        origin = origin_url(args.origin)
    except ValueError as error:
        parser.error(str(error))
    token = os.environ.get("OPERATOR_TOKEN")
    if not token:
        parser.error("set OPERATOR_TOKEN in the environment")
    asyncio.run(verify(origin, args.ca_file, token))
    print("Certificate-verified HTTPS, HSTS and WebSocket replay passed")


if __name__ == "__main__":
    main()
