import io
import json
import urllib.error
from collections import deque
from types import SimpleNamespace

import pytest

from backend.app.negotiation import llm_client


def test_rolling_limit_smooths_bursts_and_respects_quota(monkeypatch):
    clock = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setenv("NEXUS_GEMINI_RPM", "3")
    monkeypatch.setattr(llm_client, "_request_times", deque())
    monkeypatch.setattr(llm_client, "_last_start", None)
    monkeypatch.setattr(
        llm_client, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep)
    )
    for _ in range(3):
        llm_client.pace_requests()
    assert sleeps == [20]
    llm_client.pace_requests()
    assert sleeps == [20, 40]


def test_transient_error_retries_and_respects_retry_after(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-for-unit-tests-only")
    sleeps, calls = [], []
    monkeypatch.setattr(llm_client, "MAX_TRANSPORT_ATTEMPTS", 3)
    monkeypatch.setattr(llm_client, "time", SimpleNamespace(sleep=sleeps.append))

    def request(req, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                req.full_url, 429, "rate limited", {"Retry-After": "2"}, None
            )
        return io.BytesIO(json.dumps({"candidates": []}).encode())

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", request)
    assert llm_client.request_content({}) == {"candidates": []}
    assert len(calls) == 2
    assert sleeps == [2]


def test_long_retry_after_fails_without_ignoring_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-for-unit-tests-only")
    monkeypatch.setattr(llm_client, "MAX_TRANSPORT_ATTEMPTS", 3)

    def request(req, timeout):
        raise urllib.error.HTTPError(
            req.full_url, 429, "rate limited", {"Retry-After": "120"}, None
        )

    monkeypatch.setattr(llm_client.urllib.request, "urlopen", request)
    with pytest.raises(llm_client.ProviderError, match="429"):
        llm_client.request_content({})


def test_google_retry_info_is_respected():
    body = json.dumps(
        {
            "error": {
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "12.5s",
                    }
                ]
            }
        }
    ).encode()
    error = urllib.error.HTTPError(
        "https://example.invalid", 429, "limited", {}, io.BytesIO(body)
    )
    assert llm_client.http_error(error).retry_after == 12.5
