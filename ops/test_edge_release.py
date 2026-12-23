"""Exercise the release overlay and TLS edge in a disposable Compose project."""

import argparse
import asyncio
import os
from pathlib import Path
import secrets
import subprocess
import ssl
import sys
import tempfile
from uuid import uuid4

from websockets.asyncio.client import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--caddy-image", required=True)
    parser.add_argument("--allow-disposable", action="store_true")
    args = parser.parse_args()
    if not args.allow_disposable:
        parser.error("requires --allow-disposable")
    import re

    if not re.fullmatch(r"(?:[a-z0-9./:_-]+@)?sha256:[0-9a-f]{64}", args.image):
        parser.error("image must be an immutable digest or image ID")
    if not re.fullmatch(r"[a-z0-9./:_-]+@sha256:[0-9a-f]{64}", args.caddy_image):
        parser.error("Caddy image must be pinned by digest")
    root = Path(__file__).resolve().parents[1]
    project = "nexus-edge-drill-" + uuid4().hex
    with tempfile.TemporaryDirectory(prefix="nexus-edge-drill-", dir=root) as temp:
        directory = Path(temp)
        password, app_password, bootstrap = (secrets.token_hex(32) for _ in range(3))
        values = {
            "postgres_password": password,
            "app_password": app_password,
            "database_url": f"postgresql://nexus_app:{app_password}@db/nexus",
            "migration_url": f"postgresql://postgres:{password}@db/nexus",
            "operator_token": bootstrap,
        }
        for name, value in values.items():
            (directory / name).write_text(value, encoding="utf-8")
        override = directory / "loopback.yml"
        override.write_text(
            'services:\n  edge:\n    ports: !override ["127.0.0.1::443"]\n',
            encoding="utf-8",
        )
        env = {
            **os.environ,
            "NEXUS_SECRET_DIR": str(directory),
            "NEXUS_IMAGE": args.image,
            "NEXUS_AGENT_MODE": "policy",
            "NEXUS_CADDY_IMAGE": args.caddy_image,
            "NEXUS_DOMAIN": "localhost",
            "NEXUS_EDGE_SUBNET": "172.29.244.0/24",
            "NEXUS_EDGE_PROXY_IP": "172.29.244.254",
            "TRUSTED_PROXY_IPS": "172.29.244.254",
        }
        base = ["docker", "compose", "-p", project]
        for path in (
            root / "docker-compose.yml",
            root / "ops/compose.release.yml",
            root / "ops/compose.edge.yml",
            override,
        ):
            base += ["-f", str(path)]

        def run(command):
            result = subprocess.run(
                command, cwd=root, env=env, capture_output=True, text=True
            )
            if result.returncode:
                message = result.stderr[-2000:]
                for value in values.values():
                    message = message.replace(value, "[redacted]")
                raise RuntimeError(message or "Command failed")
            return result.stdout.strip()

        try:
            bootstrap_base = base + ["-f", str(root / "ops/compose.bootstrap.yml")]
            run(bootstrap_base + ["up", "-d", "--pull", "never", "--wait", "edge"])
            address = run(base + ["port", "edge", "443"])
            port = address.rsplit(":", 1)[1]
            edge = run(base + ["ps", "-q", "edge"])
            ca = directory / "root.crt"
            run(
                [
                    "docker",
                    "cp",
                    edge + ":/data/caddy/pki/authorities/local/root.crt",
                    str(ca),
                ]
            )
            probe = """
import json, ssl, urllib.request, urllib.error
context = ssl.create_default_context(cafile=CA)
def request(path, token, body=None):
    req = urllib.request.Request(ORIGIN + '/api/v1/' + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={'Authorization':'Bearer '+token, 'Content-Type':'application/json',
                 'Idempotency-Key':KEY})
    with urllib.request.urlopen(req, context=context, timeout=30) as response:
        assert response.headers.get('Strict-Transport-Security')
        return json.load(response)
"""
            # Pass generated credentials via stdin, never command arguments.
            source = (
                f"CA={str(ca)!r}\nORIGIN={'https://localhost:' + port!r}\n"
                f"KEY={uuid4().hex!r}\n"
                + probe
                + f"result=request('operators', {bootstrap!r}, "
                + "{'name':'edge-admin','role':'administrator'})\n"
                + "print(result['token'])\n"
            )
            result = subprocess.run(
                [sys.executable, "-"],
                input=source,
                text=True,
                capture_output=True,
                cwd=root,
                env=env,
            )
            if result.returncode:
                raise RuntimeError("Administrator provisioning over TLS failed")
            token = result.stdout.strip()
            run(base + ["up", "-d", "--no-deps", "--wait", "api"])
            source = (
                f"CA={str(ca)!r}\nORIGIN={'https://localhost:' + port!r}\n"
                f"KEY={uuid4().hex!r}\n"
                + probe
                + f"assert request('session', {token!r})['role']=='administrator'\n"
                + f"try: request('session', {bootstrap!r})\n"
                + "except urllib.error.HTTPError as e: assert e.code == 401\n"
                + "else: raise AssertionError('bootstrap still enabled')\n"
            )
            result = subprocess.run(
                [sys.executable, "-"],
                input=source,
                text=True,
                capture_output=True,
                cwd=root,
                env=env,
            )
            if result.returncode:
                raise RuntimeError("Release authentication verification failed")
            source = (
                f"CA={str(ca)!r}\nORIGIN={'https://localhost:' + port!r}\n"
                f"KEY={uuid4().hex!r}\n"
                + probe
                + f"scenario=request('scenarios', {token!r}, {{'name':'Edge drill'}})\n"
                + f"run=request('runs', {token!r}, {{'scenario_id':scenario['id']}})\n"
                + f"request('runs/'+run['id']+'/start', {token!r}, {{}})\n"
                + "print(run['id'])\n"
            )
            result = subprocess.run(
                [sys.executable, "-"],
                input=source,
                text=True,
                capture_output=True,
                cwd=root,
                env=env,
            )
            if result.returncode:
                raise RuntimeError("Release simulation over TLS failed")
            run_id = result.stdout.strip()

            async def websocket_check():
                origin = "https://localhost:" + port
                async with connect(
                    "wss://localhost:" + port + "/ws/runs/" + run_id,
                    ssl=ssl.create_default_context(cafile=str(ca)),
                    origin=origin,
                    additional_headers={"Authorization": "Bearer " + token},
                    proxy=None,
                    open_timeout=15,
                ) as socket:
                    await asyncio.wait_for(socket.recv(), timeout=10)

            asyncio.run(websocket_check())
            print(
                "Release TLS, WebSocket, named administrator and bootstrap revocation verified"
            )
        finally:
            subprocess.run(
                base + ["down", "--volumes"],
                cwd=root,
                env=env,
                capture_output=True,
                check=True,
            )


if __name__ == "__main__":
    main()
