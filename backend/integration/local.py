"""Run against a disposable isolated local PostgreSQL instance on Windows."""

from pathlib import Path
import tempfile
import subprocess
import sys
import secrets
import os
import socket


def main():
    binaries = Path(os.getenv("PG_BIN", r"C:\Program Files\PostgreSQL\18\bin"))
    with tempfile.TemporaryDirectory(prefix="nexus-test-") as tmp:
        root = Path(tmp)
        data = root / "data"
        password = secrets.token_hex(24)
        secret = root / "pw"
        secret.write_text(password, encoding="ascii")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        subprocess.run(
            [
                binaries / "initdb.exe",
                "--no-sync",
                "-D",
                data,
                "-U",
                "postgres",
                "--auth=scram-sha-256",
                "--pwfile",
                secret,
                "--locale=C",
                "-E",
                "UTF8",
            ],
            check=True,
        )
        secret.unlink()
        pg = [binaries / "pg_ctl.exe", "-D", data, "-w"]
        subprocess.run(
            [*pg, "-l", root / "server.log", "-o", f"-p {port} -h 127.0.0.1", "start"],
            check=True,
        )
        try:
            os.environ["NEXUS_TEST_ADMIN"] = (
                f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
            )
            return subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "backend/integration",
                    "-q",
                    "--tb=short",
                    *sys.argv[1:],
                ]
            )
        finally:
            subprocess.run([*pg, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    sys.exit(main())
