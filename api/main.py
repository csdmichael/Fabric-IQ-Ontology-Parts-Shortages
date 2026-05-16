from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
PROMPTS_FILE = ROOT / "src" / "assets" / "data" / "fabric-agent-prompts.json"
SHORTAGES_FILE = ROOT / "src" / "assets" / "data" / "sample-shortages.json"
FEEDBACK_STORE = ROOT / "api" / "data" / "feedback-store.json"


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_read_json(path: Path, fallback: Any) -> Any:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return fallback


def _safe_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _get_feedback_entries() -> list[dict[str, Any]]:
    value = _safe_read_json(FEEDBACK_STORE, [])
    return value if isinstance(value, list) else []


def _fetch_managed_identity_token(resource: str = "https://cognitiveservices.azure.com/") -> str:
    query = urlencode(
        {
            "api-version": "2018-02-01",
            "resource": resource,
        }
    )
    url = f"http://169.254.169.254/metadata/identity/oauth2/token?{query}"
    req = Request(url, headers={"Metadata": "true"})
    with urlopen(req, timeout=8) as response:
        data = json.loads(response.read().decode("utf-8"))
    access_token = str(data.get("access_token", "")).strip()
    if not access_token:
        raise RuntimeError("Managed identity token endpoint did not return access_token")
    return access_token


def _normalize_project_endpoint(endpoint: str) -> str:
    candidate = endpoint.strip().rstrip("/")
    if not candidate:
        raise ValueError("Empty Foundry project endpoint")
    parsed = urlsplit(candidate)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError("Invalid Foundry project endpoint")
    return candidate


