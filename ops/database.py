"""Encrypted PostgreSQL backup and isolated restore through Docker Compose."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import shutil
from uuid import uuid4


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def compose(*args, **kwargs):
    return run("docker", "compose", "exec", "-T", "db", *args, **kwargs)


def pipe(source, destination):
    """Stream a dump without writing plaintext to the host filesystem."""
    with subprocess.Popen(source, stdout=subprocess.PIPE) as producer:
        try:
            with producer.stdout as stream:
                consumer = subprocess.run(destination, stdin=stream, check=False)
        finally:
            producer.wait()
        if consumer.returncode or producer.returncode:
            raise RuntimeError("Database stream failed")


def age_command(*args):
    executable = shutil.which("age")
    if not executable:
        raise RuntimeError("age must be available on PATH")
    return [executable, *args]


def backup(destination, recipient):
    destination = Path(destination).resolve()
    if not destination.is_dir():
        raise ValueError("backup destination must already exist")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = destination / f"nexus-{stamp}-{uuid4().hex[:8]}.dump.age"
    partial = target.with_suffix(".partial")
    try:
        pipe(
            [
                "docker",
                "compose",
                "exec",
                "-T",
                "db",
                "pg_dump",
                "-U",
                "postgres",
                "-d",
                "nexus",
                "-Fc",
            ],
            age_command("-r", recipient, "-o", str(partial)),
        )
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    print(target)


def restore(archive, identity):
    # Always restore into a new database. Existing databases are never replaced.
    name = "nexus_restore_" + uuid4().hex[:12]
    archive = str(Path(archive).resolve())
    # Authenticate the entire archive before creating a restore database.
    executable = age_command("-d", "-i", identity, archive)
    subprocess.run(executable, stdout=subprocess.DEVNULL, check=True)
    compose("createdb", "-U", "postgres", name)
    pipe(
        executable,
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "db",
            "pg_restore",
            "-U",
            "postgres",
            "--exit-on-error",
            "-d",
            name,
        ],
    )
    compose(
        "psql",
        "-U",
        "postgres",
        "-d",
        name,
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        "select version_num from alembic_version; select count(*) from runs; "
        "select count(*) from events;",
    )
    print("Restored into", name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    save = sub.add_parser("backup")
    save.add_argument("destination")
    save.add_argument("--recipient", required=True)
    load = sub.add_parser("restore")
    load.add_argument("archive")
    load.add_argument("--identity", required=True)
    args = parser.parse_args()
    if args.action == "backup":
        backup(args.destination, args.recipient)
    else:
        restore(args.archive, args.identity)
