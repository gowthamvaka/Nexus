# SupplyChain Nexus production readiness review

**Follow-up · A01, A02 and A04 fixed after this review.** The original findings and counts below describe the audited snapshot. New plans enforce the receiving window for each lot and retry feasible alternatives. See [delivery-window regression tests](../backend/integration/test_delivery_windows.py) and the [current tracker](readiness-backlog.csv). Carrier agreements now specify dispatch dates, arrival dates and quantities. See the [transport regression tests](../backend/integration/test_transport.py). A04 skips unchanged inputs and preserves unaffected orders across versions. See the [targeted replanning tests](../backend/integration/test_changes.py).

**Release decision — keep the current system on a trusted local machine with synthetic data.** It is a working demonstration of bargaining, disruptions and optimization. It is not ready for shared production planning or for making commitments against real inventory.

The highest-impact finding is a planning error. When only R2 orders 50 units, raising daily factory capacity from 49 to 50 changes fulfilment from 50 to zero. Correct this before investing in additional screens or infrastructure.

[Work tracker](readiness-backlog.csv) · [66-file snapshot manifest](readiness-snapshot.sha256) · [Original setup](../README.md) · [Existing experiment results](seeded-results.json)

## What was reviewed

The two supplied PDFs, domain and agent logic, live planner and simulation writer, persistence and migration, REST and WebSocket interfaces, optimization, evaluation, experiments, React client, deployment files, test suites, CI definitions and documentation. The manifest records source and project artifacts. It excludes secrets, dependency trees, generated builds and test caches. No Git history was available in this workspace.

**Release target assumed** — a shared service for named operators working with confidential simulation data. The current design explicitly chooses a trusted single operator and a fixed six-day demo. Some release work below becomes relevant only when crossing that boundary. For actual procurement or dispatch authority, also apply the additional deployment conditions at the end.

The review made no application changes. New test observations came from isolated processes and disposable PostgreSQL clusters. The recommendations are engineering judgments. A missing repository artifact does not establish that a separate hosting team lacks that control.

## Evidence and limits

| Check | Evidence |
|---|---|
| Unit and regression tests | 17 passed in this review |
| PostgreSQL, API, optimization and network integration | 22 passed, including live loopback HTTP and WebSocket tests, with four dependency deprecation warnings |
| Coverage | Integration suite alone covered 83% of backend.app statements. The standalone replanning orchestrator was 0% in that run. This is not combined branch coverage. |
| Build and static checks | Ruff lint and format passed for 35 Python files. TypeScript and the Vite production build passed. Compose configuration was checked. |
| Experiment replay | Recomputed all 30 paired trials from seed 42. Parsed result matched the saved JSON exactly. |
| Additional observations | Direct planner scenarios and two isolated database probes below. These record behavior, not passing requirements. |
| Browser | Reviewed the Playwright flow and saved screenshots. The previous implementation run passed one Chrome journey. This audit did not rerun it against the persistent user database. |
| Outside this review | Remote CI, live production infrastructure, independent security assessment, dependency advisory inventory, restore and failover drills, load certification, accessibility sign-off and organizational compliance. No such sign-off is implied. |

## Reproduction notes

Use a disposable database and a fresh default scenario for each case. All changes are absolute. Use the current expected version and unique disruption key when testing shocks.

| Case | Steps | Observed | Interpretation |
|---|---|---|---|
| A01 | Set R1 demand to 0 and R2 to 50. Compare factory capacities 49 and 50. | 49 allows lots of 49 on day 4 and 1 on day 5. At 50, R2 is rejected and receives zero. | The seller fixes bargaining to the latest selected arrival. One early lot is rejected, but an early lot alongside a later lot is allowed. The current validator does not enforce a consistent earliest day. |
| A01 sweep | Keep factory at 60. Sweep R1 demand from 0 through 60 while R2 requests 50. | R2 receives zero at each R1 value from 0 through 10 and 50 at the remaining values. | Default high-demand scenarios mask this discontinuity. Confirm the business rule before changing the algorithm. |
| A02 | Start the default run. Compare L1 negotiation terms with shipment rows. | One 110-unit agreement on day 2, with 60 dispatched day 2 and 50 day 3. | The single date does not encode the multi-day schedule. |
| A04/A06 | Start a default run. Submit DEMAND for R1 with its existing quantity 60. Read version 1 again. | HTTP 202, version 2, zero route churn, all prior reservation states RELEASED. | No-op churn and mixed historical/current state. No evidence of stock over-allocation. |
| A05 | Advance that run through day 6. | Run COMPLETED and shipments DELIVERED, while agreement rows still showed COMMITTED. | Lifecycle and closeout mismatch. |
| B01 | On day 2 send step twice, as a client might after losing the first response. | Successive day values 3 and 4. | Two deliberate steps are valid. There is no protocol to distinguish an accidental retry. |
| C02 | Set S1 stock to 0 and S2 to 40 chips. | Negotiated zero, benchmark 20 for R1 against its 30-unit floor. | This is a deliberate soft-floor model choice in the detailed design. It limits equivalent-constraint claims. |
| C06 | After day 2 reduce R1 demand to 20. Inspect metrics and shipment rows. | Metrics credit 70 units and the physical plan still totals 110. | Frozen dispatch is correct. The excess must be explained to operators. |

