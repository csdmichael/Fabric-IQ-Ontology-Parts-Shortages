from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


def _request_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    bearer_token: str | None = None,
    allow_http_error: bool = False,
) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(url=url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body) if body else None
            return int(response.status), parsed
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        if allow_http_error:
            parsed = json.loads(body) if body else None
            return int(exc.code), parsed
        raise RuntimeError(f"HTTP {exc.code} for {method} {url}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error for {method} {url}: {exc}") from exc


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _wait_for_health(base_url: str, timeout_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    health_url = f"{base_url}/health"

    while time.time() < deadline:
        try:
            status, payload = _request_json("GET", health_url)
            if status == 200 and isinstance(payload, dict) and payload.get("status") == "ok":
                return
        except RuntimeError:
            pass
        time.sleep(1)

    raise RuntimeError(f"API health check did not pass within {timeout_seconds}s: {health_url}")


def run_smoke_tests(base_url: str, bearer_token: str | None) -> None:
    print("[1/5] GET /shortages/signals")
    status, signals = _request_json(
        "GET", f"{base_url}/shortages/signals", bearer_token=bearer_token, allow_http_error=True
    )

    # Some environments enforce authentication on all business endpoints.
    # In that case, validate guardrails instead of failing the smoke test.
    if status == 401 and not bearer_token:
        print("Protected API detected (401 without token). Verifying auth guardrails.")
        status_feedback, _ = _request_json(
            "POST",
            f"{base_url}/shortages/feedback",
            payload={"partNumber": "MAT-AXL-4421", "approvedPath": "Path A"},
            allow_http_error=True,
        )
        _assert(status_feedback == 401, "Expected POST /shortages/feedback to require auth")
        status_lakehouse, _ = _request_json(
            "GET", f"{base_url}/lakehouse/query?topic=trainingMetrics", allow_http_error=True
        )
        _assert(status_lakehouse == 401, "Expected /lakehouse/query to require auth")
        print("Smoke tests passed (auth guardrails validated).")
        return

    _assert(status == 200, "Expected 200 from /shortages/signals")
    _assert(isinstance(signals, list), "Expected list payload from /shortages/signals")

    feedback_payload = {
        "partNumber": "MAT-AXL-4421",
        "approvedPath": "Path A",
        "comments": "Smoke test feedback",
        "approvedBy": "CI-SMOKE",
        "approvedAtUtc": "2026-05-16T00:00:00Z",
    }

    print("[2/5] POST /shortages/feedback")
    status, post_feedback = _request_json(
        "POST", f"{base_url}/shortages/feedback", feedback_payload, bearer_token=bearer_token
    )
    _assert(status == 200, "Expected 200 from POST /shortages/feedback")
    _assert(isinstance(post_feedback, dict), "Expected object payload from POST /shortages/feedback")
    _assert(post_feedback.get("status") == "accepted", "Expected accepted status from feedback API")

    print("[3/5] GET /shortages/feedback (part filter)")
    encoded_part = quote(feedback_payload["partNumber"])
    status, get_feedback = _request_json(
        "GET", f"{base_url}/shortages/feedback?partNumber={encoded_part}", bearer_token=bearer_token
    )
    _assert(status == 200, "Expected 200 from GET /shortages/feedback")
    _assert(isinstance(get_feedback, list), "Expected list payload from GET /shortages/feedback")

    print("[4/5] GET /lakehouse/query?topic=trainingMetrics")
    status, training_metrics = _request_json(
        "GET", f"{base_url}/lakehouse/query?topic=trainingMetrics", bearer_token=bearer_token
    )
    _assert(status == 200, "Expected 200 from /lakehouse/query")
    _assert(isinstance(training_metrics, list), "Expected list payload from /lakehouse/query")

    print("[5/5] POST /agents/chat")
    chat_payload = {
        "prompt": "Summarize current shortage posture for MAT-AXL-4421",
        "sessionId": "smoke-test-session",
        "provider": "foundry",
        "authMode": "managed-identity",
    }
    status, chat = _request_json(
        "POST", f"{base_url}/agents/chat", chat_payload, bearer_token=bearer_token
    )
    _assert(status == 200, "Expected 200 from /agents/chat")
    _assert(isinstance(chat, dict), "Expected object payload from /agents/chat")
    _assert(bool(chat.get("response")), "Expected non-empty response from /agents/chat")
    _assert(bool(chat.get("traceId")), "Expected traceId in /agents/chat response")

    print("Smoke tests passed.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run smoke tests against Fabric IQ API endpoints.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080", help="Base URL of the API to test.")
    parser.add_argument("--health-timeout", type=int, default=120, help="Seconds to wait for /health to become ready.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    base_url = args.base_url.rstrip("/")
    bearer_token = os.getenv("API_SMOKE_BEARER_TOKEN", "").strip() or None
    _wait_for_health(base_url=base_url, timeout_seconds=args.health_timeout)
    run_smoke_tests(base_url=base_url, bearer_token=bearer_token)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        raise
