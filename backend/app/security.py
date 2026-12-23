"""Operator authentication, permissions and request budgets."""

from hashlib import sha256
import secrets
import re
import os
from sqlalchemy import text

from .infrastructure import Store

PUBLIC_DEMO_TOKEN = "nexus-public-demo"


def public_demo_enabled():
    return os.getenv("NEXUS_PUBLIC_DEMO", "false").lower() == "true"


ROLES = ("administrator", "operator", "manager", "analyst", "auditor", "viewer")
PERMISSIONS = {
    "read": set(ROLES) - {"viewer"},
    "overview": set(ROLES),
    "simulate": {"administrator", "operator"},
    "scenario": {"administrator", "manager", "operator"},
    "benchmark": {"administrator", "operator", "analyst"},
    "history": {"administrator", "operator", "manager", "auditor"},
    "users": {"administrator"},
    "audit": {"administrator", "auditor"},
}


def token_hash(token):
    return sha256(token.encode()).hexdigest()


def issue_token():
    token = secrets.token_urlsafe(48)
    return token, token_hash(token)


def principal(engine, token, bootstrap, allow_bootstrap):
    if not token:
        return None
    if public_demo_enabled() and secrets.compare_digest(
        token.encode(), PUBLIC_DEMO_TOKEN.encode()
    ):
        return {"id": "public-demo", "name": "public-demo", "role": "operator"}
    if allow_bootstrap and secrets.compare_digest(token.encode(), bootstrap.encode()):
        return {"id": "bootstrap", "name": "local-operator", "role": "administrator"}
    with engine.connect() as conn:
        rows = Store(conn).rows(
            "select id,name,role from operators where token_hash=:hash and active",
            hash=token_hash(token),
        )
    return dict(rows[0], id=str(rows[0]["id"])) if rows else None


class RequestBudget:
    """Atomic per-identity quotas shared by all API processes."""

    def __init__(self, engine, read=600, write=120, stream=30):
        self.engine = engine
        self.limits = {"read": read, "write": write, "stream": stream}
        if any(n < 1 for n in self.limits.values()):
            raise ValueError("request budgets must be positive")

    def allow(self, name, category="read"):
        with self.engine.begin() as conn:
            conn.exec_driver_sql("SET LOCAL lock_timeout = '1000ms'")
            return (
                conn.scalar(
                    text("""
                  insert into request_budgets(identity_hash,category,window_start,hits)
                  values(:identity,:category,date_trunc('minute',statement_timestamp()),1)
                  on conflict(identity_hash,category) do update set
                    window_start=excluded.window_start,
                    hits=case when request_budgets.window_start < excluded.window_start
                              then 1 else request_budgets.hits+1 end
                  where request_budgets.window_start < excluded.window_start
                     or request_budgets.hits < :maximum
                  returning hits
                """),
                    {
                        "identity": sha256(name.encode()).hexdigest(),
                        "category": category,
                        "maximum": self.limits[category],
                    },
                )
                is not None
            )


def permission(method, path):
    if path == "/api/v1/audit":
        return "audit"
    if path.startswith("/api/v1/operators"):
        return "users"
    if method == "POST":
        if path.endswith("/baseline"):
            return "benchmark"
        if path == "/api/v1/scenarios":
            return "scenario"
        return "simulate"
    if method == "GET" and (
        path in ("/api/v1/session", "/api/v1/health", "/api/v1/runs")
        or re.fullmatch(r"/api/v1/runs/[0-9a-fA-F-]{36}(/overview)?", path)
    ):
        return "overview"
    if path.endswith("/comparison"):
        return "benchmark"
    if path.startswith("/api/v1/negotiations/") or path.endswith(
        ("/negotiations", "/events", "/inventory", "/chain")
    ):
        return "history"
    return "read"
