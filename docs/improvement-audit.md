# Improvement audit

This is the current assessment of the 49 items in the supplied improvement list. The
older readiness review describes its original snapshot. Status here reflects the
workspace implementation and the checks listed below. A partial item still needs
the work described in its row.

| ID | Status | Evidence and remaining work |
| --- | --- | --- |
| A01 | Implemented | `simulation/planner.py` validates every lot against receiving windows. `test_delivery_windows.py` covers the capacity boundary. |
| A02 | Implemented | Dated dispatch schedules in domain contracts and persisted agreement dispatches. `test_transport.py` checks coverage. |
| A03 | Implemented | `simulation/engine.py` validates and holds resources before acceptance and commitment in the transaction. `test_reservations.py` and `test_verified_plans.py` cover rollback and validation. |
| A04 | Implemented | Targeted recovery and unchanged-value handling in the engine. `test_changes.py` exercises preservation. |
| A05 | Implemented | Agreement closeout reconciles deliveries at completion. `test_agreement_completion.py` covers final states. |
| A06 | Implemented | Stored plan projections preserve historical states. Current agreement disposition is separate. `test_verified_plans.py` covers history. |
| A07 | Implemented | The live planner uses the shared allocation implementation in `app/replanning`. |
| A08 | Implemented | Planner records attempted subjects, affected orders, outcomes and constraint reason codes. Fallback reports exclude withdrawn tentative proposals. |
| A09 | Implemented | Buyer policies enforce factory and retailer budgets. The writer reconciles committed and consumed spend and persists private balances. |
| A10 | Implemented | Negotiation uses an absolute tick deadline and bounded planning attempts. Per-version termination counts distinguish round limits, rejection, timeout, withdrawal and commitment. Analytics shows the round-limit rate. Older snapshots can lack these statistics. |
| A11 | Implemented | Change-specific targeted recovery and atomic batch disruptions. The disruption form accepts multiple changes and displays their causal chain. `test_operational_controls.py` and the browser journey verify combined changes. |
| A12 | Implemented | Shared BOM constants, receiving rules and versioned directional monetary rounding in `app/domain`. `test_money_rules.py` covers rounding. |
| B01 | Implemented | Durable transactional command receipts in `app/infrastructure` and required keys on mutation routes. |
| B02 | Implemented | The dashboard reads its run, metrics, allocations and negotiations in one repeatable-read snapshot. Individual API calls can request a plan version. |
| B03 | Implemented | Migration 006 adds lifecycle checks and shipment ownership constraints. |
| B04 | Implemented | Inventory ledger reconciliation endpoint and completion checks in the engine. |
| B05 | Implemented | Run locks have a bounded timeout and transient database conflicts return retryable responses. |
| B06 | Implemented | Startup checks schema and inventory consistency. Tests cover interrupted transactions and rollback at audit, hold, acceptance and commitment boundaries. |
| B07 | Implemented | Typed response contracts cover dashboard, runs, metrics, allocations, events, messages, commands, operators and benchmarks. |
| B08 | Implemented | Bounded list and event reads, sequence replay and a bounded client event buffer. Database retention remains governed by D06. |
| B09 | Implemented | `test_profile_workload.py` measures before/after plans on 50 synthetic runs. Migration 011 adds the measured reservation and causal-event indexes. Production workloads still need profiling. |
| C01 | Implemented | Benchmark loading and errors are independent of dashboard data in `frontend/src/main.tsx`. |
| C02 | Implemented | A second benchmark enforces the planner's minimum quantities. The UI explicitly identifies private policy differences. |
| C03 | Implemented | Migration 008 keys cached results by input hash, model and dependency versions, and benchmark kind. |
| C04 | Implemented | Database advisory locks limit concurrent solver work to two slots. |
| C05 | Implemented | Reports distinguish projected margin and spend, earned revenue, consumed spend and delay measures. |
| C06 | Implemented | Quantity summaries distinguish requested, allocated, dispatched, delivered, credited and excess units. |
| C07 | Implemented | Migration 009 and agent reason codes expose decision explanations without private limits. |
| C08 | Partial | Keyboard semantics, focusable scroll regions, reduced motion and automated WCAG 2.2 AA checks cover sign-in and desktop/mobile dashboards. Independent usability and screen-reader review remain outstanding. See `accessibility.md`. |
| C09 | Implemented | Last-good dashboard, offline indicator, reconnect backoff and command receipt recovery. |
| C10 | Implemented | `backend/experiments.py --suite` produces paired seeded cases. `ops/experiment_disruptions.py` adds sequential shocks, raw inputs and paired bootstrap intervals. |
| D01 | Implemented | Named operators, hashed tokens, role permissions and rotation/revocation endpoints. |
| D02 | Implemented | Private agent data uses row-level security. Viewer responses and live events expose quantities only. Role and browser tests cover access boundaries. |
| D03 | Implemented | Shared deployment can enforce TLS for HTTP and WebSockets with trusted proxy configuration. Deployment requires a configured TLS proxy. |
| D04 | Partial | The isolated release drill verifies mounted secrets, database credential rotation and rejection of old credentials. Named token rotation is tested. Production secret-manager integration and scheduled rotation require the deployment owner. |
| D05 | Implemented | PostgreSQL enforces atomic per-identity read, write and stream quotas across API processes. Solver slots bound concurrent optimization. Configure gateway protection for anonymous traffic. |
| D06 | Partial | `docs/operations.md` defines retention and archive procedures. Data-owner approval, expiry configuration and deletion execution remain outstanding. |
| D07 | External | The internal threat model and selected OWASP controls are in `security-assessment.md`. Independent assessment, remediation and sign-off remain outstanding. |
| E01 | Partial | Encrypted backup and isolated restore were exercised with a synthetic run and ledger verification. Offsite scheduling, freshness alerts and agreed recovery objectives require deployment configuration. |
| E02 | Partial | The isolated release drill verifies a populated schema's index migration downgrade and upgrade. A full previous-image rollback and compatibility rehearsal on staging remain outstanding. |
| E03 | Partial | Tagged images include provenance and SBOM, with digest-based promotion. Remote branch protection and release approvals require repository administration. |
| E04 | Partial | HTTP and database spans export via OTLP with W3C context. Metrics include solver duration and pool use, with Prometheus and Grafana examples. Local OTLP export is tested. Central collection and alert delivery require staging configuration. |
| E05 | Implemented | Pinned images, hashed Python lock and npm lock support reproducible builds. A scheduled dependency review checks vulnerabilities, produces a license inventory and uses Dependabot for updates. Remote execution remains unverified. |
| E06 | Partial | Digest-based promotion workflow and isolated release drill exist. Actual staging and production hosts, protected environments and unsuccessful deployment rehearsals require deployment access. |
| E07 | Implemented | Readiness and liveness endpoints, graceful server shutdown and Compose restart policies and configurable CPU and memory limits. |
| E08 | Partial | The load tool supports fixed-duration tests and configurable p95 and error thresholds. Local query profiling and burst measurements exist. Agreed objectives and sustained representative staging workloads remain outstanding. |
| E09 | Partial | Incident playbooks cover the listed failure modes. On-call ownership and a continuity exercise by the deployment team remain outstanding. |
| E10 | Partial | CI includes Python type checks, React component tests, browser journeys, migration drills and redacted quality summaries. Remote execution and protected release gates remain unverified. |
| E11 | Implemented | Security, telemetry and response contracts are separated into focused modules, with regression tests. |

