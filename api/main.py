from __future__ import annotations

import csv
import io
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

# ROOT resolution:
#   - Local dev: this file is at <repo>/api/main.py, so the repo root is parents[1].
#   - Azure App Service deploy: this file is flattened to /home/site/wwwroot/main.py
#     (no "api/" parent), so the data root is the same directory as main.py.
#   - FABRICIQ_DATA_ROOT env var overrides both (useful for tests / alternate layouts).
_HERE = Path(__file__).resolve()
_ENV_ROOT = os.getenv("FABRICIQ_DATA_ROOT", "").strip()
if _ENV_ROOT:
    ROOT = Path(_ENV_ROOT).resolve()
elif _HERE.parent.name == "api":
    ROOT = _HERE.parents[1]
else:
    ROOT = _HERE.parent
PROMPTS_FILE = ROOT / "src" / "assets" / "data" / "fabric-agent-prompts.json"
SHORTAGES_FILE = ROOT / "src" / "assets" / "data" / "sample-shortages.json"
FEEDBACK_STORE = ROOT / "api" / "data" / "feedback-store.json"
ONELAKE_OBJECTS_DIR = ROOT / "fabric" / "output" / "objects"
ONTOLOGY_TRIPLES_FILE = ONELAKE_OBJECTS_DIR / "ontology_triples.csv"

TABLE_DESCRIPTION_HINTS: dict[str, str] = {
    "ecc": "Operational SAP ECC transactional records used for shortages and execution telemetry.",
    "mdm": "Master data records for suppliers, materials, and core planning entities.",
    "cdm": "Curated data-model outputs prepared for analytics and executive consumption.",
    "scm": "Supply chain management datasets including purchase order and logistics context.",
    "eng": "Engineering datasets used for BOM and quality correlation insights.",
    "quality": "Quality events and defect streams used in shortage risk enrichment.",
    "plan": "Planning model extracts used for shortage scenario projection and scheduling.",
}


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


def _allowed_cors_origins() -> list[str]:
    configured = str(os.getenv("UI_PUBLIC_BASE_URL", "")).strip()
    defaults = [
        "http://localhost:8100",
        "http://localhost:4200",
        "https://fabriciq-shortages-ui-b3.azurewebsites.net",
    ]
    if configured:
        defaults.append(configured)
    return defaults


def _table_name_for_path(path: Path) -> str:
    return path.stem.strip().lower()


def _table_description(table_name: str) -> str:
    prefix = table_name.split(".", 1)[0] if "." in table_name else table_name.split("_", 1)[0]
    return TABLE_DESCRIPTION_HINTS.get(prefix.lower(), "OneLake table used by Fabric IQ analytics and agent workflows.")


def _get_table_files() -> list[Path]:
    if not ONELAKE_OBJECTS_DIR.exists():
        return []
    files = [path for path in ONELAKE_OBJECTS_DIR.glob("*.csv") if path.is_file()]
    files.sort(key=lambda path: path.name.lower())
    return files


def _resolve_table_file(table_name: str) -> Path:
    normalized = table_name.strip().lower()
    if not normalized:
        raise HTTPException(status_code=400, detail="tableName is required.")

    for path in _get_table_files():
        if _table_name_for_path(path) == normalized:
            return path

    raise HTTPException(status_code=404, detail=f"OneLake table CSV was not found for '{table_name}'.")


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = [str(item) for item in (reader.fieldnames or []) if item is not None]
        rows: list[dict[str, str]] = []
        for row in reader:
            normalized_row: dict[str, str] = {}
            for key in columns:
                value = row.get(key)
                normalized_row[key] = "" if value is None else str(value)
            rows.append(normalized_row)
    return columns, rows


