from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
PROMPTS_FILE = ROOT / "src" / "assets" / "data" / "fabric-agent-prompts.json"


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


@app.post("/agents/chat", response_model=PromptResponse)
def execute_prompt(payload: PromptRequest) -> PromptResponse:
    session_id = payload.sessionId or str(uuid4())
    trace_id = str(uuid4())

    response_text = (
        "Stub assistant response from API layer. Connect this endpoint to Azure AI Foundry "
        "runtime using managed identity and private endpoint routing for production. "
        f"Prompt received: {payload.prompt[:180]}"
    )

    return PromptResponse(
        response=response_text,
        sessionId=session_id,
        traceId=trace_id,
        timestamp="2026-05-15T00:00:00Z",
    )