## Local verification

The latest rebuilt image passed five Playwright journeys, including visible
agreement disposition after completion. The hardened release overlay passed
the isolated migration, workload, retention, credential rotation and failed
deployment rollback drills. The TLS edge overlay passed Compose validation.
Public certificate issuance and external HTTPS/WebSocket checks remain pending.

The current regression run passed 83 tests with one optional workload profile
skipped. The browser suite previously passed five journeys, including combined
disruptions. A manual local browser review exercised sign-in rejection, network
selection, negotiations, all disruption types, multi-change validation,
historical plans, delivery, keyboard interaction and offline reconnection.
Separate role credentials, benchmark-only failure and visible final agreement
disposition still need manual verification. Browser security headers and
TLS-compatible liveness are covered by the current regression run.

The PostgreSQL-backed backend suite passed 81 tests with the 50-run workload
profile enabled. The standard local run passed 80 tests with that profile skipped.
Its median execution times before and after indexes were 0.057/0.019 ms for
shipment ledger, 0.081/0.042 ms for inventory and 0.029/0.023 ms for causal
events. These are synthetic local measurements.

Four Chrome tests passed, including viewer access, offline benchmark failure
and automated WCAG checks for sign-in and the dashboard. The React component
test and TypeScript build passed. Ruff lint and
format checks passed. The isolated release drill verified mounted secrets,
index migration downgrade and upgrade. Database credential rotation rejected
old credentials. The API reconnected after a database restart in 4.70 seconds.
An encrypted backup and restore of a
synthetic run passed ledger verification in 4.56 seconds.

The patched image built successfully. Python and npm dependency audits reported
no known vulnerabilities. Python contract type checks passed.

The audit distinguishes local implementation from deployment readiness.
Independent security review, remote release controls, offsite recovery,
staging capacity, alert delivery and operational ownership remain open.
See [operations](operations.md) and [security assessment](security-assessment.md).
