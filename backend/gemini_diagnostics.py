"""Test Gemini access and the application's structured response format."""

from .app.negotiation import gemini, llm_client


def main():
    if llm_client.provider_name() != "gemini":
        raise SystemExit('Set NEXUS_LLM_PROVIDER to "gemini" first.')
    try:
        llm_client.validate_configuration()
        llm_client.request_content({"contents": [{"parts": [{"text": "Reply OK."}]}]})
    except llm_client.ProviderError as exc:
        raise SystemExit(f"Basic Gemini request failed. {exc}") from None
    except Exception:
        raise SystemExit("Basic Gemini response could not be read.") from None
    print("Basic Gemini request succeeded.")
    try:
        gemini.route_preferences(
            dict(
                agent_id="M1",
                role="Manufacturer",
                supplier_options=["S1", "S2"],
                carrier_options=["L1", "L2"],
                order_options=["R1", "R2"],
            )
        )
    except gemini.AgentUnavailable as exc:
        raise SystemExit(f"Structured Gemini request failed. {exc}") from None
    print("Structured Gemini request succeeded. Run backend.agent_transcript next.")


if __name__ == "__main__":
    main()
