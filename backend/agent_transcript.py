"""Run a synthetic negotiation using the configured provider."""

import os

from .demo import chips
from .app.negotiation.gemini import AgentUnavailable, mode


def main():
    if mode() != "live":
        raise SystemExit("Set NEXUS_AGENT_MODE=live for a provider transcript.")
    thread = chips()
    try:
        agreement = thread.run(lambda _: True)
    except AgentUnavailable as exc:
        raise SystemExit(str(exc)) from None
    print("Synthetic negotiation; reservation callback is for this CLI only.")
    print("Provider:", os.getenv("NEXUS_LLM_PROVIDER", "gemini"))
    for message in thread.history:
        evidence = thread.decision_evidence.get(message.seq, {})
        terms = message.terms
        print(
            message.seq,
            message.sender,
            message.type.value,
            ""
            if terms is None
            else f"qty={terms.quantity} price_minor={terms.price} day={terms.day}",
            f"[{evidence.get('source', 'SYSTEM')}]",
            evidence.get("explanation", ""),
        )
    print("Outcome:", thread.status, "agreement:", agreement is not None)


if __name__ == "__main__":
    main()
