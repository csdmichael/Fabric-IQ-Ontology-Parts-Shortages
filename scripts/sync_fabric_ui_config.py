from __future__ import annotations

import json
import os
from pathlib import Path

RUNTIME_CONFIG_PATH = Path("fabric/config/runtime.config.json")
UI_CONFIG_PATH = Path("configs/app-config.json")
UI_PROFILE_DIR = Path("configs/profiles")
AUTH_DOMAIN_CONFIG_PATH = Path("configs/auth-domain.json")

# Values commonly used as placeholders in CI secrets or .env templates. When
# any of these slip through into AUTH_ENTRA_* secrets they would otherwise be
# baked into the deployed app-config.json and produce broken authority URLs
# like https://login.microsoftonline.com/-  →  AADSTS900023 at sign-in.
_AUTH_PLACEHOLDER_VALUES = {
    "",
    "-",
    "--",
    "<tenant-id>",
    "<tenantid>",
    "<your-tenant-id>",
    "placeholder",
    "todo",
    "tbd",
    "changeme",
    "null",
    "none",
}


def _clean_auth_env(name: str) -> str:
    """Read an auth-related env var, treating common placeholders as empty.

    Returning "" lets downstream code preserve the value already baked into the
    static config files instead of overwriting it with an invalid placeholder.
    """
    raw = os.getenv(name, "").strip()
    if raw.lower() in _AUTH_PLACEHOLDER_VALUES:
        return ""
    return raw


def read_json(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")
    # Use utf-8-sig to transparently strip a UTF-8 BOM if present (e.g. files
    # produced/edited on Windows by PowerShell's Out-File / Set-Content).
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def ensure_object(payload: dict, key: str, label: str) -> dict:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"{label}.{key} is missing or invalid")
    return value


def _trim_trailing_slash(value: str) -> str:
    return value[:-1] if value.endswith("/") else value


def apply_runtime_to_ui_payload(
    ui_payload: dict,
    runtime_payload: dict,
    fabric_api_endpoint: str,
    ui_public_base_url: str,
    auth_overrides: dict | None = None,
) -> dict:
    runtime_workspace = ensure_object(runtime_payload, "workspace", "runtime")
    runtime_azure = ensure_object(runtime_payload, "azure", "runtime")
    runtime_network = ensure_object(runtime_payload, "network", "runtime")
    runtime_training = ensure_object(runtime_payload, "training", "runtime")

    ui_azure = ensure_object(ui_payload, "azure", "ui")
    ui_fabric = ensure_object(ui_payload, "fabric", "ui")
    ui_network = ensure_object(ui_payload, "network", "ui")
    ui_ai_agent = ensure_object(ui_payload, "aiAgent", "ui")
    integrations = ensure_object(ui_payload, "integrations", "ui")
    # Validate structure exists — endpoints are managed statically in the
    # config JSON files (see note below where they used to be rewritten).
    ensure_object(integrations, "endpoints", "ui.integrations")

    ui_azure["subscriptionId"] = runtime_azure.get("subscriptionId", ui_azure.get("subscriptionId"))
    ui_azure["resourceGroup"] = runtime_azure.get("resourceGroup", ui_azure.get("resourceGroup"))
    ui_azure["location"] = runtime_azure.get("location", ui_azure.get("location"))

    ui_fabric["workspaceId"] = runtime_workspace.get("fabricWorkspaceId", ui_fabric.get("workspaceId"))
    ui_fabric["lakehouseName"] = runtime_workspace.get("lakehouse", ui_fabric.get("lakehouseName"))
    ui_fabric["warehouseName"] = runtime_workspace.get("warehouse", ui_fabric.get("warehouseName"))

    ui_ai_agent["confidenceTarget"] = runtime_training.get("targetValue", ui_ai_agent.get("confidenceTarget"))

    private_vnet_name = runtime_network.get("privateVnet")
    if isinstance(private_vnet_name, str) and private_vnet_name:
        ui_network["privateVnetName"] = private_vnet_name

    if ui_public_base_url:
        ui_network["uiPublicBaseUrl"] = ui_public_base_url

    if fabric_api_endpoint:
        api_base = _trim_trailing_slash(fabric_api_endpoint)
        # `ai_agent.endpoint` is consumed by the UI for display + as a fallback
        # for the user-management service, so keep it as the public API origin.
        ui_ai_agent["endpoint"] = api_base
        # NOTE: `integrations.endpoints.*` are intentionally NOT rewritten to
        # the absolute API origin. The deployed SPA uses same-origin relative
        # paths like "/api/lakehouse/query" so that:
        #   1. requests flow through the Express /api/* reverse proxy (which
        #      adds the App Service VNet-integration hop to the private API), and
        #   2. the Angular auth interceptor recognizes them as API requests
        #      (it matches urls starting with `auth.apiBaseUrl` or "/") and
        #      attaches the Bearer token. Absolute https://...api.../... URLs
        #      were skipped by the interceptor, causing 401s on every page
        #      that hit /lakehouse/query, /shortages/signals, etc.
        # The local profile (profiles/local.app-config.json) keeps its
        # localhost endpoints — it doesn't run the Express proxy.

    if auth_overrides:
        auth_block = ui_payload.setdefault("auth", {})
        for key, value in auth_overrides.items():
            if value is None:
                continue
            if isinstance(value, str):
                cleaned = value.strip()
                if not cleaned or cleaned.lower() in _AUTH_PLACEHOLDER_VALUES:
                    continue
                auth_block[key] = cleaned
                continue
            if isinstance(value, list) and not value:
                continue
            auth_block[key] = value
        if fabric_api_endpoint and not auth_block.get("apiBaseUrl"):
            auth_block["apiBaseUrl"] = _trim_trailing_slash(fabric_api_endpoint)

    return ui_payload


