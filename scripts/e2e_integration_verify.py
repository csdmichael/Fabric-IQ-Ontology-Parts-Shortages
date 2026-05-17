from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class RouteCheck:
    route: str
    must_contain: str | None = None


def _request_json(method: str, url: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = Request(url=url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body) if body else None
            return int(response.status), parsed
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {exc.code} for {method} {url}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error for {method} {url}: {exc}") from exc


def _request_text(url: str) -> tuple[int, str]:
    request = Request(url=url, headers={"Accept": "text/html"}, method="GET")
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8", errors="ignore")
            return int(response.status), body
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {exc.code} for GET {url}: {body[:500]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error for GET {url}: {exc}") from exc


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _wait_for_health(base_url: str, timeout_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    last_error = ""

    while time.time() < deadline:
        try:
            status, health = _request_json("GET", f"{base_url}/health")
            if status == 200 and isinstance(health, dict) and health.get("status") == "ok":
                return
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)

        time.sleep(2)

    detail = f" Last error: {last_error}" if last_error else ""
    raise RuntimeError(f"API health check did not pass within {timeout_seconds}s.{detail}")


def verify_api(base_url: str, health_timeout_seconds: int) -> None:
    print("Verifying API endpoints and data contracts...")
    _wait_for_health(base_url, timeout_seconds=health_timeout_seconds)

    status, signals = _request_json("GET", f"{base_url}/shortages/signals")
    _assert(status == 200 and isinstance(signals, list) and len(signals) > 0, "Expected non-empty /shortages/signals")

    status, prompts = _request_json("GET", f"{base_url}/data-agents/prompts")
    _assert(status == 200 and isinstance(prompts, list) and len(prompts) > 0, "Expected non-empty /data-agents/prompts")

    feedback_payload = {
        "partNumber": "MAT-AXL-4421",
        "approvedPath": "Path A",
        "comments": "E2E integration gate",
        "approvedBy": "CI-E2E",
        "approvedAtUtc": "2026-05-16T00:00:00Z",
    }
    status, feedback_post = _request_json("POST", f"{base_url}/shortages/feedback", feedback_payload)
    _assert(status == 200 and isinstance(feedback_post, dict) and feedback_post.get("status") == "accepted", "POST /shortages/feedback failed")

    required_topics = [
        "dataflowSteps",
        "mlProblems",
        "ingestionVolume",
        "ingestionQuality",
        "featureImportance",
        "coefficientMatrix",
        "trainingMetrics",
        "predictionsInsights",
        "agentStages",
        "feedbackLearning",
        "powerBiAssets",
        "recentFeedback",
    ]

    for topic in required_topics:
        query = urlencode({"topic": topic})
        status, payload = _request_json("GET", f"{base_url}/lakehouse/query?{query}")
        _assert(status == 200, f"Topic query failed: {topic}")
        _assert(isinstance(payload, list), f"Topic payload must be list: {topic}")
        _assert(len(payload) > 0, f"Topic payload is empty: {topic}")

    status, powerbi_assets = _request_json("GET", f"{base_url}/lakehouse/query?{urlencode({'topic': 'powerBiAssets'})}")
    _assert(isinstance(powerbi_assets, list) and len(powerbi_assets) > 0, "powerBiAssets topic must be non-empty")

    for idx, asset in enumerate(powerbi_assets, start=1):
        _assert(isinstance(asset, dict), f"powerBiAssets[{idx}] must be object")
        embed_url = str(asset.get("embedUrl", "")).strip()
        _assert(embed_url.startswith("https://"), f"powerBiAssets[{idx}] embedUrl must be https URL")

    print("API integration verification passed.")


def verify_ui(ui_url: str) -> None:
    print("Verifying UI routes and shell rendering...")
    routes = [
        RouteCheck(route="/", must_contain="<app-root"),
        RouteCheck(route="/home", must_contain="<app-root"),
        RouteCheck(route="/data-ingestion", must_contain="<app-root"),
        RouteCheck(route="/feature-engineering", must_contain="<app-root"),
        RouteCheck(route="/model-training", must_contain="<app-root"),
        RouteCheck(route="/predictions-insights", must_contain="<app-root"),
        RouteCheck(route="/agent-orchestration", must_contain="<app-root"),
        RouteCheck(route="/ai-agents", must_contain="<app-root"),
        RouteCheck(route="/visualization-layer", must_contain="<app-root"),
        RouteCheck(route="/feedback-learning", must_contain="<app-root"),
        RouteCheck(route="/powerbi-reports", must_contain="<app-root"),
        RouteCheck(route="/dashboard", must_contain="<app-root"),
        RouteCheck(route="/prompts", must_contain="<app-root"),
        RouteCheck(route="/packaging", must_contain="<app-root"),
    ]

    for check in routes:
        status, body = _request_text(f"{ui_url}{check.route}")
        _assert(status == 200, f"UI route failed with non-200 status: {check.route}")
        if check.must_contain:
            _assert(check.must_contain in body, f"UI route did not return Angular shell marker '{check.must_contain}': {check.route}")

    print("UI route integration verification passed.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate end-to-end Fabric IQ integration contracts.")
    parser.add_argument("--api-url", required=True, help="Base URL for deployed API")
    parser.add_argument("--ui-url", required=False, default="", help="Base URL for deployed UI")
    parser.add_argument("--health-timeout", type=int, default=120, help="Seconds to wait for API health to become ready")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    api_url = args.api_url.rstrip("/")
    ui_url = args.ui_url.rstrip("/")

    verify_api(api_url, health_timeout_seconds=args.health_timeout)

    if ui_url:
        verify_ui(ui_url)
    else:
        print("UI URL not provided. Skipping UI route checks.")

    print("End-to-end integration verification passed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Integration verification failed: {exc}", file=sys.stderr)
        raise
