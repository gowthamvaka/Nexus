"""Authenticated Nexus API. Deployment configuration comes from environment variables."""

import asyncio
import json
import logging
import os
import secrets
import re
from contextlib import asynccontextmanager
from uuid import UUID, uuid4
from typing import Literal
from fastapi import (
    FastAPI,
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    Request,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.encoders import jsonable_encoder
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError, DBAPIError
from .infrastructure import database, Store, Conflict, Missing
from .negotiation.gemini import AgentUnavailable
from .simulation.engine import (
    initialize,
    command,
    disrupt,
    apply_disruptions,
    current,
    inventory_audit,
)
from .schemas import Scenario, RunRequest, Disruption, DisruptionBatch
from .optimization import (
    solve,
    solve_floor_constrained,
    MODEL_VERSION,
    DEPENDENCY_VERSION,
)
from .evaluation import evaluate, churn, quantity_summary
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from .security import (
    principal,
    permission,
    PERMISSIONS,
    RequestBudget,
    issue_token,
    public_demo_enabled,
)
from pydantic import BaseModel, Field
from .schemas.responses import (
    RunResponse,
    MetricsResponse,
    NegotiationResponse,
    AllocationResponse,
    DashboardResponse,
    ErrorResponse,
    ScenarioSummary,
    RunSummary,
    EventResponse,
    MessageResponse,
    InventoryResponse,
    BenchmarkResponse,
    ComparisonResponse,
    SessionResponse,
    OperatorResponse,
    OperatorChangeResponse,
    AccessAuditResponse,
    DisruptionResponse,
    HealthResponse,
    OverviewResponse,
    CommandResult,
)
from .telemetry import Telemetry
from .tracing import tracing, trace_id
from .config import setting
from opentelemetry.trace import Status, StatusCode
from time import monotonic


class OperatorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Literal[
        "administrator", "operator", "manager", "analyst", "auditor", "viewer"
    ]


def create_app(
    url=None, token=None, solver=solve, floor_solver=solve_floor_constrained
):
    @asynccontextmanager
    async def lifespan(app):
        app.state.bootstrap = (
            os.getenv("NEXUS_ALLOW_OPERATOR_TOKEN", "true").lower() == "true"
        )
        app.state.secret = token or setting(
            "OPERATOR_TOKEN", required=app.state.bootstrap
        )
        if app.state.bootstrap and len(app.state.secret) < 32:
            raise RuntimeError(
                "Bootstrap requires an operator token of at least 32 characters"
            )
        app.state.engine = database(url or setting("DATABASE_URL"))
        app.state.budget = RequestBudget(
            app.state.engine,
            read=int(os.getenv("NEXUS_REQUESTS_PER_MINUTE", "600")),
            write=int(os.getenv("NEXUS_WRITES_PER_MINUTE", "120")),
            stream=int(os.getenv("NEXUS_CONNECTIONS_PER_MINUTE", "30")),
        )
        try:
            yield
        finally:
            tracing.provider.force_flush(timeout_millis=5000)
            app.state.engine.dispose()

    private_docs = os.getenv("NEXUS_DISABLE_DOCS", "false").lower() == "true"
    app = FastAPI(
        title="SupplyChain Nexus",
        version="1.0",
        lifespan=lifespan,
        docs_url=None if private_docs else "/docs",
        redoc_url=None if private_docs else "/redoc",
        openapi_url=None if private_docs else "/openapi.json",
    )
    telemetry = Telemetry()

    def matches(value):
        return secrets.compare_digest(
            value.encode(), ("Bearer " + app.state.secret).encode()
        )

    def authorize(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(
            HTTPBearer(auto_error=False)
        ),
    ):
        actor = principal(
            app.state.engine,
            credentials.credentials if credentials else "",
            app.state.secret,
            app.state.bootstrap,
        )
        if not actor:
            raise HTTPException(401, "operator token required")
        if (
            actor["role"]
            not in PERMISSIONS[permission(request.method, request.url.path)]
        ):
            raise HTTPException(403, "permission denied")
        category = "read" if request.method == "GET" else "write"
        if not app.state.budget.allow(actor["name"], category):
            raise HTTPException(429, "request budget exceeded")
        request.state.actor = actor

    @app.middleware("http")
    async def trace(request, call_next):
        with tracing.request(request.headers, request.method) as span:
            return await handle_trace(request, call_next, span)

    async def handle_trace(request, call_next, span):
        cid = str(uuid4())
        started = monotonic()
        if (
            os.getenv("NEXUS_REQUIRE_TLS", "false").lower() == "true"
            and request.url.scheme != "https"
            and request.url.path not in ("/ready", "/live")
        ):
            return JSONResponse({"message": "HTTPS required"}, status_code=403)
        try:
            response = await call_next(request)
        except Exception:
            span.set_status(Status(StatusCode.ERROR))
            telemetry.observe(
                getattr(request.scope.get("route"), "path", "unmatched"),
                request.method if request.method in ("GET", "POST") else "OTHER",
                500,
                monotonic() - started,
            )
            raise
        telemetry.observe(
            getattr(request.scope.get("route"), "path", "unmatched"),
            request.method if request.method in ("GET", "POST") else "OTHER",
            response.status_code,
            monotonic() - started,
        )
        route = getattr(request.scope.get("route"), "path", "unmatched")
        span.update_name(request.method + " " + route)
        span.set_attribute("http.route", route)
        span.set_attribute("http.response.status_code", response.status_code)
        if response.status_code >= 500:
            span.set_status(Status(StatusCode.ERROR))
        response.headers["X-Request-ID"] = cid
        response.headers["X-Trace-ID"] = trace_id(span) or ""
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if not request.url.path.startswith(("/api/", "/docs", "/redoc", "/openapi")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
                "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
            )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        logging.getLogger("uvicorn.error").info(
            json.dumps(
                dict(
                    request_id=cid,
                    trace_id=trace_id(span),
                    method=request.method,
                    route=getattr(request.scope.get("route"), "path", None),
                    status=response.status_code,
                )
            )
        )
        return response

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(HTTPException)
    @app.exception_handler(Missing)
    @app.exception_handler(Conflict)
    @app.exception_handler(IntegrityError)
    @app.exception_handler(DBAPIError)
    @app.exception_handler(AgentUnavailable)
    async def errors(request, exc):
        if isinstance(exc, AgentUnavailable):
            code, msg = 503, str(exc)
        elif isinstance(exc, HTTPException):
            code, msg = exc.status_code, exc.detail
        elif isinstance(exc, RequestValidationError):
            code, msg = 422, "invalid input"
        elif isinstance(exc, IntegrityError):
            code, msg = 409, "database constraint violation"
        elif isinstance(exc, DBAPIError):
            if getattr(exc.orig, "pgcode", None) not in ("55P03", "40001", "40P01"):
                raise exc
            code, msg = 409, "resource busy; retry with the same idempotency key"
        else:
            code, msg = (404 if isinstance(exc, Missing) else 409), str(exc)
        return JSONResponse(dict(code=code, message=msg, details={}), status_code=code)

    api = APIRouter(
        prefix="/api/v1",
        dependencies=[Depends(authorize)],
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
        },
    )

    @app.get("/ready", response_model=HealthResponse)
    def ready():
        with app.state.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return {"status": "ready"}

    @app.get("/api/v1/demo-access")
    def demo_access():
        return {"enabled": public_demo_enabled()}

    @app.get("/live", response_model=HealthResponse)
    def liveness():
        return {"status": "alive"}

    @api.get("/session", response_model=SessionResponse)
    def session(request: Request):
        return {key: request.state.actor[key] for key in ("name", "role")}

    @api.get("/ops/metrics", response_class=PlainTextResponse)
    def operational_metrics(request: Request):
        if request.state.actor["role"] != "administrator":
            raise HTTPException(403, "permission denied")
        return PlainTextResponse(
            telemetry.render(app.state.engine.pool),
            media_type="text/plain; version=0.0.4",
        )

    @api.get("/commands/{key}", response_model=CommandResult)
    def command_receipt(key: str, request: Request, scope: str):
        if not re.fullmatch(
            r"scenarios|runs|runs/[0-9a-fA-F-]{36}/(start|pause|step|disruptions|baseline)",
            scope,
        ):
            raise HTTPException(400, "invalid command scope")
        required = (
            "scenario"
            if scope == "scenarios"
            else "benchmark"
            if scope.endswith("/baseline")
            else "simulate"
        )
        if request.state.actor["role"] not in PERMISSIONS[required]:
            raise HTTPException(403, "permission denied")
        with app.state.engine.connect() as conn:
            return Store(conn).one(
                "select response from command_receipts where scope=:scope and key=:key and owner_id=:owner",
                scope=scope,
                key=key,
                owner=request.state.actor["id"],
            )["response"]

    @api.get("/operators", response_model=list[OperatorResponse])
    def operators():
        with app.state.engine.connect() as conn:
            return Store(conn).rows(
                "select id,name,role,active,created_at from operators order by name"
            )

    @api.post("/operators", status_code=201, response_model=OperatorChangeResponse)
    def create_operator(
        body: OperatorCreate,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        # Credentials are returned once and never written to command receipts.
        with app.state.engine.begin() as conn:
            db = Store(conn, actor=request.state.actor)
            issued = []

            def execute():
                token, digest = issue_token()
                issued.append(token)
                row = db.one(
                    """insert into operators(name,role,token_hash)
                    values(:name,:role,:hash) returning id,name,role""",
                    name=body.name,
                    role=body.role,
                    hash=digest,
                )
                db.query(
                    "insert into access_audit(actor,action,subject) values(:actor,'created',:subject)",
                    actor=request.state.actor["name"],
                    subject=body.name,
                )
                return row

            row = db.command(
                "operators/" + request.state.actor["name"],
                idempotency_key,
                body.model_dump(),
                execute,
            )
            return dict(row, token=issued[0] if issued else None)

    @api.post("/operators/{oid}/rotate", response_model=OperatorChangeResponse)
    def rotate_operator(
        oid: UUID,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, actor=request.state.actor)
            issued = []

            def execute():
                row = db.one(
                    "select name from operators where id=:id and active for update",
                    id=oid,
                )
                token, digest = issue_token()
                issued.append(token)
                db.query(
                    "update operators set token_hash=:hash where id=:id",
                    hash=digest,
                    id=oid,
                )
                db.query(
                    "insert into access_audit(actor,action,subject) values(:actor,'rotated',:subject)",
                    actor=request.state.actor["name"],
                    subject=row["name"],
                )
                return dict(id=oid)

            row = db.command(f"operators/{oid}/rotate", idempotency_key, {}, execute)
            return dict(row, token=issued[0] if issued else None)

    @api.post("/operators/{oid}/revoke", response_model=OperatorChangeResponse)
    def revoke_operator(
        oid: UUID,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, actor=request.state.actor)

            def execute():
                row = db.one(
                    "update operators set active=false where id=:id returning name",
                    id=oid,
                )
                db.query(
                    "insert into access_audit(actor,action,subject) values(:actor,'revoked',:subject)",
                    actor=request.state.actor["name"],
                    subject=row["name"],
                )
                return {"id": oid, "active": False}

            return db.command(f"operators/{oid}/revoke", idempotency_key, {}, execute)

    @api.get("/audit", response_model=list[AccessAuditResponse])
    def access_audit(
        after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)
    ):
        with app.state.engine.connect() as conn:
            return Store(conn).rows(
                "select * from access_audit where id>:after order by id limit :limit",
                after=after,
                limit=limit,
            )

    @api.get("/health", response_model=HealthResponse)
    def health():
        with app.state.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return {"status": "ok"}

    @api.post("/scenarios", status_code=201, response_model=ScenarioSummary)
    def scenario(
        body: Scenario,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, actor=request.state.actor)
            return db.command(
                "scenarios",
                idempotency_key,
                body.model_dump(),
                lambda: db.one(
                    "insert into scenarios(name,config) values(:name,:config) returning id,name",
                    name=body.name,
                    config=body.model_dump(),
                ),
            )

    @api.get("/scenarios", response_model=list[ScenarioSummary])
    def scenarios(cursor: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
        with app.state.engine.connect() as conn:
            return Store(conn).rows(
                "select id,name from scenarios order by name,id offset :cursor limit :limit",
                cursor=cursor,
                limit=limit,
            )

    @api.get("/runs", response_model=list[RunSummary])
    def runs(cursor: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
        with app.state.engine.connect() as conn:
            return Store(conn).rows(
                """select r.id,s.name,r.version,r.status,r.tick,r.seed,r.seq
              from runs r join scenarios s on s.id=r.scenario_id order by s.name,r.id
              offset :cursor limit :limit""",
                cursor=cursor,
                limit=limit,
            )

    def status(db):
        return db.one(
            """select r.id,r.scenario_id,r.status,r.tick,r.version,r.seed,r.seq,s.name
               from runs r join scenarios s on s.id=r.scenario_id where r.id=:run"""
        )

    @api.post("/runs", status_code=201, response_model=RunResponse)
    def create(
        body: RunRequest,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, actor=request.state.actor)

            def execute():
                s = db.one("select * from scenarios where id=:id", id=body.scenario_id)
                initialize(
                    db, s, body.seed if body.seed is not None else s["config"]["seed"]
                )
                return status(db)

            return db.command(
                "runs", idempotency_key, body.model_dump(mode="json"), execute
            )

    @api.get("/runs/{rid}", response_model=RunResponse)
    def read(rid: UUID):
        with app.state.engine.connect() as conn:
            return status(Store(conn, rid))

    @api.get("/runs/{rid}/overview", response_model=OverviewResponse)
    def overview(rid: UUID):
        with app.state.engine.connect() as conn:
            conn.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            db = Store(conn, rid)
            run = status(db)
            config = Scenario(
                **db.one("select config from runs where id=:run")["config"]
            )
            return dict(run=run, quantities=quantity_summary(config, current(db)))

    @api.post(
        "/runs/{rid}/disruptions",
        status_code=202,
        response_model=DisruptionResponse,
        response_model_exclude_unset=True,
    )
    def shock(
        rid: UUID,
        body: Disruption,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid, actor=request.state.actor)
            return db.command(
                f"runs/{rid}/disruptions",
                idempotency_key,
                body.model_dump(),
                lambda: disrupt(db, body, idempotency_key),
            )

    @api.post(
        "/runs/{rid}/disruptions/batch",
        status_code=202,
        response_model=DisruptionResponse,
        response_model_exclude_unset=True,
    )
    def batch_shock(
        rid: UUID,
        body: DisruptionBatch,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid, actor=request.state.actor)
            payload = body.model_dump()
            return db.command(
                f"runs/{rid}/disruptions",
                idempotency_key,
                payload,
                lambda: apply_disruptions(db, body.changes, idempotency_key, payload),
            )

    @api.get("/runs/{rid}/disruptions/{did}/chain", response_model=list[EventResponse])
    def chain(rid: UUID, did: UUID):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            db.one("select id from disruptions where run_id=:run and id=:did", did=did)
            return db.rows(
                """with recursive chain as (
                select * from events where run_id=:run and type='disruption.received' and payload->>'id'=:did
                union all select e.* from events e join chain c on e.run_id=c.run_id and e.cause_seq=c.seq)
                select * from chain order by seq""",
                did=str(did),
            )

    @api.get("/runs/{rid}/events", response_model=list[EventResponse])
    def replay(
        rid: UUID,
        after_seq: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=500),
    ):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            status(db)
            return db.rows(
                """select * from events where run_id=:run and seq>:after
                   order by seq limit :limit""",
                after=after_seq,
                limit=limit,
            )

    @api.get("/runs/{rid}/inventory", response_model=InventoryResponse)
    def inventory(rid: UUID):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            status(db)
            mismatches = inventory_audit(db)
            return dict(reconciled=not mismatches, mismatches=mismatches)

    def read_negotiations(db, version, cursor=0, limit=100):
        return db.rows(
            """select n.*,a.id agreement_id,a.price unit_price,a.qty quantity,a.day,a.status agreement_status,
             a.supersedes_id, a.status current_agreement_status,
             (select j->>'status' from plan_projections p,
               jsonb_array_elements(p.projection->'agreements') j
               where p.run_id=n.run_id and p.version=n.version and j->>'id'=a.id::text) plan_status,
             (select jsonb_agg(jsonb_build_object('dispatch_day',d.dispatch_day,
                 'arrive_day',d.arrive_day,'quantity',d.quantity) order by d.dispatch_day)
                 from agreement_dispatches d where d.agreement_id=a.id) schedule,
             exists(select from agreement_dispatches d where d.agreement_id=a.id
                 and d.reconstructed) schedule_reconstructed
             from negotiations n left join agreements a on a.negotiation_id=n.id
             where n.run_id=:run and (:v is null or n.version=:v) order by n.version,n.code offset :cursor limit :limit""",
            v=version,
            cursor=cursor,
            limit=limit,
        )

    @api.get("/runs/{rid}/negotiations", response_model=list[NegotiationResponse])
    def negotiations(
        rid: UUID,
        version: int | None = None,
        cursor: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=500),
    ):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            status(db)
            return read_negotiations(db, version, cursor, limit)

    @api.get("/negotiations/{nid}/messages", response_model=list[MessageResponse])
    def messages(nid: UUID, cursor: int = Query(0, ge=0)):
        with app.state.engine.connect() as conn:
            db = Store(conn)
            db.one("select id from negotiations where id=:nid", nid=nid)
            return db.rows(
                """select m.*,n.version scenario_version,e.reason_code,
             case when d.message_id is null and m.sender <> 'SYSTEM' then
               jsonb_build_object('source','LEGACY_UNKNOWN')
             when d.message_id is null then null else jsonb_build_object(
               'source',d.source,'provider',d.provider,'model',d.model,
               'prompt_version',d.prompt_version,'round',d.round,
               'explanation',d.explanation,'validation',d.validation,
               'fallback',d.fallback,'attempts',d.attempts,'created_at',d.created_at,
               'context',d.context) end decision from messages m
             join negotiations n on n.id=m.negotiation_id
             left join decision_explanations e on e.message_id=m.id
             left join decision_evidence d on d.message_id=m.id
             where negotiation_id=:nid and seq>:cursor order by seq""",
                nid=nid,
                cursor=cursor,
            )

    def report(db, v):
        run = status(db)
        data = db.one(
            "select * from metrics where run_id=:run and version=:v",
            v=run["version"] if v is None else v,
        )
        snap = data["snapshot"]
        # Existing snapshots predate per-lot windows. Keep their original
        # latest-only validation and baseline semantics without rewriting storage.
        snap["inputs"].setdefault("window_version", 1)
        info = evaluate(snap["inputs"], snap["allocations"])
        money = db.one(
            """with projection as (
              select projection from plan_projections where run_id=:run and version=:v
             ), lots as (
              select l.* from projection p, jsonb_to_recordset(p.projection->'lots')
                as l(id uuid,qty int,retail_id uuid)
             ), legs as (
              select l.* from projection p, jsonb_to_recordset(p.projection->'reservations')
                as l(qty int,agreement_id uuid)
             )
             select coalesce((select sum(l.qty*a.price) from lots l join agreements a on a.id=l.retail_id),0) revenue,
              coalesce((select sum(l.qty*a.price) from legs l join agreements a on a.id=l.agreement_id),0) spend""",
            v=data["version"],
        )
        info["spend"] = int(money["spend"])
        info["margin"] = (
            int(money["revenue"])
            - info["spend"]
            - info["costs"]["assembly"]
            - info["costs"]["late"]
        )
        info["projected_margin"] = info["margin"]
        info["contract_spend"] = info["spend"]
        info["replacement_resource_cost"] = info["resource_cost"]
        finance = db.one(
            """
          with p as (select projection from plan_projections where run_id=:run and version=:v),
          lots as (select l.* from p,jsonb_to_recordset(p.projection->'lots')
            as l(id uuid,qty int,retail_id uuid)),
          legs as (select l.* from p,jsonb_to_recordset(p.projection->'reservations')
            as l(qty int,agreement_id uuid,status text))
          select coalesce((select sum(l.qty*a.price) from lots l join shipments s on s.id=l.id
              join agreements a on a.id=l.retail_id where s.arrive_day<=:tick),0) earned_revenue,
            coalesce((select sum(l.qty*a.price) from legs l join agreements a on a.id=l.agreement_id
              where l.status='CONSUMED'),0) consumed_contract_spend,
            coalesce((select sum(l.qty*greatest(0,s.arrive_day-a.day))
              from lots l join shipments s on s.id=l.id join agreements a on a.id=l.retail_id),0)
              contractual_delay
        """,
            v=data["version"],
            tick=snap["inputs"]["tick"],
        )
        info.update({k: int(v) for k, v in finance.items()})
        old = db.rows(
            "select snapshot->'allocations' as rows from metrics where run_id=:run and version=:v",
            v=data["version"] - 1,
        )
        info["churn"] = churn(old[0]["rows"], snap["allocations"]) if old else 0
        info.update(
            db.one(
                """select count(*) filter(where m.type in ('OFFER','COUNTEROFFER')) offers,
             count(*) filter(where m.type='REJECT') rejections,
             count(*) filter(where m.type='COMMIT') agreements
             from messages m join negotiations n on n.id=m.negotiation_id
             where n.run_id=:run and n.version=:v""",
                v=data["version"],
            )
        )
        data["result"].update(info)
        return data

    def read_allocations(db, version):
        data = report(db, version)
        saved = db.one(
            "select * from plan_projections where run_id=:run and version=:v",
            v=data["version"],
        )
        projection = saved["projection"]
        legs = projection["reservations"]
        if version is None:
            statuses = {
                str(r["id"]): r["status"]
                for r in db.rows(
                    """select id,status from reservations where run_id=:run
                       and id=any(cast(:ids as uuid[]))""",
                    ids=[r["id"] for r in legs],
                )
            }
            legs = [dict(r, status=statuses.get(r["id"], r["status"])) for r in legs]
        bookings = {}
        for leg in legs:
            if not leg["resource"].startswith("L"):
                continue
            key = (
                leg["agreement_id"],
                leg["carrier"],
                leg["dispatch_day"],
                leg["arrive_day"],
            )
            bookings[key] = bookings.get(key, 0) + leg["qty"]
        transport = [
            dict(
                agreement_id=k[0],
                carrier=k[1],
                dispatch_day=k[2],
                arrive_day=k[3],
                quantity=q,
            )
            for k, q in sorted(
                bookings.items(),
                key=lambda item: (item[0][2], item[0][1], str(item[0][0])),
            )
        ]
        return dict(
            version=data["version"],
            transport_schedule=transport,
            reservations=[
                dict(r, reservation_id=r["id"], id=r["bundle_id"]) for r in legs
            ],
            agreement_plan_states=projection["agreements"],
            reconstructed=saved["reconstructed"],
            unmet=data["result"]["unmet"],
            shipments=current(db) if version is None else projection["shipments"],
        )

    @api.get("/runs/{rid}/allocations", response_model=AllocationResponse)
    def allocations(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            return read_allocations(Store(conn, rid), version)

    @api.get("/runs/{rid}/metrics", response_model=MetricsResponse)
    def metrics(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            data = report(Store(conn, rid), version)
            return dict(
                version=data["version"], input_hash=data["input_hash"], **data["result"]
            )

    @api.get("/runs/{rid}/dashboard", response_model=DashboardResponse)
    def dashboard(rid: UUID, request: Request, version: int | None = None):
        # One PostgreSQL snapshot covers the operational dashboard.
        with app.state.engine.connect() as conn:
            conn.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            db = Store(conn, rid)
            run = status(db)
            selected = run["version"] if version is None else version

            def stats(v):
                row = report(db, v)
                return dict(
                    version=row["version"],
                    input_hash=row["input_hash"],
                    **row["result"],
                )

            return dict(
                run=run,
                metrics=stats(selected),
                previous=stats(selected - 1) if selected > 1 else None,
                allocations=read_allocations(db, None if version is None else selected),
                threads=read_negotiations(db, selected, limit=500)
                if request.state.actor["role"] in PERMISSIONS["history"]
                else [],
                execution=quantity_summary(
                    Scenario(
                        **db.one("select config from runs where id=:run")["config"]
                    ),
                    current(db),
                )
                if version is None
                else None,
            )

    def cached_benchmark(db, data, kind):
        rows = db.rows(
            """select * from benchmark_results where run_id=:run and version=:v
               and input_hash=:hash and model_version=:model and dependency_version=:dep and kind=:kind""",
            v=data["version"],
            hash=data["input_hash"],
            model=MODEL_VERSION,
            dep=DEPENDENCY_VERSION,
            kind=kind,
        )
        return rows[0] if rows else None

    @api.post("/runs/{rid}/baseline", response_model=BenchmarkResponse)
    def baseline(
        rid: UUID,
        request: Request,
        version: int | None = None,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid, actor=request.state.actor)

            def execute():
                data = report(db, version)
                kinds = (("relaxed", solver), ("minimums", floor_solver))
                cached = [cached_benchmark(db, data, kind) for kind, _ in kinds]
                if not all(cached):
                    locked = db.query(
                        "select pg_try_advisory_xact_lock(hashtextextended(:key,0))",
                        key=f"benchmark:{rid}:{data['version']}:{MODEL_VERSION}:{DEPENDENCY_VERSION}",
                    ).scalar_one()
                    if not locked:
                        raise Conflict("benchmark already running; retry shortly")
                    if not any(
                        db.query(
                            "select pg_try_advisory_xact_lock(76341,:slot)", slot=i
                        ).scalar_one()
                        for i in range(2)
                    ):
                        raise Conflict("benchmark capacity reached; retry shortly")
                results = []
                for kind, optimize in kinds:
                    row = cached_benchmark(db, data, kind)
                    if not row:
                        started = monotonic()
                        try:
                            result = optimize(data["snapshot"]["inputs"])
                        finally:
                            telemetry.observe_solver(kind, monotonic() - started)
                        db.query(
                            """insert into benchmark_results values(:run,:v,:hash,:model,:dep,:kind,:result)
                               on conflict do nothing""",
                            v=data["version"],
                            hash=data["input_hash"],
                            model=MODEL_VERSION,
                            dep=DEPENDENCY_VERSION,
                            kind=kind,
                            result=result,
                        )
                        row = cached_benchmark(db, data, kind)
                    results.append(row["result"])
                return dict(
                    run_id=rid,
                    version=data["version"],
                    input_hash=data["input_hash"],
                    model_version=MODEL_VERSION,
                    dependency_version=DEPENDENCY_VERSION,
                    result=results[0],
                    constrained=results[1],
                )

            return db.command(
                f"runs/{rid}/baseline", idempotency_key, {"version": version}, execute
            )

    @api.get("/runs/{rid}/comparison", response_model=ComparisonResponse)
    def comparison(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            data = report(db, version)
            relaxed = cached_benchmark(db, data, "relaxed")
            constrained = cached_benchmark(db, data, "minimums")
            if not relaxed or not constrained:
                raise Missing("benchmark has not been calculated for this model")
            return dict(
                version=data["version"],
                negotiated=data["result"],
                baseline=relaxed["result"],
                constrained=constrained["result"],
                model_version=MODEL_VERSION,
                dependency_version=DEPENDENCY_VERSION,
            )

    def act(rid: UUID, action: Literal["start", "pause", "step"], key, actor):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid, actor=actor)

            def execute():
                command(db, action)
                return status(db)

            return db.command(f"runs/{rid}/{action}", key, {}, execute)

    @api.post("/runs/{rid}/start", response_model=RunResponse)
    def start(
        rid: UUID,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return act(rid, "start", idempotency_key, request.state.actor)

    @api.post("/runs/{rid}/pause", response_model=RunResponse)
    def pause(
        rid: UUID,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return act(rid, "pause", idempotency_key, request.state.actor)

    @api.post("/runs/{rid}/step", response_model=RunResponse)
    def step(
        rid: UUID,
        request: Request,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return act(rid, "step", idempotency_key, request.state.actor)

    app.include_router(api)

    def events(rid, after):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            status(db)
            return db.rows(
                "select * from events where run_id=:run and seq>:after order by seq limit 100",
                after=after,
            )

    @app.websocket("/ws/runs/{rid}")
    async def live(ws: WebSocket, rid: UUID, after_seq: int = Query(0, ge=0)):
        origin = ws.headers.get("origin")
        if origin:
            scheme = "https" if ws.url.scheme == "wss" else "http"
            same_origin = f"{scheme}://{ws.url.netloc}"
            allowed = {
                item.strip().rstrip("/")
                for item in os.getenv("NEXUS_ALLOWED_ORIGINS", "").split(",")
                if item.strip()
            }
            if origin not in (allowed or {same_origin}):
                await ws.close(code=1008)
                return
        protocols = ws.scope.get("subprotocols", [])
        browser = len(protocols) == 2 and protocols[0] == "nexus"
        credential = (
            protocols[1]
            if browser
            else ws.headers.get("authorization", "").removeprefix("Bearer ")
        )
        if (
            os.getenv("NEXUS_REQUIRE_TLS", "false").lower() == "true"
            and ws.url.scheme != "wss"
        ):
            await ws.close(code=1008)
            return
        actor = await asyncio.to_thread(
            principal,
            app.state.engine,
            credential,
            app.state.secret,
            app.state.bootstrap,
        )
        if not actor or not await asyncio.to_thread(
            app.state.budget.allow, actor["name"], "stream"
        ):
            await ws.close(code=1008)
            return
        await ws.accept(subprotocol="nexus" if browser else None)
        checked = monotonic()
        try:
            while True:
                if monotonic() - checked >= 30:
                    actor = await asyncio.to_thread(
                        principal,
                        app.state.engine,
                        credential,
                        app.state.secret,
                        app.state.bootstrap,
                    )
                    if not actor:
                        await ws.close(code=1008)
                        return
                    checked = monotonic()
                batch = await asyncio.to_thread(events, rid, after_seq)
                for event in batch:
                    after_seq = event["seq"]
                    if actor["role"] not in PERMISSIONS["history"]:
                        if event["type"] not in (
                            "run.stable",
                            "run.paused",
                            "run.resumed",
                            "run.stepped",
                        ):
                            continue
                        event = dict(
                            event,
                            cause_seq=None,
                            payload={
                                k: v
                                for k, v in event["payload"].items()
                                if k in ("tick", "status", "filled", "version")
                            },
                        )
                    await ws.send_json(jsonable_encoder(event))
                if not batch:
                    try:
                        if (await asyncio.wait_for(ws.receive(), 0.25))[
                            "type"
                        ] == "websocket.disconnect":
                            return
                    except asyncio.TimeoutError:
                        pass
        except Missing:
            await ws.close(code=1008)
        except WebSocketDisconnect:
            return

    static = Path(__file__).resolve().parents[1] / "static"
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app


app = create_app()
