# Tenant Migration Runbook — LamResearch

Move Fabric IQ deployment from the original Azure/Fabric tenant to the LamResearch tenant. **No code changes** — config + identity + resource provisioning only.

> **Discovery completed 2026-05-21** via Azure CLI + Fabric REST against tenant `3cc95026-9374-4a2c-9a4c-c587d557fef5` as `admin@MngEnvMCAP313542.onmicrosoft.com`. All values below are verified live unless marked TBD.

## 1. Verified target coordinates

| Field | Value | Notes |
|---|---|---|
| Azure tenant ID | `3cc95026-9374-4a2c-9a4c-c587d557fef5` | verified |
| Azure subscription ID | `54426691-02e5-474a-8a6e-4a7ec8d8919e` | verified |
| Resource group `rg-lamresearch` | **`eastus`** (NOT eastus2) | exists, **empty** |
| Resource group for Foundry | **`rg-aifoundry-genai-dev`** | host of `lamresearch-agents-resource` |
| Foundry region | `eastus2` | account+project both eastus2 |
| Fabric workspace `LamResearch` | `a319ea19-8093-406f-a13b-9ea1f9e9f12b` | verified |
| Fabric capacity | `cfd80758-0b2c-40a9-9d22-9dd89b40fdda` (West US 3) | **⚠ INACTIVE — must be resumed** |
| OneLake DFS endpoint | `https://westus3-onelake.dfs.fabric.microsoft.com` | West US 3 region |
| Power BI workspace URL | `https://app.powerbi.com/groups/a319ea19-8093-406f-a13b-9ea1f9e9f12b` | |
| Foundry account | `lamresearch-agents-resource` | in `rg-aifoundry-genai-dev` / eastus2 |
| Foundry project | `lamresearch-agents` (default) | endpoint verified |
| Foundry project endpoint | `https://lamresearch-agents-resource.services.ai.azure.com/api/projects/lamresearch-agents` | |
| Foundry project MI principalId | `2c0fc535-68e4-41e0-8321-2448e8d0fa4e` | system-assigned |
| Foundry model deployments | **none** | `project-genai-dev` does **not** exist — must deploy a model |
| Cosmos DB | **none in scope** | must create |
| Web Apps `lamresearch-parts-intelligence-*` | **none** | must create |
| UAMIs | none in scope | must create for OIDC |
| Networking | Public endpoints only | |
| Data seeding | Demo data via workflow 08 | |

## 1a. Existing Fabric items in workspace `LamResearch`

Fabric REST `GET /workspaces/{id}/items` returned items that overlap with what this repo deploys. **You must decide: reuse-in-place vs deploy under repo-default names** (see step 1b).

