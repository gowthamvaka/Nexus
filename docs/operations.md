# Operations and release procedures

## Deployment boundary

The default deployment controller includes `ops/compose.edge.yml`. It removes
the API host port and exposes Caddy on ports 80 and 443. Before deployment,
configure the following on the deployment host using its protected environment
or Compose environment file.

- `NEXUS_DOMAIN` is the public DNS name pointing to the host.
- `NEXUS_CADDY_IMAGE` is a reviewed Caddy image reference pinned by digest.
- `NEXUS_EDGE_SUBNET` is an unused private Docker subnet.
- `NEXUS_EDGE_PROXY_IP` is a free address in that subnet reserved for Caddy.
- `TRUSTED_PROXY_IPS` must equal the proxy address for Compose interpolation.

Allow inbound 80 and 443 for certificate issuance and HTTPS. Keep Caddy's
data volume persistent. Verify the public certificate, HTTPS login and
WebSocket reconnect from an external client before approving traffic.
The edge configuration has been validated with Compose. Public DNS and
certificate issuance require a deployment environment.
The deployment controller rejects an unpinned edge image and checks
`https://NEXUS_DOMAIN/ready` with normal certificate validation after startup.
The deployment host must be able to resolve and reach that public name.

The default Compose file is for a trusted local operator. Shared deployment
uses `ops/compose.release.yml` with a TLS reverse proxy, a trusted proxy address
list, individual operator tokens and a secret manager. Set
`NEXUS_IMAGE` to the image digest, `TRUSTED_PROXY_IPS` to the proxy addresses
seen by Uvicorn, and keep database credentials outside Git. Configure the
proxy to forward HTTPS and WebSocket upgrades. Do not expose PostgreSQL.
Disable the bootstrap token after creating a named administrator. For initial
provisioning, enable it only on an isolated host, create the administrator
through `POST /api/v1/operators`, then disable it and restart.

Set `NEXUS_SECRET_DIR` to a protected host directory provisioned by the secret
manager. Supply files named `postgres_password`, `app_password`, `database_url`
and `migration_url`. URL files contain complete PostgreSQL connection URLs
with URL-encoded passwords. Restrict directory access to the deployment service.
Compose mounts each file only into the services that need it.

For initial provisioning on an isolated host, also supply `operator_token`
with at least 32 random characters and add `ops/compose.bootstrap.yml` to the
Compose files. Create a named administrator, store the returned token securely,
then remove the bootstrap overlay and restart.

For database credential rotation, schedule a maintenance window, stop API
writes, update database role passwords through the database administrator,
and replace the corresponding password and URL files in the secret manager.
Restart migration and API services and verify readiness before reopening traffic.
Keep a tested recovery path for the previous credentials during the change.

Operator creation and rotation return a token once. Store it in the recipient's
secret manager. A repeated receipt has a null token. Rotate again if the
original response was lost. Revoke compromised credentials and inspect
`access_audit`. Use a gateway or identity provider for MFA and anonymous traffic
protection. The application shares per-identity read, write and WebSocket
connection quotas through PostgreSQL. Configure `NEXUS_REQUESTS_PER_MINUTE`,
`NEXUS_WRITES_PER_MINUTE` and `NEXUS_CONNECTIONS_PER_MINUTE` as needed.
Browser WebSockets require a matching Origin by default. Set
`NEXUS_ALLOWED_ORIGINS` to a comma-separated list of trusted HTTPS origins
when the proxy's public origin differs from the API request host.

## Backups and recovery

Install the age CLI and configure an encrypted destination in a separate
failure domain. Keep the age identity in a separate protected location.
From the project root run

```powershell
python ops/database.py backup E:\NexusBackups --recipient age1RECIPIENT
python ops/database.py restore E:\NexusBackups\backup.dump.age --identity C:\Secure\age-key.txt
```

