# Hosted hackathon demo

Use a Render Free Docker web service and a PostgreSQL database. Render Free
Postgres expires after 30 days. Use synthetic scenarios only.

1. Create a Render Postgres instance. Copy its external connection URL privately.
2. From the repository root install the backend requirements in a Python venv.
3. Run `python ops/provision_hosted.py` and enter the external administrator URL
   at the hidden prompt. The script creates the restricted `nexus_app` role,
   migrates the database and writes runtime credentials to `.nexus-hosted.env`.
   It requires a database owner with permission to create roles. Keep that file
   private and never commit it.
4. Create a Render Web Service from this repository and the deployment branch.
   Select Docker, `backend/Dockerfile`, repository root as build context, Free.
5. Set `DATABASE_URL` and `OPERATOR_TOKEN` from the private file. Set
   `NEXUS_AGENT_MODE=live` and `GEMINI_API_KEY` to your Google AI Studio key.
   Set `NEXUS_DISABLE_DOCS=true`. Keep the bootstrap token private.
6. Set the health check path to `/ready` and deploy. Sign in with the operator
   token. Use a new run and inspect negotiations, disruptions and analytics.
7. Each negotiation turn asks Gemini to choose an offer, counteroffer, acceptance
   or rejection using the participant's goal, constraints and public history.
   The application validates terms and reserves resources before commitment.
   Live failures return HTTP 503 and roll back the command. They never silently
   switch to policy decisions. Use synthetic data. Free quotas can be exhausted
   and Render may sleep while idle.

`NEXUS_AGENT_MODE=policy` explicitly enables the deterministic offline mode for
automated tests and local demonstrations. Live is the default. Model requests run
synchronously during a simulation command, so a run can take longer and incur
multiple API calls. This is turn-based live inference, not a background service.

Never commit API keys or database URLs. For wider access provision named
operators and disable the bootstrap token after initial setup. See
`docs/operations.md` for shared deployment controls.
