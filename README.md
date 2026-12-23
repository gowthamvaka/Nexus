# SupplyChain Nexus

An interactive multi-agent supply chain simulator that negotiates orders, reacts to disruptions and explains how allocations change. Nexus combines a live operations dashboard with a transactional backend and a centralized optimization benchmark.

![Nexus command center showing the supply chain network and shipment plan](docs/overview.png)

## What you can explore

- **Overview** shows fulfilment, costs, fairness, agreements, shipments and live activity.
- **Negotiations** shows offers, counteroffers, decisions and transport schedules.
- **Network** lets you select agents and trace their allocated routes.
- **Disruptions** changes supply, demand, cost or capacity during a run, including combined changes.
- **Analytics** compares negotiated plans with relaxed and minimum-order benchmarks. It also lets you inspect earlier plan versions.
- **Simulation controls** pause, resume and advance the six-day run. Deliveries and agreement states update as time advances.

The default scenario has two suppliers, a manufacturer, two carriers and two retailers. Agents use distinct policies and private limits. Reservations and agreements are validated before commitment, and historical plan projections are preserved.

## Hackathon demo

Open [Nexus](https://nexus-hackathon-iagz.onrender.com/) to enter the shared
demo workspace automatically when public demo access is enabled. Judges can
start simulations, apply disruptions and inspect analytics. Use
[`?operator=1`](https://nexus-hackathon-iagz.onrender.com/?operator=1) for
the private operator sign-in.

Set `NEXUS_PUBLIC_DEMO=true` to enable this mode on a synthetic demo instance.
The public workspace uses a shared operator identity. Visitors can see and
modify shared simulation data and consume API quota. Keep real data and
administrator credentials private, and disable public mode after the event.

## Run locally

Install Docker Desktop with Linux containers and Docker Compose v2, plus Python 3.10 or later. Start Docker Desktop first. Run these commands from the cloned repository root.

```powershell
git clone https://github.com/gowthamvaka/Nexus.git
Set-Location Nexus
if (-not (Test-Path .env)) { python -m backend.bootstrap }
docker compose up --build --wait api
docker compose ps
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Enter the `OPERATOR_TOKEN` from your local `.env` file on the sign-in screen. The bootstrap command creates random local credentials and never overwrites an existing file. Keep `.env` private.

To stop the services while keeping the database, run `docker compose down`. If you reuse the database volume, keep the same credentials.

## Five-minute demo

1. Select **New run**, keep the default scenario and start the simulation. The plan should allocate **110 units**.
2. Open **Negotiations** and inspect the manufacturer’s offers to a supplier. Select **Network** to trace an agent’s routes.
3. Open **Disruptions**, choose the S1 chip supply change and set the new quantity to **60**. Apply it on day zero.
4. Observe the revised **80-unit** plan, with 50 units for R1 and 30 for R2. Inspect the recovery chain.
5. Open **Analytics** to compare the negotiated plan with the centralized benchmark. Select version 1 to inspect the original plan.
6. Return to the latest version and use **Step** to advance the simulation through day six.

![Nexus analytics comparison](docs/analytics.png)

The centralized benchmarks use the same physical resources and delivery windows. The minimum-order benchmark enforces order floors. Both benchmarks ignore private price and budget limits, so their results are not a guarantee of an achievable negotiated outcome.

## Architecture

```mermaid
flowchart LR
    UI[React dashboard] <-->|REST and WebSocket| API[FastAPI service]
    API --> Planner[Agent negotiation and planning]
    API --> Solver[OR-Tools CP-SAT benchmark]
    Planner --> Ledger[Reservation and agreement lifecycle]
    API --> DB[(PostgreSQL)]
    Ledger --> DB
    Solver --> DB
```

The backend uses Python, FastAPI, SQLAlchemy, Alembic and PostgreSQL. The frontend uses React, TypeScript and Vite. Docker Compose runs the API, database and migration job. The API exposes interactive documentation at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) in the local configuration.

## Verify locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
python -m pytest backend/tests -q
python -m backend.smoke
npm ci --prefix frontend
npm run test:unit --prefix frontend
npm run build --prefix frontend
```

The smoke test requires the Compose stack to be running. For browser tests, install Playwright browsers with `npx playwright install` from `frontend`, then run `npm test` with the stack running. On Windows the Chromium project uses installed Chrome. Set `OPERATOR_TOKEN` in the test environment if the token is not in the root `.env`. For the full three-browser suite, set `PLAYWRIGHT_CROSS_BROWSER=1` and start a dedicated test stack with higher request quotas as shown in the CI workflow. The suite creates many runs under one identity.

## Project guide

| Area | Location |
| --- | --- |
| Agent policies and negotiation | [Role 1](backend/README.md) |
| APIs, persistence and lifecycle | [Role 2](docs/role2.md) |
| Dashboard and benchmarks | [Role 3](docs/role3.md) |
| Operations and recovery | [Operations guide](docs/operations.md) |
| Verification and limitations | [Readiness report](docs/final-readiness.md) |
| Manual demo verification | [Live dashboard check](docs/manual-demo-check.md) |

This repository is ready to explore locally with synthetic scenarios. Shared production deployment requires the additional infrastructure, security review and operational approvals listed in the readiness report.