## Proposed order of work

P0 means resolve before shared use or document why a particular deployment is exempt. P1 means complete before general availability, with workload-specific limits agreed in advance. P2 means a further improvement. These are proposed priorities, not inherited requirements. **20 P0, 27 P1 and 2 P2**. These counts include control gaps and decisions as well as defects.

| Gate | Role 1 · Policy | Role 2 · Platform | Role 3 · UI and evaluation | Exit evidence |
|---|---|---|---|---|
| 1 · Correct plans | A01–A03, A12 | Dated contract and transaction enforcement | C02 and shared feasibility cases | All reproduced scheduling failures closed. Each promised date and quantity reconciles. |
| 2 · Correct history | A07–A11 | A04–A06, B01–B07 | B02, C01, C03–C07 | No-op, crash, retry, frozen and multi-shock tests pass. Historic reports are stable. |
| 3 · Controlled staging | Policy privacy and actor rules | D01–D07, E01–E05 | Credentials, session and audit UI | Access matrix, protected transport, reproducible release and timed restore demonstrated. |
| 4 · Pilot and general availability | Workload scenarios | B08–B09, E06–E10 | C08–C09 and operator testing | Performance, accessibility, observation, rollback and incident drills pass on the proposed deployment. |
| 5 · Continuous improvement | Extend the model where needed | Refactor and monitor | C10 and user research | E11 and model enhancements are prioritized by measured impact. |

Roles are suggestions for the existing three-person team. The first role listed leads each item. Role 2 has a disproportionate operations workload. Assign Role 1 the scenario and reconciliation fixtures and Role 3 the client contract, CI browser checks and performance reporting to share delivery. Require a second reviewer for release-critical changes.

## Phase 1 design acceptance matrix

This maps evidence to the 16 design gates. A green individual test is narrower than a release decision. Test paths below are relative to backend unless prefixed with frontend.

| ID | Assessment | Evidence and next check |
|---|---|---|
| AT-01 | Partial | tests/test_regression.py checks weight sensitivity. Prove all four live policy configurations can be varied independently. |
| AT-02 | Gap | ACCEPT uses a successful in-memory callback. Resolve actual hold timing and illegal-message side effects at the persistence boundary, A03. |
| AT-03 | Partial | tests/test_role1.py checks 1,000 seeded bargains. Expand to all role pairs, date boundaries, budgets and rounding. |
| AT-04 | Partial | integration/test_changes.py exercises the shock families. Assert specific affected and unaffected commitments, not only version and totals. |
| AT-05 | Gap | History exists but includes current state in old responses. Reconstruct every published metric and original disposition, A06. |
| AT-06 | Partial | integration/test_api.py covers restricted rows and message fields. Complete the end-to-end canary matrix, D02. |
| AT-07 | Partial | Termination is tested in isolation. Live fallback attempts and the time model need A08 and A10. |
| AT-08 | Partial | Hash and optimality checks exist. Align floor semantics, dates and model versioning, C02–C03. |
| AT-09 | Partial | The test asserts the first and last event. Assert ancestry, subjects, quantities and coverage of S2, M1, L2, R1 and R2. |
| AT-10 | Partial | integration/test_reservations.py injects each resource failure. Extend across the full API transaction including audit and replacement state. |
| AT-11 | Demonstrated in scope | 50 concurrent attempts for 180 units at 10 each yield 18 successes. Extend to mixed resources and multiple processes. |
| AT-12 | Partial | Repeated shocks and in-memory duplicates are covered. Persist deduplication for restart and broader commands, B01. |
| AT-13 | Demonstrated in scope | integration/test_lifecycle.py compares normalized messages and metrics across two runs. Extend to multi-shock and restart replay. |
| AT-14 | Partial | Key default prices, allocations, costs and margins match. Add full sequence, date, agreement linkage and event assertions. |
| AT-15 | Partial | Parameter changes and independent trials work, but the delivery-window counterexample requires a live regression grid. |
| AT-16 | Prior demonstration only | frontend/e2e/dashboard.spec.ts times disruption through analytics. Also time the complete start-through-comparison flow on target hardware under load. |

## Detailed work register

Line references use the snapshot above. File names abbreviated after the first path are under the same source tree. Items labelled reproduced were observed directly. Other items are code observations, proposed controls or verification work.

## A · Planning and negotiation

### A01 · Delivery windows

**P0 · Role 1** · `backend/app/simulation/planner.py:52,257–312`

Reproduced. The scheduler accepts any arrival by the latest day. Retail bargaining uses the preferred day as the earliest and fixes the seller to the last arrival. A feasible order can disappear or an early split can pass.