Schedule the backup command using the host scheduler and alert on missing
or stale files. The restore command creates a new database with a unique name.
It never replaces the active database. Validate inventory, event continuity
and the API against the restored database in an isolated environment. Record
recovery time and the newest recovered transaction. Remove the temporary
database only after review. The temporary dump contains plaintext, so use a
protected temporary directory.

Linux systemd examples live in `ops/systemd`. Adapt the working directory,
backup mount and environment file to the host. Install age and configure an
offsite mounted destination. Restrict `/etc/nexus/backup.env` and provision
the same Compose environment used by the deployment. Enable the two timers
after reviewing the units. Configure the node exporter textfile collector
to read the metrics directory and load `ops/alerts.yml` in Prometheus.
Verify a deliberately stale backup triggers the alert and reaches the
on-call destination. The freshness check validates the age header and file
timestamp. Schedule separate decrypt-and-restore drills to prove recoverability.

## Releases and rollback

The release-image workflow builds an image on a version tag and records its
digest with signed provenance. The promotion workflow accepts the digest and
release tag, verifies the signer workflow and source tag, and uses GitHub environment
approval and SSH secrets. Configure separate staging and production hosts,
registry access, host keys, protected environments and a reviewed deployment
directory before enabling promotion. Promote the same digest through both
environments. Keep the previous digest and a verified backup.

`ops/deploy.py` pulls the immutable image and compares the live schema revision
with the candidate's migration head before stopping a running API. A difference
requires `--allow-schema-change` after reviewing the migration, verifying a
backup and accepting the rollback risk. The promotion workflow exposes the same
option through its protected environment approval. The script then migrates,
starts the candidate and checks readiness. On failure it probes the previous image against
the current schema and ledger before restarting it. If the probe fails, the API
stays stopped. Review each migration for compatibility with the previous image.
If the schema is incompatible, stop writes and
use a reviewed forward migration or restore into a new database. Do not run a
destructive Alembic downgrade against live data. Validate balances and
readiness before reopening traffic.

The deployment host needs Python 3, Docker Compose, registry access and the
protected secret configuration. Run `python3 ops/deploy.py --image IMAGE_DIGEST`
from the reviewed deployment directory. The release drill tests a failed
candidate and compatible rollback on a disposable project.

For example, an approved schema-changing release uses
`python3 ops/deploy.py --image IMAGE_DIGEST --allow-schema-change`. The flag
does not guarantee that the previous image can run against the new schema.

## Repository governance

Review `ops/governance/branch-ruleset.json` and `release-tags.json` with the
repository administrator. The templates require reviews and the named quality
checks on the default branch, and prevent release tag updates and deletion.
They have not been applied automatically. Confirm the checks run successfully
before enabling the rules. An administrator can create them with the GitHub CLI
after approval.

```sh
gh api --method POST repos/OWNER/REPO/rulesets --input ops/governance/branch-ruleset.json
gh api --method POST repos/OWNER/REPO/rulesets --input ops/governance/release-tags.json
python3 ops/check_governance.py --repository OWNER/REPO
```

Configure staging and production environments, production required reviewers,
deployment secrets and environment branch restrictions. Restrict release tag
creation to authorized maintainers. The audit accepts `GH_TOKEN` for access to
protected settings. Missing evidence produces a nonzero exit status.

## Incident response

| Incident | First actions |
| --- | --- |
| Failed deployment | Check migration and API logs, readiness and the release digest. Follow the rollback procedure. |
| Database unavailable | Check database health and disk space. Pause writes, restore service or follow recovery. |
| Inventory mismatch | Stop writes. Inspect `/runs/{id}/inventory` and ledger entries. Preserve a backup before any reviewed repair. |
| Stale dashboard | Check WebSocket connectivity and `/ready`. Refresh the snapshot and replay events after the last sequence. |
| Solver timeout | Continue using the negotiated plan. Inspect capacity and retry the benchmark later. |
| Credential compromise | Revoke the operator token, rotate affected infrastructure credentials and review the access audit. |

