# Prompt-driven negotiation agents

Nexus runs seven participant identities inside the FastAPI process. Their
system prompts are built in `backend/app/agent_profiles.py`. Print the exact
system instructions with

```powershell
python -m backend.app.agent_profiles --prompts
```

| ID | Role | Focus |
| --- | --- | --- |
| S1 | Supplier | Chip supply |
| S2 | Supplier | Component supply |
| M1 | Manufacturer | Procurement, production and sales |
| L1 | Logistics | Road transport |
| L2 | Logistics | Express transport |
| R1 | Retailer | Order priorities |
| R2 | Retailer | Inventory and delivery |

## Decision flow

`backend/app/negotiation/gemini.py` constructs the turn prompt with the
participant's goal, private limits, incoming offer, public history, own recent
decisions, available alternatives, relevant disruptions and remaining rounds.
The model returns a structured action and terms. The protocol validates the
action, price, quantity, timing and budget. The reservation system checks
resources before issuing a system COMMIT.

M1 also ranks sourcing, transport and customer order alternatives. The
scheduler applies these rankings subject to physical feasibility. After a
failed or partial negotiation, M1 receives the recent offers, exclusions and
revised caps and ranks the alternatives again. The
centralized OR-Tools benchmark remains separate. Physical scheduling,
resource constraints and the offline test policy are deterministic.

When S1 negotiates a later delivery, production is rescheduled against that
arrival day and the negotiated date is retained in the plan snapshot.

Disruptions trigger a new plan with updated constraints and recent
participant-specific history. A participant receives the new numeric value
only when it is that participant's own target. Private prompts, limits and
memory are never included in public decision evidence.

Negotiation history records the provider, model, prompt version, round,
validation, attempt count, timestamp and public explanation. The model can
generate a short explanation using public language. A restricted vocabulary
filter substitutes the model-selected reason category if the explanation
cannot safely be published. Routing decisions appear in the event log.

## Configure locally

Use `NEXUS_AGENT_MODE=live`, `NEXUS_LLM_PROVIDER=gemini`,
`GEMINI_API_KEY` and optionally `GEMINI_MODEL`. Keep the key private.
For local Python runs, you can instead place the key alone in
`.gemini-api-key` at the repository root. This file takes precedence over the
environment variable and is excluded from Git and Docker builds. Remove the
file to use the environment variable again. Docker and hosted deployments
continue to use their environment secrets.
Gemini request starts are limited to 10 per rolling minute per process by
default. An initial pair can start promptly, and later starts are spaced to
reduce bursts. Set
`NEXUS_GEMINI_RPM` to a lower limit if your quota requires it, or `0` to disable
pacing. Other processes using the same key also consume quota.
Docker Compose reads these variables from the environment or the ignored
`.env` file. Run

```powershell
docker compose up -d --build --wait api
```

Open the local dashboard, create a new run, and inspect Negotiations and
the event log after starting it. Gemini calls happen during simulation
commands and can incur usage charges. Transient transport failures are retried
up to three attempts, honoring provider retry delays up to 60 seconds. Longer
delays fail immediately. Invalid model output is retried once. Exhausted
attempts fail the command with HTTP 503. Live mode never silently switches to
the offline policy.

Older messages without recorded decision evidence are shown as legacy with
unknown source. Their original provider cannot be established retrospectively.

To exercise one synthetic negotiation directly, with the key set in the
current Python environment, run

```powershell
python -m backend.agent_transcript
```

This calls the configured provider and prints only public terms and
explanations. Its reservation callback is a CLI demonstration; the web
application uses PostgreSQL reservations.

## Tests and limitations

`NEXUS_LLM_PROVIDER=mock` enables a deterministic, explicitly labelled test
provider. `NEXUS_AGENT_MODE=policy` enables the older offline policy for
regression tests. Neither represents live AI decisions. Automated tests use
mocked responses and require no API key.

Live inference is synchronous and turn-based. It can be slow or hit provider
quotas. The planner still enforces lot schedules and exact quantities for
some negotiations. Agents cannot independently change physical capacity or
committed shipments.