**Change** — Define earliest, preferred and latest days separately. Validate every lot. Search other feasible days before abandoning an order.

**Verify** — With R1 zero, R2 receives all 50 at both factory capacities 49 and 50. Test R1 demand 0–60, split and mixed carriers.

### A02 · Transport agreement dates

**P0 · Role 1+2** · `backend/app/simulation/planner.py:207–230 and engine.py:45,203`

Reproduced. L1 agrees to 110 on day 2 but 50 dispatch on day 3. Carrier purchase days are constants. Later rounds may quote dates already past.

**Change** — Define the meaning of each date. Negotiate one dated leg or an explicit multi-day schedule. Check remaining contractual quantity by date before reserving.

**Verify** — Each shipment has sufficient coverage for its dispatch and arrival. A wrong-day or overdrawn agreement fails the entire bundle.

### A03 · Acceptance and commitment

**P0 · Role 2+1** · `backend/app/simulation/planner.py:123 and engine.py:45,221`

Negotiations use a callback that always returns true. Audit confirms the bundle before database holds. The surrounding transaction protects persistence, but ACCEPT does not itself create the promised hold.

**Change** — Separate tentative decisions from durable reservations. Issue commit events only after all dated legs and retail terms validate. Either implement the specified ACCEPT boundary or formally revise AT-02.

**Verify** — Inject failure after every leg and immediately before commit. No successful event, held stock or partial deal survives. Distinguish accepted candidates from reservations.

### A04 · Targeted replanning

**P0 · Role 2** · `backend/app/simulation/engine.py:221,400`

Reproduced. An unchanged demand creates a version, releases previous reservations and replaces planned shipments. The writer loops through every committed bundle even for a local change.

**Change** — Detect no-ops before version increments. Compute impact from shared dependencies, freeze unaffected commitments and replace only the affected set in one transaction.

**Verify** — No-op requests leave business state unchanged. An isolated R2 change preserves R1 IDs, holds, prices and dates unless a shared dependency explains the change.

### A05 · Delivery lifecycle

**P0 · Role 2** · `backend/app/simulation/engine.py:146,372 and backend/app/domain/__init__.py:115`

Reproduced. After day 6 all shipments were delivered while agreements remained COMMITTED. Bundles and linked contracts have separate lifecycles.

**Change** — Reconcile delivered quantities to all retail, component and carrier contracts. Distinguish filled, shortened, superseded and cancelled balances. Record transition events.

**Verify** — The final run has zero unexplained active obligations, holds or pending shipments. Repeated reconciliation has no further effect.

### A06 · Immutable plan history

**P0 · Role 2+3** · `backend/app/main.py:168,243 and simulation/engine.py:221`

Reproduced. An old version combines snapshot shipments with today's reservation and agreement statuses. A reviewer cannot reconstruct the exact approval state from one response.

**Change** — Store as-of lifecycle history or immutable projections per version. Expose current disposition separately. Record transition time and reason.

**Verify** — Capture V1 responses, apply two shocks and complete delivery. V1 as-of data still matches the capture, and supersession links remain available.

### A07 · One recovery implementation

**P1 · Role 1** · `backend/app/replanning/orchestrator.py:26,98 and backend/app/simulation/planner.py:192`

The live engine uses allocate and a separate planner. The standalone impact, recover and amend behavior is not the live implementation. Integration coverage of orchestrator.py was zero.

**Change** — Consolidate policy into a single production entry point. Reuse it in the demo, experiments and API. Remove or clearly label reference-only code.

**Verify** — Trace a real shock from HTTP to the same tested policy. Include supply, transport, factory, cost and demand changes in combinations.

### A08 · Fallback evidence

**P1 · Role 1+3** · `backend/app/replanning/__init__.py:154 and simulation/engine.py:300–349`

The runtime infers alternate, split, late and partial labels from final routes. It can label an ordinary S2 purchase as recovery and lose unsuccessful attempts.

**Change** — Record each attempted option, previous failure, residual quantity, outcome and stop reason. Separate shipment characteristics from recovery attempts.

**Verify** — Recompute thread failures, order fallback rates and per-rung totals exclusively from persisted decisions. Each allowed rung terminates.

### A09 · Policy and private state

**P1 · Role 1** · `backend/app/agents/__init__.py:58–189 and simulation/planner.py:98–316`

The live planner constructs policies centrally with constants. Budget updates, quoting helpers and persistent perceptions are not consistently used. The policy table records decisions after the fact.

**Change** — Choose the authoritative policy source. Pass restricted observations to each role. Persist budget changes after commit and release. Expose only approved inputs for experiments.

**Verify** — Changing one role's price weight, stock or budget changes its decisions predictably. Concurrent commitments cannot overspend the budget.

### A10 · Termination and time

**P1 · Role 1** · `backend/app/negotiation/__init__.py:51,91,149 and simulation/engine.py:372`

