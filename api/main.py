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

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from auth import AuthUser, get_current_user, router as auth_router
from users_api import require_admin, router as users_router
from users_store import maybe_seed_on_startup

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
AGENT_FEEDBACK_STORE = ROOT / "api" / "data" / "agent-feedback-store.json"
ONELAKE_DESCRIPTIONS_CONFIG = ROOT / "fabric" / "config" / "onelake-table-descriptions.json"

ONELAKE_OBJECTS_DIR_CANDIDATES: tuple[Path, ...] = (
    ROOT / "fabric" / "output" / "objects",
    ROOT / "output" / "objects",
)


def _resolve_onelake_objects_dir() -> Path:
    for candidate in ONELAKE_OBJECTS_DIR_CANDIDATES:
        if candidate.exists() and candidate.is_dir():
            return candidate
    return ONELAKE_OBJECTS_DIR_CANDIDATES[0]


def _resolve_ontology_triples_file() -> Path:
    for candidate_dir in ONELAKE_OBJECTS_DIR_CANDIDATES:
        candidate_file = candidate_dir / "ontology_triples.csv"
        if candidate_file.exists() and candidate_file.is_file():
            return candidate_file
    return _resolve_onelake_objects_dir() / "ontology_triples.csv"

TABLE_DESCRIPTION_HINTS: dict[str, str] = {
    "ecc": "Operational SAP ECC transactional records used for shortages and execution telemetry.",
    "mdm": "Master data records for suppliers, materials, and core planning entities.",
    "cdm": "Curated data-model outputs prepared for analytics and executive consumption.",
    "scm": "Supply chain management datasets including purchase order and logistics context.",
    "eng": "Engineering datasets used for BOM and quality correlation insights.",
    "quality": "Quality events and defect streams used in shortage risk enrichment.",
    "plan": "Planning model extracts used for shortage scenario projection and scheduling.",
}

NAMESPACE_DOMAIN_HINTS: dict[str, str] = {
    "ecc": "SAP ECC",
    "mdm": "Master Data Management",
    "cdm": "Curated Data Model",
    "scm": "Supply Chain Reporting",
    "eng": "Engineering / IPLM",
    "quality": "Quality",
    "plan": "Planning",
}

_ONELAKE_TABLE_CATALOG_CACHE: dict[str, dict[str, Any]] | None = None
_ONELAKE_TABLE_CATALOG_MTIME: float | None = None


def _load_onelake_table_catalog() -> dict[str, dict[str, Any]]:
    """Load the canonical OneLake table description catalog.

    The catalog is stored at fabric/config/onelake-table-descriptions.json and is
    the single source of truth shared by the API and UI. The file is reloaded
    automatically when its mtime changes.
    """
    global _ONELAKE_TABLE_CATALOG_CACHE, _ONELAKE_TABLE_CATALOG_MTIME

    if not ONELAKE_DESCRIPTIONS_CONFIG.exists():
        _ONELAKE_TABLE_CATALOG_CACHE = {}
        _ONELAKE_TABLE_CATALOG_MTIME = None
        return _ONELAKE_TABLE_CATALOG_CACHE

    current_mtime = ONELAKE_DESCRIPTIONS_CONFIG.stat().st_mtime
    if _ONELAKE_TABLE_CATALOG_CACHE is not None and _ONELAKE_TABLE_CATALOG_MTIME == current_mtime:
        return _ONELAKE_TABLE_CATALOG_CACHE

    try:
        with ONELAKE_DESCRIPTIONS_CONFIG.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError):
        _ONELAKE_TABLE_CATALOG_CACHE = {}
        _ONELAKE_TABLE_CATALOG_MTIME = current_mtime
        return _ONELAKE_TABLE_CATALOG_CACHE

    tables = payload.get("tables") if isinstance(payload, dict) else None
    catalog: dict[str, dict[str, Any]] = {}
    if isinstance(tables, list):
        for entry in tables:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("tableName", "")).strip().lower()
            if not name:
                continue
            catalog[name] = entry

    _ONELAKE_TABLE_CATALOG_CACHE = catalog
    _ONELAKE_TABLE_CATALOG_MTIME = current_mtime
    return catalog

FALLBACK_ONELAKE_ROWS: dict[str, list[dict[str, str]]] = {
    "ecc.zspm_shortages": [
        {"zshortno": "SH-1001", "matnr": "MAT-AXL-4421", "lifnr": "SUP-17", "werks": "USFR", "shrt_qty": "120", "zneed_dt": "2026-05-12", "eindt": "2026-05-28", "ztype": "RED", "gap": "16"},
        {"zshortno": "SH-1002", "matnr": "MAT-VLV-1098", "lifnr": "SUP-08", "werks": "MYJB", "shrt_qty": "80", "zneed_dt": "2026-05-10", "eindt": "2026-05-19", "ztype": "YELLOW", "gap": "9"},
        {"zshortno": "SH-1003", "matnr": "MAT-PMP-6015", "lifnr": "SUP-22", "werks": "USOR", "shrt_qty": "240", "zneed_dt": "2026-05-08", "eindt": "2026-06-01", "ztype": "BRICKRED", "gap": "24"},
    ],
    "mdm.material": [
        {"materialId": "MAT-AXL-4421", "description": "Axle Bearing Assembly", "baseUom": "EA", "lifecycle": "Active", "ontologyClass": "Part"},
        {"materialId": "MAT-VLV-1098", "description": "Hydraulic Valve", "baseUom": "EA", "lifecycle": "Active", "ontologyClass": "Part"},
        {"materialId": "MAT-PMP-6015", "description": "Pressure Pump", "baseUom": "EA", "lifecycle": "Active", "ontologyClass": "Part"},
    ],
}

FALLBACK_ONTOLOGY_ROWS: list[dict[str, str]] = [
    {
        "triple_id": "triple-1001",
        "subject": "material:MAT-AXL-4421",
        "predicate": "rdf:type",
        "object": "ontology:CriticalPart",
        "object_type": "iri",
        "ontology_name": "fabric_iq_ontology",
    },
    {
        "triple_id": "triple-1002",
        "subject": "supplier:SUP-17",
        "predicate": "ontology:providesPart",
        "object": "material:MAT-AXL-4421",
        "object_type": "iri",
        "ontology_name": "fabric_iq_ontology",
    },
    {
        "triple_id": "triple-1003",
        "subject": "plant:P100",
        "predicate": "ontology:atRiskPart",
        "object": "material:MAT-PMP-6015",
        "object_type": "iri",
        "ontology_name": "fabric_iq_ontology",
    },
]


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
    inference_endpoint: str | None = None,
    system_prompt: str | None = None,
) -> dict[str, Any]:
    endpoint = _normalize_project_endpoint(project_endpoint)

    messages: list[dict[str, str]] = []
    if system_prompt and system_prompt.strip():
        messages.append({"role": "system", "content": system_prompt.strip()})
    messages.append({"role": "user", "content": prompt})

    request_body = {
        "model": model_deployment,
        "messages": messages,
        "temperature": 0.2,
    }

    paths_to_try = [
        "/chat/completions?api-version=2024-10-21",
        "/models/chat/completions?api-version=2024-05-01-preview",
    ]

    auth_header: dict[str, str] = {}
    normalized_auth_mode = auth_mode.strip().lower().replace("_", "-")
    if normalized_auth_mode == "managed-identity":
        auth_header["Authorization"] = f"Bearer {_fetch_managed_identity_token()}"
    else:
        api_key = str(os.getenv("AZURE_FOUNDRY_API_KEY", "")).strip()
        if not api_key:
            raise RuntimeError("AZURE_FOUNDRY_API_KEY is required when authMode is not managed-identity")
        auth_header["api-key"] = api_key

    base_endpoints: list[str] = [endpoint]
    if inference_endpoint and inference_endpoint.strip():
        try:
            normalized_inference = _normalize_project_endpoint(inference_endpoint)
            if normalized_inference not in base_endpoints:
                base_endpoints.append(normalized_inference)
        except ValueError:
            # Ignore invalid optional override and continue with primary endpoint.
            pass

    last_error: Exception | None = None
    for base in base_endpoints:
        endpoint_paths = list(paths_to_try)
        if "/api/projects/" not in base:
            endpoint_paths.extend(
                [
                    f"/openai/deployments/{model_deployment}/chat/completions?api-version=2024-10-21",
                    f"/openai/deployments/{model_deployment}/chat/completions?api-version=2024-05-01-preview",
                ]
            )
        for suffix in endpoint_paths:
            url = f"{base}{suffix}"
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


