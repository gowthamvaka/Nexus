"""Loopback HTTP plus a live WebSocket, independent of FastAPI TestClient."""

import socket
import threading
import time
from uuid import uuid4

import httpx
import uvicorn
from websockets.sync.client import connect

from backend.app.main import create_app
from backend.smoke import main


def test_loopback(service):
    token = service.app.state.secret
    app = create_app(service.app.state.engine.url, token)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            base = f"127.0.0.1:{port}"
            url = f"http://{base}/api/v1/"
            main(url, token)
            with httpx.Client(
                base_url=url,
                headers={"Authorization": "Bearer " + token},
                trust_env=False,
            ) as api:
                scenario = api.get("scenarios").json()[0]
                rid = api.post(
                    "runs",
                    headers={"Idempotency-Key": uuid4().hex},
                    json={"scenario_id": scenario["id"]},
                ).json()["id"]
                with connect(
                    f"ws://{base}/ws/runs/{rid}",
                    subprotocols=["nexus", token],
                    proxy=None,
                ) as ws:
                    assert "run.created" in ws.recv(timeout=3)
                    api.post(
                        f"runs/{rid}/start", headers={"Idempotency-Key": uuid4().hex}
                    ).raise_for_status()
                    assert "run.negotiating" in ws.recv(timeout=3)
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()
