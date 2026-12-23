"""SQLAlchemy transaction helpers. Bind values, including JSON, on every query."""

from contextlib import contextmanager
from sqlalchemy import create_engine, text
from psycopg2.extras import Json
import hashlib
import json
from time import monotonic
from fastapi.encoders import jsonable_encoder
from ..tracing import tracing
from ..telemetry import observe_database_lock


class Conflict(Exception):
    pass


class Missing(Exception):
    pass


def database(url):
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=6, max_overflow=6, hide_parameters=True
    )
    with engine.connect() as conn:
        if conn.scalar(
            text(
                "select rolsuper or rolbypassrls or rolname <> 'nexus_app' from pg_roles where rolname=current_user"
            )
        ):
            raise RuntimeError("Use the restricted nexus_app account")
        if conn.scalar(text("select version_num from alembic_version")) != "014":
            raise RuntimeError("Check migrations")
        mismatch = conn.scalar(
            text("""
          select exists(
            select 1 from resource_buckets b left join reservations r
              on r.run_id=b.run_id and r.resource=b.resource
            group by b.run_id,b.resource,b.held,b.committed,b.consumed
            having b.held != coalesce(sum(r.qty) filter(where r.status='HELD'),0)
              or b.committed != coalesce(sum(r.qty) filter(where r.status='COMMITTED'),0)
              or b.consumed != coalesce(sum(r.qty) filter(where r.status='CONSUMED'),0)
          )
        """)
        )
        if mismatch:
            engine.dispose()
            raise RuntimeError("Inventory ledger mismatch; reconcile before starting")
    return engine


class Store:
    def __init__(self, conn, run=None, actor=None):
        self.conn = conn
        self.run = run
        self.actor = actor["name"] if actor else None
        self.owner_id = actor["id"] if actor else None

    def query(self, sql, **values):
        params = {"run": self.run, **values}
        with tracing.query(sql):
            return self.conn.execute(
                text(sql),
                {k: Json(v) if isinstance(v, dict) else v for k, v in params.items()},
            )

    def rows(self, sql, **values):
        return [dict(r) for r in self.query(sql, **values).mappings()]

    def one(self, sql, **values):
        row = self.query(sql, **values).mappings().one_or_none()
        if row is None:
            raise Missing("record not found")
        return dict(row)

    def lock(self):
        self.query("select set_config('lock_timeout','3000ms',true)")
        started = monotonic()
        try:
            return self.one("select * from runs where id=:run for update")
        finally:
            observe_database_lock(monotonic() - started)

    def command(self, scope, key, body, execute):
        """Store the response in the same transaction as the command."""
        if key is None:
            return execute()
        fingerprint = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.query(
            "select pg_advisory_xact_lock(hashtextextended(:lock,0))",
            lock=json.dumps([scope, key]),
        )
        prior = self.rows(
            "select fingerprint,response,owner_id from command_receipts where scope=:scope and key=:key",
            scope=scope,
            key=key,
        )
        if prior:
            if prior[0]["owner_id"] != self.owner_id:
                raise Conflict("idempotency key belongs to another or unknown operator")
            if prior[0]["fingerprint"] != fingerprint:
                raise Conflict("idempotency key reused with different input")
            return prior[0]["response"]
        result = execute()
        encoded = jsonable_encoder(result)
        self.query(
            "insert into command_receipts(scope,key,fingerprint,response,owner_id) values(:scope,:key,:hash,:response,:owner)",
            scope=scope,
            key=key,
            hash=fingerprint,
            response=encoded,
            owner=self.owner_id,
        )
        if self.actor:
            self.query(
                "insert into access_audit(actor,action,subject) values(:actor,'command',:subject)",
                actor=self.actor,
                subject=scope,
            )
        return result

    @contextmanager
    def scope(self, agent):
        self.query("select set_config('nexus.agent_id',:agent,true)", agent=str(agent))
        try:
            yield
        except Exception:
            raise
        else:
            self.query("select set_config('nexus.agent_id','',true)")

    def event(self, kind, payload, cause=None):
        return self.query(
            """with r as (update runs set seq=seq+1 where id=:run returning seq,version)
         insert into events(run_id,seq,type,version,cause_seq,payload)
         select :run,seq,:kind,version,:cause,:payload from r returning seq""",
            kind=kind,
            payload=payload,
            cause=cause,
        ).scalar_one()
