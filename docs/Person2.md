# Person 2 integration contract

## Runtime

A command opens one SQLAlchemy transaction. PostgreSQL locks the run row before reading its current version. The request performs a complete planning round synchronously and returns after commit. Other runs can progress concurrently. A process crash before commit leaves no partial bundle. During a write, WebSocket clients continue reading the previous committed state.

The controller demo has S1 and S2, M1, L1 and L2, R1 and R2. Configure their stock, daily capacity, cost, demand and priority through the Scenario schema at /openapi.json. Prices are integer minor units. Day 0 is the planning round. Day 1 is the first possible production day. One controller uses two chips and one casing. The planner treats the two chips as a pair from a single source. The six-day horizon and participants are fixed in this release. A seed is stored for compatible experiments. Deterministic policies currently need no random draws.

## Storage

```mermaid
erDiagram
    scenarios ||--o{ runs : starts
    runs ||--o{ agents : owns
    agents ||--|| agent_private : restricts
    runs ||--o{ negotiations : records
    negotiations ||--o{ messages : orders
    messages ||--o| agent_decisions : explains
    negotiations ||--o| agreements : establishes
    runs ||--o{ orders : versions
    orders ||--o| bundles : groups
    bundles ||--o{ shipments : routes
    shipments ||--o{ reservations : consumes
    resource_buckets ||--o{ reservations : limits
    agreements ||--o{ reservations : covers
    runs ||--o{ disruptions : receives
    disruptions ||--|| replanning_runs : triggers
    runs ||--o{ events : sequences
    runs ||--o{ metrics : snapshots
    metrics ||--o| baseline_results : compares
    products ||--o{ bom_lines : requires
```

The planner stages Role 1 agreements in memory. The writer allocates each procurement contract across order legs, locks buckets in resource order and verifies held + committed + consumed ≤ capacity. Factory slots use production day. Carrier slots use dispatch day. A failed hold aborts the transaction, including provisional acceptance records. Successful rounds publish all events after commit. Planned lots are rebuilt together on a shock to preserve shared constraints. Eligible prices and existing contract quantities can be reused without new negotiations. Dispatched quantities remain consumed. A cut below consumed stock returns 409. Failed cost amendments roll back with the original agreement still in force.

Historical allocations expose the original shipment and reservation states. Without a version the endpoint returns current shipment and reservation states, including frozen shipments from earlier versions. Metrics count fulfilled demand up to each retailer's requested quantity. A reduction after dispatch can leave a physically larger shipped quantity. Fallback records describe rejected negotiation attempts, while route features describe alternate sources, splits, late arrivals, partial fills and unmet demand.

## Operator API

All business endpoints under /api/v1 require Authorization with a Bearer token. API documentation is public on loopback. Errors use HTTP status, code, message and details. Responses carry X-Request-ID. Structured access logs exclude secrets and message bodies.

| Method and path | Behavior |
|---|---|
| GET /health | Verifies database connectivity |
| POST or GET /scenarios | Create from a Scenario object or list IDs and names |
| POST /runs | Supply scenario_id and optional seed |
| GET /runs/{id} | Read status, tick, version and last event sequence |
| POST /runs/{id}/start | Plan at day zero or resume after pause |
| POST /runs/{id}/pause | Pause a stable run and reject shocks until resumed |
| POST /runs/{id}/step | First call on CREATED plans. Later calls advance one day even while paused. Day six completes the run |
| GET /runs/{id}/negotiations | Optional version, cursor offset and limit |
| GET /negotiations/{id}/messages | Ordered public terms after the sequence cursor |
| GET /runs/{id}/allocations | Optional version, shipments, leg reservations and unmet demand |
| POST /runs/{id}/disruptions | Idempotency-Key header, type, target, new_value and expected_version. Returns 202 with ID and version |
| GET /runs/{id}/disruptions/{did}/chain | Flat ordered event tree linked through cause_seq |
| GET /runs/{id}/metrics | Optional version, demand, filled units, fallback data and message counts |
| GET /runs | List saved run IDs, names, versions, status, tick and seed |
| GET /audit | Administrators and auditors can read immutable account and successful command attribution. Use `after` for the last audit ID and `limit` for pagination |
| POST /runs/{id}/baseline | Optional version. Solve with OR-Tools and return the cached benchmark for the same input hash on retries |
| GET /runs/{id}/comparison | Only returns a baseline with the same version and input hash. Returns 404 before calculation |

Use SUPPLY or SUPPLY_CUT with S1/CHIP, S2/CHIP or S2/CASING. DEMAND accepts R1 or R2. CAPACITY accepts M1, L1 or L2. COST accepts component suppliers with product, M1 assembly or L1/L2 transport. Values are absolute. Retrying an identical request with the same key returns the original ID. A different body with the same key or a stale version returns 409.

Successful commands record the authenticated operator and command scope in the
same transaction as their receipt. Retries do not create duplicate audit entries.
Failed commands leave no successful-command audit entry. Account changes are
recorded separately without credentials.

Receipts belong to the operator who submitted the command. Another operator
cannot replay or retrieve them. Receipts created before migration 013 have no
verified owner and cannot be replayed or retrieved. Check the current run state
before submitting a new command with a fresh key after an upgrade.

The WebSocket path is /ws/runs/{id}?after_seq=N. Send the HTTP Bearer header or use the browser subprotocols ["nexus", token]. Keep credentials out of the URL. A reconnect uses the last processed sequence. The server reads up to 100 committed events per batch and polls every 250 ms when idle. Deduplicate by run_id and seq. On a different frontend port use a same-origin development proxy for /api and /ws.

## Privacy and handoff

## Acceptance and historical plans

The planner prepares terms without accepting them. Within the run transaction,
the writer validates the agreement and holds resource quantities, checks that
each agreement is covered, records acceptance, then commits the bundle.
Any failed hold rolls back the round.

An explicit `version` on the allocations endpoint returns the stored plan
projection, including reservation states at approval. The endpoint also
returns `agreement_plan_states`. Negotiations expose
`current_agreement_status` and `plan_status` separately. Without a version,
allocations show current shipment and reservation states.

The migration marks older projections as `reconstructed` because their
original reservation states were not captured. New projections are stored
immutably when the plan is approved.

The runtime account cannot bypass PostgreSQL row-level security. A transaction-local agent ID gates private policies and decision rows. The privileged orchestrator reads scenario inputs and passes one policy to each agent. This assumes trusted Python code in one process. Do not give agents SQL access. Raw configs, input snapshots and utilities stay off public endpoints. The trusted Role 3 solver receives versioned inputs including frozen shipments. Cost aggregates are operator-only and may reveal unit costs in simple scenarios.

Tests cover real database rollback, concurrent stock requests, retry behavior, privacy, message history, ordered replay, stale requests, all shock classes, protected shipments and native loopback traffic. Run the commands in the root README. Before upgrading a persistent database, back it up and test migrations on a copy. Downgrading the initial revision drops simulation data.