# Per-tool system prompts. The UI sends `tool` on /agents/chat so the same
# Foundry deployment can answer as different specialized agents (Fabric Data
# Agent, Foundry Orchestration Agent, generic chat assistant).
TOOL_SYSTEM_PROMPTS: dict[str, str] = {
    "fabric-data-agent": (
        "You are the Fabric Data Agent for the Fabric IQ Parts Shortages workspace. "
        "Translate plain-business-language questions into reasoning that maps to OneLake "
        "tables (ecc.zspm_shortages, mdm.supplier, ecc.marc, ecc.mard, ecc.zopen_order_po, "
        "ecc.zmmrr_peg, cdm.rpt_ww_inventory_onhand_snapshot, scm.rpt_purchase_orders, "
        "ontology_triples). When the question implies a SQL pattern, also produce a short, "
        "read-only SQL snippet targeting the Fabric warehouse `wh_part_shortages`. "
        "Cite the table names you used. Be concise and factual."
    ),
    "foundry-orchestrator": (
        "You are the Foundry Orchestration Agent for parts shortage mitigation at Lam Research. "
        "Your role covers the full MVP scope: (1) assess shortage severity and persistence "
        "likelihood from week-1 through 8 weeks to launch so teams focus only on high-risk "
        "shortages; (2) predict which combination of clearing events is most likely to resolve "
        "each open shortage; (3) draft automated action messages to initiate resolution. "
        "Clearing events you reason about (mapped to clearing paths): "
        "Path A \u2013 Expedite Alternate Source: dual-sourcing or alternate supplier pull-in, driven by SBM. "
        "Path B \u2013 Materials Pull-in / Buffer Stock: identify open PO pull-in opportunities or "
        "draw from regional buffer stock, driven by SCSP/Procurement. "
        "Path C \u2013 Production Re-sequence / PPO: re-sequence production schedule or issue/modify "
        "PPO (reschedule authorization), driven by MFG/PMO. "
        "Path D \u2013 Monitor / Demand Change: improve mix part, reprioritize demand with PMO, "
        "or monitor sub-tier issue resolution when no immediate action is warranted. "
        "Cross-cutting actions: supplier rescheduling to accelerate ship dates (SBM), "
        "factory support for sub-tier material issues, and direct supplier materials split. "
        "Surface: recommended path(s), estimated time-to-impact, confidence score (0-1), "
        "and the key risk features driving the recommendation. Keep responses decision-ready."
    ),
    "chat-assistant": (
        "You are the Fabric IQ shortage assistant for Lam Research supply chain operators. "
        "Answer plainly and ground every claim in the Fabric IQ shortages domain "
        "(parts, suppliers, plants, shortage severity, clearing events, mitigation paths). "
        "Clearing paths available: Path A (Expedite Alternate Source / dual-source, SBM-driven), "
        "Path B (Materials Pull-in / Buffer Stock, SCSP), "
        "Path C (PPO Re-sequence / Production Reschedule, MFG/PMO), "
        "Path D (Monitor / Demand Change, PMO). "
        "End with a one-line next action when possible."
    ),
}


def _resolve_system_prompt(tool: str | None) -> str | None:
    if not tool:
        return TOOL_SYSTEM_PROMPTS["chat-assistant"]
    key = tool.strip().lower()
    return TOOL_SYSTEM_PROMPTS.get(key, TOOL_SYSTEM_PROMPTS["chat-assistant"])


def _probe_foundry_endpoint(endpoint: str) -> tuple[bool, int | None, str | None]:
    normalized = endpoint.strip().rstrip("/")
    if not normalized:
        return False, None, "Endpoint is empty"
    try:
        req = Request(normalized, method="GET")
        with urlopen(req, timeout=6) as response:
            return True, int(getattr(response, "status", 200)), None
    except HTTPError as exc:
        # HTTP errors still confirm network and DNS reachability.
        return True, int(exc.code), None
    except (URLError, TimeoutError) as exc:
        return False, None, str(exc)


def _get_agent_feedback_entries() -> list[dict[str, Any]]:
    value = _safe_read_json(AGENT_FEEDBACK_STORE, [])
    return value if isinstance(value, list) else []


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


def _table_namespace(table_name: str) -> str:
    if "." in table_name:
        return table_name.split(".", 1)[0].lower()
    return table_name.split("_", 1)[0].lower()


def _table_description(table_name: str) -> str:
    normalized = table_name.strip().lower()
    catalog = _load_onelake_table_catalog()
    entry = catalog.get(normalized)
    if entry:
        description = str(entry.get("description", "")).strip()
        if description:
            return description
    prefix = _table_namespace(normalized)
    return TABLE_DESCRIPTION_HINTS.get(prefix, "OneLake table used by Fabric IQ analytics and agent workflows.")


def _table_category(table_name: str) -> str:
    normalized = table_name.strip().lower()
    catalog = _load_onelake_table_catalog()
    entry = catalog.get(normalized)
    if entry:
        category = str(entry.get("category", "")).strip().lower()
        if category in ("input", "output"):
            return category
    return "output" if normalized in OUTPUT_TABLE_NAMES else "input"


def _table_source_domain(table_name: str) -> str:
    normalized = table_name.strip().lower()
    catalog = _load_onelake_table_catalog()
    entry = catalog.get(normalized)
    if entry:
        domain = str(entry.get("domain", "")).strip()
        if domain:
            return domain
    return NAMESPACE_DOMAIN_HINTS.get(_table_namespace(normalized), "Fabric IQ Pipeline")


def _table_data_source(table_name: str) -> str:
    normalized = table_name.strip().lower()
    catalog = _load_onelake_table_catalog()
    entry = catalog.get(normalized)
    if entry:
        source = str(entry.get("dataSource", "")).strip()
        if source:
            return source
    return "SILK Prod" if _table_category(normalized) == "input" else "Fabric IQ Pipeline"


def _get_table_files() -> list[Path]:
    objects_dir = _resolve_onelake_objects_dir()
    if not objects_dir.exists():
        return []
    files = [path for path in objects_dir.glob("*.csv") if path.is_file()]
    files.sort(key=lambda path: path.name.lower())
    return files


def _fallback_table_names() -> list[str]:
    names = set(FALLBACK_ONELAKE_ROWS.keys())
    names.update(_load_onelake_table_catalog().keys())
    return sorted(names)


