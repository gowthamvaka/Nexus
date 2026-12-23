"""Provider transport for negotiation decisions. No credentials enter audit data."""

import json
import os
from pathlib import Path
from collections import deque
import random
import threading
import time
import urllib.error
import urllib.request

KEY_FILE = Path(__file__).resolve().parents[3] / ".gemini-api-key"
_request_lock = threading.Lock()
_request_times = deque()
_last_start = None
MAX_TRANSPORT_ATTEMPTS = 3
DEFAULT_MODEL = "gemini-3.1-flash-lite"


def pace_requests():
    """Limit rolling-minute starts and smooth bursts to protect provider quota."""
    global _last_start
    try:
        rpm = int(os.getenv("NEXUS_GEMINI_RPM", "10"))
    except ValueError:
        raise ProviderError("NEXUS_GEMINI_RPM must be a nonnegative integer.") from None
    if rpm < 0:
        raise ProviderError("NEXUS_GEMINI_RPM must be a nonnegative integer.")
    if rpm == 0:
        return
    while True:
        with _request_lock:
            now = time.monotonic()
            while _request_times and now - _request_times[0] >= 60:
                _request_times.popleft()
            # Permit a pair of initial requests, then space starts at the quota rate.
            spacing = (
                0 if _last_start is None else max(0, 60 / rpm - (now - _last_start))
            )
            if len(_request_times) == 1 and now - _request_times[0] < 1:
                spacing = 0
            if len(_request_times) < rpm and spacing == 0:
                _request_times.append(now)
                _last_start = now
                return
            delay = max(
                0.001,
                spacing,
                60 - (now - _request_times[0]) if len(_request_times) >= rpm else 0,
            )
        time.sleep(delay)


