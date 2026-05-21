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
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from auth import AuthUser, get_current_user, router as auth_router
from users_api import require_admin, router as users_router
from users_store import maybe_seed_on_startup
from onelake_sql import OneLakeUnavailable
import onelake_queries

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
FEEDBACK_STORE = ROOT / "api" / "data" / "feedback-store.json"
AGENT_FEEDBACK_STORE = ROOT / "api" / "data" / "agent-feedback-store.json"
ONELAKE_DESCRIPTIONS_CONFIG = ROOT / "fabric" / "config" / "onelake-table-descriptions.json"
AZURE_CONFIG_PATH = ROOT / "api" / "config" / "azure.config.json"


def _load_azure_config() -> dict[str, Any]:
    """Load non-secret Azure resource coordinates (UI URL, foundry endpoint, etc.).

    Component-owned at api/config/azure.config.json. Returns {} when the file is
    missing so callers can fall back to environment variables.
    """
    if not AZURE_CONFIG_PATH.exists():
        return {}
    try:
        with AZURE_CONFIG_PATH.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

ONTOLOGY_SPEC_DIR_CANDIDATES: tuple[Path, ...] = (
    ROOT / "fabric" / "ontology" / "entities",
)

ONTOLOGY_NAME = "on_part_shortages"


def _resolve_ontology_spec_dir() -> Path | None:
    for candidate in ONTOLOGY_SPEC_DIR_CANDIDATES:
        if candidate.exists() and candidate.is_dir():
            return candidate
    return None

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

