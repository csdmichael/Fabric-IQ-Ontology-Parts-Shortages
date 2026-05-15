from __future__ import annotations

import json
import os
from pathlib import Path

RUNTIME_CONFIG_PATH = Path("fabric/config/runtime.config.json")
UI_CONFIG_PATH = Path("src/assets/config/app-config.json")


def read_json(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def ensure_object(payload: dict, key: str, label: str) -> dict:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"{label}.{key} is missing or invalid")
    return value


def main() -> None:
    runtime = read_json(RUNTIME_CONFIG_PATH)
    ui = read_json(UI_CONFIG_PATH)

    runtime_workspace = ensure_object(runtime, "workspace", "runtime")
    runtime_azure = ensure_object(runtime, "azure", "runtime")
    runtime_network = ensure_object(runtime, "network", "runtime")
    runtime_training = ensure_object(runtime, "training", "runtime")

    ui_azure = ensure_object(ui, "azure", "ui")
    ui_fabric = ensure_object(ui, "fabric", "ui")
    ui_network = ensure_object(ui, "network", "ui")
    ui_ai_agent = ensure_object(ui, "aiAgent", "ui")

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

    fabric_api_endpoint = os.getenv("FABRIC_API_ENDPOINT", "").strip()
    if fabric_api_endpoint:
        ui_ai_agent["endpoint"] = fabric_api_endpoint

    with UI_CONFIG_PATH.open("w", encoding="utf-8") as handle:
        json.dump(ui, handle, indent=2)
        handle.write("\n")

    print("Synchronized UI config from Fabric runtime config.")
    print(f"Runtime config: {RUNTIME_CONFIG_PATH}")
    print(f"UI config: {UI_CONFIG_PATH}")
    if fabric_api_endpoint:
        print("Applied FABRIC_API_ENDPOINT from environment.")


if __name__ == "__main__":
    main()