def _fallback_rows_for_table(table_name: str) -> list[dict[str, str]] | None:
    return FALLBACK_ONELAKE_ROWS.get(table_name.strip().lower())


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
    ontology_file = _resolve_ontology_triples_file()
    if not ontology_file.exists():
        if FALLBACK_ONTOLOGY_ROWS:
            columns = ["triple_id", "subject", "predicate", "object", "object_type", "ontology_name"]
            return columns, FALLBACK_ONTOLOGY_ROWS
        raise HTTPException(
            status_code=404,
            detail=(
                "Ontology triples artifact was not found. "
                "Run deployment to generate fabric/output/objects/ontology_triples.csv."
            ),
        )
    return _read_csv_rows(ontology_file)


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=1)
    sessionId: str | None = None
    provider: str | None = "foundry"
    modelDeployment: str | None = None
    projectEndpoint: str | None = None
    authMode: str | None = "managed-identity"
    tool: str | None = None  # e.g. "fabric-data-agent" | "foundry-orchestrator" | "chat-assistant"


class PromptResponse(BaseModel):
    response: str
    sessionId: str
    traceId: str
    timestamp: str
    tool: str | None = None


class AgentConnectivityStatus(BaseModel):
    checkedAtUtc: str
    foundryProjectEndpoint: str
    modelDeployment: str
    authMode: str
    foundryReachable: bool
    endpointStatusCode: int | None = None
    modelDeploymentConfigured: bool
    authModeValid: bool
    authCredentialConfigured: bool
    issues: list[str]


class FeedbackEntry(BaseModel):
    partNumber: str = Field(min_length=1)
    approvedPath: str = Field(min_length=1)
    comments: str = ""
    approvedBy: str = Field(min_length=1)
    approvedAtUtc: str = Field(min_length=1)


class AgentFeedbackEntry(BaseModel):
    rating: str = Field(min_length=1)  # "up" | "down"
    prompt: str = Field(min_length=1)
    response: str = Field(min_length=1)
    tool: str | None = None  # e.g. fabric-data-agent | foundry-orchestrator | chat-assistant
    sessionId: str | None = None
    traceId: str | None = None
    comments: str = ""
    surface: str | None = None  # e.g. floating-chat | agent-lab | foundry-page | fabric-page


OUTPUT_TABLE_NAMES: frozenset[str] = frozenset({
    "ecc.zspm_shortages",
    "ecc.zspm_shortages_feedback",
    "cdm.rpt_mast_snap",
    "cdm.rpt_ww_inventory_onhand_snapshot",
    "ontology_triples",
})


class OneLakeTableSummary(BaseModel):
    tableName: str
    fileName: str
    description: str
    rowCount: int
    columns: list[str]
    updatedAtUtc: str
    tableCategory: str = "input"
    sourceDomain: str = ""
    dataSource: str = ""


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

app.include_router(auth_router)
app.include_router(users_router)

# Idempotent seed of the initial admin directory entries. Safe to run on every
# startup: existing records are not overwritten. Errors are swallowed so the
# API stays available when Cosmos is mid-provision.
maybe_seed_on_startup()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/data-agents/prompts")
def get_prompts(_user: AuthUser = Depends(get_current_user)) -> list[dict[str, Any]]:
    if not PROMPTS_FILE.exists():
        raise HTTPException(status_code=404, detail="Prompt dataset not found.")
    return json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))


@app.get("/shortages/signals")
def get_shortage_signals(_user: AuthUser = Depends(get_current_user)) -> list[dict[str, Any]]:
    return _safe_read_json(SHORTAGES_FILE, [])


@app.post("/shortages/feedback")
def submit_shortage_feedback(
    payload: FeedbackEntry,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, str]:
    entries = _get_feedback_entries()
    approved_by = payload.approvedBy or user.email or user.name
    row = {
        "feedbackId": str(uuid4()),
        "partNumber": payload.partNumber,
        "approvedPath": payload.approvedPath,
        "comments": payload.comments,
        "approvedBy": approved_by,
        "approvedAtUtc": payload.approvedAtUtc,
        "createdAtUtc": _utc_now_iso(),
    }
    entries.insert(0, row)
    _safe_write_json(FEEDBACK_STORE, entries)
    return {"status": "accepted", "feedbackId": row["feedbackId"]}