def _count_csv_rows(path: Path) -> tuple[int, list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = [str(item) for item in (reader.fieldnames or []) if item is not None]
        count = sum(1 for _ in reader)
    return count, columns


def _append_or_replace_table(*, table_path: Path, upload_content: bytes, mode: str) -> dict[str, int]:
    parsed_mode = mode.strip().lower()
    if parsed_mode not in {"replace", "append"}:
        raise HTTPException(status_code=400, detail="mode must be either 'replace' or 'append'.")

    upload_text = upload_content.decode("utf-8-sig")
    incoming_reader = csv.DictReader(io.StringIO(upload_text))
    incoming_columns = [str(item) for item in (incoming_reader.fieldnames or []) if item is not None]
    if not incoming_columns:
        raise HTTPException(status_code=400, detail="Uploaded CSV must include a header row.")

    incoming_rows: list[dict[str, str]] = []
    for row in incoming_reader:
        normalized_row: dict[str, str] = {}
        for key in incoming_columns:
            value = row.get(key)
            normalized_row[key] = "" if value is None else str(value)
        incoming_rows.append(normalized_row)

    if parsed_mode == "replace":
        existing_rows: list[dict[str, str]] = []
        output_columns = incoming_columns
    else:
        output_columns, existing_rows = _read_csv_rows(table_path)
        if output_columns != incoming_columns:
            raise HTTPException(
                status_code=400,
                detail=(
                    "CSV schema mismatch for append mode. "
                    f"Expected columns: {output_columns}, uploaded columns: {incoming_columns}."
                ),
            )

    existing_keys = {
        tuple(existing_row.get(column, "") for column in output_columns)
        for existing_row in existing_rows
    }

    inserted = 0
    for incoming_row in incoming_rows:
        row_key = tuple(incoming_row.get(column, "") for column in output_columns)
        if row_key in existing_keys:
            continue
        existing_rows.append(incoming_row)
        existing_keys.add(row_key)
        inserted += 1

    with table_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=output_columns)
        writer.writeheader()
        writer.writerows(existing_rows)

    return {
        "rowsInUpload": len(incoming_rows),
        "rowsInserted": inserted,
        "rowsIgnored": len(incoming_rows) - inserted,
        "finalRowCount": len(existing_rows),
    }


def _read_ontology_triples() -> tuple[list[str], list[dict[str, str]]]:
    if not ONTOLOGY_TRIPLES_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail=(
                "Ontology triples artifact was not found. "
                "Run deployment to generate fabric/output/objects/ontology_triples.csv."
            ),
        )
    return _read_csv_rows(ONTOLOGY_TRIPLES_FILE)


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


class OneLakeTableSummary(BaseModel):
    tableName: str
    fileName: str
    description: str
    rowCount: int
    columns: list[str]
    updatedAtUtc: str


class OneLakeTableRowsResponse(BaseModel):
    tableName: str
    page: int
    pageSize: int
    totalRows: int
    totalPages: int
    columns: list[str]
    rows: list[dict[str, str]]


class OntologyTripleRow(BaseModel):
    tripleId: str
    subject: str
    predicate: str
    object: str
    objectType: str
    ontologyName: str


class OntologyBrowseResponse(BaseModel):
    page: int
    pageSize: int
    totalRows: int
    totalPages: int
    rows: list[OntologyTripleRow]


class OntologySearchResponse(BaseModel):
    query: str
    totalMatches: int
    uniqueSubjects: int
    uniquePredicates: int
    uniqueObjects: int
    rows: list[OntologyTripleRow]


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

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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

    reports_dir = ROOT / "fabric" / "reports"
    dashboards_dir = ROOT / "fabric" / "dashboards"
    power_bi_group_url = str(os.getenv("POWERBI_GROUP_URL", "https://app.powerbi.com/")).strip() or "https://app.powerbi.com/"

    power_bi_assets: list[dict[str, Any]] = []
    if reports_dir.exists():
        for report_path in sorted(reports_dir.glob("*.pbir")):
            report_title = report_path.stem.replace("-", " ").title()
            power_bi_assets.append(
                {
                    "title": f"Report: {report_title}",
                    "description": "Fabric report definition available for deployment. Open workspace link to validate visuals and data bindings.",
                    "embedUrl": power_bi_group_url,
                }
            )
    if dashboards_dir.exists():
        for dashboard_path in sorted(dashboards_dir.glob("*.json")):
            try:
                parsed = json.loads(dashboard_path.read_text(encoding="utf-8"))
                dashboard_title = str(parsed.get("displayName") or parsed.get("name") or dashboard_path.stem)
            except Exception:
                dashboard_title = dashboard_path.stem.replace("-", " ").title()
            power_bi_assets.append(
                {
                    "title": f"Dashboard: {dashboard_title}",
                    "description": "Dashboard artifact detected. After deployment, pin report visuals into this dashboard to surface live metrics.",
                    "embedUrl": power_bi_group_url,
                }
            )

    if ONTOLOGY_TRIPLES_FILE.exists():
        power_bi_assets.append(
            {
                "title": "Report: Ontology Explorer Demo",
                "description": "Demo-focused ontology relationship report over materialized ontology_triples data in Lakehouse.",
                "embedUrl": power_bi_group_url,
            }
        )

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
        "powerBiAssets": power_bi_assets,
    }

    return fallback.get(topic, [])


