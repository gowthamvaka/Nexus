# Security assessment preparation

This is an internal control inventory. An independent assessor must review the
actual deployment and record findings, owners and remediation dates before
public exposure. No independent assessment has been completed here.

## Trust boundaries

- Browser and API clients cross the TLS proxy boundary. Treat tokens and all
  request fields as untrusted. Browser WebSockets validate Origin and use
  explicit bearer credentials in the negotiated subprotocol.
- The API authenticates named operators and checks role permissions. Viewer
  responses contain quantities only. The bootstrap administrator is disabled
  in the release overlay.
- Agent policies and commercial terms are private. Database row-level policies
  restrict private agent data. Historical plan projections are immutable.
- The API connects as a restricted database role. Migrations use a separate
  privileged credential. Deployment maintainers control secret files, backups,
  release images and proxy configuration.
- Solver work consumes bounded database advisory slots. Per-identity request
  quotas are shared across API instances. A gateway must handle anonymous
  traffic and identity-provider protections.

## Selected verification controls

The references below use [OWASP ASVS 5](https://asvs.owasp.org/) chapter names.
Use the [WebSocket cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html)
for deployment testing. This selection is a starting inventory and requires
an assessor to determine applicable requirements and record exceptions.

| Control area | Evidence | Review owner |
| --- | --- | --- |
| V3 Browser security | WebSocket Origin checks and browser journey tests | Frontend and deployment |
| V4 API and web services | Typed requests, role checks and request budgets | Backend |
| V6 Authentication | Hashed individual tokens, rotation and revocation tests | Backend and identity owner |
| V8 Authorization | Role checks, viewer projections and database policies | Backend |
| V12 Secure communication | TLS enforcement tests, proxy deployment configuration | Deployment |
| V13 Configuration | Secret-file release drill, separate database roles | Deployment |
| V14 Data protection | Encrypted backup and restore drill, retention procedures | Data owner |
| V15 Secure coding and architecture | Hashed dependencies, image provenance and review workflow | Release owner |

## Independent assessment

The assessor should test cross-role and cross-agent access, token revocation
on live sockets, origin enforcement, injection and malformed inputs, TLS and
proxy trust, secret rotation, backup access and dependency provenance. Record
scope, environment, evidence, severity, owner, due date and retest results.
The deployment owner must resolve or formally accept findings before exposure.

## Latest local verification

Python locked-dependency audit and npm audit reported no known vulnerabilities
at the time of the local check. This does not cover future advisories or a
deployed host. Role and isolation tests, token rotation and revocation,
secret-file provisioning, and encrypted streaming backup/restore were exercised
in disposable environments. No independent penetration assessment was performed.
The CI workflow masks the generated local test token before browser tests.
