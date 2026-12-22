"""SQLAlchemy transaction helpers. Bind values, including JSON, on every query."""

from contextlib import contextmanager
from sqlalchemy import create_engine, text
from psycopg2.extras import Json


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
        if conn.scalar(text("select version_num from alembic_version")) != "001":
            raise RuntimeError("Check migrations")
    return engine


class Store:
    def __init__(self, conn, run=None):
        self.conn = conn
        self.run = run

    def query(self, sql, **values):
        params = {"run": self.run, **values}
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
        return self.one("select * from runs where id=:run for update")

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