def _invoke_foundry_chat(
    *,
    project_endpoint: str,
    model_deployment: str,
    prompt: str,
    auth_mode: str,
) -> dict[str, Any]:
    endpoint = _normalize_project_endpoint(project_endpoint)

    request_body = {
        "model": model_deployment,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
    }

    paths_to_try = [
        "/chat/completions?api-version=2024-10-21",
        "/models/chat/completions?api-version=2024-05-01-preview",
    ]

    auth_header: dict[str, str] = {}
    normalized_auth_mode = auth_mode.strip().lower()
    if normalized_auth_mode == "managed-identity":
        auth_header["Authorization"] = f"Bearer {_fetch_managed_identity_token()}"
    else:
        api_key = str(os.getenv("AZURE_FOUNDRY_API_KEY", "")).strip()
        if not api_key:
            raise RuntimeError("AZURE_FOUNDRY_API_KEY is required when authMode is not managed-identity")
        auth_header["api-key"] = api_key

    last_error: Exception | None = None
    for suffix in paths_to_try:
        url = f"{endpoint}{suffix}"
        payload_bytes = json.dumps(request_body).encode("utf-8")
        req = Request(
            url,
            data=payload_bytes,
            headers={
                "Content-Type": "application/json",
                **auth_header,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc

    if last_error:
        raise RuntimeError(f"Foundry invocation failed: {last_error}")
    raise RuntimeError("Foundry invocation failed with unknown error")


def _extract_chat_response(payload: dict[str, Any]) -> str:
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content
    return "Foundry response did not include choices.message.content"


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=1)
    sessionId: str | None = None
    provider: str | None = "foundry"
    modelDeployment: str | None = None
    projectEndpoint: str | None = None
    authMode: str | None = "managed-identity"


class PromptResponse(BaseModel):
    response: str
    sessionId: str
    traceId: str
    timestamp: str


class FeedbackEntry(BaseModel):
    partNumber: str = Field(min_length=1)
    approvedPath: str = Field(min_length=1)
    comments: str = ""
    approvedBy: str = Field(min_length=1)
    approvedAtUtc: str = Field(min_length=1)


app = FastAPI(
    title="Fabric IQ Shortages API",
    version="1.0.0",
    description=(
        "API layer for shortages insights, feedback capture, prompt retrieval, and "
        "Foundry-backed chat assistant execution."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/data-agents/prompts")
def get_prompts() -> list[dict[str, Any]]:
    if not PROMPTS_FILE.exists():
        raise HTTPException(status_code=404, detail="Prompt dataset not found.")
    return json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))


@app.get("/shortages/signals")
def get_shortage_signals() -> list[dict[str, Any]]:
    return _safe_read_json(SHORTAGES_FILE, [])


@app.post("/shortages/feedback")
def submit_shortage_feedback(payload: FeedbackEntry) -> dict[str, str]:
    entries = _get_feedback_entries()
    row = {
        "feedbackId": str(uuid4()),
        "partNumber": payload.partNumber,
        "approvedPath": payload.approvedPath,
        "comments": payload.comments,
        "approvedBy": payload.approvedBy,
        "approvedAtUtc": payload.approvedAtUtc,
        "createdAtUtc": _utc_now_iso(),
    }
    entries.insert(0, row)
    _safe_write_json(FEEDBACK_STORE, entries)
    return {"status": "accepted", "feedbackId": row["feedbackId"]}


@app.get("/shortages/feedback")
def get_shortage_feedback(partNumber: str | None = None) -> list[dict[str, Any]]:
    entries = _get_feedback_entries()
    if not partNumber:
        return entries[:200]
    part = partNumber.strip().lower()
    return [item for item in entries if str(item.get("partNumber", "")).strip().lower() == part][:200]


def _lakehouse_topic_payload(topic: str, part_number: str | None) -> list[dict[str, Any]]:
    shortage_signals = _safe_read_json(SHORTAGES_FILE, [])
    feedback_entries = _get_feedback_entries()

    if topic == "recentFeedback":
        if part_number:
            lower = part_number.lower()
            filtered = [f for f in feedback_entries if str(f.get("partNumber", "")).lower() == lower]
            return filtered[:50]
        return feedback_entries[:50]

    if topic == "predictionsInsights":
        rows: list[dict[str, Any]] = []
        for signal in shortage_signals[:40]:
            demand = float(signal.get("demandQty", 0) or 0)
            on_hand = float(signal.get("onHandQty", 0) or 0)
            gap_ratio = max(0.0, (demand - on_hand) / max(demand, 1.0))
            rows.append(
                {
                    "partNumber": signal.get("partNumber", ""),
                    "risk": round(min(1.0, gap_ratio + 0.15), 3),
                    "forecastRate": round(min(1.0, gap_ratio + 0.08), 3),
                    "recommendation": "Path A" if gap_ratio >= 0.6 else "Path B",
                    "impactDays": int(round(float(signal.get("leadTimeDays", 0) or 0))),
                }
            )
        if part_number:
            lower = part_number.lower()
            return [row for row in rows if str(row.get("partNumber", "")).lower() == lower]
        return rows

    fallback: dict[str, list[dict[str, Any]]] = {
        "dataflowSteps": [
            {"id": "01", "title": "Validate", "summary": "Validate code and config", "details": ["UI build", "Python compile", "Workflow lint"]},
            {"id": "02", "title": "Train", "summary": "Train shortage models", "details": ["Forecast", "Risk", "Recommender"]},
            {"id": "03", "title": "Deploy", "summary": "Deploy Fabric/API/UI/Foundry", "details": ["Fabric", "API", "UI", "Foundry"]},
        ],
        "mlProblems": [
            {"title": "Forecasting", "objective": "Predict next-horizon shortage rate", "algorithm": "GBR + RF ensemble", "outputs": ["rate", "MAE", "RMSE"]},
            {"title": "Risk Classification", "objective": "Predict binary risk and severity", "algorithm": "Dual RandomForest", "outputs": ["risk", "severity", "F1"]},
            {"title": "Recommendation", "objective": "Rank action paths", "algorithm": "Policy + calibrated outcome", "outputs": ["rank", "score", "success prob"]},
        ],
        "ingestionVolume": [
            {"label": "SAP", "value": 120000},
            {"label": "Kinaxis", "value": 64000},
            {"label": "MAST", "value": 52000},
        ],
        "ingestionQuality": [
            {"source": "SAP", "sla": 99.1},
            {"source": "Kinaxis", "sla": 98.8},
            {"source": "MAST", "sla": 99.3},
        ],
        "featureImportance": [
            {"feature": "lead_time_days", "score": 0.26},
            {"feature": "onhand_ratio", "score": 0.23},
            {"feature": "quality_risk_score", "score": 0.18},
        ],
        "coefficientMatrix": [
            {"xFeature": "demand_qty", "yFeature": "lead_time_days", "coefficient": 0.41},
            {"xFeature": "onhand_qty", "yFeature": "shortage_probability", "coefficient": -0.52},
            {"xFeature": "quality_risk_score", "yFeature": "shortage_probability", "coefficient": 0.33},
        ],
        "trainingMetrics": [
            {"model": "forecast", "metric": "mae", "value": 0.074, "target": 0.1},
            {"model": "risk_binary", "metric": "accuracy", "value": 0.956, "target": 0.95},
            {"model": "recommender_outcome", "metric": "f1", "value": 0.902, "target": 0.85},
        ],
        "agentStages": [
            {"stage": "orchestrate", "tool": "routing", "purpose": "dispatch to specialist agents", "latencyMs": 140},
            {"stage": "analyze", "tool": "semantic query", "purpose": "retrieve shortage context", "latencyMs": 190},
            {"stage": "recommend", "tool": "policy+outcome", "purpose": "rank action paths", "latencyMs": 120},
        ],
        "feedbackLearning": [
            {"week": "W-3", "precision": 0.88, "recall": 0.81, "approvedRate": 0.74},
            {"week": "W-2", "precision": 0.9, "recall": 0.83, "approvedRate": 0.76},
            {"week": "W-1", "precision": 0.92, "recall": 0.84, "approvedRate": 0.79},
        ],
        "powerBiAssets": [
            {
                "title": "Shortage Severity Overview",
                "description": "Severity trend and exposure by plant and supplier.",
                "embedUrl": "https://app.powerbi.com/",
            },
            {
                "title": "Recommendation Outcome Tracker",
                "description": "Approved-path performance and closure outcomes.",
                "embedUrl": "https://app.powerbi.com/",
            },
        ],
    }

    return fallback.get(topic, [])


@app.get("/lakehouse/query")
def query_lakehouse_topic(topic: str, partNumber: str | None = None) -> list[dict[str, Any]]:
    if not topic.strip():
        raise HTTPException(status_code=400, detail="Query parameter 'topic' is required.")
    return _lakehouse_topic_payload(topic=topic.strip(), part_number=partNumber.strip() if partNumber else None)


@app.post("/agents/chat", response_model=PromptResponse)
def execute_prompt(payload: PromptRequest) -> PromptResponse:
    session_id = payload.sessionId or str(uuid4())
    trace_id = str(uuid4())

    project_endpoint = payload.projectEndpoint or os.getenv("FOUNDRY_PROJECT_ENDPOINT", "")
    model_deployment = payload.modelDeployment or os.getenv("FOUNDRY_MODEL_DEPLOYMENT", "")
    auth_mode = payload.authMode or "managed-identity"

    if not project_endpoint.strip() or not model_deployment.strip():
        response_text = (
            "Foundry runtime is not fully configured. Set projectEndpoint/modelDeployment in request "
            "or provide FOUNDRY_PROJECT_ENDPOINT and FOUNDRY_MODEL_DEPLOYMENT environment variables."
        )
        return PromptResponse(
            response=response_text,
            sessionId=session_id,
            traceId=trace_id,
            timestamp=_utc_now_iso(),
        )

    try:
        runtime_payload = _invoke_foundry_chat(
            project_endpoint=project_endpoint,
            model_deployment=model_deployment,
            prompt=payload.prompt,
            auth_mode=auth_mode,
        )
        response_text = _extract_chat_response(runtime_payload)
    except Exception as exc:
        response_text = (
            "Foundry runtime invocation failed. Verify private endpoint reachability, managed identity role assignment, "
            f"and deployment/model configuration. Details: {exc}"
        )

    return PromptResponse(
        response=response_text,
        sessionId=session_id,
        traceId=trace_id,
        timestamp=_utc_now_iso(),
    )