@app.get("/onelake/tables", response_model=list[OneLakeTableSummary])
def list_onelake_tables() -> list[OneLakeTableSummary]:
    summaries: list[OneLakeTableSummary] = []
    for table_file in _get_table_files():
        row_count, columns = _count_csv_rows(table_file)
        updated_at = datetime.fromtimestamp(table_file.stat().st_mtime, tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        table_name = _table_name_for_path(table_file)
        summaries.append(
            OneLakeTableSummary(
                tableName=table_name,
                fileName=table_file.name,
                description=_table_description(table_name),
                rowCount=row_count,
                columns=columns,
                updatedAtUtc=updated_at,
            )
        )
    return summaries


@app.get("/onelake/tables/{table_name}/rows", response_model=OneLakeTableRowsResponse)
def get_onelake_table_rows(table_name: str, page: int = 1, pageSize: int = 25) -> OneLakeTableRowsResponse:
    safe_page = max(1, page)
    safe_page_size = min(200, max(5, pageSize))
    table_path = _resolve_table_file(table_name)

    columns, rows = _read_csv_rows(table_path)
    total_rows = len(rows)
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages

    start_index = (safe_page - 1) * safe_page_size
    end_index = start_index + safe_page_size
    page_rows = rows[start_index:end_index]

    return OneLakeTableRowsResponse(
        tableName=_table_name_for_path(table_path),
        page=safe_page,
        pageSize=safe_page_size,
        totalRows=total_rows,
        totalPages=total_pages,
        columns=columns,
        rows=page_rows,
    )


@app.get("/onelake/tables/{table_name}/download")
def download_onelake_table(table_name: str) -> FileResponse:
    table_path = _resolve_table_file(table_name)
    return FileResponse(path=table_path, media_type="text/csv", filename=table_path.name)


@app.post("/onelake/tables/{table_name}/import")
async def import_onelake_table_csv(
    table_name: str,
    file: UploadFile = File(...),
    mode: str = Form("append"),
) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files are supported for import.")

    table_path = _resolve_table_file(table_name)
    content = await file.read()
    stats = _append_or_replace_table(table_path=table_path, upload_content=content, mode=mode)
    return {
        "status": "ok",
        "tableName": _table_name_for_path(table_path),
        "mode": mode.strip().lower(),
        **stats,
    }


@app.get("/ontology/browse", response_model=OntologyBrowseResponse)
def browse_ontology_triples(
    page: int = 1,
    pageSize: int = 50,
    predicate: str | None = None,
    subjectContains: str | None = None,
) -> OntologyBrowseResponse:
    safe_page = max(1, page)
    safe_page_size = min(500, max(10, pageSize))

    _, rows = _read_ontology_triples()

    filtered = rows
    if predicate and predicate.strip():
        p = predicate.strip().lower()
        filtered = [row for row in filtered if str(row.get("predicate", "")).lower() == p]
    if subjectContains and subjectContains.strip():
        s = subjectContains.strip().lower()
        filtered = [row for row in filtered if s in str(row.get("subject", "")).lower()]

    total_rows = len(filtered)
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages

    start_index = (safe_page - 1) * safe_page_size
    end_index = start_index + safe_page_size
    page_rows = filtered[start_index:end_index]

    response_rows = [
        OntologyTripleRow(
            tripleId=str(row.get("triple_id", "")),
            subject=str(row.get("subject", "")),
            predicate=str(row.get("predicate", "")),
            object=str(row.get("object", "")),
            objectType=str(row.get("object_type", "")),
            ontologyName=str(row.get("ontology_name", "")),
        )
        for row in page_rows
    ]

    return OntologyBrowseResponse(
        page=safe_page,
        pageSize=safe_page_size,
        totalRows=total_rows,
        totalPages=total_pages,
        rows=response_rows,
    )


@app.get("/ontology/search", response_model=OntologySearchResponse)
def search_ontology_triples(q: str, limit: int = 100) -> OntologySearchResponse:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query parameter 'q' is required.")

    safe_limit = min(1000, max(1, limit))
    _, rows = _read_ontology_triples()

    lowered = query.lower()
    matches = [
        row
        for row in rows
        if lowered in str(row.get("subject", "")).lower()
        or lowered in str(row.get("predicate", "")).lower()
        or lowered in str(row.get("object", "")).lower()
    ]

    sliced = matches[:safe_limit]
    response_rows = [
        OntologyTripleRow(
            tripleId=str(row.get("triple_id", "")),
            subject=str(row.get("subject", "")),
            predicate=str(row.get("predicate", "")),
            object=str(row.get("object", "")),
            objectType=str(row.get("object_type", "")),
            ontologyName=str(row.get("ontology_name", "")),
        )
        for row in sliced
    ]

    return OntologySearchResponse(
        query=query,
        totalMatches=len(matches),
        uniqueSubjects=len({str(row.get("subject", "")) for row in matches}),
        uniquePredicates=len({str(row.get("predicate", "")) for row in matches}),
        uniqueObjects=len({str(row.get("object", "")) for row in matches}),
        rows=response_rows,
    )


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