FALLBACK_ONTOLOGY_ROWS: list[dict[str, str]] = [
    {
        "triple_id": "triple-fallback-001",
        "subject": "entity:ShortageEvent",
        "predicate": "fiq:boundTo",
        "object": "lakehouseTable:zspm_shortages",
        "object_type": "iri",
        "ontology_name": ONTOLOGY_NAME,
    },
    {
        "triple_id": "triple-fallback-002",
        "subject": "entity:ShortageEvent",
        "predicate": "fiq:forMaterial",
        "object": "entity:MaterialPlant",
        "object_type": "iri",
        "ontology_name": ONTOLOGY_NAME,
    },
    {
        "triple_id": "triple-fallback-003",
        "subject": "entity:ShortageEvent",
        "predicate": "fiq:fromSupplier",
        "object": "entity:Supplier",
        "object_type": "iri",
        "ontology_name": ONTOLOGY_NAME,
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
    """Acquire a managed identity access token.

    Azure App Service Linux containers expose managed identity via the
    ``IDENTITY_ENDPOINT`` / ``IDENTITY_HEADER`` env vars (NOT the IMDS endpoint at
    169.254.169.254 which only works on Azure VMs / VMSS). Hitting IMDS from App
    Service surfaces as ``[Errno 111] Connection refused``. We therefore prefer
    ``azure-identity``\\'s :class:`DefaultAzureCredential` which transparently
    chooses the right provider (App Service identity, IMDS, env vars, az CLI,
    VS Code) and falls back to a raw IMDS call only if azure-identity is not
    importable for some reason.
    """

    scope = resource.rstrip("/") + "/.default"

    try:
        from azure.identity import DefaultAzureCredential

        credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        token = credential.get_token(scope)
        access_token = str(token.token).strip()
        if access_token:
            return access_token
        raise RuntimeError("azure-identity returned an empty access_token")
    except ImportError:
        pass  # Fall through to IMDS attempt.

    identity_endpoint = os.getenv("IDENTITY_ENDPOINT", "").strip()
    identity_header = os.getenv("IDENTITY_HEADER", "").strip()
    if identity_endpoint and identity_header:
        # App Service / Container Apps managed-identity REST contract.
        query = urlencode({"api-version": "2019-08-01", "resource": resource})
        url = f"{identity_endpoint}?{query}"
        req = Request(url, headers={"X-IDENTITY-HEADER": identity_header})
        with urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        access_token = str(data.get("access_token", "")).strip()
        if not access_token:
            raise RuntimeError("IDENTITY_ENDPOINT did not return access_token")
        return access_token

    # Final fallback: Azure VM / VMSS IMDS. Will fail with Errno 111 on App Service.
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


def _audiences_for_base(base: str) -> list[str]:
    """Return the access-token audiences to try for a given Foundry base URL.

    - AI Foundry Project data-plane (`*.services.ai.azure.com/api/projects/*`)
      primarily requires the `https://ai.azure.com/` audience. The legacy
      `https://cognitiveservices.azure.com/` audience is kept as a fallback
      because some account configurations still honor it.
    - Azure OpenAI / Foundry Models inference (`*.openai.azure.com` and
      `*.cognitiveservices.azure.com`) uses the cognitive-services audience.
    """
    lowered = base.lower()
    if "/api/projects/" in lowered or ".services.ai.azure.com" in lowered:
        return ["https://ai.azure.com/", "https://cognitiveservices.azure.com/"]
    return ["https://cognitiveservices.azure.com/", "https://ai.azure.com/"]


def _read_http_error_body(exc: HTTPError) -> str:
    try:
        raw = exc.read() or b""
        text = raw.decode("utf-8", errors="replace").strip()
        return text[:500]
    except Exception:  # noqa: BLE001
        return ""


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

    normalized_auth_mode = auth_mode.strip().lower().replace("_", "-")
    use_managed_identity = normalized_auth_mode == "managed-identity"
    api_key_value = ""
    if not use_managed_identity:
        api_key_value = str(os.getenv("AZURE_FOUNDRY_API_KEY", "")).strip()
        if not api_key_value:
            raise RuntimeError("AZURE_FOUNDRY_API_KEY is required when authMode is not managed-identity")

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
    last_error_detail: str = ""

    # Cache MI tokens per audience so we don't re-acquire across path retries.
    token_cache: dict[str, str] = {}

    def _auth_header_for(audience: str) -> dict[str, str]:
        if not use_managed_identity:
            return {"api-key": api_key_value}
        token = token_cache.get(audience)
        if not token:
            token = _fetch_managed_identity_token(resource=audience)
            token_cache[audience] = token
        return {"Authorization": f"Bearer {token}"}

    for base in base_endpoints:
        endpoint_paths = list(paths_to_try)
        if "/api/projects/" not in base:
            endpoint_paths.extend(
                [
                    f"/openai/deployments/{model_deployment}/chat/completions?api-version=2024-10-21",
                    f"/openai/deployments/{model_deployment}/chat/completions?api-version=2024-05-01-preview",
                ]
            )
        audiences = _audiences_for_base(base) if use_managed_identity else ["api-key"]
        for suffix in endpoint_paths:
            url = f"{base}{suffix}"
            payload_bytes = json.dumps(request_body).encode("utf-8")
            for audience in audiences:
                try:
                    headers = _auth_header_for(audience)
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    last_error_detail = f"token acquisition failed for audience {audience}: {exc}"
                    continue
                req = Request(
                    url,
                    data=payload_bytes,
                    headers={
                        "Content-Type": "application/json",
                        **headers,
                    },
                    method="POST",
                )
                try:
                    with urlopen(req, timeout=20) as response:
                        return json.loads(response.read().decode("utf-8"))
                except HTTPError as exc:
                    body = _read_http_error_body(exc)
                    last_error = exc
                    last_error_detail = f"HTTP {exc.code} {exc.reason} at {url} (audience={audience}): {body}"
                    # Only loop to the next audience on auth-related failures.
                    if exc.code not in (401, 403):
                        break
                except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                    last_error = exc
                    last_error_detail = f"{type(exc).__name__} at {url}: {exc}"
                    break

    if last_error_detail:
        raise RuntimeError(f"Foundry invocation failed: {last_error_detail}")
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
        "tables (ecc.zspm_shortages, ecc.marc, ecc.ekko, ecc.mbew, ecc.mdkp, ecc.mdtb, "
        "ecc.resb, ecc.vbap, ecc.zmmforecast, ecc.zsupp_code_mstr, ecc.zpp_lpr_mch_head, "
        "ecc.zpp_lpr_mch_item, ecc.zpp_lpr_mch_detl, ecc.zpp_lpr_pom, ecc.zpp_lpr_product, "
        "eng.zt_iplm_problem_report, eng.zt_iplm_part_pr, mdm.supplier, quality.rpt_nci_legacy, "
        "scm.rpt_purchase_orders). When the question implies a SQL pattern, also produce a short, "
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
    ]
    azure_cfg = _load_azure_config()
    ui_cfg = azure_cfg.get("ui") if isinstance(azure_cfg.get("ui"), dict) else {}
    for origin in ui_cfg.get("corsOrigins", []) or []:
        if isinstance(origin, str) and origin and origin not in defaults:
            defaults.append(origin)
    public_url = ui_cfg.get("publicUrl")
    if isinstance(public_url, str) and public_url and public_url not in defaults:
        defaults.append(public_url)
    if configured and configured not in defaults:
        defaults.append(configured)
    return defaults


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


def _derive_ontology_triples_from_spec() -> list[dict[str, str]]:
    """Project the curated entity/relationship JSON spec into RDF-style triples.

    Each entity binds to a real OneLake table; each property maps to a real column;
    each relationship is a verifiable join. The projection is deterministic and
    matches what `python scripts/build_ontology_artifacts.py` writes to disk.
    """
    spec_dir = _resolve_ontology_spec_dir()
    if spec_dir is None:
        return []

    rows: list[dict[str, str]] = []
    counter = [0]

    def _emit(subject: str, predicate: str, obj: str, object_type: str) -> None:
        counter[0] += 1
        rows.append(
            {
                "triple_id": f"triple-{counter[0]:05d}",
                "subject": subject,
                "predicate": predicate,
                "object": obj,
                "object_type": object_type,
                "ontology_name": ONTOLOGY_NAME,
            }
        )

    entity_dir = spec_dir / "entities"
    relationship_dir = spec_dir / "relationships"

    if entity_dir.is_dir():
        for entity_file in sorted(entity_dir.glob("*.json")):
            try:
                payload = json.loads(entity_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            name = str(payload.get("name", "")).strip()
            if not name:
                continue
            subject = f"entity:{name}"
            _emit(subject, "rdf:type", "fiq:Entity", "iri")
            binding = payload.get("dataBinding") or {}
            source_table = str(binding.get("sourceTableName", "")).strip()
            if source_table:
                _emit(subject, "fiq:boundTo", f"lakehouseTable:{source_table}", "iri")
            display = str(payload.get("displayNameProperty", "")).strip()
            if display:
                _emit(subject, "fiq:displayProperty", display, "literal")
            for prop in payload.get("properties", []) or []:
                if not isinstance(prop, dict):
                    continue
                prop_name = str(prop.get("name", "")).strip()
                if not prop_name:
                    continue
                _emit(subject, "fiq:hasProperty", f"property:{name}.{prop_name}", "iri")
                value_type = str(prop.get("valueType", "")).strip()
                if value_type:
                    _emit(f"property:{name}.{prop_name}", "fiq:valueType", value_type, "literal")

    if relationship_dir.is_dir():
        for rel_file in sorted(relationship_dir.glob("*.json")):
            try:
                payload = json.loads(rel_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            name = str(payload.get("name", "")).strip()
            source = (payload.get("source") or {}).get("entity")
            target = (payload.get("target") or {}).get("entity")
            if not (name and source and target):
                continue
            subject = f"entity:{source}"
            _emit(subject, f"fiq:{name}", f"entity:{target}", "iri")

    return rows


def _read_ontology_triples() -> tuple[list[str], list[dict[str, str]]]:
    columns = ["triple_id", "subject", "predicate", "object", "object_type", "ontology_name"]
    rows = _derive_ontology_triples_from_spec()
    if rows:
        return columns, rows
    if FALLBACK_ONTOLOGY_ROWS:
        return columns, FALLBACK_ONTOLOGY_ROWS
    raise HTTPException(
        status_code=404,
        detail=(
            "Ontology spec was not found. "
            "Run `python scripts/build_ontology_artifacts.py` to regenerate fabric/ontology/entities/."
        ),
    )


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
    "mlout.pred_shortage_risk",
    "mlout.pred_action_recommendation",
    "mlout.pred_demand_forecast",
    "mlout.pred_shortage_insights",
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
    try:
        return onelake_queries.get_shortage_signals(limit=500)
    except OneLakeUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"OneLake SQL endpoint unavailable: {exc}") from exc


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
    feedback_entries = _get_feedback_entries()

    # Topics backed by live Fabric OneLake SQL — always query the lakehouse so
    # the UI reflects the real customer dataset and never the stale CSV mocks.
    sql_topics = {
        "shortageKpi": lambda: onelake_queries.get_shortage_kpis(),
        "shortageSeverity": lambda: onelake_queries.get_shortage_severity(),
        "shortagesByPlant": lambda: onelake_queries.get_shortages_by_plant(),
        "shortageTrend": lambda: onelake_queries.get_shortage_trend(),
        "topAtRiskParts": lambda: onelake_queries.get_top_at_risk_parts(limit=20),
        "shortagesBySeverity": lambda: onelake_queries.get_shortages_by_severity(limit=500),
        "supplierHealth": lambda: onelake_queries.get_supplier_health(),
        "pipelineHealth": lambda: onelake_queries.get_pipeline_health(),
        "actionMixQueue": lambda: onelake_queries.get_action_mix_queue(),
        "predictionsInsights": lambda: onelake_queries.get_predictions_insights(
            part_number=part_number, limit=100
        ),
        "mlPerformance": lambda: onelake_queries.get_ml_performance(),
    }
    if topic in sql_topics:
        try:
            return sql_topics[topic]()
        except OneLakeUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail=f"OneLake SQL endpoint unavailable while resolving topic '{topic}': {exc}",
            ) from exc

    if topic == "recentFeedback":
        if part_number:
            lower = part_number.lower()
            filtered = [f for f in feedback_entries if str(f.get("partNumber", "")).lower() == lower]
            return filtered[:50]
        return feedback_entries[:50]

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
            {"name": "lead_time_days", "dataType": "numeric", "source": "ecc.marc + scm.rpt_purchase_orders", "transformation": "estimate lead time from requirement and open PO cadence", "importance": 0.184, "retained": True, "model": "forecast,risk,recommender"},
            {"name": "onhand_ratio", "dataType": "numeric", "source": "ecc.mbew + ecc.zspm_shortages", "transformation": "available valuation stock proxy / shortage demand proxy", "importance": 0.162, "retained": True, "model": "forecast,risk"},
            {"name": "quality_risk_score", "dataType": "numeric", "source": "quality.rpt_nci_legacy", "transformation": "weighted_sum(open_incidents, closure_lag)", "importance": 0.131, "retained": True, "model": "forecast,risk"},
            {"name": "supplier_otd_rate", "dataType": "numeric", "source": "ecc.ekko + scm.rpt_purchase_orders", "transformation": "1 - late_deliveries_90d / total_deliveries_90d", "importance": 0.108, "retained": True, "model": "forecast,risk,recommender"},
            {"name": "demand_qty_lag_7", "dataType": "numeric", "source": "ecc.zspm_shortages", "transformation": "lag(7) over (partition by part_number order by snapshot_date)", "importance": 0.092, "retained": True, "model": "forecast"},
            {"name": "open_po_qty", "dataType": "numeric", "source": "scm.rpt_purchase_orders", "transformation": "sum(open_qty) where loekz not closed", "importance": 0.081, "retained": True, "model": "forecast,risk"},
            {"name": "plant_capacity_util", "dataType": "numeric", "source": "ecc.marc + ecc.mdtb", "transformation": "planned_requirements_7d / safety_stock_proxy", "importance": 0.063, "retained": True, "model": "forecast"},
            {"name": "defect_rate_30d", "dataType": "numeric", "source": "quality.rpt_nci_legacy", "transformation": "rolling_mean(open_incidents, window=30d)", "importance": 0.051, "retained": True, "model": "risk"},
            {"name": "bom_explosion_depth", "dataType": "integer", "source": "ecc.zpp_lpr_mch_item + ecc.zpp_lpr_mch_detl", "transformation": "max depth inferred from parentknum chain", "importance": 0.044, "retained": True, "model": "recommender"},
            {"name": "mrp_signal_strength", "dataType": "numeric", "source": "ecc.mdkp + ecc.mdtb", "transformation": "normalized(mrp_signal_count_7d)", "importance": 0.038, "retained": True, "model": "forecast,recommender"},
            {"name": "planner_priority", "dataType": "categorical", "source": "ecc.zspm_shortages", "transformation": "encode_ordinal(priority_band)", "importance": 0.027, "retained": True, "model": "recommender"},
            {"name": "weekday_seasonality", "dataType": "categorical", "source": "ecc.zspm_shortages", "transformation": "extract_dow(snapshot_date)", "importance": 0.019, "retained": True, "model": "forecast"},
            {"name": "supplier_region_code", "dataType": "categorical", "source": "ecc.ekko", "transformation": "one_hot(region_code)", "importance": 0.008, "retained": False, "model": "(dropped: high cardinality, low gain)"},
            {"name": "raw_unit_cost", "dataType": "numeric", "source": "ecc.mbew", "transformation": "raw value (no transform)", "importance": 0.004, "retained": False, "model": "(dropped: correlated with onhand_ratio)"},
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
        # Operations Cockpit + AI Action Queue topics — shortageKpi,
        # shortageSeverity, shortagesByPlant, shortageTrend, topAtRiskParts,
        # supplierHealth, pipelineHealth, actionMixQueue, predictionsInsights
        # and mlPerformance are all served from live OneLake SQL above via
        # `sql_topics`. They are intentionally absent from this fallback dict
        # so a lakehouse outage surfaces HTTP 503 instead of stale CSV-era
        # sample data.
        # ----------------------------------------------------------------------
        "powerBiAssets": power_bi_assets,
    }

    return fallback.get(topic, [])


