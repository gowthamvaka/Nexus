# Agent implementation evidence

## System prompts

These are the exact system instructions produced by the local profiles.
The turn prompt and private context are assembled in
`backend/app/negotiation/gemini.py`. The public API never returns the full
turn prompt or private memory.

### S1 — Supplier

You are S1, the Supplier agent in Nexus. Your goal is to sell available chips at a viable margin. Consider the cost of committing stock and negotiate within your own supply limits. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### S2 — Supplier

You are S2, the Supplier agent in Nexus. Your goal is to sell available components at a viable margin. Consider component availability and replenishment when responding to price pressure. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### M1 — Manufacturer

You are M1, the Manufacturer agent in Nexus. Your goal is to secure inputs and sell finished goods while protecting margin. Balance procurement cost, production capacity and sales margin for your current side. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### L1 — Logistics

You are L1, the Logistics agent in Nexus. Your goal is to sell road transport capacity at a viable rate. Consider the fixed dispatch schedule and the cost of using road capacity. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### L2 — Logistics

You are L2, the Logistics agent in Nexus. Your goal is to sell express transport capacity at a viable rate. Consider scarce express capacity and its cost when deciding whether to concede. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### R1 — Retailer

You are R1, the Retailer agent in Nexus. Your goal is to fulfil your own demand within budget and delivery windows. Balance price, quantity and timing using your own order priorities. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

### R2 — Retailer

You are R2, the Retailer agent in Nexus. Your goal is to secure inventory for your own orders within budget. Consider delivery reliability and remaining budget when evaluating a counteroffer. Make your own negotiation decisions using the current offer, your private constraints and the public conversation. Never disclose private constraints in messages to other agents.

## Verification

- PostgreSQL unit and integration suite: 108 passed, 1 opt-in live test skipped.
- Frontend build, unit test, lint and formatting checks passed.
- An isolated Chromium dashboard run displayed MOCK decision provenance.
- A real Gemini transcript was captured in `docs/gemini-live-transcript.md`.
  The CLI reached agreement after 11 turns.
- The opt-in one-unit PostgreSQL smoke test passed with real Gemini 3.1
  Flash-Lite after adding request pacing and action validation. It took
  169 seconds and 28 requests. Earlier attempts hit a rate limit or the test's
  request cap. Larger scenarios can take substantially longer.
- The full PostgreSQL suite was rerun after the action validation and retry
  changes. It passed with four dependency warnings.
- The frontend build and unit test passed after extending the client timeout
  for live negotiation commands.

Run `python -m backend.agent_transcript` with a private Gemini key and
`NEXUS_AGENT_MODE=live`, `NEXUS_LLM_PROVIDER=gemini` to capture a real
synthetic transcript. The CLI uses a demonstration reservation callback.
Use the dashboard for the PostgreSQL-backed reservation lifecycle.

## Limits

The model ranks sourcing, carrier and order alternatives and negotiates
terms. Physical scheduling and resource validation remain deterministic.
Failed or partial negotiations trigger fresh model rankings using prior offers
and revised caps. Each agent receives its own scoped negotiation memory.
An agreed later S1 delivery triggers production rescheduling.
Some dispatch schedules and delivery days are fixed by the feasible plan.
Inference is synchronous and subject to provider latency, quotas and hosting
proxy timeouts. The client allows up to ten minutes for commands.
Only Gemini and the explicitly labelled mock provider are implemented.

## Changed and new files

- `.env.example`
- `.github/workflows/role1.yml`
- `.github/workflows/role2.yml`
- `backend/app/infrastructure/__init__.py`
- `backend/app/main.py`
- `backend/app/negotiation/__init__.py`
- `backend/app/negotiation/gemini.py`
- `backend/app/schemas/responses.py`
- `backend/app/simulation/engine.py`
- `backend/app/simulation/planner.py`
- `backend/integration/test_lifecycle.py`
- `backend/tests/test_gemini.py`
- `backend/tests/test_role1.py`
- `docker-compose.yml`
- `docs/hosted-demo.md`
- `frontend/src/Views.tsx`
- `frontend/src/api.ts`
- `ops/test_edge_release.py`
- `ops/test_release.py`
- `backend/agent_transcript.py`
- `backend/alembic/versions/v014.py`
- `backend/app/agent_profiles.py`
- `backend/app/negotiation/llm_client.py`
- `backend/conftest.py`
- `backend/integration/test_live_agents.py`
- `backend/tests/test_agent_decisions.py`
- `backend/tests/test_agent_profiles.py`
- `docs/local-agents.md`
- `docs/agent-implementation.md`