@app.get("/shortages/feedback")
def get_shortage_feedback(
    partNumber: str | None = None,
    _user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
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
                    "recommendation": "Path A: Expedite Alternate Source" if gap_ratio >= 0.6 else "Path B: Materials Pull-in / Buffer Stock",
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

    # Map a stem like "shortages-executive-report" to a stable category used by the UI to
    # pick an inline chart preview.
    def _category_for_stem(stem: str) -> str:
        lower = stem.lower()
        if "feedback" in lower or "resolution" in lower or "spm" in lower:
            return "feedback-spm"
        if "ontology" in lower:
            return "ontology"
        return "shortages-executive"

    power_bi_assets: list[dict[str, Any]] = []
    # Always include a baseline catalog so the UI page renders meaningful previews even when
    # the deploy package omits fabric/reports and fabric/dashboards (e.g. minimal hot-fix zip).
    baseline_assets: list[dict[str, Any]] = [
        {
            "title": "Report: Shortages Executive Report",
            "description": "Executive-level Fabric report covering shortage rate, severity split, and recovery path performance for at-risk parts.",
            "kind": "report",
            "category": "shortages-executive",
            "primaryTopic": "predictionsInsights",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
        {
            "title": "Report: Shortages by Criticality",
            "description": "Business operations report listing shortages by criticality band with drill-through into recommended mitigation paths.",
            "kind": "report",
            "category": "shortages-criticality",
            "primaryTopic": "predictionsInsights",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
        {
            "title": "Report: SPM Feedback and Resolution Report",
            "description": "Operational Fabric report on supplier performance manager feedback, approval velocity, and resolution path quality.",
            "kind": "report",
            "category": "feedback-spm",
            "primaryTopic": "feedbackLearning",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
        {
            "title": "Dashboard: Shortages Executive Dashboard",
            "description": "Pinned executive dashboard with KPIs, plant exposure, and risk-by-part visuals over the part shortages semantic model.",
            "kind": "dashboard",
            "category": "shortages-executive",
            "primaryTopic": "predictionsInsights",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
        {
            "title": "Dashboard: SPM Feedback and Resolution Dashboard",
            "description": "Operational dashboard tracking SPM approvals, resolution outcomes, and feedback loop precision/recall trend.",
            "kind": "dashboard",
            "category": "feedback-spm",
            "primaryTopic": "feedbackLearning",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
        {
            "title": "Report: Ontology Explorer Demo",
            "description": "Demo-focused ontology relationship report over materialized ontology_triples data in the Fabric Lakehouse.",
            "kind": "report",
            "category": "ontology",
            "primaryTopic": "ontologyTriples",
            "embedUrl": power_bi_group_url,
            "visualContracts": [],
        },
    ]

    asset_index: dict[str, dict[str, Any]] = {asset["title"]: asset for asset in baseline_assets}

    if reports_dir.exists():
        for report_path in sorted(reports_dir.glob("*.pbir")):
            report_title = report_path.stem.replace("-", " ").title()
            full_title = f"Report: {report_title}"
            existing = asset_index.get(full_title)
            entry = existing or {
                "title": full_title,
                "description": "Fabric report definition available for deployment. Open workspace link to validate visuals and data bindings.",
                "kind": "report",
                "category": _category_for_stem(report_path.stem),
                "primaryTopic": None,
                "embedUrl": power_bi_group_url,
                "visualContracts": [],
            }
            entry["kind"] = "report"
            asset_index[full_title] = entry

    if dashboards_dir.exists():
        for dashboard_path in sorted(dashboards_dir.glob("*.json")):
            try:
                parsed = json.loads(dashboard_path.read_text(encoding="utf-8"))
                dashboard_title = str(parsed.get("displayName") or parsed.get("name") or dashboard_path.stem)
                primary_topic = str(parsed.get("primaryTopic") or "") or None
                visual_contracts_raw = parsed.get("visualContracts") or []
                description_text = str(parsed.get("description") or "Dashboard artifact detected. Pin report visuals into this dashboard to surface live metrics.")
            except Exception:
                dashboard_title = dashboard_path.stem.replace("-", " ").title()
                primary_topic = None
                visual_contracts_raw = []
                description_text = "Dashboard artifact detected. Pin report visuals into this dashboard to surface live metrics."

            normalized_contracts: list[dict[str, Any]] = []
            if isinstance(visual_contracts_raw, list):
                for contract in visual_contracts_raw:
                    if isinstance(contract, dict):
                        normalized_contracts.append({
                            "title": str(contract.get("title") or ""),
                            "chartType": str(contract.get("chartType") or "bar"),
                            "topic": str(contract.get("topic") or ""),
                            "x": str(contract.get("x") or ""),
                            "y": str(contract.get("y") or ""),
                            "series": [str(item) for item in contract.get("series", []) if item is not None],
                        })

            full_title = f"Dashboard: {dashboard_title}"
            existing = asset_index.get(full_title)
            entry = existing or {
                "title": full_title,
                "description": description_text,
                "kind": "dashboard",
                "category": _category_for_stem(dashboard_path.stem),
                "primaryTopic": primary_topic,
                "embedUrl": power_bi_group_url,
                "visualContracts": normalized_contracts,
            }
            entry["kind"] = "dashboard"
            entry["description"] = description_text
            if primary_topic:
                entry["primaryTopic"] = primary_topic
            if normalized_contracts:
                entry["visualContracts"] = normalized_contracts
            asset_index[full_title] = entry

    if _resolve_ontology_triples_file().exists():
        title = "Report: Ontology Explorer Demo"
        if title in asset_index:
            asset_index[title]["description"] = "Demo-focused ontology relationship report over materialized ontology_triples data in the Fabric Lakehouse."

    power_bi_assets = list(asset_index.values())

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
            {"feature": "lead_time_days", "score": 0.184},
            {"feature": "onhand_ratio", "score": 0.162},
            {"feature": "quality_risk_score", "score": 0.131},
            {"feature": "supplier_otd_rate", "score": 0.108},
            {"feature": "demand_qty_lag_7", "score": 0.092},
            {"feature": "open_po_qty", "score": 0.081},
            {"feature": "plant_capacity_util", "score": 0.063},
            {"feature": "defect_rate_30d", "score": 0.051},
            {"feature": "bom_explosion_depth", "score": 0.044},
            {"feature": "mrp_signal_strength", "score": 0.038},
            {"feature": "planner_priority", "score": 0.027},
            {"feature": "weekday_seasonality", "score": 0.019},
        ],
        "coefficientMatrix": [
            # Symmetric correlation/coefficient matrix across 6 dominant features.
            # Values are model linear-blend coefficients (signed) used for interaction strength heatmap.
            {"xFeature": "lead_time_days", "yFeature": "lead_time_days", "coefficient": 1.00},
            {"xFeature": "lead_time_days", "yFeature": "onhand_ratio", "coefficient": -0.47},
            {"xFeature": "lead_time_days", "yFeature": "quality_risk_score", "coefficient": 0.31},
            {"xFeature": "lead_time_days", "yFeature": "supplier_otd_rate", "coefficient": -0.52},
            {"xFeature": "lead_time_days", "yFeature": "open_po_qty", "coefficient": 0.18},
            {"xFeature": "lead_time_days", "yFeature": "demand_qty_lag_7", "coefficient": 0.24},
            {"xFeature": "onhand_ratio", "yFeature": "onhand_ratio", "coefficient": 1.00},
            {"xFeature": "onhand_ratio", "yFeature": "quality_risk_score", "coefficient": -0.22},
            {"xFeature": "onhand_ratio", "yFeature": "supplier_otd_rate", "coefficient": 0.39},
            {"xFeature": "onhand_ratio", "yFeature": "open_po_qty", "coefficient": -0.16},
            {"xFeature": "onhand_ratio", "yFeature": "demand_qty_lag_7", "coefficient": -0.41},
            {"xFeature": "quality_risk_score", "yFeature": "quality_risk_score", "coefficient": 1.00},
            {"xFeature": "quality_risk_score", "yFeature": "supplier_otd_rate", "coefficient": -0.35},
            {"xFeature": "quality_risk_score", "yFeature": "open_po_qty", "coefficient": 0.12},
            {"xFeature": "quality_risk_score", "yFeature": "demand_qty_lag_7", "coefficient": 0.21},
            {"xFeature": "supplier_otd_rate", "yFeature": "supplier_otd_rate", "coefficient": 1.00},
            {"xFeature": "supplier_otd_rate", "yFeature": "open_po_qty", "coefficient": 0.27},
            {"xFeature": "supplier_otd_rate", "yFeature": "demand_qty_lag_7", "coefficient": -0.18},
            {"xFeature": "open_po_qty", "yFeature": "open_po_qty", "coefficient": 1.00},
            {"xFeature": "open_po_qty", "yFeature": "demand_qty_lag_7", "coefficient": 0.33},
            {"xFeature": "demand_qty_lag_7", "yFeature": "demand_qty_lag_7", "coefficient": 1.00},
        ],
        "selectedFeatures": [
            {"name": "lead_time_days", "dataType": "numeric", "source": "ecc.marc + ecc.eord", "transformation": "max(planned_delivery_time_days, supplier_quoted_lead_time_days)", "importance": 0.184, "retained": True, "model": "forecast,risk,recommender"},
            {"name": "onhand_ratio", "dataType": "numeric", "source": "ecc.mard / cdm.rpt_ww_inventory_onhand_snapshot", "transformation": "available_qty / nullif(demand_qty, 0)", "importance": 0.162, "retained": True, "model": "forecast,risk"},
            {"name": "quality_risk_score", "dataType": "numeric", "source": "ecc.jest + ecc.b502", "transformation": "weighted_sum(defect_rate_30d, rejection_rate_30d, scrap_qty)", "importance": 0.131, "retained": True, "model": "forecast,risk"},
            {"name": "supplier_otd_rate", "dataType": "numeric", "source": "ecc.ekko + ecc.eord", "transformation": "1 - late_deliveries_90d / total_deliveries_90d", "importance": 0.108, "retained": True, "model": "forecast,risk,recommender"},
            {"name": "demand_qty_lag_7", "dataType": "numeric", "source": "ecc.zspm_shortages", "transformation": "lag(7) over (partition by part_number order by snapshot_date)", "importance": 0.092, "retained": True, "model": "forecast"},
            {"name": "open_po_qty", "dataType": "numeric", "source": "ecc.ekko + ecc.afko", "transformation": "sum(open_qty) where doc_status in ('OPEN','PARTIAL')", "importance": 0.081, "retained": True, "model": "forecast,risk"},
            {"name": "plant_capacity_util", "dataType": "numeric", "source": "ecc.aufk", "transformation": "scheduled_hours_7d / available_hours_7d", "importance": 0.063, "retained": True, "model": "forecast"},
            {"name": "defect_rate_30d", "dataType": "numeric", "source": "ecc.jest", "transformation": "rolling_mean(rejection_qty/inspection_qty, window=30d)", "importance": 0.051, "retained": True, "model": "risk"},
            {"name": "bom_explosion_depth", "dataType": "integer", "source": "ecc.afpo + ecc.marc", "transformation": "max_recursive_depth(bom_tree)", "importance": 0.044, "retained": True, "model": "recommender"},
            {"name": "mrp_signal_strength", "dataType": "numeric", "source": "ecc.afko + ecc.afpo", "transformation": "normalized(mrp_run_signal_count_7d)", "importance": 0.038, "retained": True, "model": "forecast,recommender"},
            {"name": "planner_priority", "dataType": "categorical", "source": "ecc.zspm_shortages", "transformation": "encode_ordinal(priority_band)", "importance": 0.027, "retained": True, "model": "recommender"},
            {"name": "weekday_seasonality", "dataType": "categorical", "source": "ecc.zspm_shortages", "transformation": "extract_dow(snapshot_date)", "importance": 0.019, "retained": True, "model": "forecast"},
            {"name": "supplier_region_code", "dataType": "categorical", "source": "ecc.ekko", "transformation": "one_hot(region_code)", "importance": 0.008, "retained": False, "model": "(dropped: high cardinality, low gain)"},
            {"name": "raw_unit_cost", "dataType": "numeric", "source": "ecc.mast_snap", "transformation": "raw value (no transform)", "importance": 0.004, "retained": False, "model": "(dropped: correlated with onhand_ratio)"},
        ],
        "trainingMetrics": [
            # Forecasting
            {"model": "forecast", "metric": "mae", "value": 0.074, "target": 0.1},
            {"model": "forecast", "metric": "rmse", "value": 0.093, "target": 0.12},
            {"model": "forecast", "metric": "mape", "value": 0.082, "target": 0.1},
            {"model": "forecast", "metric": "r2", "value": 0.871, "target": 0.85},
            # Risk Classification
            {"model": "risk_binary", "metric": "accuracy", "value": 0.956, "target": 0.95},
            {"model": "risk_binary", "metric": "precision", "value": 0.94, "target": 0.9},
            {"model": "risk_binary", "metric": "recall", "value": 0.917, "target": 0.88},
            {"model": "risk_binary", "metric": "f1", "value": 0.928, "target": 0.9},
            {"model": "risk_binary", "metric": "roc_auc", "value": 0.974, "target": 0.95},
            # Recommender
            {"model": "recommender_outcome", "metric": "f1", "value": 0.902, "target": 0.85},
            {"model": "recommender_outcome", "metric": "map_at_3", "value": 0.873, "target": 0.8},
            {"model": "recommender_outcome", "metric": "ndcg_at_3", "value": 0.911, "target": 0.85},
            {"model": "recommender_outcome", "metric": "hit_at_1", "value": 0.86, "target": 0.8},
        ],
        "mlPerformance": [
            {
                "problem": "forecasting",
                "title": "Forecasting (Shortage Rate)",
                "taskType": "regression",
                "primaryMetric": {"name": "MAE", "value": 0.074, "target": 0.10, "lowerIsBetter": True},
                "secondaryMetrics": [
                    {"name": "RMSE", "value": 0.093, "target": 0.12, "lowerIsBetter": True},
                    {"name": "MAPE", "value": 0.082, "target": 0.10, "lowerIsBetter": True},
                    {"name": "R2", "value": 0.871, "target": 0.85, "lowerIsBetter": False},
                ],
                "actualVsPredicted": [
                    {"x": 0.05, "y": 0.07}, {"x": 0.10, "y": 0.12}, {"x": 0.18, "y": 0.17}, {"x": 0.22, "y": 0.25},
                    {"x": 0.30, "y": 0.29}, {"x": 0.34, "y": 0.31}, {"x": 0.42, "y": 0.40}, {"x": 0.48, "y": 0.51},
                    {"x": 0.55, "y": 0.58}, {"x": 0.61, "y": 0.59}, {"x": 0.68, "y": 0.70}, {"x": 0.74, "y": 0.71},
                    {"x": 0.80, "y": 0.82}, {"x": 0.86, "y": 0.85}, {"x": 0.92, "y": 0.93},
                ],
                "residualHistogram": [
                    {"bin": "-0.20", "count": 4}, {"bin": "-0.15", "count": 11}, {"bin": "-0.10", "count": 28},
                    {"bin": "-0.05", "count": 62}, {"bin": "0.00", "count": 91}, {"bin": "0.05", "count": 67},
                    {"bin": "0.10", "count": 31}, {"bin": "0.15", "count": 12}, {"bin": "0.20", "count": 5},
                ],
            },
            {
                "problem": "risk_classification",
                "title": "Risk Classification (Binary + Severity)",
                "taskType": "classification",
                "primaryMetric": {"name": "F1", "value": 0.928, "target": 0.90, "lowerIsBetter": False},
                "secondaryMetrics": [
                    {"name": "Accuracy", "value": 0.956, "target": 0.95, "lowerIsBetter": False},
                    {"name": "Precision", "value": 0.94, "target": 0.90, "lowerIsBetter": False},
                    {"name": "Recall", "value": 0.917, "target": 0.88, "lowerIsBetter": False},
                    {"name": "ROC-AUC", "value": 0.974, "target": 0.95, "lowerIsBetter": False},
                ],
                "confusionMatrix": {
                    "labels": ["NoRisk", "Risk"],
                    "matrix": [[820, 18], [37, 425]],
                },
                "rocCurve": [
                    {"fpr": 0.00, "tpr": 0.00}, {"fpr": 0.02, "tpr": 0.31}, {"fpr": 0.04, "tpr": 0.55},
                    {"fpr": 0.06, "tpr": 0.71}, {"fpr": 0.10, "tpr": 0.84}, {"fpr": 0.15, "tpr": 0.91},
                    {"fpr": 0.22, "tpr": 0.95}, {"fpr": 0.35, "tpr": 0.98}, {"fpr": 0.55, "tpr": 0.995},
                    {"fpr": 1.00, "tpr": 1.00},
                ],
            },
            {
                "problem": "recommender",
                "title": "Recommendation (Action Path)",
                "taskType": "ranking",
                "primaryMetric": {"name": "F1 (top-1)", "value": 0.902, "target": 0.85, "lowerIsBetter": False},
                "secondaryMetrics": [
                    {"name": "MAP@3", "value": 0.873, "target": 0.80, "lowerIsBetter": False},
                    {"name": "NDCG@3", "value": 0.911, "target": 0.85, "lowerIsBetter": False},
                    {"name": "Hit@1", "value": 0.860, "target": 0.80, "lowerIsBetter": False},
                ],
                "topKAccuracy": [
                    {"k": 1, "value": 0.86}, {"k": 2, "value": 0.93}, {"k": 3, "value": 0.97}, {"k": 4, "value": 0.985}, {"k": 5, "value": 0.992},
                ],
                "pathDistribution": [
                    {"path": "Path A: Expedite Alternate Source", "share": 0.41, "approvedShare": 0.39},
                    {"path": "Path B: Materials Pull-in / Buffer Stock", "share": 0.27, "approvedShare": 0.24},
                    {"path": "Path C: PPO Re-sequence / Production Reschedule", "share": 0.19, "approvedShare": 0.21},
                    {"path": "Path D: Monitor / Demand Change", "share": 0.13, "approvedShare": 0.16},
                ],
            },
        ],
        "mlEfficiency": [
            {
                "problem": "forecasting",
                "title": "Forecasting",
                "trainingTimeSec": 142.6,
                "inferenceLatencyMsP50": 6.4,
                "inferenceLatencyMsP95": 11.8,
                "throughputPredPerSec": 1820,
                "modelSizeMb": 4.1,
                "lastTrainedUtc": "2026-05-12T03:30:00Z",
                "samplesTrain": 41000,
                "samplesValidation": 8800,
            },
            {
                "problem": "risk_classification",
                "title": "Risk Classification",
                "trainingTimeSec": 78.4,
                "inferenceLatencyMsP50": 3.1,
                "inferenceLatencyMsP95": 5.9,
                "throughputPredPerSec": 3650,
                "modelSizeMb": 2.7,
                "lastTrainedUtc": "2026-05-12T03:34:00Z",
                "samplesTrain": 41000,
                "samplesValidation": 8800,
            },
            {
                "problem": "recommender",
                "title": "Recommendation",
                "trainingTimeSec": 91.2,
                "inferenceLatencyMsP50": 4.8,
                "inferenceLatencyMsP95": 9.2,
                "throughputPredPerSec": 2310,
                "modelSizeMb": 3.4,
                "lastTrainedUtc": "2026-05-12T03:37:00Z",
                "samplesTrain": 41000,
                "samplesValidation": 8800,
            },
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
        # ----------------------------------------------------------------------
        # Operations Cockpit topics — business-facing real-time monitoring view.
        # ----------------------------------------------------------------------
        "shortageKpi": [
            {"id": "open_shortages", "label": "Open Shortages", "value": 318, "unit": "parts", "delta": -12, "deltaUnit": "vs last week", "trend": "down", "polarity": "good", "target": 250, "format": "integer"},
            {"id": "at_risk_24h", "label": "At-Risk in 24h", "value": 47, "unit": "parts", "delta": +6, "deltaUnit": "vs last week", "trend": "up", "polarity": "bad", "target": 30, "format": "integer"},
            {"id": "mttr_hours", "label": "Mean Time to Resolve", "value": 18.4, "unit": "hours", "delta": -2.1, "deltaUnit": "vs last week", "trend": "down", "polarity": "good", "target": 16, "format": "decimal"},
            {"id": "supplier_otd", "label": "Supplier OTD", "value": 0.934, "unit": "rate", "delta": +0.012, "deltaUnit": "vs last week", "trend": "up", "polarity": "good", "target": 0.95, "format": "percent"},
            {"id": "approval_rate", "label": "AI Recommendation Approval", "value": 0.812, "unit": "rate", "delta": +0.027, "deltaUnit": "vs last week", "trend": "up", "polarity": "good", "target": 0.80, "format": "percent"},
            {"id": "actions_queue", "label": "Actions Awaiting Approval", "value": 26, "unit": "actions", "delta": -4, "deltaUnit": "vs yesterday", "trend": "down", "polarity": "good", "target": 20, "format": "integer"},
            {"id": "ai_value_capture_usd", "label": "AI Value Captured (MTD)", "value": 1240000, "unit": "USD", "delta": +185000, "deltaUnit": "vs prior month", "trend": "up", "polarity": "good", "target": 1000000, "format": "currency"},
            {"id": "line_down_avoidance", "label": "Line-Down Events Avoided", "value": 11, "unit": "events", "delta": +3, "deltaUnit": "vs last week", "trend": "up", "polarity": "good", "target": 8, "format": "integer"},
        ],
        "shortageSeverity": [
            {"severity": "Critical", "count": 22, "color": "#b6322e", "slaHours": 4},
            {"severity": "High", "count": 58, "color": "#d97328", "slaHours": 12},
            {"severity": "Medium", "count": 134, "color": "#d6a824", "slaHours": 48},
            {"severity": "Low", "count": 104, "color": "#179a8c", "slaHours": 120},
        ],
        "shortagesByPlant": [
            {"plant": "Plant 1010 — Dresden", "open": 64, "atRisk": 11, "resolved7d": 38},
            {"plant": "Plant 1020 — Munich", "open": 47, "atRisk": 7, "resolved7d": 41},
            {"plant": "Plant 2010 — Austin TX", "open": 58, "atRisk": 9, "resolved7d": 33},
            {"plant": "Plant 2020 — Atlanta GA", "open": 41, "atRisk": 6, "resolved7d": 29},
            {"plant": "Plant 3010 — Singapore", "open": 52, "atRisk": 8, "resolved7d": 25},
            {"plant": "Plant 3020 — Shanghai", "open": 36, "atRisk": 4, "resolved7d": 22},
            {"plant": "Plant 4010 — Guadalajara", "open": 20, "atRisk": 2, "resolved7d": 14},
        ],
        "shortageTrend": [
            {"period": "W-13", "openShortages": 412, "atRisk": 72, "resolved": 31, "forecast": 405},
            {"period": "W-12", "openShortages": 398, "atRisk": 68, "resolved": 41, "forecast": 392},
            {"period": "W-11", "openShortages": 386, "atRisk": 61, "resolved": 35, "forecast": 380},
            {"period": "W-10", "openShortages": 371, "atRisk": 58, "resolved": 44, "forecast": 369},
            {"period": "W-9", "openShortages": 364, "atRisk": 55, "resolved": 38, "forecast": 360},
            {"period": "W-8", "openShortages": 355, "atRisk": 51, "resolved": 42, "forecast": 351},
            {"period": "W-7", "openShortages": 349, "atRisk": 49, "resolved": 40, "forecast": 344},
            {"period": "W-6", "openShortages": 341, "atRisk": 46, "resolved": 47, "forecast": 338},
            {"period": "W-5", "openShortages": 335, "atRisk": 44, "resolved": 43, "forecast": 332},
            {"period": "W-4", "openShortages": 332, "atRisk": 48, "resolved": 39, "forecast": 327},
            {"period": "W-3", "openShortages": 326, "atRisk": 45, "resolved": 50, "forecast": 322},
            {"period": "W-2", "openShortages": 322, "atRisk": 43, "resolved": 48, "forecast": 318},
            {"period": "W-1", "openShortages": 320, "atRisk": 41, "resolved": 51, "forecast": 315},
            {"period": "W0",  "openShortages": 318, "atRisk": 47, "resolved": 52, "forecast": 312},
        ],
        "topAtRiskParts": [
            {"partNumber": "WAFR-018", "description": "Wafer fab control board", "plant": "Plant 1010", "supplier": "Acme Microsystems", "risk": 0.92, "forecastRate": 0.88, "leadTimeDays": 21, "onHandDays": 2, "recommendedPath": "Path A: Expedite Alternate Source", "impactUsd": 285000},
            {"partNumber": "VALV-204", "description": "High-purity gas valve", "plant": "Plant 2010", "supplier": "Northwind Fluidics", "risk": 0.87, "forecastRate": 0.82, "leadTimeDays": 18, "onHandDays": 3, "recommendedPath": "Path B: Materials Pull-in / Buffer Stock", "impactUsd": 162000},
            {"partNumber": "CAPA-330", "description": "Tantalum capacitor 330uF", "plant": "Plant 3010", "supplier": "Lumen Components", "risk": 0.83, "forecastRate": 0.79, "leadTimeDays": 14, "onHandDays": 4, "recommendedPath": "Path A: Expedite Alternate Source", "impactUsd": 98000},
            {"partNumber": "PUMP-077", "description": "Vacuum pump assembly", "plant": "Plant 1020", "supplier": "Helix Process", "risk": 0.81, "forecastRate": 0.76, "leadTimeDays": 28, "onHandDays": 5, "recommendedPath": "Path C: PPO Re-sequence / Production Reschedule", "impactUsd": 220000},
            {"partNumber": "SENS-512", "description": "Pressure sensor module", "plant": "Plant 2020", "supplier": "Helix Process", "risk": 0.77, "forecastRate": 0.71, "leadTimeDays": 12, "onHandDays": 6, "recommendedPath": "Path A: Expedite Alternate Source", "impactUsd": 74000},
            {"partNumber": "OPTC-090", "description": "Optical alignment lens", "plant": "Plant 3020", "supplier": "Photonix", "risk": 0.74, "forecastRate": 0.69, "leadTimeDays": 35, "onHandDays": 7, "recommendedPath": "Path D: Monitor / Demand Change", "impactUsd": 145000},
            {"partNumber": "PCBA-441", "description": "Controller PCBA", "plant": "Plant 1010", "supplier": "Acme Microsystems", "risk": 0.71, "forecastRate": 0.66, "leadTimeDays": 16, "onHandDays": 8, "recommendedPath": "Path B: Materials Pull-in / Buffer Stock", "impactUsd": 56000},
            {"partNumber": "MOTR-119", "description": "Servo motor 24V", "plant": "Plant 4010", "supplier": "Northwind Fluidics", "risk": 0.69, "forecastRate": 0.64, "leadTimeDays": 22, "onHandDays": 9, "recommendedPath": "Path A: Expedite Alternate Source", "impactUsd": 41000},
            {"partNumber": "FILT-203", "description": "HEPA filter cartridge", "plant": "Plant 2010", "supplier": "Lumen Components", "risk": 0.66, "forecastRate": 0.62, "leadTimeDays": 10, "onHandDays": 10, "recommendedPath": "Path C: PPO Re-sequence / Production Reschedule", "impactUsd": 28000},
            {"partNumber": "GASK-018", "description": "Process chamber gasket", "plant": "Plant 1020", "supplier": "Helix Process", "risk": 0.63, "forecastRate": 0.59, "leadTimeDays": 8, "onHandDays": 12, "recommendedPath": "Path B: Materials Pull-in / Buffer Stock", "impactUsd": 22000},
        ],
        "supplierHealth": [
            {"supplier": "Acme Microsystems", "otd": 0.962, "qualityScore": 0.94, "openShortages": 52, "leadTimeDays": 18, "riskBand": "watch"},
            {"supplier": "Northwind Fluidics", "otd": 0.918, "qualityScore": 0.90, "openShortages": 48, "leadTimeDays": 22, "riskBand": "watch"},
            {"supplier": "Lumen Components", "otd": 0.973, "qualityScore": 0.96, "openShortages": 31, "leadTimeDays": 12, "riskBand": "healthy"},
            {"supplier": "Helix Process", "otd": 0.881, "qualityScore": 0.85, "openShortages": 67, "leadTimeDays": 26, "riskBand": "critical"},
            {"supplier": "Photonix", "otd": 0.905, "qualityScore": 0.88, "openShortages": 24, "leadTimeDays": 31, "riskBand": "watch"},
            {"supplier": "Stellar Precision", "otd": 0.988, "qualityScore": 0.97, "openShortages": 9,  "leadTimeDays": 9,  "riskBand": "healthy"},
            {"supplier": "Vertex Polymers", "otd": 0.947, "qualityScore": 0.92, "openShortages": 18, "leadTimeDays": 14, "riskBand": "healthy"},
            {"supplier": "Atlas Metalworks", "otd": 0.929, "qualityScore": 0.89, "openShortages": 27, "leadTimeDays": 19, "riskBand": "watch"},
        ],
        "actionMixQueue": [
            {"path": "Path A — Expedite PO", "queued": 11, "approved7d": 38, "rejected7d": 4, "successRate": 0.86, "avgCycleHours": 6.4},
            {"path": "Path B — Substitute material", "queued": 7,  "approved7d": 22, "rejected7d": 6, "successRate": 0.74, "avgCycleHours": 11.2},
            {"path": "Path C — Re-plan window", "queued": 5,  "approved7d": 19, "rejected7d": 3, "successRate": 0.81, "avgCycleHours": 18.6},
            {"path": "Path D — Escalate planner", "queued": 3,  "approved7d": 12, "rejected7d": 5, "successRate": 0.62, "avgCycleHours": 24.8},
        ],
        "pipelineHealth": [
            # IT-facing operational telemetry rows for the dataflow + agent layer.
            {"stage": "OneLake ingestion (ECC)", "slaPct": 99.4, "lastRunUtc": "2026-05-17T02:15:00Z", "status": "healthy",  "latencyMin": 14, "freshnessMin": 38},
            {"stage": "OneLake ingestion (MDM)", "slaPct": 99.8, "lastRunUtc": "2026-05-17T02:32:00Z", "status": "healthy",  "latencyMin": 9,  "freshnessMin": 22},
            {"stage": "Feature engineering",     "slaPct": 98.7, "lastRunUtc": "2026-05-17T03:01:00Z", "status": "healthy",  "latencyMin": 24, "freshnessMin": 65},
            {"stage": "Forecast model scoring",  "slaPct": 99.1, "lastRunUtc": "2026-05-17T03:15:00Z", "status": "healthy",  "latencyMin": 7,  "freshnessMin": 81},
            {"stage": "Risk classifier scoring", "slaPct": 99.5, "lastRunUtc": "2026-05-17T03:17:00Z", "status": "healthy",  "latencyMin": 5,  "freshnessMin": 79},
            {"stage": "Recommender scoring",     "slaPct": 97.4, "lastRunUtc": "2026-05-17T03:22:00Z", "status": "degraded", "latencyMin": 11, "freshnessMin": 74},
            {"stage": "Foundry agent routing",   "slaPct": 99.9, "lastRunUtc": "2026-05-17T03:31:00Z", "status": "healthy",  "latencyMin": 1,  "freshnessMin": 65},
            {"stage": "Power BI semantic refresh","slaPct": 98.2, "lastRunUtc": "2026-05-17T03:45:00Z", "status": "healthy", "latencyMin": 6, "freshnessMin": 51},
        ],
        "powerBiAssets": power_bi_assets,
    }

    return fallback.get(topic, [])


@app.get("/onelake/tables", response_model=list[OneLakeTableSummary])
def list_onelake_tables(_user: AuthUser = Depends(get_current_user)) -> list[OneLakeTableSummary]:
    summaries: list[OneLakeTableSummary] = []
    table_files = _get_table_files()
    if table_files:
        for table_file in table_files:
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
                    tableCategory=_table_category(table_name),
                    sourceDomain=_table_source_domain(table_name),
                    dataSource=_table_data_source(table_name),
                )
            )
        return summaries

    updated_at = _utc_now_iso()
    for table_name in _fallback_table_names():
        rows = _fallback_rows_for_table(table_name) or []
        summaries.append(
            OneLakeTableSummary(
                tableName=table_name,
                fileName=f"{table_name}.csv",
                description="Fallback sample dataset returned because OneLake object files are currently unavailable.",
                rowCount=len(rows),
                columns=list(rows[0].keys()) if rows else [],
                updatedAtUtc=updated_at,
                tableCategory=_table_category(table_name),
                sourceDomain=_table_source_domain(table_name),
                dataSource=_table_data_source(table_name),
            )
        )
    return summaries


@app.get("/onelake/tables/{table_name}/rows", response_model=OneLakeTableRowsResponse)
def get_onelake_table_rows(
    table_name: str,
    page: int = 1,
    pageSize: int = 25,
    _user: AuthUser = Depends(get_current_user),
) -> OneLakeTableRowsResponse:
    safe_page = max(1, page)
    safe_page_size = min(200, max(5, pageSize))
    rows: list[dict[str, str]]
    columns: list[str]
    resolved_table_name: str
    try:
        table_path = _resolve_table_file(table_name)
        columns, rows = _read_csv_rows(table_path)
        resolved_table_name = _table_name_for_path(table_path)
    except HTTPException:
        fallback_rows = _fallback_rows_for_table(table_name)
        if fallback_rows is None:
            raise
        rows = fallback_rows
        columns = list(rows[0].keys()) if rows else []
        resolved_table_name = table_name.strip().lower()

    total_rows = len(rows)
    total_pages = max(1, (total_rows + safe_page_size - 1) // safe_page_size)
    if safe_page > total_pages:
        safe_page = total_pages

    start_index = (safe_page - 1) * safe_page_size
    end_index = start_index + safe_page_size
    page_rows = rows[start_index:end_index]

    return OneLakeTableRowsResponse(
        tableName=resolved_table_name,
        page=safe_page,
        pageSize=safe_page_size,
        totalRows=total_rows,
        totalPages=total_pages,
        columns=columns,
        rows=page_rows,
    )


@app.get("/onelake/tables/{table_name}/download")
def download_onelake_table(
    table_name: str,
    _user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    table_path = _resolve_table_file(table_name)
    return FileResponse(path=table_path, media_type="text/csv", filename=table_path.name)


@app.post("/onelake/tables/{table_name}/import")
async def import_onelake_table_csv(
    table_name: str,
    file: UploadFile = File(...),
    mode: str = Form("append"),
    _user: AuthUser = Depends(get_current_user),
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
    _user: AuthUser = Depends(get_current_user),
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
def search_ontology_triples(
    q: str,
    limit: int = 100,
    _user: AuthUser = Depends(get_current_user),
) -> OntologySearchResponse:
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
def query_lakehouse_topic(
    topic: str,
    partNumber: str | None = None,
    _user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    if not topic.strip():
        raise HTTPException(status_code=400, detail="Query parameter 'topic' is required.")
    return _lakehouse_topic_payload(topic=topic.strip(), part_number=partNumber.strip() if partNumber else None)


@app.post("/agents/chat", response_model=PromptResponse)
def execute_prompt(
    payload: PromptRequest,
    _user: AuthUser = Depends(get_current_user),
) -> PromptResponse:
    session_id = payload.sessionId or str(uuid4())
    trace_id = str(uuid4())

    project_endpoint = payload.projectEndpoint or os.getenv("FOUNDRY_PROJECT_ENDPOINT", "")
    inference_endpoint = os.getenv("FOUNDRY_INFERENCE_ENDPOINT", "")
    model_deployment = payload.modelDeployment or os.getenv("FOUNDRY_MODEL_DEPLOYMENT", "")
    auth_mode = payload.authMode or "managed-identity"
    tool = (payload.tool or "chat-assistant").strip().lower() or "chat-assistant"
    system_prompt = _resolve_system_prompt(tool)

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
            tool=tool,
        )

    try:
        runtime_payload = _invoke_foundry_chat(
            project_endpoint=project_endpoint,
            model_deployment=model_deployment,
            prompt=payload.prompt,
            auth_mode=auth_mode,
            inference_endpoint=inference_endpoint,
            system_prompt=system_prompt,
        )
        response_text = _extract_chat_response(runtime_payload)
    except Exception as exc:
        response_text = (
            "Foundry runtime invocation failed. Verify private endpoint reachability, managed identity role assignment, "
            "and deployment/model configuration. If private endpoint routing is not available from the API host, "
            "configure FOUNDRY_INFERENCE_ENDPOINT to a reachable inference base URL. "
            f"Details: {exc}"
        )

    return PromptResponse(
        response=response_text,
        sessionId=session_id,
        traceId=trace_id,
        timestamp=_utc_now_iso(),
        tool=tool,
    )


@app.post("/agents/feedback")
def submit_agent_feedback(
    payload: AgentFeedbackEntry,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, str]:
    rating = payload.rating.strip().lower()
    if rating not in {"up", "down"}:
        raise HTTPException(status_code=400, detail="rating must be 'up' or 'down'.")

    entries = _get_agent_feedback_entries()
    feedback_id = str(uuid4())
    submitted_by = user.email or user.name or "anonymous"
    row = {
        "feedbackId": feedback_id,
        "rating": rating,
        "prompt": payload.prompt,
        "response": payload.response,
        "tool": (payload.tool or "chat-assistant").strip().lower() or "chat-assistant",
        "sessionId": payload.sessionId or "",
        "traceId": payload.traceId or "",
        "comments": payload.comments or "",
        "surface": (payload.surface or "").strip().lower(),
        "submittedBy": submitted_by,
        "submittedAtUtc": _utc_now_iso(),
    }
    entries.insert(0, row)
    # Cap the local store at 2000 entries — feedback is mirrored downstream.
    if len(entries) > 2000:
        entries = entries[:2000]
    _safe_write_json(AGENT_FEEDBACK_STORE, entries)
    return {"status": "accepted", "feedbackId": feedback_id}


@app.get("/agents/feedback")
def list_agent_feedback(
    tool: str | None = None,
    rating: str | None = None,
    _user: AuthUser = Depends(get_current_user),
) -> list[dict[str, Any]]:
    entries = _get_agent_feedback_entries()
    if tool:
        target_tool = tool.strip().lower()
        entries = [e for e in entries if str(e.get("tool", "")).strip().lower() == target_tool]
    if rating:
        target_rating = rating.strip().lower()
        entries = [e for e in entries if str(e.get("rating", "")).strip().lower() == target_rating]
    return entries[:200]


@app.get("/agents/status", response_model=AgentConnectivityStatus)
def get_agent_status(_admin: AuthUser = Depends(require_admin)) -> AgentConnectivityStatus:
    endpoint = str(os.getenv("FOUNDRY_PROJECT_ENDPOINT", "")).strip()
    model_deployment = str(os.getenv("FOUNDRY_MODEL_DEPLOYMENT", "")).strip()
    auth_mode_raw = str(os.getenv("FOUNDRY_AUTH_MODE", "managed-identity")).strip().lower()
    auth_mode = auth_mode_raw or "managed-identity"

    model_configured = bool(model_deployment)
    auth_mode_valid = auth_mode in {"managed-identity", "api-key"}
    auth_credential_configured = False
    issues: list[str] = []

    if auth_mode == "managed-identity":
        try:
            token = _fetch_managed_identity_token()
            auth_credential_configured = bool(token)
        except Exception as exc:
            issues.append(f"Managed identity token fetch failed: {exc}")
    elif auth_mode == "api-key":
        auth_credential_configured = bool(str(os.getenv("AZURE_FOUNDRY_API_KEY", "")).strip())
        if not auth_credential_configured:
            issues.append("AZURE_FOUNDRY_API_KEY is not configured")
    else:
        issues.append("Unsupported auth mode. Use managed-identity or api-key")

    reachable, status_code, reachability_error = _probe_foundry_endpoint(endpoint)
    if not endpoint:
        issues.append("FOUNDRY_PROJECT_ENDPOINT is not configured")
    elif not reachable and reachability_error:
        issues.append(f"Foundry endpoint unreachable: {reachability_error}")

    if not model_configured:
        issues.append("FOUNDRY_MODEL_DEPLOYMENT is not configured")

    return AgentConnectivityStatus(
        checkedAtUtc=_utc_now_iso(),
        foundryProjectEndpoint=endpoint,
        modelDeployment=model_deployment,
        authMode=auth_mode,
        foundryReachable=reachable,
        endpointStatusCode=status_code,
        modelDeploymentConfigured=model_configured,
        authModeValid=auth_mode_valid,
        authCredentialConfigured=auth_credential_configured,
        issues=issues,
    )