@app.get("/onelake/tables", response_model=list[OneLakeTableSummary])
def list_onelake_tables(_user: AuthUser = Depends(get_current_user)) -> list[OneLakeTableSummary]:
    """List every table that lives in the Fabric Lakehouse SQL endpoint.

    The lakehouse is queried directly; there is no local CSV fallback. The
    UI-facing logical name (`ecc.zspm_shortages`, `mdm.supplier`, ...) is
    derived from the catalog mapping while the row count and columns come
    straight from `INFORMATION_SCHEMA`.
    """
    try:
        summaries_raw = onelake_queries.list_known_tables()
    except OneLakeUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"OneLake SQL endpoint unavailable: {exc}") from exc

    catalog = _load_onelake_table_catalog()
    seen: set[str] = set()
    summaries: list[OneLakeTableSummary] = []
    updated_at = _utc_now_iso()

    for entry in summaries_raw:
        physical_name = str(entry.get("physicalName", "")).strip().lower()
        if not physical_name:
            continue
        logical_name = str(entry.get("logicalName", physical_name)).strip().lower()
        seen.add(logical_name)
        summaries.append(
            OneLakeTableSummary(
                tableName=logical_name,
                fileName=f"{physical_name}.delta",
                description=_table_description(logical_name),
                rowCount=int(entry.get("rowCount", 0) or 0),
                columns=list(entry.get("columns", []) or []),
                updatedAtUtc=updated_at,
                tableCategory=_table_category(logical_name),
                sourceDomain=_table_source_domain(logical_name),
                dataSource=_table_data_source(logical_name),
            )
        )

    # Surface catalog entries that don't (yet) exist physically — most
    # commonly the ML output tables before the notebooks have written to them.
    # They're shown with rowCount=0 so the UI can render the placeholder card.
    for catalog_name in sorted(catalog.keys()):
        normalized = catalog_name.strip().lower()
        if normalized in seen:
            continue
        summaries.append(
            OneLakeTableSummary(
                tableName=normalized,
                fileName=f"{normalized.split('.', 1)[-1]}.delta",
                description=_table_description(normalized),
                rowCount=0,
                columns=[],
                updatedAtUtc=updated_at,
                tableCategory=_table_category(normalized),
                sourceDomain=_table_source_domain(normalized),
                dataSource=_table_data_source(normalized),
            )
        )

    summaries.sort(key=lambda s: s.tableName)
    return summaries