class ProviderError(Exception):
    def __init__(self, message, *, retryable=False, retry_after=None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


def http_error(exc):
    """Expose actionable status without logging provider bodies or credentials."""
    category = ""
    if exc.code == 400:
        try:
            raw = exc.read(8192)
            if raw.lstrip().startswith(b"<"):
                category = "Non-JSON gateway response. Check your network proxy."
            error = json.loads(raw).get("error", {})
            message = str(error.get("message", "")).lower()
            reasons = {
                d.get("reason") for d in error.get("details", []) if isinstance(d, dict)
            }
            if (
                "API_KEY_INVALID" in reasons
                or "api key not valid" in message
                or "api key expired" in message
            ):
                category = "API key rejected. Create a fresh AI Studio key."
            elif "API_KEY_SERVICE_BLOCKED" in reasons:
                category = "API key restrictions block Gemini access."
            elif "schema" in message or "generation_config" in message:
                category = "Structured request rejected. Run the Gemini diagnostic."
            elif error.get("status") == "FAILED_PRECONDITION":
                category = "Project configuration rejected the request."
            elif not category and error.get("status") == "INVALID_ARGUMENT":
                category = "Google rejected the request as invalid. Check key and model configuration."
        except (ValueError, TypeError, AttributeError, OSError):
            pass
    hints = {
        400: "Check the API key and request configuration.",
        401: "Check that the API key is valid.",
        403: "Check key restrictions and project access.",
        404: "Check GEMINI_MODEL and model availability.",
        429: "Check rate limits and quota, then retry later.",
    }
    hint = hints.get(exc.code, "Check provider availability and retry later.")
    return ProviderError(
        f"Gemini HTTP {exc.code}. {category or hint}",
        retryable=exc.code == 429 or exc.code >= 500,
        retry_after=retry_after_seconds(exc),
    )


def retry_after_seconds(exc):
    """Read the provider's retry delay without exposing response contents."""
    try:
        value = float(exc.headers.get("Retry-After", ""))
        if 0 <= value <= 86400:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    if exc.code != 429 and exc.code < 500:
        return None
    try:
        details = json.loads(exc.read(8192)).get("error", {}).get("details", [])
        for detail in details:
            if isinstance(detail, dict) and str(detail.get("@type", "")).endswith(
                "google.rpc.RetryInfo"
            ):
                delay = str(detail.get("retryDelay", ""))
                if delay.endswith("s"):
                    value = float(delay[:-1])
                    if 0 <= value <= 86400:
                        return value
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    return None


def provider_name():
    return os.getenv("NEXUS_LLM_PROVIDER", "gemini").lower()


def gemini_key():
    """Prefer the local private file when present, otherwise use the environment."""
    try:
        if KEY_FILE.exists():
            with KEY_FILE.open(encoding="utf-8-sig") as key_file:
                value = key_file.read(4097)
            if len(value) > 4096:
                raise ProviderError("Gemini key file is too large.")
        else:
            value = os.getenv("GEMINI_API_KEY", "")
    except (OSError, UnicodeError):
        raise ProviderError("Cannot read .gemini-api-key as UTF-8 text.") from None
    key = value.strip()
    if not key:
        raise ProviderError("Enter the full key in .gemini-api-key or GEMINI_API_KEY.")
    if len(key) < 20 or not key.isascii() or any(c.isspace() for c in key):
        raise ProviderError(
            "Gemini key appears incomplete. Enter the full key privately."
        )
    return key


def validate_configuration():
    provider = provider_name()
    if provider not in ("gemini", "mock"):
        raise ProviderError("Unsupported NEXUS_LLM_PROVIDER")
    if provider == "gemini":
        gemini_key()


def generate(system_prompt, prompt, schema, context, correction=""):
    provider = provider_name()
    if provider == "mock":
        # Explicit test provider. Its output is always identified as MOCK.
        if "suppliers" in schema["properties"]:
            return dict(
                suppliers=context["supplier_options"],
                carriers=context["carrier_options"],
                orders=context["order_options"],
                reason="TERMS",
                explanation="The proposed terms support the current offer.",
            )
        p = context["private_constraints"]
        incoming = context["incoming"]
        qty = context["required_quantity"] or p["quantity_max"]
        day = context["required_day"]
        if context["fixed_dispatch_schedule"]:
            slots = context["fixed_dispatch_schedule"]
            qty = sum(s["quantity"] for s in slots)
            day = slots[0]["dispatch_day"]
        if day is None:
            day = p["earliest"]
        buying = context["side"] == "buyer"
        if incoming:
            price = incoming["price"]
            feasible = (
                p["quantity_min"] <= incoming["quantity"] <= p["quantity_max"]
                and p["earliest"] <= incoming["day"] <= p["latest"]
                and (price <= p["price_limit"] if buying else price >= p["price_limit"])
                and (p["budget"] is None or incoming["quantity"] * price <= p["budget"])
                and (
                    context["required_quantity"] is None or incoming["quantity"] == qty
                )
                and (context["required_day"] is None or incoming["day"] == day)
            )
            if feasible:
                return dict(
                    action="ACCEPT",
                    **incoming,
                    reason="TERMS",
                    explanation="The proposed terms are acceptable.",
                )
        price = p["price_limit"]
        if p["budget"] is not None:
            price = min(price, p["budget"] // qty)
        return dict(
            action="COUNTEROFFER" if incoming else "OFFER",
            quantity=qty,
            price=price,
            day=day,
            reason="TERMS",
            explanation="The proposed terms support the current offer.",
        )
    if provider != "gemini":
        raise ProviderError("Unsupported LLM provider")
    result = request_content(
        {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": prompt + correction}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
    )
    return json.loads(result["candidates"][0]["content"]["parts"][-1]["text"])


def request_content(payload):
    key = gemini_key()
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    if not key or not model.replace("-", "").replace(".", "").isalnum():
        raise ProviderError("Gemini credentials or model configuration missing")
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    # Transport retries are separate from model-output validation retries.
    # Each attempt also counts against the local request limit.
    for attempt in range(MAX_TRANSPORT_ATTEMPTS):
        pace_requests()
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            error = http_error(exc)
        except (urllib.error.URLError, TimeoutError):
            error = ProviderError(
                "Gemini connection failed or timed out.", retryable=True
            )
        if (
            not error.retryable
            or attempt == MAX_TRANSPORT_ATTEMPTS - 1
            or (error.retry_after is not None and error.retry_after > 60)
        ):
            raise error from None
        delay = (
            error.retry_after
            if error.retry_after is not None
            else (
                (30 if "HTTP 429" in str(error) else 1) * 2**attempt
                + random.uniform(0, 0.5)
            )
        )
        time.sleep(delay)


def model_name():
    return (
        "deterministic-test"
        if provider_name() == "mock"
        else os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    )
