"""Provision a hosted demo database from a trusted terminal. Never print secrets."""

import getpass
import os
from pathlib import Path
import secrets
import subprocess
import sys
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
import re

import psycopg2
from psycopg2 import sql


class SetupError(ValueError):
    """Safe to display without including credentials."""


def normalize(url):
    url = url.strip()
    try:
        parts = urlsplit(url.replace("postgres://", "postgresql://", 1))
        valid = (
            parts.scheme == "postgresql"
            and parts.hostname
            and parts.username
            and parts.password
            and re.fullmatch(r"/[A-Za-z0-9_]+", parts.path)
            and not any(c.isspace() for c in url)
            and url.count("://") == 1
        )
    except ValueError:
        valid = False
    if not valid:
        raise SetupError(
            "Copy only the External Database URL from Render, then reset NEXUS_ADMIN_URL from the clipboard."
        )
    query = dict(parse_qsl(parts.query))
    query.setdefault("sslmode", "require")
    return urlunsplit(parts._replace(query=urlencode(query)))


def main():
    admin = normalize(
        os.getenv("NEXUS_ADMIN_URL")
        or getpass.getpass("Hosted external administrator URL (hidden): ")
    )
    path = Path(".nexus-hosted.env")
    if path.exists():
        values = dict(line.split("=", 1) for line in path.read_text().splitlines())
        runtime = values["DATABASE_URL"]
        password = unquote(urlsplit(runtime).password or "")
        if not password or urlsplit(runtime).hostname != urlsplit(admin).hostname:
            raise SetupError(
                "The existing private settings belong to a different database or are invalid."
            )
        parts = urlsplit(admin)
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        runtime = urlunsplit(
            parts._replace(netloc=f"nexus_app:{quote(password, safe='')}@{host}")
        )
        path.write_text(
            f"DATABASE_URL={runtime}\nOPERATOR_TOKEN={values['OPERATOR_TOKEN']}\n",
            encoding="utf-8",
        )
    else:
        password = secrets.token_hex(32)
        parts = urlsplit(admin)
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        runtime = urlunsplit(
            parts._replace(netloc=f"nexus_app:{quote(password, safe='')}@{host}")
        )
        with path.open("x", encoding="utf-8") as f:
            f.write(f"DATABASE_URL={runtime}\nOPERATOR_TOKEN={secrets.token_hex(32)}\n")
    with psycopg2.connect(admin) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname='nexus_app'")
            if not cur.fetchone():
                cur.execute(
                    sql.SQL(
                        "CREATE ROLE nexus_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Literal(password))
                )
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    # Verify the application login before changing the schema.
    with psycopg2.connect(runtime):
        pass
    env = dict(os.environ, MIGRATION_URL=admin)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "backend/alembic.ini",
            "upgrade",
            "head",
        ],
        env=env,
        check=True,
    )
    print(
        "Migrations complete. Copy DATABASE_URL and OPERATOR_TOKEN from .nexus-hosted.env into Render secrets."
    )


if __name__ == "__main__":
    try:
        main()
    except SetupError as exc:
        print(f"Setup: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Database errors may contain connection details.
        print(
            f"Provisioning failed ({type(exc).__name__}). Check database access and role permissions.",
            file=sys.stderr,
        )
        sys.exit(1)
