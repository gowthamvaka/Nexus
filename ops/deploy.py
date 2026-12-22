"""Deploy an immutable image and recover the previous image when compatible."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.request

IMAGE = re.compile(r"(?:[a-z0-9][a-z0-9./:_-]*@sha256:|sha256:)[0-9a-f]{64}\Z")
PROBE = "from backend.app.config import setting; from backend.app.infrastructure import database; database(setting('DATABASE_URL')).dispose()"
SMOKE = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=10).read()"
SCHEMA_PROBE = """\
import json
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from backend.app.config import setting
engine = create_engine(setting('MIGRATION_URL'))
with engine.connect() as conn:
    current = conn.scalar(text('select version_num from alembic_version'))
engine.dispose()
target = ScriptDirectory.from_config(Config('backend/alembic.ini')).get_current_head()
print(json.dumps({'current': current, 'target': target}))
"""


class Deployment:
    def __init__(self, compose, env=None, edge=False):
        self.compose = compose
        self.env = dict(os.environ if env is None else env)
        self.edge = edge

    def edge_config(self, image):
        config = json.loads(self.dc(["config", "--format", "json"], image, True))
        service = config["services"]["edge"]
        if not re.fullmatch(
            r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}", service["image"]
        ):
            raise ValueError("TLS edge image must be pinned by digest")
        domain = service["environment"]["NEXUS_DOMAIN"]
        if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?", domain):
            raise ValueError("Invalid TLS domain")
        return domain

    def edge_smoke(self, domain):
        deadline = time.monotonic() + 90
        while True:
            try:
                with urllib.request.urlopen(
                    f"https://{domain}/ready", timeout=5
                ) as response:
                    if response.status == 200:
                        return
            except (OSError, urllib.error.URLError):
                pass
            if time.monotonic() >= deadline:
                raise subprocess.CalledProcessError(1, ["https", "readiness"])
            time.sleep(2)

    def command(self, args, image, capture=False):
        return subprocess.run(
            args,
            env={**self.env, "NEXUS_IMAGE": image},
            text=True,
            capture_output=capture,
            check=True,
        ).stdout

    def dc(self, args, image, capture=False):
        return self.command(self.compose + args, image, capture)

    def previous_image(self, target):
        container = self.dc(["ps", "-q", "api"], target, True).strip()
        if not container:
            return None
        image = self.command(
            ["docker", "inspect", "--format", "{{.Image}}", container], target, True
        ).strip()
        if not IMAGE.fullmatch(image) or not image.startswith("sha256:"):
            raise RuntimeError("Cannot identify the running immutable image")
        return image

    def compatible(self, image):
        try:
            self.dc(
                [
                    "run",
                    "--rm",
                    "--no-deps",
                    "--pull",
                    "never",
                    "api",
                    "python",
                    "-c",
                    PROBE,
                ],
                image,
            )
            return True
        except subprocess.CalledProcessError:
            return False

    def start(self, image):
        self.dc(
            [
                "up",
                "-d",
                "--no-deps",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "90",
                "api",
            ],
            image,
        )
        self.dc(["exec", "-T", "api", "python", "-c", SMOKE], image)
        if self.edge:
            self.dc(["up", "-d", "--no-deps", "--pull", "never", "edge"], image)
            self.edge_smoke(self.edge_config(image))

    def deploy(self, image, allow_schema_change=False):
        if not IMAGE.fullmatch(image):
            raise ValueError("Use a registry digest or local image ID")
        if not image.startswith("sha256:"):
            self.command(["docker", "image", "pull", image], image)
        if self.edge:
            self.edge_config(image)
            self.dc(["pull", "edge"], image)
        previous = self.previous_image(image)
        # Bootstrap the database on a new host without recreating an existing one.
        self.dc(
            ["up", "-d", "--no-recreate", "--wait", "--wait-timeout", "90", "db"], image
        )
        if previous:
            versions = json.loads(
                self.dc(
                    [
                        "run",
                        "--rm",
                        "--no-deps",
                        "--pull",
                        "never",
                        "migrate",
                        "python",
                        "-c",
                        SCHEMA_PROBE,
                    ],
                    image,
                    True,
                )
            )
            if not versions.get("current") or not versions.get("target"):
                raise RuntimeError("Cannot establish database schema versions")
            if versions["current"] != versions["target"] and not allow_schema_change:
                raise RuntimeError(
                    "Schema change requires review and --allow-schema-change. "
                    "The running API was left untouched"
                )
        if previous:
            self.dc(["stop", "api"], image)
        try:
            self.dc(["run", "--rm", "--no-deps", "--pull", "never", "migrate"], image)
            self.start(image)
        except subprocess.CalledProcessError as error:
            # Never downgrade the database automatically. The old image must
            # pass its own schema and ledger startup checks against this schema.
            self.dc(["stop", "api"], image)
            if previous and self.compatible(previous):
                self.start(previous)
                raise RuntimeError(
                    "Deployment failed; previous image restored"
                ) from error
            raise RuntimeError(
                "Deployment failed; no compatible previous image. API remains stopped"
            ) from error
        print("Deployment and readiness checks passed")


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    parser.add_argument("--compose-file", action="append", type=Path)
    parser.add_argument("--project-name")
    parser.add_argument("--allow-schema-change", action="store_true")
    args = parser.parse_args()
    compose = ["docker", "compose"]
    if args.project_name:
        compose += ["-p", args.project_name]
    for path in args.compose_file or [
        root / "docker-compose.yml",
        root / "ops/compose.release.yml",
        root / "ops/compose.edge.yml",
    ]:
        compose += ["-f", str(path.resolve())]
    Deployment(compose, edge=not args.compose_file).deploy(
        args.image, args.allow_schema_change
    )


if __name__ == "__main__":
    main()
