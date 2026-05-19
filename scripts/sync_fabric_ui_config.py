from __future__ import annotations

import json
import os
from pathlib import Path

RUNTIME_CONFIG_PATH = Path("fabric/config/runtime.config.json")
UI_CONFIG_PATH = Path("src/assets/config/app-config.json")
UI_PROFILE_DIR = Path("src/assets/config/profiles")
AUTH_DOMAIN_CONFIG_PATH = Path("configs/auth-domain.json")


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
    endpoints = ensure_object(integrations, "endpoints", "ui.integrations")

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
        ui_ai_agent["endpoint"] = api_base
        endpoints["shortageSignals"] = f"{api_base}/shortages/signals"
        endpoints["shortageFeedback"] = f"{api_base}/shortages/feedback"
        endpoints["dataAgentPrompts"] = f"{api_base}/data-agents/prompts"
        endpoints["chatAssistant"] = f"{api_base}/agents/chat"
        endpoints["lakehouseQuery"] = f"{api_base}/lakehouse/query"

    if auth_overrides:
        auth_block = ui_payload.setdefault("auth", {})
        for key, value in auth_overrides.items():
            if value is None or value == "":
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
        "tenantId": os.getenv("AUTH_ENTRA_TENANT_ID", "").strip(),
        "uiClientId": os.getenv("AUTH_ENTRA_UI_CLIENT_ID", "").strip(),
        "apiClientId": os.getenv("AUTH_ENTRA_API_CLIENT_ID", "").strip(),
        "apiAppIdUri": os.getenv("AUTH_ENTRA_API_APP_ID_URI", "").strip(),
    }
    tenant_id = auth_overrides["tenantId"]
    if tenant_id:
        auth_overrides["authority"] = f"https://login.microsoftonline.com/{tenant_id}"
    scope_env = os.getenv("AUTH_ENTRA_API_SCOPE", "").strip()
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
