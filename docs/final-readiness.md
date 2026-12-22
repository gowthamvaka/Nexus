# Final local readiness assessment

## Decision

**GO for trusted local simulation with synthetic data. NO-GO for shared production.**
Public deployment, independent security assessment and operational approval
remain unverified.

## Verification evidence

| Check | Result |
| --- | --- |
| Backend, operations and PostgreSQL integration | 107 passed against a fresh PostgreSQL container, including the index profile, receipt ownership and deployment schema gate |
| Test warnings | Four dependency deprecation warnings remain in Starlette and websockets |
| Browser regression | 18 passed across Chromium, Firefox and WebKit against the rebuilt local image with isolated test quotas |
| Client build and unit tests | TypeScript, Vite and Node test passed |
| Python quality | Ruff lint and formatting, mypy domain/schema checks and pip check passed |
| Production image | Docker build and isolated Compose startup/health passed |
| HTTPS edge | Caddy loopback test passed certificate verification, HSTS and WebSocket replay using a locally trusted test CA |
| Release edge | test_edge_release.py verified the release overlay, named administrator provisioning, bootstrap revocation and WebSocket replay over TLS |
| Dependency security | Python and npm advisory audits found no known vulnerabilities at check time |
| Release drills | Final image passed secret provisioning, migration downgrade/upgrade, encrypted streaming backup and restore, retention hold review, credential rotation, database restart recovery and failed-rollout rollback |
| Concurrent workload | 120 seconds, six active runs, eight readers plus eight burst readers and four sockets, zero errors |
| Visual review | Local sign-in and desktop, mobile and analytics captures inspected. Earlier manual journey evidence is recorded in improvement-audit.md. Full independent accessibility sign-off remains open |

The workload result is in [capacity-extended-local-2026-12-22.json](capacity-extended-local-2026-12-22.json).
Dashboard p95 was 187 ms and disruption p95 was 969 ms. The API averaged
0.54 CPU cores with a peak resident memory of 159,072,256 bytes.
The recorded throughput includes resource samples. Excluding them gives 23.31
successful operations per second. These are local synthetic
measurements collected alongside browser tests. They do not establish a production
capacity guarantee. The test deployment used elevated request quotas to avoid
cross-test interference.

The final release drill measured API reconnection after a database restart at
4.78 seconds and encrypted backup/restore at 4.12 seconds. All drill resources
were isolated from the existing local project.

## Final fixes

- Added a Windows platform marker to the Linux-only uvloop lock entry.
- Preserved the selected historical plan when live events arrive.
- Added run pagination and selected-run labels so older runs remain reachable.
- Used unique default scenario names to avoid collisions.
- Added cross-browser and historical-view regression coverage and CI checks.
- Corrected zero-count negotiation metrics and synchronized browser test fixtures.
- Recorded authenticated command attribution transactionally and added an
  administrator and auditor read path for the immutable access log.
- Bound command receipts to stable operator identities and rejected cross-operator
  and unowned legacy receipt replay. The rebuilt image passed the isolated
  migration, recovery, workload and rollback drill.
- Streamed encrypted backups and restores without plaintext host dump files.
- Added CPU, memory and throughput measurements to the capacity tool.
- Added a reusable certificate-verifying HTTPS and WebSocket probe.
- Added a disposable release-edge drill to CI.

## Requirements and ownership

The [improvement audit](improvement-audit.md) maps the original 49 findings to
implementation and remaining controls. [Role 1](../backend/README.md) covers
agent policies and allocation, [Role 2](role2.md) covers persistence and APIs,
and [Role 3](role3.md) covers the client and evaluation. The
[completion tracker](goal-traceability.md) records full-objective evidence and open work.
The original design PDFs were not available in the workspace for a fresh review.
The historical acceptance matrix in [production-readiness.md](production-readiness.md)
provides the available design mapping.

## Release boundaries

Before shared production, the deployment owner must provision protected secrets,
TLS and identity controls, verify public HTTPS and WebSockets, run representative
staging load and failover tests, and verify offsite restoration and alert delivery.
An independent assessor must review security findings. Repository administrators
must verify protected CI and release approvals. Data owners must approve retention
and incident owners must exercise the runbooks. See [operations](operations.md)
and [security assessment](security-assessment.md).