@app.get("/onelake/tables/{table_name}/rows", response_model=OneLakeTableRowsResponse)
def get_onelake_table_rows(
    table_name: str,
    page: int = 1,
    pageSize: int = 25,
    _user: AuthUser = Depends(get_current_user),
) -> OneLakeTableRowsResponse:
    try:
        result = onelake_queries.read_table_rows(table_name, page=page, page_size=pageSize)
    except OneLakeUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"OneLake SQL endpoint unavailable: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return OneLakeTableRowsResponse(
        tableName=str(result.get("tableName") or table_name).lower(),
        page=int(result.get("page", page)),
        pageSize=int(result.get("pageSize", pageSize)),
        totalRows=int(result.get("totalRows", 0)),
        totalPages=int(result.get("totalPages", 1)),
        columns=list(result.get("columns", [])),
        rows=list(result.get("rows", [])),
    )


@app.get("/onelake/tables/{table_name}/download")
def download_onelake_table(
    table_name: str,
    _user: AuthUser = Depends(get_current_user),
) -> StreamingResponse:
    try:
        physical_name, columns, rows = onelake_queries.stream_table_rows(table_name)
    except OneLakeUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"OneLake SQL endpoint unavailable: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    def _generator() -> Any:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns)
        writer.writeheader()
        yield buffer.getvalue()
        for row in rows:
            buffer.seek(0)
            buffer.truncate()
            writer.writerow({c: ("" if row.get(c) is None else str(row.get(c))) for c in columns})
            yield buffer.getvalue()

    headers = {"Content-Disposition": f'attachment; filename="{physical_name}.csv"'}
    return StreamingResponse(_generator(), media_type="text/csv", headers=headers)


@app.post("/onelake/tables/{table_name}/import")
async def import_onelake_table_csv(
    table_name: str,
    file: UploadFile = File(...),
    mode: str = Form("append"),
    _user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Write paths are intentionally disabled in this fail-fast OneLake build.

    The lakehouse is the single source of truth and must be written via the
    Fabric notebooks / data pipelines so the change is captured by lineage and
    governance. Inline UI uploads would bypass that.
    """
    _ = (file, mode, table_name)
    raise HTTPException(
        status_code=501,
        detail=(
            "Inline CSV import is disabled. Load data into the OneLake lakehouse via "
            "fabric/notebooks or fabric/deploy/populate-demo-lakehouse-tables.ps1 so "
            "OneLake remains the single source of truth."
        ),
    )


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