Assign a primary and backup incident owner before shared use. Record incident
times, affected runs, actions and recovery evidence. Exercise these procedures
in staging with the on-call team.

## Retention

History, receipts and access audit records are immutable in the application.
Retain them until the data owner approves a retention period and legal
requirements. Archive encrypted copies and verify restoration before any
reviewed administrative deletion. The local API has no deletion endpoint.
Set backup expiry and archive access controls with the deployment owner.

Before deletion, the data owner records the affected runs, retention basis,
legal hold check and approval. Export and restore the affected records in an
isolated environment, then verify ledger balances and event continuity. A
database administrator prepares a scoped deletion and validates dependencies
on a restored copy. Record approval, execution and verification in the audit
record. Keep held records and their backups until the hold is released.

## Measurements

Use `ops/load.py` against staging with `OPERATOR_TOKEN` in the environment.
Capture p50, p95, p99, throughput and errors for steady and burst workloads.
Use `ops/profile_queries.py RUN_ID` with a read-only `NEXUS_PROFILE_URL`
to capture PostgreSQL plans and buffer use. Compare plans on representative
data before adding indexes. Scrape the administrator-only `/api/v1/ops/metrics`
endpoint from the monitoring system. Metrics are per process.

For sequential disruption experiments, use a disposable deployment and set
`OPERATOR_TOKEN` in the environment. This command creates synthetic scenarios
and runs, applies combined disruptions, and emits paired results.

```powershell
python ops/experiment_disruptions.py http://127.0.0.1:8000/api/v1 --seed 42 --count 10 --allow-write
```

Each trial records the seed, inputs, model version and benchmark results.
The minimum-constrained benchmark shares the quantity floors and physical
limits. It excludes private price and budget policies.

## Tracing and monitoring

Set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to the collector's OTLP HTTP traces
URL, including `/v1/traces`. Set `NEXUS_TRACE_SAMPLE_RATIO` between 0 and 1
to control root trace sampling. Incoming W3C trace context is propagated.
HTTP and PostgreSQL operation spans exclude SQL values. Responses include
`X-Trace-ID` for correlation. Configure collector authentication and TLS at
the deployment boundary.

`ops/prometheus.example.yml` shows a scrape configuration for the protected
metrics endpoint and `ops/alerts.yml`. Replace the hostname and mount the
rules and a protected token file. Metrics currently require an administrator
token. Restrict its access and rotate it with other credentials. Configure
Alertmanager routing and verify alert delivery in staging. Metrics are
per API process, so scrape each instance separately.
Import `ops/grafana-nexus.json` into Grafana and select the Prometheus data
source to view request rates, errors, latency, solver duration and pool use.

## Sustained load checks

Use a staging run and set `OPERATOR_TOKEN` in the environment. For example

```powershell
python ops/load.py https://nexus.example.internal/api/v1 RUN_ID --seconds 300 --concurrency 5 --p95-ms 500 --max-error-rate 0.01
```

Thresholds are examples. Agree on service objectives before using them as
release gates. The command exits unsuccessfully when a configured threshold
is exceeded. Latency percentiles use up to 100,000 successful samples per
worker. The request count and error rate cover the full run.

For synthetic multi-run workloads, run `ops/capacity.py` with
`--sample-resources` and an administrator token. The report includes
successful operations per second, average CPU cores and peak resident bytes
for one API process. Resident memory is available on Linux. Collect
database and container metrics separately for a complete deployment profile.

## HTTPS verification

For an authorized test deployment, set OPERATOR_TOKEN and run
`python ops/check_tls.py https://YOUR_DOMAIN --allow-write`.
The probe creates a synthetic run and verifies the certificate, HSTS and
WebSocket replay. Supply --ca-file only for a trusted test CA. Choose a
free high address for NEXUS_EDGE_PROXY_IP and verify it is unused before
starting the edge. Public DNS and certificate issuance require the host owner.
