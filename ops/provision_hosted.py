"""Provision a hosted demo database from a trusted terminal. Never print secrets."""
import getpass
import os
from pathlib import Path
import secrets
import subprocess
import sys
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import psycopg2
from psycopg2 import sql


def normalize(url):
    parts = urlsplit(url.replace("postgres://", "postgresql://", 1))
    if parts.scheme != "postgresql" or not parts.hostname or not parts.username:
        raise ValueError("Expected a PostgreSQL connection URL")
    query = dict(parse_qsl(parts.query))
    query.setdefault("sslmode", "require")
    return urlunsplit(parts._replace(query=urlencode(query)))


def main():
    admin = normalize(getpass.getpass("Hosted external administrator URL (hidden): "))
    path = Path(".nexus-hosted.env")
    if path.exists():
        values = dict(line.split("=", 1) for line in path.read_text().splitlines())
        runtime = values["DATABASE_URL"]
        password = __import__("urllib.parse", fromlist=["unquote"]).unquote(
            urlsplit(runtime).password or ""
        )
        if not password or urlsplit(runtime).hostname != urlsplit(admin).hostname:
            raise ValueError("Existing hosted settings do not match this database")
    else:
        password = secrets.token_hex(32)
        parts = urlsplit(admin)
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        runtime = urlunsplit(parts._replace(
            netloc=f"nexus_app:{quote(password, safe='')}@{host}"
        ))
        with path.open("x", encoding="utf-8") as f:
            f.write(f"DATABASE_URL={runtime}\nOPERATOR_TOKEN={secrets.token_hex(32)}\n")
    with psycopg2.connect(admin) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname='nexus_app'")
            if not cur.fetchone():
                cur.execute(sql.SQL(
                    "CREATE ROLE nexus_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                ).format(sql.Literal(password)))
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    # Verify the application login before changing the schema.
    with psycopg2.connect(runtime):
        pass
    env = dict(os.environ, MIGRATION_URL=admin)
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        env=env, check=True,
    )
    print("Migrations complete. Copy DATABASE_URL and OPERATOR_TOKEN from .nexus-hosted.env into Render secrets.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Database errors may contain connection details.
        print(f"Provisioning failed ({type(exc).__name__}). Check database access and role permissions.", file=sys.stderr)
        sys.exit(1)