| Existing item | Type | ID | Repo default | Recommendation |
|---|---|---|---|---|
| `Lam_Lakehouse` | Lakehouse | `0744c8ba-623e-4103-8085-616894ad4d50` | `lh_part_shortages` | **Reuse** (data plane) |
| `Lam_Parts_SemanticModel` | SemanticModel | `7b245795-604c-4648-9ada-534d35fe26dd` | `sm_part_shortages` | **Reuse** |
| `Parts_Ontology` | Ontology | `a1099d38-07d1-40dd-b683-54ecd10e9e53` | `on_part_shortages` | **Reuse** (or have workflow 03 overwrite definition with this repo's TTL) |
| `Parts_Ontology_lh_…` | Lakehouse | `c5cee310-6e49-45a4-b020-54169ae18826` | — | Ontology runtime LH (auto-created by ontology item) |
| `Parts_Ontology_graph_…` | GraphModel | `63a42bf1-43c6-49d1-8ad3-4c133184b344` | — | Ontology graph (auto) |
| `OperationsAgent_1`, `OperationsAgent_2` | OperationsAgent | … | — | Pre-existing — leave alone unless used by Foundry agent layer |
| `sample_lakehouse`, `sample_warehouse` | sample | … | — | Ignore |
| — | Warehouse | — | `wh_part_shortages` | **No existing target** — workflow 03 will create |

## 1b. Decisions required before applying config

| # | Decision | Default if you don't pick |
|---|---|---|
| D1 | **Resume Fabric capacity** `cfd80758-0b2c-40a9-9d22-9dd89b40fdda` (West US 3). Without this, every Fabric REST call returns `CapacityNotActive` and no workflow will succeed. | **Required** |
| D2 | App Service region. `rg-lamresearch` is in **eastus** but your earlier answer said eastus2. I will use eastus (RG region) unless you say otherwise. | `eastus` |
| D3 | Reuse existing `Lam_Lakehouse` / `Lam_Parts_SemanticModel` / `Parts_Ontology` (set IDs in `deployment.target.json`) **OR** create new items with repo-default names alongside? | **Reuse** (cleaner; less duplication) |
| D4 | Warehouse `wh_part_shortages` — workflow 03 will create new (no existing target). | Create new |
| D5 | Foundry model deployment — none exist on `lamresearch-agents-resource`. Deploy `gpt-4o` / `gpt-4.1` / other? Deployment name will go into `modelDeployment` config field. | Deploy `gpt-4o` as deployment name `gpt-4o` |
| D6 | Cosmos DB — create `lamresearch-pi-cosmos` in `rg-lamresearch / eastus`? | Yes |
| D7 | Entra app registrations — net-new in this tenant via `bootstrap_entra_auth.ps1`? | Yes (net-new) |
| D8 | GitHub repo for OIDC federation — same repo (`Fabric-IQ-Ontology-Parts-Shortages`) on a new branch, or different repo? | Same repo, new branch `onboarding/lamresearch` |

---

## 2. Pre-deployment provisioning in the new tenant (manual)

### 2.1 Resume Fabric capacity (REQUIRED FIRST)
```powershell
az resource invoke-action `
  --ids /subscriptions/54426691-02e5-474a-8a6e-4a7ec8d8919e/resourceGroups/<capacity-rg>/providers/Microsoft.Fabric/capacities/<capacity-name> `
  --action resume --api-version 2023-11-01
```
Locate the capacity with `az fabric capacity list`. Capacity GUID is `cfd80758-0b2c-40a9-9d22-9dd89b40fdda` and lives in West US 3.

### 2.2 Tenant admin settings (Power BI admin portal)
- **Allow service principals to use Fabric APIs** → Enabled for a security group that will include the GitHub OIDC SP.
- **Allow service principals to use Power BI APIs** → Enabled for the same group.
- **Users can create Fabric items** → Enabled for the same group.

### 2.3 Cosmos DB (user directory)
```powershell
az cosmosdb create --name lamresearch-pi-cosmos --resource-group rg-lamresearch `
  --locations regionName=eastus --default-consistency-level Session
az cosmosdb sql database create --account-name lamresearch-pi-cosmos `
  --resource-group rg-lamresearch --name fabriciq
```

### 2.4 Deploy a Foundry model
```powershell
az cognitiveservices account deployment create `
  --name lamresearch-agents-resource --resource-group rg-aifoundry-genai-dev `
  --deployment-name gpt-4o --model-name gpt-4o --model-version 2024-11-20 `
  --model-format OpenAI --sku-name GlobalStandard --sku-capacity 50
```
Use the **deployment-name** you choose as the `modelDeployment` value in step 4.

### 2.5 Entra app registrations
Run [scripts/bootstrap_entra_auth.ps1](../../scripts/bootstrap_entra_auth.ps1) under a tenant admin to create:
- Internal SSO app (Entra ID auth for IT/Admin users)
- API app exposing scopes consumed by UI
Persist returned `clientId` / `tenantId` for [api/config/auth.config.json](../../api/config/auth.config.json).

---

## 3. Bootstrap GitHub OIDC + RBAC

Run [scripts/bootstrap_github_secrets_and_rbac.ps1](../../scripts/bootstrap_github_secrets_and_rbac.ps1) **after** `deployments/config/azure.config.json` has been updated (step 4). It will:
- Create UAMI `msi-fdryvnetgwapi-eastus` (rename if desired) + federated credential for this repo/branch
- Add the GitHub OIDC SP as **Admin** to the Fabric workspace `LamResearch`
- Assign Foundry runtime roles (`Cognitive Services User`, `Azure AI Developer`) to the SP
- Push GitHub secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `FABRIC_WORKSPACE_ID`, `FOUNDRY_PROJECT_ENDPOINT`

```powershell
pwsh scripts/bootstrap_github_secrets_and_rbac.ps1 `
  -ResourceGroup rg-lamresearch `
  -UiWebAppName lamresearch-parts-intelligence-ui `
  -ApiWebAppName lamresearch-parts-intelligence-api `
  -UiPublicUrl https://lamresearch-parts-intelligence-ui.azurewebsites.net `
  -ApiBaseUrl  https://lamresearch-parts-intelligence-api.azurewebsites.net `
  -FoundryAccountName lamresearch-agents-resource `
  -FoundryProjectName lamresearch-agents `
  -FabricWorkspaceId <GUID-from-step-2.2> `
  -WhatIf   # remove -WhatIf for real run
```

---

## 4. Config change-set (apply on a new branch `onboarding/lamresearch`)

Values marked **REUSE** point at existing items in the `LamResearch` workspace.

### 4.1 [deployments/config/azure.config.json](../../deployments/config/azure.config.json)
```diff
- "subscriptionId": "86b37969-9445-49cf-b03f-d8866235171c",
- "tenantId": "b158173c-91f6-4f99-b5e9-aa9bcb463863",
- "resourceGroup": "ai-myaacoub",
- "location": "eastus",
+ "subscriptionId": "54426691-02e5-474a-8a6e-4a7ec8d8919e",
+ "tenantId": "3cc95026-9374-4a2c-9a4c-c587d557fef5",
+ "resourceGroup": "rg-lamresearch",
+ "location": "eastus",  // RG is eastus, not eastus2
  "apps": {
    "ui": {
-     "name": "fabriciq-shortages-ui-b3",
-     "publicUrl": "https://fabriciq-shortages-ui-b3.azurewebsites.net",
-     "scmHost": "fabriciq-shortages-ui-b3.scm.azurewebsites.net"
+     "name": "lamresearch-parts-intelligence-ui",
+     "publicUrl": "https://lamresearch-parts-intelligence-ui.azurewebsites.net",
+     "scmHost": "lamresearch-parts-intelligence-ui.scm.azurewebsites.net"
    },
    "api": {
-     "name": "fabriciq-shortages-api-b3",
-     "publicUrl": "https://fabriciq-shortages-api-b3.azurewebsites.net",
-     "privateUrl": "https://fabriciq-shortages-api-b3.privatelink.azurewebsites.net",
-     "scmHost": "fabriciq-shortages-api-b3.scm.azurewebsites.net"
+     "name": "lamresearch-parts-intelligence-api",
+     "publicUrl": "https://lamresearch-parts-intelligence-api.azurewebsites.net",
+     "privateUrl": null,
+     "scmHost": "lamresearch-parts-intelligence-api.scm.azurewebsites.net"
    }
  },
  "fabric": {
-   "workspaceId": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
+   "workspaceId": "a319ea19-8093-406f-a13b-9ea1f9e9f12b"
  },
  "foundry": {
-   "accountName": "002-ai-poc-private",
-   "projectName": "proj-default",
-   "projectEndpoint": "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default",
-   "modelDeployment": "gpt-4.1"
+   "accountName": "lamresearch-agents-resource",
+   "accountResourceGroup": "rg-aifoundry-genai-dev",  // foundry lives in a different RG
+   "projectName": "lamresearch-agents",
+   "projectEndpoint": "https://lamresearch-agents-resource.services.ai.azure.com/api/projects/lamresearch-agents",
+   "modelDeployment": "<deployment-name-from-step-2.4>"  // e.g. "gpt-4o"
  },
  "managedIdentity": {
-   "appServicePrincipalId": "0cebfed9-2875-4177-a06e-76038688076f"
+   "appServicePrincipalId": "<UAMI-principalId-from-step-3>"
  }
```

### 4.2 [deployments/config/deployment.target.json](../../deployments/config/deployment.target.json)

**REUSE strategy** (recommended) — map config to the existing `Lam_*` items:
```diff
- "powerBiUrl": "https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/list?ctid=b158173c-91f6-4f99-b5e9-aa9bcb463863&experience=power-bi",
- "workspaceId": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
- "tenantId": "b158173c-91f6-4f99-b5e9-aa9bcb463863",
- "subscriptionId": "86b37969-9445-49cf-b03f-d8866235171c",
+ "powerBiUrl": "https://app.powerbi.com/groups/a319ea19-8093-406f-a13b-9ea1f9e9f12b/list?ctid=3cc95026-9374-4a2c-9a4c-c587d557fef5&experience=power-bi",
+ "workspaceId": "a319ea19-8093-406f-a13b-9ea1f9e9f12b",
+ "tenantId": "3cc95026-9374-4a2c-9a4c-c587d557fef5",
+ "subscriptionId": "54426691-02e5-474a-8a6e-4a7ec8d8919e",
  "deploymentMode": "create-or-update",
  "fabricItems": {
-   "lakehouse": "lh_part_shortages",
-   "lakehouseId": "e37a4a36-465c-46ee-ac08-ede02adcaab3",
-   "lakehouseSqlEndpoint": "hqlvrmpwsgmu7npjvkn4wrrymm-...datawarehouse.fabric.microsoft.com",
+   "lakehouse": "Lam_Lakehouse",
+   "lakehouseId": "0744c8ba-623e-4103-8085-616894ad4d50",
+   "lakehouseSqlEndpoint": "<fetch via Fabric REST after capacity resumed>",
    "warehouse": "wh_part_shortages",
-   "warehouseId": "4ed01805-71a4-4ca6-8aaf-4af7518db6c6",
+   "warehouseId": "<populated after workflow 03 first run — no existing target>",
-   "semanticModel": "sm_part_shortages",
-   "semanticModelId": "96cabc5e-0c2a-453d-9ded-b2ec5046ee63"
+   "semanticModel": "Lam_Parts_SemanticModel",
+   "semanticModelId": "7b245795-604c-4648-9ada-534d35fe26dd",
+   "ontology": "Parts_Ontology",
+   "ontologyId": "a1099d38-07d1-40dd-b683-54ecd10e9e53"
  }
```
> The repo's source-of-truth ontology is under [fabric/ontology/](../../fabric/ontology). Workflow 03 will **overwrite** the existing `Parts_Ontology` item's definition with the repo's TTL. If that is not desired, decide D3 differently (deploy a second ontology item under repo-default name).

### 4.3 [fabric/config/runtime.config.json](../../fabric/config/runtime.config.json)
```diff
  "workspace": {
-   "fabricWorkspaceId": "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
-   "lakehouse": "lh_part_shortages",
-   "warehouse": "wh_part_shortages",
-   "semanticModel": "sm_part_shortages",
+   "fabricWorkspaceId": "a319ea19-8093-406f-a13b-9ea1f9e9f12b",
+   "lakehouse": "Lam_Lakehouse",
+   "warehouse": "wh_part_shortages",
+   "semanticModel": "Lam_Parts_SemanticModel",
    ...
  },
  "azure": {
-   "subscriptionId": "86b37969-9445-49cf-b03f-d8866235171c",
-   "resourceGroup": "ai-myaacoub",
-   "location": "eastus"
+   "subscriptionId": "54426691-02e5-474a-8a6e-4a7ec8d8919e",
+   "resourceGroup": "rg-lamresearch",
+   "location": "eastus"
  },
  "network": {
-   "privateVnet": "vnet-fabric-data-plane",
-   "privateEndpointStrategy": "reuse-existing",
+   "privateVnet": null,
+   "privateEndpointStrategy": "none",
    "privateDnsZones": [],
    "allowPublicUi": true
  },
  "foundry": {
-   "projectEndpoint": "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default",
-   "modelDeployment": "gpt-4.1",
+   "projectEndpoint": "https://lamresearch-agents-resource.services.ai.azure.com/api/projects/lamresearch-agents",
+   "modelDeployment": "<from step 2.4>",
    "authentication": "managed-identity",
-   "privateEndpointRequired": true,
-   "publicNetworkAccessEnabled": false,
-   "privateEndpointResourceId": "/subscriptions/.../pe-foundry-project"
+   "privateEndpointRequired": false,
+   "publicNetworkAccessEnabled": true,
+   "privateEndpointResourceId": null
  }
```

### 4.4 [api/config/azure.config.json](../../api/config/azure.config.json)
Mirror the tenant/subscription/RG/Foundry/Cosmos values. Update Cosmos endpoint to `https://lamresearch-pi-cosmos.documents.azure.com:443/`.

### 4.5 [src/config/app-config.json](../../src/config/app-config.json) + profiles
```diff
- "endpoints.apiBaseUrl": "https://fabriciq-shortages-api-b3.azurewebsites.net"
- "endpoints.uiBaseUrl":  "https://fabriciq-shortages-ui-b3.azurewebsites.net"
+ "endpoints.apiBaseUrl": "https://lamresearch-parts-intelligence-api.azurewebsites.net"
+ "endpoints.uiBaseUrl":  "https://lamresearch-parts-intelligence-ui.azurewebsites.net"

- "aiAgent.foundryProjectEndpoint": "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default"
+ "aiAgent.foundryProjectEndpoint": "https://lamresearch-agents-resource.services.ai.azure.com/api/projects/lamresearch-agents"

- "aiAgent.privateEndpointRequired": true
- "aiAgent.publicNetworkAccessEnabled": false
+ "aiAgent.privateEndpointRequired": false
+ "aiAgent.publicNetworkAccessEnabled": true

- "aiAgent.fabricDataAgentDeepLink": "https://app.powerbi.com/groups/2b2c447d-.../aiskills/2ec6cb5e-.../..."
+ "aiAgent.fabricDataAgentDeepLink": "<rebuild after Fabric Data Agent is created in LamResearch workspace>"
```
Apply the same `apiBaseUrl`/`uiBaseUrl` swap in [src/config/profiles/dev.app-config.json](../../src/config/profiles/dev.app-config.json) and [src/config/profiles/prod.app-config.json](../../src/config/profiles/prod.app-config.json).

### 4.6 [api/config/auth.config.json](../../api/config/auth.config.json)
Replace internal Entra `tenantId` + `clientId` with values from the new app registration in step 2.5.

### 4.7 Run sync helper
After saving the above, run:
```powershell
python scripts/sync_fabric_ui_config.py
```
This propagates `fabric/config/runtime.config.json` values into the UI config catalogs to keep them consistent.

---

## 5. Workflow execution order

| # | Workflow | Inputs | Purpose |
|---|---|---|---|
| 0 | `00-contract-validate.yml` | — | Schema-check config files |
| 1 | `01-dataflow-validate.yml` | — | Prereqs + workspace access |
| 2 | `03-dataflow-deploy-fabric.yml` | `what_if=true` | Dry-run Fabric items (Lakehouse, Notebooks, Ontology, SM) |
| 3 | `03-dataflow-deploy-fabric.yml` | `what_if=false` | Real deploy. **Capture lakehouseId / warehouseId / semanticModelId from logs and commit to `deployment.target.json`** |
| 4 | `08-dataflow-demo-populate-lakehouse.yml` | `enable_mock_data=true` | Seed 20 source tables with demo CSVs → Delta |
| 5 | `04-dataflow-deploy-api.yml` | — | Deploy FastAPI to App Service |
| 6 | `05-dataflow-deploy-ui.yml` | — | Build + deploy Angular UI |
| 7 | `02-dataflow-model-train.yml` | — | Train RF/GB models, write `mlout.*` Delta tables |
| 8 | `07-dataflow-deploy-foundry-agents.yml` | — | Register Foundry agents (skip if not in scope yet) |
| 9 | `06-dataflow-smoke-test.yml` | — | E2E health check |

---

## 6. Post-deployment validation

- `GET https://lamresearch-parts-intelligence-api.azurewebsites.net/healthz` → 200
- `GET /api/shortages/signals` → live OneLake data (or `503 ONELAKE_UNAVAILABLE` if seeding incomplete)
- UI loads at `https://lamresearch-parts-intelligence-ui.azurewebsites.net`
- `/admin/users` (App Owner only) → Cosmos-backed directory loads
- `/admin/ml-config` → all three `mlcfg.*` tables populate
- Power BI workspace `LamResearch` shows `lh_part_shortages`, `wh_part_shortages`, `sm_part_shortages`, and the `on_part_shortages` ontology item
- Trigger one prompt from `/prompts` → Foundry returns a response with trace ID

---

## 7. Rollback

Nothing in the original tenant changes. Roll back by reverting the `onboarding/lamresearch` branch — original `fabriciq-shortages-*` resources are untouched.

---

## 8. Open items requiring your confirmation

See **section 1b** (Decisions D1–D8). The deployment cannot proceed until D1 (Fabric capacity resume) is done. D2–D8 determine the exact contents of the config change-set.
