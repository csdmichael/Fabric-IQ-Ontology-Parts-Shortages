# Fabric IQ — Customer Tenant Deployment Guide

> **Short, table-driven runbook.** Manual steps create only the three Azure resources that require human decisions (Resource Group, Fabric capacity, Foundry account). Everything else is provisioned, wired, and verified by five idempotent PowerShell scripts under [scripts/deploy/](../scripts/deploy/).

**Solution short name:** `fabriciq` (Fabric IQ — Parts Shortages)
**Single source of truth:** [deployments/config/azure.config.json](../deployments/config/azure.config.json) — every script and workflow reads from this file.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Manual Steps (One-Time, ~15 min)](#2-manual-steps-one-time-15-min)
3. [Automated Deployment — 5-Script Pipeline](#3-automated-deployment--5-script-pipeline)
4. [Deployment Workstation (Optional VM)](#4-deployment-workstation-optional-vm)
5. [Appendix A — Manual Kudu Deploy Fallback](#appendix-a--manual-kudu-deploy-fallback)
6. [Appendix B — GitHub Actions Billing](#appendix-b--github-actions-billing)
7. [Appendix C — Troubleshooting](#appendix-c--troubleshooting)

---

## 1. Prerequisites

| Role / tool | Where | Notes |
|---|---|---|
| `Owner` (or `Contributor` + `User Access Administrator`) | Target Azure subscription | Required to create RG-scope role assignments |
| `Application Administrator` | Microsoft Entra ID tenant | Required for [scripts/bootstrap_entra_auth.ps1](../scripts/bootstrap_entra_auth.ps1) |
| `Fabric Capacity Admin` + tenant setting "Service principals can use Fabric APIs" = ON | Microsoft Fabric | Needed for [fabric/deploy/](../fabric/deploy/) workflows |
| `admin` | Forked GitHub repo | Required for OIDC federated credential + secret push |
| **az CLI** ≥ 2.60 | Workstation | `az login` to target tenant |
| **gh CLI** ≥ 2.40 | Workstation | `gh auth login` with `admin:repo` scope |
| **PowerShell** 7+ | Workstation | All 5 deploy scripts target pwsh |
| **Python 3.12** + **Node 20 LTS** | Workstation | Only needed if you use the `-Local` deploy path |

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
| 1 | [`scripts/deploy/01_provision_infra.ps1`](../scripts/deploy/01_provision_infra.ps1) | VNet + 2 subnets, 4 private DNS zones, App Service plan (S1 Linux), API web app (Python 3.12), UI web app (Node 20 LTS), Cosmos DB account + 3 containers (`users`, `audit`, `mlconfig`), 2 UAMIs (GitHub OIDC + runtime) | `az webapp list -g <rg> --query "[].name"` shows both apps `Running`; `az cosmosdb show` returns `Succeeded` |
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

## 4. Deployment Workstation (Optional VM)

If your customer environment blocks GitHub-hosted runners (egress controls, no GitHub billing, audit requirement to deploy from inside the tenant), provision a small VM in the same region:

| Spec | Value |
|---|---|
| SKU | `Standard_D2s_v5` (2 vCPU / 8 GB) |
| OS | Ubuntu 22.04 LTS |
| Tools | `az`, `gh`, `pwsh`, `python3.12`, `node 20`, `git`, `curl`, `azcopy` |
| Network | In the same VNet so the API stays reachable after lockdown (PASS 2) |
| RBAC | Assign the deployment identity Contributor + UAA on the RG |

Then run all five scripts from `/home/<user>/Fabric-IQ-Ontology-Parts-Shortages`. Use `pwsh -File scripts/deploy/03_deploy_application.ps1 -Local` to bypass GitHub Actions entirely (see [Appendix A](#appendix-a--manual-kudu-deploy-fallback) for the raw Kudu zipdeploy recipe the `-Local` path uses).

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

---

**Document version:** 2.0 (short, table-driven)
**Source of truth for resource names:** [deployments/config/azure.config.json](../deployments/config/azure.config.json)