def write_json(path: Path, payload: dict) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def load_internal_domains_override() -> list[str]:
    if not AUTH_DOMAIN_CONFIG_PATH.exists():
        return []
    payload = read_json(AUTH_DOMAIN_CONFIG_PATH)
    domains = payload.get("internalDomains") if isinstance(payload, dict) else None
    if not isinstance(domains, list):
        return []
    return [str(item).strip() for item in domains if str(item).strip()]


def main() -> None:
    runtime = read_json(RUNTIME_CONFIG_PATH)
    ui = read_json(UI_CONFIG_PATH)
    fabric_api_endpoint = os.getenv("FABRIC_API_ENDPOINT", "").strip()
    ui_public_base_url = os.getenv("FABRIC_UI_BASE_URL", "").strip()

    auth_overrides = {
        "tenantId": _clean_auth_env("AUTH_ENTRA_TENANT_ID"),
        "uiClientId": _clean_auth_env("AUTH_ENTRA_UI_CLIENT_ID"),
        "apiClientId": _clean_auth_env("AUTH_ENTRA_API_CLIENT_ID"),
        "apiAppIdUri": _clean_auth_env("AUTH_ENTRA_API_APP_ID_URI"),
    }
    tenant_id = auth_overrides["tenantId"]
    if tenant_id:
        auth_overrides["authority"] = f"https://login.microsoftonline.com/{tenant_id}"
    scope_env = _clean_auth_env("AUTH_ENTRA_API_SCOPE")
    if not scope_env and auth_overrides["apiAppIdUri"]:
        scope_env = f"{auth_overrides['apiAppIdUri']}/access_as_user"
    if scope_env:
        auth_overrides["scopes"] = [scope_env]
    domains = load_internal_domains_override()
    if domains:
        auth_overrides["internalDomains"] = domains

    synced_ui = apply_runtime_to_ui_payload(
        ui_payload=ui,
        runtime_payload=runtime,
        fabric_api_endpoint=fabric_api_endpoint,
        ui_public_base_url=ui_public_base_url,
        auth_overrides=auth_overrides,
    )
    write_json(UI_CONFIG_PATH, synced_ui)

    profile_updates = 0
    if UI_PROFILE_DIR.exists():
        for profile_path in sorted(UI_PROFILE_DIR.glob("*.json")):
            profile_payload = read_json(profile_path)
            synced_profile = apply_runtime_to_ui_payload(
                ui_payload=profile_payload,
                runtime_payload=runtime,
                fabric_api_endpoint=fabric_api_endpoint,
                ui_public_base_url=ui_public_base_url,
                auth_overrides=auth_overrides,
            )
            write_json(profile_path, synced_profile)
            profile_updates += 1

    print("Synchronized UI config from Fabric runtime config.")
    print(f"Runtime config: {RUNTIME_CONFIG_PATH}")
    print(f"UI config: {UI_CONFIG_PATH}")
    if profile_updates:
        print(f"Updated UI profile files: {profile_updates}")
    if fabric_api_endpoint:
        print("Applied FABRIC_API_ENDPOINT from environment.")
    if ui_public_base_url:
        print("Applied FABRIC_UI_BASE_URL from environment.")
    if auth_overrides.get("uiClientId"):
        print("Applied AUTH_ENTRA_UI_CLIENT_ID from environment.")
    if auth_overrides.get("apiClientId"):
        print("Applied AUTH_ENTRA_API_CLIENT_ID from environment.")
    if domains:
        print(f"Applied internal auth domains from {AUTH_DOMAIN_CONFIG_PATH}.")


if __name__ == "__main__":
    main()