Automated exchanges run at one tick. A separate silence timeout exists, but the integrated loop never simulates waiting. Planner retries have a fixed eight-pass ceiling.

**Change** — Document the synchronous protocol or implement message ticks and timeouts. Give exhaustion a typed, auditable partial outcome. Define what pause and step can interrupt.

**Verify** — A silent party, rejected amendment and exhausted route all terminate predictably. Test no negative or duplicated commitments.

### A11 · Change-specific rules

**P1 · Role 1** · `backend/app/simulation/engine.py:221–260 and simulation/planner.py:192`

Full recalculation can reprice an entire retail order after a demand increase. A cost conflict can roll back the shock itself. Lower costs can change the selected route.

**Change** — Separate external facts from commercial amendments. Retain old terms until replacement, negotiate demand deltas, and define which decreases affect only future deals.

**Verify** — A cost increase rejected by a counterparty leaves a visible unresolved fact and the original contract. Demand increases preserve the original priced quantity.

### A12 · Model authority and rounding

**P1 · Role 1+2** · `backend/app/domain/__init__.py:47, agents/__init__.py:106 and simulation/planner.py:14–88`

The database BOM, domain model, planner and solver duplicate assumptions. Prices are stored in minor units but policy inversion uses floating point. The same-source chip pair rule is implicit in planning.

**Change** — Version the scenario, BOM, lead times, currency scale, time rules and rounding. Adopt tested rounding around exact boundaries. Document indivisible chip pairs.

**Verify** — Golden tests cover odd stock, equal bounds, zero demand, fractional percentages and exact cents. A BOM change cannot silently alter only one method.

## B · Data integrity, services and recovery

### B01 · Retry-safe commands

**P0 · Role 2** · `backend/app/simulation/engine.py:372,400 and frontend/src/main.tsx:304`

Reproduced. Identical step requests advance two days. Only disruptions have durable key-based deduplication. Creation and start have ambiguous lost-response behavior.

**Change** — Add a command ID, payload fingerprint, expected tick and version, plus a stored result for every mutation. Reuse the same key across retries and reloads.

**Verify** — After commit but before response, simulate a disconnect. Ten retries return one outcome. A conflicting payload or stale expected tick is rejected.

### B02 · Consistent reads

**P0 · Role 2+3** · `backend/app/main.py:198–310 and frontend/src/api.ts:139`

Static finding. The client loads versioned metrics and an unversioned current allocation concurrently. Separate queries can observe different commits. Version alone also misses step changes.

**Change** — Serve a single coherent view with run, tick, version, last sequence and visible allocations. Alternatively pin all reads to one snapshot and reject inconsistent responses.

**Verify** — Run simultaneous step, shock, history and refresh operations. Never combine numbers or reservations from different revisions. Reconnect without losing the selected historical view.

### B03 · Relational invariants

**P0 · Role 2** · `backend/alembic/versions/v001.py and backend/app/reservations/__init__.py:21`

Some references only check the target UUID. The schema does not fully enforce that an agreement, shipment, reservation and bundle share the same owner and run. Several states are free text.

**Change** — Enforce composite ownership, valid states, allowed quantities, predecessor relationships and dated coverage. Permit intentional cross-version reuse only within the same run.

**Verify** — Database tests reject mismatched runs, shipment-to-bundle links and impossible transitions even if a writer bypasses application validation.

### B04 · Inventory reconciliation

**P1 · Role 2** · `backend/app/reservations/__init__.py:7–101 and simulation/engine.py:146`

Bucket totals duplicate reservation rows. Freeze updates counters separately. Local checks constrain totals but do not prove that every total matches its ledger.

**Change** — Add reconciliation per run, bucket, agreement and shipment, plus controlled repair procedures. Use one transition service for consumption and release.

**Verify** — After every mutation and restart, sums of HELD, COMMITTED and CONSUMED match buckets. A deliberately inconsistent test fixture raises an alert.

### B05 · Transaction contention

**P1 · Role 2** · `backend/app/infrastructure/__init__.py:16,53 and backend/app/simulation/engine.py:221`

Planning and many inserts execute while holding the run lock. Sorted per-call locks do not prove every multi-bundle workflow is deadlock-free.

**Change** — Measure transaction time, set appropriate timeouts, acquire resources in one global order and retry only transient failures with idempotency. Consider planning outside the write transaction with a version check.

**Verify** — Competing shocks, holds, expiry, retries and delivery finish within an agreed latency budget. No lost updates or partial effects.

### B06 · Crash recovery

**P1 · Role 2** · `backend/app/negotiation/__init__.py:91 and backend/app/reservations/__init__.py:89`

Thread deduplication lives in memory. Expiry runs only during stepping. Durable command resumption and crash-point evidence are limited.

**Change** — Specify synchronous rollback versus resumable work. Add durable request outcomes and startup reconciliation. If longer-lived holds are introduced, define expiry while paused.

