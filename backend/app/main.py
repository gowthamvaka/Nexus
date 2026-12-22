"""Authenticated Nexus API. Deployment configuration comes from environment variables."""

import asyncio
import json
import logging
import os
import secrets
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
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from .infrastructure import database, Store, Conflict, Missing
from .simulation.engine import initialize, command, disrupt, current
from .schemas import Scenario, RunRequest, Disruption


def create_app(url=None, token=None, solver=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.secret = token or os.getenv("OPERATOR_TOKEN", "")
        if len(app.state.secret) < 32:
            raise RuntimeError("Set OPERATOR_TOKEN to at least 32 characters")
        app.state.engine = database(url or os.environ["DATABASE_URL"])
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="SupplyChain Nexus", version="1.0", lifespan=lifespan)

    def matches(value):
        return secrets.compare_digest(
            value.encode(), ("Bearer " + app.state.secret).encode()
        )

    def authorize(
        credentials: HTTPAuthorizationCredentials | None = Depends(
            HTTPBearer(auto_error=False)
        ),
    ):
        if not credentials or not matches("Bearer " + credentials.credentials):
            raise HTTPException(401, "operator token required")

    @app.middleware("http")
    async def trace(request, call_next):
        cid = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = cid
        logging.getLogger("uvicorn.error").info(
            json.dumps(
                dict(
                    request_id=cid,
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
    async def errors(request, exc):
        if isinstance(exc, HTTPException):
            code, msg = exc.status_code, exc.detail
        elif isinstance(exc, RequestValidationError):
            code, msg = 422, "invalid input"
        elif isinstance(exc, IntegrityError):
            code, msg = 409, "database constraint violation"
        else:
            code, msg = (404 if isinstance(exc, Missing) else 409), str(exc)
        return JSONResponse(dict(code=code, message=msg, details={}), status_code=code)

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(authorize)])

    @api.get("/health")
    def health():
        with app.state.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return {"status": "ok"}

    @api.post("/scenarios", status_code=201)
    def scenario(body: Scenario):
        with app.state.engine.begin() as conn:
            return Store(conn).one(
                "insert into scenarios(name,config) values(:name,:config) returning id,name",
                name=body.name,
                config=body.model_dump(),
            )

    @api.get("/scenarios")
    def scenarios():
        with app.state.engine.connect() as conn:
            return Store(conn).rows("select id,name from scenarios order by name")

    def status(db):
        return db.one(
            "select id,scenario_id,status,tick,version,seed,seq from runs where id=:run"
        )

    @api.post("/runs", status_code=201)
    def create(body: RunRequest):
        with app.state.engine.begin() as conn:
            db = Store(conn)
            s = db.one("select * from scenarios where id=:id", id=body.scenario_id)
            initialize(
                db, s, body.seed if body.seed is not None else s["config"]["seed"]
            )
            return status(db)

    @api.get("/runs/{rid}")
    def read(rid: UUID):
        with app.state.engine.connect() as conn:
            return status(Store(conn, rid))

    @api.post("/runs/{rid}/disruptions", status_code=202)
    def shock(
        rid: UUID,
        body: Disruption,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        with app.state.engine.begin() as conn:
            return disrupt(Store(conn, rid), body, idempotency_key)

    @api.get("/runs/{rid}/disruptions/{did}/chain")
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

    @api.get("/runs/{rid}/negotiations")
    def negotiations(
        rid: UUID,
        version: int | None = None,
        cursor: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=500),
    ):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            status(db)
            return db.rows(
                """select n.*,a.id agreement_id,a.price unit_price,a.qty quantity,a.day,a.status agreement_status,
                 a.supersedes_id from negotiations n left join agreements a on a.negotiation_id=n.id
                 where n.run_id=:run and (:v is null or n.version=:v) order by n.version,n.code offset :cursor limit :limit""",
                v=version,
                cursor=cursor,
                limit=limit,
            )

    @api.get("/negotiations/{nid}/messages")
    def messages(nid: UUID, cursor: int = Query(0, ge=0)):
        with app.state.engine.connect() as conn:
            db = Store(conn)
            db.one("select id from negotiations where id=:nid", nid=nid)
            return db.rows(
                """select m.*,n.version scenario_version from messages m join negotiations n on n.id=m.negotiation_id
             where negotiation_id=:nid and seq>:cursor order by seq""",
                nid=nid,
                cursor=cursor,
            )

    def report(db, v):
        run = status(db)
        return db.one(
            "select * from metrics where run_id=:run and version=:v",
            v=run["version"] if v is None else v,
        )

    @api.get("/runs/{rid}/allocations")
    def allocations(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            data = report(db, version)
            rows = db.rows(
                """select b.id,b.code,b.status,r.resource,r.qty,r.status reservation_status,r.agreement_id
                from bundles b join reservations r on r.bundle_id=b.id where b.run_id=:run and b.version=:v
                order by b.code,r.resource,r.qty""",
                v=data["version"],
            )
            return dict(
                version=data["version"],
                reservations=rows,
                unmet=data["result"]["unmet"],
                shipments=current(db)
                if version is None
                else data["snapshot"]["allocations"],
            )

    @api.get("/runs/{rid}/metrics")
    def metrics(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            data = report(Store(conn, rid), version)
            return dict(
                version=data["version"], input_hash=data["input_hash"], **data["result"]
            )

    @api.post("/runs/{rid}/baseline")
    def baseline(rid: UUID, version: int | None = None):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid)
            data = report(db, version)
            if solver is None:
                raise HTTPException(501, "Role 3 solver is not installed")
            result = solver(data["snapshot"]["inputs"])
            db.query(
                """insert into baseline_results values(:run,:v,:hash,:result)
                       on conflict do nothing""",
                v=data["version"],
                hash=data["input_hash"],
                result=result,
            )
            return db.one(
                "select * from baseline_results where run_id=:run and version=:v",
                v=data["version"],
            )

    @api.get("/runs/{rid}/comparison")
    def comparison(rid: UUID, version: int | None = None):
        with app.state.engine.connect() as conn:
            db = Store(conn, rid)
            data = report(db, version)
            other = db.one(
                "select result from baseline_results where run_id=:run and version=:v and input_hash=:digest",
                v=data["version"],
                digest=data["input_hash"],
            )
            return dict(
                version=data["version"],
                negotiated=data["result"],
                baseline=other["result"],
            )

    def act(rid: UUID, action: Literal["start", "pause", "step"]):
        with app.state.engine.begin() as conn:
            db = Store(conn, rid)
            command(db, action)
            return status(db)

    @api.post("/runs/{rid}/start")
    def start(rid: UUID):
        return act(rid, "start")

    @api.post("/runs/{rid}/pause")
    def pause(rid: UUID):
        return act(rid, "pause")

    @api.post("/runs/{rid}/step")
    def step(rid: UUID):
        return act(rid, "step")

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
        protocols = ws.scope.get("subprotocols", [])
        browser = (
            len(protocols) == 2
            and protocols[0] == "nexus"
            and matches("Bearer " + protocols[1])
        )
        if not browser and not matches(ws.headers.get("authorization", "")):
            await ws.close(code=1008)
            return
        await ws.accept(subprotocol="nexus" if browser else None)
        try:
            while True:
                batch = await asyncio.to_thread(events, rid, after_seq)
                for event in batch:
                    await ws.send_json(jsonable_encoder(event))
                    after_seq = event["seq"]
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

    return app


app = create_app()
