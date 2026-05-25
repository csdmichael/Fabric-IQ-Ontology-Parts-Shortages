# Fabric IQ — Customer Tenant Deployment Guide

> **Short, table-driven runbook.** Manual steps create only the three Azure resources that require human decisions (Resource Group, Fabric capacity, Foundry account). Everything else is provisioned, wired, and verified by five idempotent PowerShell scripts under [scripts/deploy/](../scripts/deploy/).

**Solution short name:** `fabriciq` (Fabric IQ — Parts Shortages)
**Single source of truth:** [deployments/config/azure.config.json](../deployments/config/azure.config.json) — every script and workflow reads from this file.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
   - [1.1 Required Access (Who Does What)](#11-required-access-who-does-what)
   - [1.2 Deployment Workstation (Recommended VM)](#12-deployment-workstation-recommended-vm)
   - [1.3 Required Tools](#13-required-tools)
2. [Manual Steps (One-Time, ~15 min)](#2-manual-steps-one-time-15-min)
3. [Automated Deployment — 5-Script Pipeline](#3-automated-deployment--5-script-pipeline)
4. [Appendix A — Manual Kudu Deploy Fallback](#appendix-a--manual-kudu-deploy-fallback)
5. [Appendix B — GitHub Actions Billing](#appendix-b--github-actions-billing)
6. [Appendix C — Troubleshooting](#appendix-c--troubleshooting)

---

## 1. Prerequisites

### 1.1 Required Access (Who Does What)

Most steps can be performed by a single **Subscription Owner**. Two items must be handled by people outside the Azure team — call them out early because they may sit in a different group with their own change-control process.

| Who | Required role | What it enables | How long |
|---|---|---|---|
| **You / Azure platform team** | **`Owner` on the target Azure subscription** | Creates the resource group, Fabric capacity, Foundry account, App Services, Cosmos DB, VNet, all role assignments. Subscription Owner already includes `Contributor` + `User Access Administrator`, so no extra roles are required at the Azure layer. | One-time |
| **Microsoft Entra ID admin** (often a *separate* identity / IT team) | **`Application Administrator`** or **`Cloud Application Administrator`** on the target tenant | One-time run of [scripts/bootstrap_entra_auth.ps1](../scripts/bootstrap_entra_auth.ps1) to create the API + UI SPA app registrations, OAuth scopes, redirect URIs, and grant tenant admin consent. *Subscription Owner is not enough — Entra app registration is a tenant-level operation.* See [§1.1 a](#11a-handoff-to-the-entra-team) for what to send them. | One-time, ~10 min |
| **Microsoft Fabric tenant admin** (often the same person as the Entra admin) | **`Fabric Admin`** or **`Power BI Admin`** | One-time toggle of **"Service principals can use Fabric APIs"** = ON at [Fabric admin portal → Tenant settings → Developer settings](https://app.fabric.microsoft.com/admin-portal/tenantSettings). *Without this the deploy identity cannot create Fabric items, workspaces, or run notebooks.* | One-time, ~2 min |
| **GitHub org admin** | `admin` on the forked repo | OIDC federated-credential creation + repo-secret push (only needed when you deploy via GitHub Actions; the `-Local` path bypasses this) | One-time |

> If the same person holds Subscription Owner + Application Administrator + Fabric Admin, they can run the full pipeline end-to-end in ~30 min. In siloed enterprise tenants, expect the Entra and Fabric items to be a separate ticket with their own SLA.

#### 1.1a Handoff to the Entra Team

If the identity / Entra team is separate, send them:

1. Repo URL + branch.
2. The script: [scripts/bootstrap_entra_auth.ps1](../scripts/bootstrap_entra_auth.ps1) (read-only — just creates two app registrations).
3. The expected tenant ID + the API/UI App Service names (from [deployments/config/azure.config.json](../deployments/config/azure.config.json) → `apps.api.name`, `apps.ui.name`).
4. Ask them to run it once with `pwsh -File scripts/bootstrap_entra_auth.ps1` after `az login --tenant <TENANT_ID>` as an Application Administrator.
5. The script prints two GUIDs (`AUTH_ENTRA_API_CLIENT_ID`, `AUTH_ENTRA_UI_CLIENT_ID`) — they paste these into the ticket reply so script 02 can pick them up.

### 1.2 Deployment Workstation (Recommended VM)

> **Recommended for any customer deployment.** A jumpbox VM in the same Azure tenant + VNet avoids the most common failure modes: GitHub-hosted-runner egress restrictions, tenant audit requirements, and "the API became unreachable after lockdown PASS 2 (§3 script 04)" because public access is disabled.

| Spec | Value | Why |
|---|---|---|
| SKU | `Standard_D2s_v5` (2 vCPU / 8 GB) | Enough for `npm ci`, `pip install`, and `pwsh` script execution |
| OS | Ubuntu 22.04 LTS *or* Windows Server 2022 | Both shells supported; Ubuntu uses ~2 GB less RAM |
| Network | **Inside the same VNet** as the API web app, in the App Service integration subnet's peer | After lockdown PASS 2, the API is only reachable from the VNet — the workstation needs to live there to keep deploying |
| RBAC | Subscription Owner (per §1.1) on the same subscription | Identical to local-workstation requirements |
| Tools | See [§1.3](#13-required-tools) | Install once |

Provisioning shortcut (run from a workstation that already has `az`):

```powershell
$RG = "rg-fabriciq-shortages"
$VNET = "vnet-fabriciq"             # the VNet created by script 01
$SUBNET = "snet-jumpbox"            # add a /28 subnet to host the VM
az network vnet subnet create -g $RG --vnet-name $VNET -n $SUBNET --address-prefix 10.10.4.0/28
az vm create -g $RG -n vm-fabriciq-deploy `
  --image Ubuntu2204 --size Standard_D2s_v5 `
  --vnet-name $VNET --subnet $SUBNET --public-ip-address "" `
  --admin-username azureuser --generate-ssh-keys `
  --assign-identity                 # so the VM's system MI can be granted Owner on the RG
```

Then SSH (via Bastion or VPN) and clone the repo to `/home/azureuser/Fabric-IQ-Ontology-Parts-Shortages` before running any deployment scripts.

### 1.3 Required Tools

Install on the workstation (or VM from §1.2):

| Tool | Min version | Notes |
|---|---|---|
| **az CLI** | 2.60 | `az login --tenant <TENANT_ID>` to the customer tenant |
| **gh CLI** | 2.40 | `gh auth login` with `admin:repo` scope (skip when using `-Local`) |
| **PowerShell** | 7+ | All 5 deploy scripts target `pwsh` (not Windows PowerShell 5.1) |
| **Python** | 3.12 | Only required for the `-Local` deploy path |
| **Node.js** | 20 LTS | Only required for the `-Local` deploy path |

---

## 2. Manual Steps (One-Time, ~15 min)

Only **three** resources need to exist before the automation runs. Create them in the Azure Portal or via `az`:

| # | Resource | Purpose | Quick command |
|---|---|---|---|
| 1 | **Resource Group** | Container for all Fabric IQ resources | `az group create -n rg-fabriciq-shortages -l eastus` |
| 2 | **Microsoft Fabric Capacity** (F2 minimum) | Hosts the lakehouse, warehouse, and semantic model | Portal → Fabric → Capacity → SKU F2 (or higher). Note the capacity name. |
| 3 | **Azure AI Foundry account + project + `gpt-4.1` deployment** | Hosts the 3 agents (data, orchestrator, chat) | Portal → AI Foundry → create account → create project `proj-default` → deploy `gpt-4.1` model. |

> Capacity and Foundry both require regional capacity quota. If the portal blocks the SKU, request a quota increase before continuing.

### 2.1 Fill `deployments/config/azure.config.json`

Start from the template and edit the placeholders:

```powershell
cp deployments/config/azure.config.template.json deployments/config/azure.config.json
code deployments/config/azure.config.json   # fill <AZURE_SUBSCRIPTION_ID>, <AZURE_TENANT_ID>, <FABRIC_*>, <FOUNDRY_*>
```

Required edits (everything else can be left at the template defaults):

| Field | Example |
|---|---|
| `subscriptionId` | `00000000-0000-0000-0000-000000000000` |
| `tenantId` | `00000000-0000-0000-0000-000000000000` |
| `resourceGroup` | `rg-fabriciq-shortages` |
| `location` | `eastus` |
| `fabric.workspaceId` | `2b2c447d-...` (after creating the workspace inside the F2 capacity) |
| `fabric.capacityName` | `fabriciq-capacity` |
| `foundry.accountName` | `fabriciq-foundry` |
| `foundry.projectEndpoint` | `https://fabriciq-foundry.services.ai.azure.com/api/projects/proj-default` |

> The `namePrefix`, `plan`, `apps`, `networking`, `cosmos`, and `identities` blocks have sensible defaults that work in any tenant — change only if you have a naming policy.

---

## 3. Automated Deployment — 5-Script Pipeline

Run scripts in order. Each is idempotent (safe to re-run). Each prints smoke commands at the end.

| # | Script | Provisions / does | Verification test |
|---|---|---|---|
| 1 | [`scripts/deploy/01_provision_infra.ps1`](../scripts/deploy/01_provision_infra.ps1) | VNet + 2 subnets, 4 private DNS zones, App Service plan (S1 Linux), API web app (Python 3.12), UI web app (Node 20 LTS), Cosmos DB account + 5 containers (`users` /email, `audit` /email, `agentchat` /tool, `mlconfig` /table, `mloutput` /table), 2 UAMIs (GitHub OIDC + runtime) | `az webapp list -g <rg> --query "[].name"` shows both apps `Running`; `az cosmosdb show` returns `Succeeded` |
| 2 | [`scripts/deploy/02_bootstrap_identity.ps1`](../scripts/deploy/02_bootstrap_identity.ps1) | Entra app registrations (API + UI SPA), OAuth scopes + redirects, HS256 JWT key, GitHub OIDC federated credential, RBAC on RG (Contributor + UAA) + Foundry project (`Cognitive Services OpenAI User`) + Fabric workspace Admin, 18+ GitHub repo secrets | `gh secret list` shows `AZURE_CLIENT_ID`, `AUTH_ENTRA_UI_CLIENT_ID`, `AZURE_FOUNDRY_PROJECT_RESOURCE_ID`, etc.; `az role assignment list --assignee <oidc-mi>` shows `Contributor`, `User Access Administrator` |
| 3 | [`scripts/deploy/03_deploy_application.ps1`](../scripts/deploy/03_deploy_application.ps1) | Triggers GitHub workflow `09-dataflow-orchestrator.yml` → Fabric items → load OneLake data → train models → API zipdeploy → UI zipdeploy → smoke + Foundry agents. Use `-Local` to bypass GitHub Actions (Kudu zipdeploy from workstation) | `curl -sI https://<ui>.azurewebsites.net/` returns `HTTP 200`; `curl -sI https://<ui>.azurewebsites.net/api/health` returns `HTTP 200` |
| 4 | [`scripts/deploy/04_lockdown_network.ps1`](../scripts/deploy/04_lockdown_network.ps1) | Wraps `setup_private_networking.ps1`. PASS 1: VNet integration on both apps + API private endpoint + Cosmos private endpoint + Cosmos data-plane RBAC (`Cosmos DB Built-in Data Contributor`). PASS 2 (`-ApplyDeny`): sets `publicNetworkAccess=Disabled` on the API. | After PASS 1: `curl https://<ui>.azurewebsites.net/api/health` still returns `200`. After PASS 2: direct `https://<api>.azurewebsites.net/health` returns `403`; UI proxy still returns `200`. |
| 5 | [`scripts/deploy/05_verify_deployment.ps1`](../scripts/deploy/05_verify_deployment.ps1) | Runs 8 read-only assertions: UI 200, API via proxy 200, API public 403 (with `-ExpectPrivate`), Cosmos `Succeeded`, Foundry deployment `Succeeded`, `scripts/api_smoke_test.py` exit 0, OTP request endpoint 200/202, `/api/auth/config` exposes `clientId`+`tenantId` | Script exits 0 on full pass, non-zero on any failure (CI-friendly) |

### Happy-path one-liner

```powershell
pwsh -File scripts/deploy/01_provision_infra.ps1
pwsh -File scripts/deploy/02_bootstrap_identity.ps1
pwsh -File scripts/deploy/03_deploy_application.ps1
pwsh -File scripts/deploy/04_lockdown_network.ps1               # PASS 1 only — verify UI proxy works
pwsh -File scripts/deploy/04_lockdown_network.ps1 -ApplyDeny    # PASS 2 — disable public API
pwsh -File scripts/deploy/05_verify_deployment.ps1 -ExpectPrivate
```

> Total wall time: ~25 min for scripts + ~30 min for workflow 09 (Fabric items + data load + ML training + deploys). Plan one half-day for a first-time deployment.

### Re-running and rollback

- Every script is idempotent — re-running is safe and is the recommended way to recover from transient failures.
- To restore public API access: `az webapp update -g <rg> -n <api> --set publicNetworkAccess=Enabled`.
- To wipe a failed deployment: delete the resource group (`az group delete`); the scripts will recreate everything next time.

---

## Appendix A — Manual Kudu Deploy Fallback

Use when GitHub Actions is unavailable (billing issue, restricted egress, audit hold). Script 03's `-Local` path automates these steps; this appendix documents the equivalent manual commands.

### A.1 API (Python) — vendored deps + raw Kudu zipdeploy

```powershell
$APIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.api.name

# 1. Stage + vendor dependencies (CP312 manylinux_2_28 wheels for App Service Python|3.12 compatibility)
Copy-Item -Recurse -Force api\* api-stage\
python -m pip install --upgrade pip wheel
python -m pip install `
  --target api-stage\.python_packages\lib\site-packages `
  --no-compile `
  --platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 --platform any `
  --python-version 3.12 --implementation cp --abi cp312 --only-binary=:all: `
  -r api-stage\requirements.txt

# 2. POSIX-path zip (do NOT use Compress-Archive — bakes Windows backslashes; Linux unzip silently flattens)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$root = (Resolve-Path .\api-stage).Path
$fs   = [System.IO.File]::Create('api-dist\api-package.zip')
$zip  = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)
try {
  Get-ChildItem $root -Recurse -File | ForEach-Object {
    $rel = $_.FullName.Substring($root.Length + 1) -replace '\\','/'
    $e   = $zip.CreateEntry($rel, [System.IO.Compression.CompressionLevel]::Fastest)
    $es  = $e.Open(); $fr = [System.IO.File]::OpenRead($_.FullName); $fr.CopyTo($es); $fr.Dispose(); $es.Dispose()
  }
} finally { $zip.Dispose(); $fs.Dispose() }

# 3. Raw Kudu async zipdeploy + clean=true (mandatory — stale wwwroot shadows vendored deps)
$TOKEN = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
curl.exe -X POST `
  -H "Authorization: Bearer $TOKEN" `
  -H "Content-Type: application/zip" `
  --data-binary "@api-dist\api-package.zip" `
  --max-time 300 `
  "https://$APIAPP.scm.azurewebsites.net/api/zipdeploy?isAsync=true&clean=true"

# 4. Poll until status==4
Start-Sleep 30
curl.exe -H "Authorization: Bearer $TOKEN" "https://$APIAPP.scm.azurewebsites.net/api/deployments?`$top=1"
```

### A.2 UI (Angular + Express) — POSIX zip + Kudu zipdeploy

```powershell
$UIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.ui.name

# 1. Build Angular SPA
npm ci
npm run build -- --configuration production

# 2. Stage server.js + node_modules + dist
$STAGE = "ui-dist\staging"
Remove-Item $STAGE -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $STAGE\browser -Force | Out-Null
Copy-Item dist\fabric-iq-ontology-parts-shortages\browser\* $STAGE\browser\ -Recurse
Copy-Item server.js $STAGE\
@'
{ "name":"fabric-iq-ui-host","version":"1.0.0","private":true,"main":"server.js",
  "scripts":{"start":"node server.js"},"engines":{"node":">=20"},
  "dependencies":{"express":"^4.21.2","http-proxy-middleware":"^3.0.3"} }
'@ | Set-Content $STAGE\package.json
Push-Location $STAGE; npm install --omit=dev --no-audit --no-fund --silent; Pop-Location

# 3. POSIX-path zip
pwsh -File scripts\_pack_ui_zip.ps1   # outputs ui-dist\ui-package.zip

# 4. Deploy
$TOKEN = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
curl.exe -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/zip" `
  --data-binary "@ui-dist\ui-package.zip" --max-time 300 `
  "https://$UIAPP.scm.azurewebsites.net/api/zipdeploy?isAsync=true&clean=true"
```

### A.3 Single-file hot-fix via Kudu VFS

```powershell
$APIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.api.name
$TOKEN  = az account get-access-token --resource https://management.core.windows.net/ --query accessToken -o tsv
Invoke-RestMethod -Method Put `
  -Uri "https://$APIAPP.scm.azurewebsites.net/api/vfs/site/wwwroot/main.py" `
  -Headers @{ Authorization = "Bearer $TOKEN"; "If-Match" = "*" } `
  -ContentType "application/octet-stream" -InFile api\main.py
az webapp restart -g (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup -n $APIAPP
```

---

## Appendix B — GitHub Actions Billing

- GitHub Actions requires active billing on the customer org. If billing fails, workflow runs queue indefinitely with no clear error in the UI. Confirm at `https://github.com/organizations/<org>/billing` before first deploy.
- Free public-repo minutes do **not** apply if the repo is private and the org's spending limit is `$0`.
- During a billing outage: use `scripts/deploy/03_deploy_application.ps1 -Local` (uses Appendix A under the hood). Re-run the workflows after billing is restored to capture the canonical history.
- Deploy workflows pin `concurrency: 1` per branch. Do not push back-to-back commits to `main` during a deploy.

---

## Appendix C — Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `az login` returns `AADSTS50020` | Account is not a member of the customer tenant | Use `--use-device-code` and an external user; or guest the deploy account with the right roles |
| `gh secret set` returns 403 | `gh` token missing `admin:repo_hook` scope | `gh auth refresh -s admin:repo_hook,repo,workflow` |
| Workflow 04 fails with `GLIBC_2.33 not found` | CI runner pulled `manylinux_2_34` wheels (Ubuntu 24.04 default) | Confirm workflow YAML still pins `--platform manylinux_2_28_x86_64` — do not edit |
| Workflow 05 deploys but UI 404s on every route | `index.html` placed flat at wwwroot root (Windows zip bug) | Confirm `scripts\_pack_ui_zip.ps1` (POSIX paths) was used, not `Compress-Archive` |
| API responds 200 on `/health` but 500 on protected routes after lockdown | API web app MI never got Cosmos role | Re-run `scripts/deploy/04_lockdown_network.ps1` (PASS 1 step 5 is idempotent) |
| Foundry agent calls return `403 InvalidApiKey` | Runtime MI missing `Cognitive Services OpenAI User` on project scope | Re-run `scripts/deploy/02_bootstrap_identity.ps1` |
| `az webapp deploy --async true` hangs ~11 min then false-fails | Az CLI does a sync warmup probe even in async mode | Use the raw Kudu `curl` recipe in Appendix A.1 (returns 202 in <60s) |
| Fabric workflow 03 cannot reach workspace | "Service principals can use Fabric APIs" disabled on tenant | Fabric tenant admin enables it; or downgrades workflow 03 to PAT-based auth |
| UI redirects to `/login` after Entra success | `API_PRIVATE_FQDN` secret empty / placeholder | `gh secret set API_PRIVATE_FQDN --body "https://<APIAPP>.privatelink.azurewebsites.net"`, then re-deploy UI |
| `WEBSITES_CONTAINER_START_TIME_LIMIT` exceeded — `SiteStartupCancelled` | Container cold-start > 230s during heavy vendored-deps extraction | Already set to 600s by script 01; if still failing, check `init_container.sh` logs in Kudu |
| Existing Cosmos container has wrong partition key after upgrade (e.g. `users` was `/id`, now `/email`) | Cosmos does not allow changing a container PK in place | Re-run `scripts/deploy/01_provision_infra.ps1 -RecreateMismatchedContainers` (DROPS and recreates the container — all docs lost). Re-seed via the notebooks + `scripts/seed_ml_config_tables.py`. |

---

## Appendix D — Storage Model (where each table lives)

| Storage | Container / schema | Contents | Updated by |
|---|---|---|---|
| **Fabric OneLake** (`lh_part_shortages`) | `dbo.*` (20 input tables) | Customer CSV inputs only | Workflow 02 / `scripts/sync_customer_contract.py` |
| **Fabric OneLake** (`lh_part_shortages` Files/) | `Files/ml_artifacts/{model_version_id}/*.joblib` | Trained sklearn/xgboost binaries | `fabric/notebooks/ml_pipeline.py` |
| **Cosmos DB** (`fabriciq` DB) | `users` (PK `/email`) | Authorized user directory | `/admin/users` API |
| **Cosmos DB** | `audit` (PK `/email`) | Login + site-visit audit log | API auth middleware |
| **Cosmos DB** | `mlconfig` (PK `/table`) | 4 `ml_config_*` config tables (model selection, feature engineering, action paths, training params) | `scripts/seed_ml_config_tables.py`, `/admin/ml-config` API |
| **Cosmos DB** | `mloutput` (PK `/table`) | 11 ML output tables (4 `pred_*` + 7 `ml_*`) | `fabric/notebooks/ml_pipeline.py` via `cosmos_writes.upsert_table` |

The `/admin/cosmos-tables` page in the UI lets App Owner + Admin users browse every Cosmos table directly. Customer CSV inputs remain in OneLake and are exposed at `/admin/onelake-tables`.

---

**Document version:** 2.2 (Cosmos-backed ML config/output/audit + agent chat telemetry with API accuracy scoring and inline feedback)
**Source of truth for resource names:** [deployments/config/azure.config.json](../deployments/config/azure.config.json)