**Verify** — Terminate a staging process during reserve, event insert and commit response. Restart and recover exactly one business outcome.

### B07 · API contracts

**P1 · Role 2** · `backend/app/main.py:84–330 and backend/app/schemas/__init__.py`

Responses are mainly untyped dictionaries. Invalid inputs lose field detail. Disruption POST returns 202 after synchronous processing. Scenario names are globally unique.

**Change** — Publish versioned response and error models, safe field-level explanations, consistent synchronous status codes or a durable job resource. Document units, compatibility and name scope.

**Verify** — Contract tests and generated frontend types agree with OpenAPI. Old clients fail cleanly or continue working against the next release.

### B08 · Bounded history

**P1 · Role 2+3** · `backend/app/main.py:113–193,331 and frontend/src/main.tsx:246–303`

Runs, scenarios and disruption chains can grow without pagination. The UI fetches one thread page, replays from zero on selection and appends events indefinitely.

**Change** — Use stable cursors and a per-run snapshot watermark. Page older activity, bound memory, handle retention gaps, reconnect with backoff and detect duplicate or missing events.

**Verify** — With long histories, the first page loads promptly and all data remains reachable. Verify a forced disconnect during a shock and a slow consumer.

### B09 · Database scale

**P1 · Role 2** · `backend/alembic/versions/v001.py and backend/app/main.py:198–226`

Aggregate reads repeatedly join reservations, lots and agreements. Several high-use references lack dedicated indexes. Small test data cannot establish production performance.

**Change** — Measure query plans with representative data. Consider shipment, agreement, event parent and run/version indexes where measured. Define retention and archive access.

**Verify** — Record peak query time and storage growth before and after indexing. Demonstrate bounded archive queries and purge behavior without losing required history.

## C · Benchmarking, evidence and operator experience

### C01 · Independent dashboard availability

**P0 · Role 3** · `frontend/src/api.ts:139 and backend/app/main.py:271`

Every view waits for an optimization POST in Promise.all. A timeout or solver conflict can hide a valid committed plan and its recovery history.

**Change** — Load the operational snapshot first. Request the benchmark separately, display pending, unavailable or failed states, and offer safe retry.

**Verify** — Force solver failure after successful planning. Operators can still see and control the current plan. Comparison never presents an unavailable result as optimal.

### C02 · Comparable feasibility rules

**P0 · Role 1+3** · `backend/app/optimization/__init__.py:11 and backend/app/evaluation/__init__.py:8`

Reproduced. With S1 zero and S2 at 40 chips, the solver fills 20 for R1 below its floor of 30. Negotiation fills zero. The soft objective is in the design, but the roadmap asks for equivalent constraints.

**Change** — Keep the omniscient relaxation explicitly labelled. Add a like-for-like variant with identical physical, window and minimum-order rules or restrict claims. Check shared invariants before either result is published.

**Verify** — Show both feasible sets and unsatisfied constraints. A test for 20 available units explains the difference. Neither result is advertised as proof of superior bargaining.

### C03 · Benchmark cache validity

**P1 · Role 3** · `backend/app/main.py:271–310 and backend/app/simulation/engine.py:336–370`

The input hash covers snapshot inputs but lacks model, evaluator, objectives and solver versions. An old baseline can be compared with a freshly recomputed metric definition.

**Change** — Include semantic model versions and dependency provenance in the cache key. Refresh on incompatibility and verify the hash on reads and writes.

**Verify** — An evaluator upgrade produces a distinct result or explicit migration. Old reports remain reproducible from archived inputs.

### C04 · Solver workload

**P1 · Role 3+2** · `backend/app/main.py:271 and backend/app/optimization/__init__.py:11`

Three passes allow three seconds each. A database transaction stays open during solving. Concurrent misses can repeat work before insert conflict handling.

**Change** — Release the DB connection during computation. Coalesce duplicate requests, limit active solves and expose a total deadline and outcome. Use a worker only if profiling warrants it.

**Verify** — Concurrent requests for one version produce one computation. A stalled solve cannot exhaust the API connection pool or delay unrelated run controls.

### C05 · Financial and delay semantics

**P1 · Role 3** · `backend/app/evaluation/__init__.py:8 and backend/app/main.py:198`

Delay uses preferred day rather than the original agreement date. Selected-version cost rates also value frozen shipments. Margin and resource cost therefore need explicit interpretation.

**Change** — Show contractual and preferred-date delay separately. Distinguish actual historical cost, projected cost and replacement valuation. Define tax, currency and rounding scope before external use.

**Verify** — Reprice after dispatch and amend a deadline. Historical actuals stay fixed and projected values reconcile to individual lots.

### C06 · Shipped versus credited units

**P1 · Role 3** · `backend/app/evaluation/__init__.py:58–87 and frontend/src/Views.tsx:98`

Reproduced. After dispatch, reducing R1 demand to 20 leaves 110 physical units in the plan but credits 70. The UI needs to explain the 40 excess units.

