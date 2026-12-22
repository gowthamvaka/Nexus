# SupplyChain Nexus

Role 1 supplies the negotiation policies. Role 2 runs them behind a PostgreSQL-backed FastAPI service. See [agent contracts](backend/README.md) and [database and API design](docs/role2.md).

## Start locally

Use Docker Desktop with Linux containers, Compose v2 or newer and Python 3.10+. Run in the repository root.

```powershell
if (-not (Test-Path .env)) { python -m backend.bootstrap }
docker compose up --build --wait api
docker compose ps
```

The bootstrap command creates three random secrets and refuses to overwrite an existing file. The migration job exits after applying Alembic revisions. Only the API binds to the host, at 127.0.0.1:8000. PostgreSQL data persists in the project volume. Keep the same passwords when reusing the volume. Use `docker compose down` to stop the stack while keeping data.

Open [interactive API docs](http://127.0.0.1:8000/docs) and use **Authorize** with the OPERATOR_TOKEN value in .env. The following PowerShell example reads it without printing it.

```powershell
$token = ((Get-Content .env | Where-Object { $_ -like 'OPERATOR_TOKEN=*' }) -split '=',2)[1]
$headers = @{ Authorization = "Bearer $token" }
$api = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$api/health" -Headers $headers
$scenario = Invoke-RestMethod "$api/scenarios" -Method Post -Headers $headers -ContentType application/json -Body (@{name="Demo $(New-Guid)"} | ConvertTo-Json)
$run = Invoke-RestMethod "$api/runs" -Method Post -Headers $headers -ContentType application/json -Body (@{scenario_id=$scenario.id} | ConvertTo-Json)
$url = "$api/runs/$($run.id)"
Invoke-RestMethod "$url/start" -Headers $headers -Method Post
Invoke-RestMethod "$url/metrics" -Headers $headers
$shock = '{"type":"SUPPLY_CUT","target":{"agent":"S1","product":"CHIP"},"new_value":60,"expected_version":1}'
$result = Invoke-RestMethod "$url/disruptions" -Method Post -Headers ($headers + @{'Idempotency-Key'='cut-1'}) -ContentType application/json -Body $shock
Invoke-RestMethod "$url/metrics" -Headers $headers
Invoke-RestMethod "$url/disruptions/$($result.id)/chain" -Headers $headers
```

Expect 110 units, then 80 with 50 for R1 and 30 for R2. The Python equivalent is `python -m backend.smoke` with httpx installed. Each smoke run creates its own scenario and run.

## Development and tests

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
python -m pytest backend/tests -q
python -m backend.integration.local
ruff check backend
ruff format --check backend
```

The local integration runner uses PostgreSQL 18 binaries on Windows. Set PG_BIN to the bin directory for other installations. It creates a disposable password-protected cluster on loopback, runs Alembic and the tests, then stops it and removes only the temporary test directory. For Linux CI use an empty dedicated PostgreSQL cluster with NEXUS_TEST_ADMIN and run `python -m pytest backend/integration`. The CI fixture creates a database role and tables. Never point it at a shared or production database.

## Native deployment

On an empty dedicated database, provision the nexus_app role using backend/init.sql in psql with APP_PASSWORD in the process environment. Set MIGRATION_URL to a schema owner connection string, run `alembic -c backend/alembic.ini upgrade head`, then remove MIGRATION_URL from the API environment. Set DATABASE_URL to the restricted nexus_app connection string and OPERATOR_TOKEN to at least 32 random ASCII characters. Run `python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`.

This is a single-operator simulation. Keep it on loopback. Multi-user deployment requires additional authentication, transport protection and operations review. The Role 3 frontend and centralized solver are separate deliverables.