**Change** — Break out requested, committed, dispatched, delivered, credited, excess and unfilled quantities. Make the per-retailer reconciliations visible.

**Verify** — The day-2 demand-reduction example shows 40 excess explicitly. Every KPI is explained by drill-down rows.

### C07 · Decision explanations

**P1 · Role 3** · `backend/app/simulation/engine.py:45–141 and frontend/src/Views.tsx:266`

Decision reason stores the message type. The UI uses generic end-of-thread copy. The design also requests individual utilities and Nash product for authorized evaluation.

**Change** — Persist safe reason codes such as deadline or capacity failure. Compute sensitive deal-quality measures inside an authorized evaluator, away from public event payloads.

**Verify** — An operator can explain each failure and amendment without exposing another agent's private limit or utility.

### C08 · Usability and accessibility

**P1 · Role 3** · `frontend/src/Network.tsx:141, Views.tsx:201 and style.css`

Custom SVG uses interactive nodes, animation and color. Browser tests cover one main journey, not complete keyboard, assistive technology or reduced-motion use.

**Change** — Provide route and offer data equivalents, accessible graph descriptions, focus management, live status announcements, clear units and keyboard controls. Respect motion preferences.

**Verify** — Verify keyboard-only flow, screen reader navigation, visible focus, contrast, zoom, reduced motion and mobile controls against the selected WCAG 2.2 target.

### C09 · Resilience in the UI

**P1 · Role 3** · `frontend/src/main.tsx:188–335 and frontend/src/api.ts:112`

A refresh can replace the selected state. A request timeout can occur after a successful mutation. Error and session recovery are limited.

**Change** — Retain a clearly marked last-good view, show pending commands, reconcile ambiguous submissions by command ID, and provide reconnect, reauthentication and retry actions.

**Verify** — Exercise offline, stale, expired session, validation error, failed benchmark, server restart and two-tab cases. No duplicated operations or silent lost edits.

### C10 · Research quality

**P2 · Role 3** · `backend/experiments.py and docs/seeded-results.json`

The 30 paired trials vary supply, road and factory capacity at the initial round. Production policy runs are deterministic. This sample does not characterize multi-shock reliability.

**Change** — Maintain named scenario suites, paired differences, uncertainty, worst cases, model versions and raw inputs. Add demand, cost, combined shocks, bottlenecks and rare failures.

**Verify** — A teammate reproduces each trial from the report and can identify which scenarios change conclusions. No general performance claim rests on the demo alone.

## D · Security, privacy and operational governance

### D01 · Identity and authorization

**P0 · Role 2** · `backend/app/main.py:35–62,113–194 and backend/alembic/versions/v001.py`

A shared operator token authorizes all operations. There is no user, organization or object-ownership policy. This fits trusted loopback use only.

**Change** — For shared service use named identities, expiring sessions, revocation, least privilege and explicit read, operate and administer permissions. Define tenant scope only if multiple organizations share the service.

**Verify** — Automated authorization matrix covers reads, mutations, history, analytics and WebSocket subscription. Removed users lose access. No shared production credential.

### D02 · Agent privacy and operator visibility

**P0 · Role 2** · `backend/app/infrastructure/__init__.py:57 and backend/alembic/versions/v001.py`

Forced RLS covers private policies and decisions. Trusted orchestration can select context and read full scenario and metrics snapshots. Aggregate costs may imply per-unit values.

**Change** — Document trust boundaries and classify each field. Keep SQL out of agent policies. Restrict raw snapshot access, enforce private evaluator permissions and validate pool context cleanup.

**Verify** — Canary checks across agents, errors, HTTP, sockets, logs, exports and recycled connections, including an exception inside the private scope. Explicitly document permitted disclosures.

### D03 · WebSocket and HTTP boundary

**P0 · Role 2+3** · `backend/app/main.py:341–376 and frontend/src/main.tsx:257`

Browser credentials use a WebSocket subprotocol. No explicit Origin allowlist or ongoing authorization check is shown. The local stack serves HTTP.

**Change** — For shared deployments terminate TLS, require secure sockets, allowlist browser origins, avoid long-lived credentials in handshake metadata, revalidate sessions and redact all sensitive headers.

**Verify** — Verify trusted origins, clean session revocation during live streams, no credentials in traces, and correct proxy handling of reconnects and idle timeouts.

### D04 · Secrets and database roles

**P0 · Role 2** · `backend/bootstrap.py, backend/init.sql and docker-compose.yml`

Local .env provisioning and a separate app account exist. Compose migrations use the PostgreSQL administrator. Rotation and production secret distribution are unspecified.

**Change** — Use an environment-specific secret store and restricted migration owner. Keep the bootstrap administrator out of regular deployment. Document database and operator rotation.

**Verify** — Rotate each secret on a staging copy with existing data, confirm revocation and service recovery. Verify artifacts, logs and backups exclude unneeded credentials.

### D05 · Resource protection

**P0 · Role 2** · `backend/app/main.py:98–376 and docker-compose.yml`

There are no explicit per-identity workload quotas, request concurrency budgets or deployment resource ceilings in the project.

**Change** — Set body size, request and socket caps, solver quotas, request budgets and timeouts at the service and gateway. Use backpressure and clear retry guidance.

**Verify** — A controlled staging overload returns bounded errors while health checks and unrelated work remain available. Measure peak memory and recovery.

### D06 · Data governance

**P1 · Role 2+3** · `backend/alembic/versions/v001.py, docs/role2.md`

Snapshots, names, messages and immutable events can accumulate indefinitely. No retention, access-review or deletion lifecycle is supplied.

**Change** — Establish whether real customer, supplier or personal data is permitted. Set ownership, retention, archival, deletion, export and audit procedures for the actual deployment.

**Verify** — Prove data inventory, expiry, controlled restore and deletion exceptions with synthetic records. Keep customer data out until reviewed.

### D07 · Security verification

**P1 · Role 2** · `.github/workflows/role2.yml and backend/integration/test_api.py`

Existing authentication and RLS tests are useful. No independent assessment or project-specific control inventory is present.

**Change** — Write a threat model covering the browser, app, private agents, solver, database and maintainers. Map relevant OWASP ASVS controls to tests, named owners and exceptions.

**Verify** — Before exposure, review evidence of identity, isolation, input handling, secrets and supply-chain controls. Resolve or formally accept findings with deadlines.

## E · Deployment, reliability and release engineering

### E01 · Backups and disaster recovery

**P0 · Role 2** · `docker-compose.yml and README.md`

A named volume survives ordinary restarts. There is no demonstrated recovery from host loss, corruption or accidental deletion.

**Change** — Agree maximum data loss and downtime. Automate encrypted backups in a separate failure domain, use WAL archiving or managed point-in-time recovery when required, and monitor backup freshness.

**Verify** — Restore to a clean staging environment. Verify event continuity, balances, run history and API behavior. Record achieved recovery point and elapsed recovery time.

### E02 · Safe migrations and rollback

**P0 · Role 2** · `backend/alembic/versions/v001.py, infrastructure/__init__.py:16 and backend/alembic/env.py`

Startup requires revision 001. Downgrading that revision drops all application tables. The test fixture only demonstrates a fresh upgrade.

**Change** — Define compatible schema ranges, expand and contract changes, backfill validation, a single migration owner and a data-preserving rollback or forward-fix plan.

**Verify** — Rehearse upgrade on populated production-like data, run old and new readers, interrupt the migration and recover without dropping data.

### E03 · Release provenance

**P0 · Role 2** · `.github/workflows, root workspace`

No .git history is present here. Workflows exist, but remote execution, branch controls and the deployed commit cannot be verified from this copy.

**Change** — Establish the authoritative repository and release tag, protected reviews and required checks. Associate the immutable release image, schema and config with that commit.

**Verify** — An independent operator can identify, reproduce and revert the running build. Preserve this snapshot manifest as an interim reference.

### E04 · Operational visibility

**P0 · Role 2** · `backend/app/main.py:63,98 and backend/app/infrastructure/__init__.py`

Structured HTTP status and request ID exist. Health checks issue SELECT 1. No supplied latency distributions, failure alerts or end-to-end trace correlation.

**Change** — Correlate request, actor, run, version, disruption and command IDs. Add liveness and readiness, metrics, alerts and a dashboard for failures, latency, queueing, locks, pool saturation, solver time and event lag.

**Verify** — An operator can follow one failed replan from UI to DB and diagnose a failed dependency. Deliberately trip an alert in staging and measure its delivery.

### E05 · Reproducible builds

**P1 · Role 2** · `backend/requirements.txt, frontend/package-lock.json and backend/Dockerfile`

Node uses npm ci. Python contains version ranges and unlocked transitive dependencies. Base images and workflow references can move.

**Change** — Generate reproducible Python locks with integrity checks for supported targets. Pin release images, record component inventory, check licenses and automate reviewed dependency updates.

**Verify** — Clean builds produce equivalent dependency manifests. CI checks outdated or affected components and records remediation owners. Address observed WebSocket and test-client deprecations.

### E06 · Deployment workflow

**P1 · Role 2** · `.github/workflows/role1.yml, role2.yml and docker-compose.yml`

CI files cover tests, Compose and browser checks. There is no demonstrated signed release, staging promotion, rollback automation or drift detection.

**Change** — Build once and promote the same image. Isolate staging from production, keep configuration reviewed and deploy with smoke checks, staged traffic and rollback triggers.

**Verify** — Deploy the same digest to staging and production. Rehearse an unsuccessful release and verify data compatibility after rollback.

### E07 · Runtime resilience

**P1 · Role 2** · `docker-compose.yml and backend/Dockerfile`

Loopback binding and non-root execution are appropriate locally. One host and one database are failure domains. The deployment has no defined restart or draining policy.

**Change** — Set restart behavior, readiness, graceful shutdown, connection budgets and resource limits. Select replicated hosting or managed database failover only against agreed availability needs.

**Verify** — Restart API and database during a workload. Confirm retries, connection recovery and zero orphaned commitments. Document measured downtime.

### E08 · Capacity tests and service objectives

**P1 · Role 2+3** · `backend/integration/test_reservations.py and frontend/e2e/dashboard.spec.ts`

Fifty concurrent bucket requests test correctness. One browser threshold does not establish user capacity, latency percentiles or uptime.

**Change** — Specify concurrent operators, active runs, sockets, dataset sizes, shocks per minute and retention. Test realistic steady load, bursts and sustained operation in staging. Report percentiles and errors per operation.

**Verify** — Record p50, p95, p99, throughput, memory and DB lock time. Meet agreed targets across the full workload and publish the supported capacity envelope.

### E09 · Incident response and continuity

**P1 · All roles** · `README.md and docs/role2.md`

Setup and shutdown are documented. Recovery ownership, on-call, incident communication and support procedures are missing from this copy.

**Change** — Write short playbooks for failed deployment, inaccessible DB, inconsistent inventory, stale dashboard, solver timeout and compromised credentials. Assign primary and backup owners.

**Verify** — A teammate outside the implementing role follows each runbook in staging. Record lessons, recovery times and unresolved risks.

### E10 · Release quality gates

**P1 · All roles** · `backend/tests, backend/integration and frontend/e2e`

The existing checks emphasize the default scenario. Browser coverage is one journey. No combined branch baseline, failure budget or release evidence bundle is defined.

**Change** — Use the AT matrix below, property tests, integration checks, seeded regression, migration tests and browser coverage. Add static type checks for Python and lint plus component tests for React.

**Verify** — The release candidate passes on a clean environment with no skipped required tests. Archive CI results, coverage, scenario snapshots, browser traces with secrets redacted and rollback evidence.

### E11 · Maintainability

**P2 · All roles** · `backend/app/main.py, simulation/engine.py and frontend/src/main.tsx`

Large modules mix API, query, orchestration and display concerns. The api package is empty. Some policy logic is duplicated.

**Change** — Extract focused routers, typed repositories, planning and reporting services, frontend data hooks and shared contract types. Record design decisions and module owners.

**Verify** — Architectural checks cover import boundaries and public contracts. A new shock type has a documented extension path and isolated tests.

## Release checklist and boundaries

- **Before any wider pilot** — name the service owner, clarify allowable data, document delivery and pricing rules, resolve all applicable P0 items, and keep the pilot read-only with respect to real trading partners.
- **Before general availability** — close P1 items or record a dated risk acceptance with owner and fallback. Attach the release digest, migration and restore results, load distribution, access tests, open limitations and incident contacts.
- **Suggested starting performance test** — run 1, 5 and 20 concurrent operators in staging with representative retained history, then a burst and sustained workload. Adapt counts to signed-off demand. Measure start through comparison separately from shock through comparison. Keep the design's 10-second browser target visible. Do not use a single local latency sample as a percentile. Set availability, recovery time and data loss targets with the operator before selecting infrastructure.
- **If real transactions are intended** — add an approval boundary before purchase or dispatch, durable external operation IDs, partner acknowledgements, reconciliation, duplicate prevention, compensation and human override. Validate item master data, lead times, units, time zones, currency, contract terms and partner permissions in a sandbox. Demonstrate no order leaves the system during simulation. These are separate product requirements.
- **If configurable networks are intended** — replace the fixed seven agents, single product, two-component BOM, continuous day buckets and six-day horizon with versioned entities. Validate extra factories, alternate BOMs, lead-time calendars and route eligibility across the planner, database, API, solver and network view. Do not assume this scope for a fixed demonstration.
- **Avoid premature rewrites** — the modular monolith and PostgreSQL are a reasonable base. New services, a queue, a different authentication token format, an LLM, external ERP connectors and cloud hosting each require a separate operational or product justification.

## Reference basis

The supplied Phase 1 design, especially pages 5–9 and 12–17, defines the worked example, state rules, metrics and AT-01 through AT-16. The industry roadmap, especially pages 3–8, defines broader engineering and release gates. Suggested verification references follow.

- Use [OWASP ASVS](https://asvs.owasp.org/) to select testable application controls for the trust model. For browser streams review [OWASP WebSocket security guidance](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).
- Review [PostgreSQL transaction isolation](https://www.postgresql.org/docs/18/transaction-iso.html) for snapshot behavior and [PostgreSQL point-in-time recovery](https://www.postgresql.org/docs/18/continuous-archiving.html) for recovery design.
- Use [WCAG 2.2](https://www.w3.org/TR/WCAG22/) when agreeing accessibility targets. No certification is implied.
