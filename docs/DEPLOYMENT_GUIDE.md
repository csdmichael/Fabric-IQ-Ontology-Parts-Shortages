# Fabric IQ — Customer Tenant Deployment Guide

> End-to-end, step-by-step plan for deploying the Fabric IQ Parts Shortages solution into a brand-new customer Azure tenant. The guide is **modular by technology** — each section can be executed independently and re-run safely (every script in this repo is idempotent).

**Solution short name:** `fabriciq-ps` (Fabric IQ — Parts Shortages)
**Default resource group:** `Part-Shortages-POC`
**Default region:** `eastus` (override per customer requirement — every script reads the region from `deployments/config/azure.config.json`)

---

## Table of Contents

0. [How to Use This Guide](#0-how-to-use-this-guide)
1. [Module — Deployment Workstation (VM vs. Laptop)](#1-module--deployment-workstation-vm-vs-laptop)
2. [Module — Resource Group, Naming, and Tagging](#2-module--resource-group-naming-and-tagging)
3. [Module — Microsoft Fabric (Capacity, Workspace, Lakehouse, Warehouse)](#3-module--microsoft-fabric-capacity-workspace-lakehouse-warehouse)
4. [Module — Azure AI Foundry (Account, Project, Model Deployment)](#4-module--azure-ai-foundry-account-project-model-deployment)
5. [Module — Networking (VNet, Subnets, Private DNS)](#5-module--networking-vnet-subnets-private-dns)
6. [Module — Azure Cosmos DB (User Directory)](#6-module--azure-cosmos-db-user-directory)
7. [Module — App Service (Plan, API Web App, UI Web App)](#7-module--app-service-plan-api-web-app-ui-web-app)
8. [Module — Managed Identities & Federated Credential (GitHub OIDC)](#8-module--managed-identities--federated-credential-github-oidc)
9. [Module — Microsoft Entra ID App Registrations (API + UI SPA)](#9-module--microsoft-entra-id-app-registrations-api--ui-spa)
10. [Module — Configure GitHub Repository (Secrets, Vars, RBAC)](#10-module--configure-github-repository-secrets-vars-rbac)
11. [Module — Private Networking Lockdown](#11-module--private-networking-lockdown)
12. [Module — Foundry Agent Provisioning](#12-module--foundry-agent-provisioning)
13. [Module — Application Deployment (Workflows 01–08)](#13-module--application-deployment-workflows-0108)
14. [Module — Load Customer Data into the Lakehouse](#14-module--load-customer-data-into-the-lakehouse)
15. [Milestone Test Cases (Per Module)](#15-milestone-test-cases-per-module)
16. [Customer Sign-Off Checklist](#16-customer-sign-off-checklist)
17. [Appendix A — Manual Kudu Deploy Fallback](#appendix-a--manual-kudu-deploy-fallback)
18. [Appendix B — GitHub Actions Billing & Operational Notes](#appendix-b--github-actions-billing--operational-notes)
19. [Appendix C — Troubleshooting](#appendix-c--troubleshooting)

---

## 0. How to Use This Guide

### 0.1 Audience
A platform engineer in the **customer tenant** with one of these role combinations:
- **Azure subscription:** `Owner` or (`Contributor` + `User Access Administrator`) on the target subscription/RG.
- **Microsoft Entra ID:** `Application Administrator` or `Cloud Application Administrator` (for creating app registrations).
- **Microsoft Fabric:** Tenant admin (or capacity admin) to create the Fabric Capacity and add the deployment identity as workspace admin.
- **GitHub:** `admin` on a fork (or a transferred copy) of this repository.

### 0.2 Execution model
Each module ends with one or more **milestone test cases** (see [Section 15](#15-milestone-test-cases-per-module)). Do **not** advance to the next module until the current milestone passes — every module assumes the previous one is green.

### 0.3 Two paths to deploy

| Path | When to use | Operator effort |
|---|---|---|
| **A — GitHub Actions (recommended)** | Customer has active GitHub billing and accepts CI/CD as their deploy plane | Lowest. Bootstrap → push → workflows do the rest. |
| **B — Manual from the deployment VM** | Customer has GitHub billing disabled, restricted egress, or wants a one-shot air-gap-friendly install | Higher. Documented in [Appendix A](#appendix-a--manual-kudu-deploy-fallback). |

Both paths reuse the same bootstrap scripts in [scripts/](../scripts/).

### 0.4 Single source of truth for resource names
Every script in this repo reads its target resource IDs from [deployments/config/azure.config.json](../deployments/config/azure.config.json). **Update that file once** and every script + GitHub Actions workflow picks up the new values. Do **not** hardcode resource names anywhere else.

```jsonc
// deployments/config/azure.config.json (template)
{
  "subscriptionId": "<customer-sub-guid>",
  "tenantId":       "<customer-tenant-guid>",
  "resourceGroup":  "Part-Shortages-POC",
  "location":       "eastus",
  "apps": {
    "ui":  { "name": "fabriciq-ps-ui-<short>", "publicUrl":  "https://fabriciq-ps-ui-<short>.azurewebsites.net" },
    "api": { "name": "fabriciq-ps-api-<short>","publicUrl":  "https://fabriciq-ps-api-<short>.azurewebsites.net",
             "privateUrl": "https://fabriciq-ps-api-<short>.privatelink.azurewebsites.net" }
  },
  "fabric":  { "workspaceId": "<filled-after-fabric-workspace-created>" },
  "foundry": { "accountName": "fdry-<short>", "projectName": "proj-default",
               "projectEndpoint": "https://fdry-<short>.services.ai.azure.com/api/projects/proj-default",
               "modelDeployment": "gpt-4.1" },
  "managedIdentity": { "appServicePrincipalId": "<filled-after-api-MI-created>" }
}
```

Pick a 3-to-6-character `<short>` tag (e.g. customer initials + region) and use it consistently — App Service names must be globally unique.

---

## 1. Module — Deployment Workstation (VM vs. Laptop)

> **TL;DR:** Provision a dedicated **Windows Server 2022 D4s_v5** VM inside the same resource group, RDP into it, and run **every** bootstrap script from there. This is materially safer than a developer laptop.

### 1.1 Why a dedicated VM beats a developer laptop

| Concern | Developer laptop | Dedicated VM in customer RG |
|---|---|---|
| Machine sleeps / locks mid-deploy | ❌ Long-running `az` / `gh` commands get killed by power policy or VPN drop. Half-applied state is the worst kind of bug. | ✅ Stays awake; `Start-Job` / scheduled task survives RDP disconnect. |
| Personal identity bleed | ❌ Engineer's MSA / corp account ends up as RG `Owner` and federated-credential subject. Hard to revoke cleanly when they leave. | ✅ Use customer-tenant break-glass admin only on the VM; tear down the VM when handover is done. |
| Network egress + private endpoints | ❌ Laptop is off-tenant; cannot reach the API/Cosmos private endpoints after lockdown — you literally cannot run smoke tests. | ✅ VM is **inside** the VNet (or peered) so private DNS resolves and PE traffic flows. |
| Tool drift / version skew | ❌ Engineer already has 3 versions of Az CLI, Python 3.10 *and* 3.12, plus a `gh` from a year ago. Bugs are unreproducible. | ✅ Pristine image; pinned versions baked in by the install script below. |
| Audit trail | ❌ Commands run from a personal device with no central log. | ✅ Boot diagnostics + `Set-PSReadLineOption -HistorySavePath` give an immutable command history per session. |
| Re-runs after handover | ❌ Engineer's laptop is gone; customer cannot replay. | ✅ Customer admin RDPs into the same VM 6 months later, pulls latest `main`, re-runs scripts. |

A **dev laptop is acceptable only for "Path B + air-gapped + single-shot install with no plan to ever re-run"**, which is rare.

### 1.2 Provision the deployment VM

Run from any machine that already has `az` (your own laptop is fine for this one step — you are only creating a VM):

```powershell
# Pick any unique RG name; this is where ALL solution resources will live.
$RG       = "Part-Shortages-POC"
$LOCATION = "eastus"
$VMNAME   = "vm-fabriciq-deploy"
$ADMIN    = "fabricdeploy"

# 1. Resource group (idempotent)
az group create --name $RG --location $LOCATION

# 2. Windows Server 2022 VM — 4 vCPU / 16 GB is plenty for bootstrap scripts.
#    A spot VM is fine too; the VM is throw-away.
az vm create `
  --resource-group $RG `
  --name $VMNAME `
  --image MicrosoftWindowsServer:WindowsServer:2022-datacenter-azure-edition:latest `
  --size Standard_D4s_v5 `
  --admin-username $ADMIN `
  --assign-identity `
  --public-ip-sku Standard `
  --nsg-rule RDP `
  --storage-sku StandardSSD_LRS `
  --os-disk-size-gb 128
```

> **Security note:** Open RDP (3389) only from your current public IP (`--source-address-prefixes <your-ip>/32`) or, better, put the VM behind **Azure Bastion** with no public IP. The CLI snippet above is the minimum — harden per customer policy before running real workloads.

### 1.3 First boot — install the deployment toolchain (one script)

After RDP, open **PowerShell as Administrator** on the VM and run this one bootstrap. It installs every CLI the rest of this guide requires, in the exact pinned versions the repo was tested against.

```powershell
# ===== Fabric IQ deployment VM bootstrap (run as Administrator) =====
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force

# winget is preinstalled on WS2022 AE; if not, install App Installer from the Store first.
$packages = @(
  'Git.Git',                       # git
  'GitHub.cli',                    # gh
  'Microsoft.AzureCLI',            # az
  'Microsoft.PowerShell',          # pwsh (7+) — required by every .ps1 in this repo
  'Microsoft.VisualStudioCode',    # editor, optional
  'OpenJS.NodeJS.LTS',             # Node 20 LTS (for ng build, npm ci)
  'Python.Python.3.12',            # vendored deps target version
  'Microsoft.OpenSSL'              # used by scripts/bootstrap_entra_auth.ps1 to mint HS256 keys
)
foreach ($p in $packages) {
  winget install --id $p --source winget --silent --accept-package-agreements --accept-source-agreements
}

# Pin Angular CLI globally (UI build path needs ng)
npm install -g @angular/cli@18

# Reload PATH for the current session
$env:Path = [System.Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
            [System.Environment]::GetEnvironmentVariable('Path','User')

# Verify versions
az      version
gh      --version
pwsh    --version
git     --version
node    --version
npm     --version
python  --version
ng      version
openssl version
```

Expected minimum versions:

| Tool | Minimum | Why |
|---|---|---|
| Azure CLI (`az`) | **2.60.0** | Needed for `az identity federated-credential` and modern `az webapp` flags. |
| GitHub CLI (`gh`) | **2.40** | `gh secret set --body` + `gh variable set`. |
| PowerShell (`pwsh`) | **7.4** | Every `.ps1` in this repo targets PS7. WS2022's bundled PS 5.1 will fail. |
| Node.js | **20.11 LTS** | Angular 18 + `http-proxy-middleware@3`. |
| Python | **3.12** | App Service runtime matches; vendored wheels are cp312. |
| OpenSSL | **3.0** | Generates the HS256 JWT signing key. |

### 1.4 Clone the repo + log in

```powershell
# Pick a stable path. This becomes your "deployment cwd" forever after.
New-Item -ItemType Directory -Path C:\fabriciq -Force | Out-Null
Set-Location C:\fabriciq

# Use HTTPS clone with a Personal Access Token, OR `gh auth login` first then `gh repo clone`.
gh auth login --hostname github.com --git-protocol https --web
gh repo clone <YourOrg>/Fabric-IQ-Ontology-Parts-Shortages
Set-Location .\Fabric-IQ-Ontology-Parts-Shortages

# Sign in to Azure in the CUSTOMER tenant
az login --tenant <customer-tenant-guid> --use-device-code
az account set --subscription <customer-subscription-guid>

# Verify
az account show --query "{tenant:tenantId,sub:id,user:user.name}" -o table
gh auth status
```

### 1.5 Optional — VM teardown after handover

When the customer has signed off and a tenant admin owns the deployment, delete the VM (the rest of the solution stays):

```powershell
az vm delete         --resource-group Part-Shortages-POC --name vm-fabriciq-deploy --yes
az network nic delete --resource-group Part-Shortages-POC --name vm-fabriciq-deployVMNic
az network public-ip delete --resource-group Part-Shortages-POC --name vm-fabriciq-deployPublicIP
az disk delete       --resource-group Part-Shortages-POC --name vm-fabriciq-deploy_OsDisk_1_* --yes
```

> ✅ **Milestone 1**: see [Test 1](#test-1--deployment-workstation).

---

## 2. Module — Resource Group, Naming, and Tagging

### 2.1 Create the resource group

```powershell
$RG       = "Part-Shortages-POC"
$LOCATION = "eastus"

az group create --name $RG --location $LOCATION `
  --tags "solution=fabriciq-ps" "env=poc" "owner=<customer-team>" "costcenter=<cc>"
```

> If the customer mandates a different naming convention (e.g. `rg-fabriciq-ps-poc-eus-001`), update **`deployments/config/azure.config.json` → `resourceGroup`** to match before running anything else.

### 2.2 Reserved global-unique names you'll need

| Resource | Default name | Constraint |
|---|---|---|
| API web app | `fabriciq-ps-api-<short>` | 2–60 chars, globally unique |
| UI web app | `fabriciq-ps-ui-<short>` | 2–60 chars, globally unique |
| Foundry account | `fdry-fabriciq-<short>` | 2–64 chars, globally unique |
| Cosmos DB account | `cosmos-fabriciq-<short>` | 3–44 chars, lower-case, globally unique |
| App Service plan | `asp-fabriciq-<short>` | 1–40 chars, unique in RG |
| VNet | `vnet-fabriciq-<short>` | unique in RG |

Reserve them all up front:

```powershell
$short = "abc1"     # ← customer-specific short tag

# Check availability for App Service + Cosmos (the two that fail loudest if taken)
az webapp list --query "[?name=='fabriciq-ps-api-$short'] | length(@)"
az webapp list --query "[?name=='fabriciq-ps-ui-$short']  | length(@)"
az cosmosdb check-name-exists --name "cosmos-fabriciq-$short"  # returns 'true' if TAKEN
```

### 2.3 Update the single source of truth

Edit [deployments/config/azure.config.json](../deployments/config/azure.config.json) with the values you just chose. Every downstream script reads this file.

> ✅ **Milestone 2**: see [Test 2](#test-2--resource-group).

---

## 3. Module — Microsoft Fabric (Capacity, Workspace, Lakehouse, Warehouse)

Fabric items are **not** managed by the GitHub workflows for the customer's tenant — workflow `03-dataflow-deploy-fabric.yml` only deploys *content* (notebooks, semantic model, reports). The **container resources** (capacity, workspace, lakehouse, warehouse) are created here, once.

### 3.1 Fabric Capacity (F-SKU)

```powershell
# F2 is the minimum SKU that supports notebooks + warehouse + semantic model.
# Use F4 for POC if cold-start latency matters; F2 if cost is the priority.
$RG       = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$LOCATION = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location
$short    = "abc1"

az fabric capacity create `
  --resource-group $RG `
  --capacity-name "fabriciq-cap-$short" `
  --sku '{name:F2,tier:Fabric}' `
  --location $LOCATION `
  --administration-members "<admin-upn-1>,<admin-upn-2>"
```

> Fabric Capacity billing is per-second; **pause** it via `az fabric capacity suspend` when the POC is idle.

### 3.2 Workspace + assign capacity

Workspaces are Fabric-plane (not ARM). Create from the Fabric portal **or** via REST:

1. Open [https://app.fabric.microsoft.com](https://app.fabric.microsoft.com) signed in as the customer tenant admin.
2. **Workspaces → New workspace**:
   - Name: `Fabric IQ Parts Shortages POC`
   - License mode: **Fabric capacity** → pick `fabriciq-cap-<short>`
3. Copy the workspace GUID from the URL (`/groups/<guid>`) and paste it into `deployments/config/azure.config.json → fabric.workspaceId`.

### 3.3 Lakehouse + Warehouse

Inside the new workspace:

| Item | Name | Type |
|---|---|---|
| Lakehouse | `lh_part_shortages` | Lakehouse |
| Warehouse | `wh_part_shortages` | Warehouse |
| Semantic model | `sm_part_shortages` | Auto-generated by workflow 03 |

Capture the IDs from each item's **Settings → About → Item ID** and update [deployments/config/deployment.target.json](../deployments/config/deployment.target.json):

```jsonc
{
  "workspaceId": "<workspace-guid>",
  "lakehouseId": "<lakehouse-guid>",
  "warehouseId": "<warehouse-guid>"
}
```

### 3.4 Grant the deployment identity workspace access

The GitHub OIDC identity (created in [Section 8](#8-module--managed-identities--federated-credential-github-oidc)) must be a **workspace Admin** so workflow 03 can deploy notebooks. After you've created that identity, return here and run:

```powershell
pwsh -File scripts\bootstrap_github_secrets_and_rbac.ps1
# (the script calls Ensure-FabricWorkspaceAccess automatically — see Section 10)
```

> If your tenant blocks service principal access to Fabric APIs, ask the Fabric tenant admin to enable **"Allow service principals to use Fabric APIs"** in the Fabric admin portal first.

> ✅ **Milestone 3**: see [Test 3](#test-3--microsoft-fabric).

---

## 4. Module — Azure AI Foundry (Account, Project, Model Deployment)

### 4.1 Create the Foundry account + project + model deployment

```powershell
$RG       = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$LOCATION = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location
$short    = "abc1"

# 4.1.1 Foundry account (formerly "AI Services" multi-service account)
az cognitiveservices account create `
  --name "fdry-fabriciq-$short" `
  --resource-group $RG `
  --kind AIServices `
  --sku S0 `
  --location $LOCATION `
  --custom-domain "fdry-fabriciq-$short" `
  --assign-identity

# 4.1.2 Foundry project (under the account) — created via the Foundry portal
#       https://ai.azure.com  → New project  → name: "proj-default"
#       (project creation is not yet in the az CLI; takes ~30 seconds)

# 4.1.3 Model deployment — gpt-4.1
az cognitiveservices account deployment create `
  --name "fdry-fabriciq-$short" `
  --resource-group $RG `
  --deployment-name "gpt-4.1" `
  --model-name "gpt-4.1" `
  --model-version "2025-04-14" `
  --model-format OpenAI `
  --sku-capacity 50 `
  --sku-name "GlobalStandard"
```

### 4.2 Update config

```jsonc
// deployments/config/azure.config.json → foundry
{
  "accountName": "fdry-fabriciq-<short>",
  "projectName": "proj-default",
  "projectEndpoint": "https://fdry-fabriciq-<short>.services.ai.azure.com/api/projects/proj-default",
  "modelDeployment": "gpt-4.1"
}
```

### 4.3 Quota check

`gpt-4.1` requires capacity in the region. If `az cognitiveservices account deployment create` returns `InsufficientQuota`, request an increase:

```powershell
az cognitiveservices usage list --location $LOCATION -o table
# Request via the portal: Azure AI Foundry → Quotas → Request quota
```

### 4.4 Optional — private endpoint

Defer to [Section 11](#11-module--private-networking-lockdown). The Foundry account can be created with public access; lockdown happens after the app is verified working.

> ✅ **Milestone 4**: see [Test 4](#test-4--azure-ai-foundry).

---

## 5. Module — Networking (VNet, Subnets, Private DNS)

> **Why now and not later?** The Cosmos and API private endpoints need subnets to land in. Create the networking shell first; flip publicNetworkAccess off in [Section 11](#11-module--private-networking-lockdown) only **after** smoke tests pass.

### 5.1 VNet + subnets

```powershell
$RG = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$LOCATION = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location
$short = "abc1"
$VNET  = "vnet-fabriciq-$short"

az network vnet create --resource-group $RG --name $VNET --location $LOCATION `
  --address-prefixes 10.1.0.0/16 `
  --subnet-name snet-appservice          --subnet-prefixes 10.1.1.0/24

# Delegate snet-appservice to Microsoft.Web/serverFarms (required for Regional VNet Integration).
az network vnet subnet update --resource-group $RG --vnet-name $VNET --name snet-appservice `
  --delegations Microsoft.Web/serverFarms

# Private endpoints subnet — MUST have privateEndpointNetworkPolicies=Disabled.
az network vnet subnet create --resource-group $RG --vnet-name $VNET `
  --name snet-private-endpoints --address-prefixes 10.1.2.0/24 `
  --disable-private-endpoint-network-policies true
```

### 5.2 Private DNS zones (created up front so PE zone groups can link them)

```powershell
$zones = @(
  'privatelink.azurewebsites.net',         # App Service PE
  'privatelink.documents.azure.com',       # Cosmos SQL PE
  'privatelink.services.ai.azure.com',     # Foundry PE
  'privatelink.fabric.microsoft.com'       # Optional — Fabric PE (only if customer wants Fabric over private link)
)
foreach ($z in $zones) {
  az network private-dns zone create --resource-group $RG --name $z
  az network private-dns link vnet create `
    --resource-group $RG `
    --zone-name $z `
    --name "$($z -replace '\.','-')-link" `
    --virtual-network $VNET `
    --registration-enabled false
}
```

> ✅ **Milestone 5**: see [Test 5](#test-5--networking-shell).

---

## 6. Module — Azure Cosmos DB (User Directory)

### 6.1 Create the account + database + container

```powershell
$RG       = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$LOCATION = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location
$short    = "abc1"
$COSMOS   = "cosmos-fabriciq-$short"

az cosmosdb create `
  --name $COSMOS `
  --resource-group $RG `
  --kind GlobalDocumentDB `
  --locations regionName=$LOCATION failoverPriority=0 isZoneRedundant=False `
  --default-consistency-level Session `
  --enable-free-tier false `
  --public-network-access Enabled   # leave Enabled for now; flip in Section 11

az cosmosdb sql database create  --account-name $COSMOS --resource-group $RG --name fabriciq
az cosmosdb sql container create --account-name $COSMOS --resource-group $RG `
  --database-name fabriciq --name users --partition-key-path /email --throughput 400
```

### 6.2 Surface the endpoint to App Service later

The endpoint URL `https://<COSMOS>.documents.azure.com:443/` is pushed into the API web app's `AUTH_COSMOS_ENDPOINT` app setting by [scripts/setup_private_networking.ps1](../scripts/setup_private_networking.ps1) and workflow `04-dataflow-deploy-api.yml`. Nothing to do here — just note the value.

### 6.3 Data-plane RBAC

Granted automatically by [scripts/setup_private_networking.ps1](../scripts/setup_private_networking.ps1) (assigns **Cosmos DB Built-in Data Contributor** to the API web app's system-assigned MI). Do **not** use account keys — the API only uses `DefaultAzureCredential`.

> ✅ **Milestone 6**: see [Test 6](#test-6--cosmos-db).

---

## 7. Module — App Service (Plan, API Web App, UI Web App)

### 7.1 App Service Plan (Linux, S1)

`Standard S1` is the **minimum** SKU that supports Regional VNet Integration. `B1` will fail when the integration is later attempted.

```powershell
$RG    = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$short = "abc1"
$PLAN  = "asp-fabriciq-$short"

az appservice plan create `
  --name $PLAN --resource-group $RG `
  --is-linux --sku S1 --location (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location
```

### 7.2 API web app (Python 3.12)

```powershell
$APIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.api.name

az webapp create --resource-group $RG --plan $PLAN --name $APIAPP --runtime "PYTHON|3.12"
az webapp identity assign --resource-group $RG --name $APIAPP    # system-assigned MI for Foundry + Cosmos

# Baseline app settings — workflow 04 will push the AUTH_* and FOUNDRY_* on first deploy.
az webapp config appsettings set --resource-group $RG --name $APIAPP --settings `
  SCM_DO_BUILD_DURING_DEPLOYMENT=false `
  ENABLE_ORYX_BUILD=false `
  WEBSITES_CONTAINER_START_TIME_LIMIT=1800 `
  WEBSITES_PORT=8000

az webapp config set --resource-group $RG --name $APIAPP `
  --linux-fx-version "PYTHON|3.12" `
  --startup-file "bash /home/site/wwwroot/startup.sh"
```

### 7.3 UI web app (Node 20)

```powershell
$UIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.ui.name

az webapp create --resource-group $RG --plan $PLAN --name $UIAPP --runtime "NODE|20-lts"
az webapp identity assign --resource-group $RG --name $UIAPP

az webapp config appsettings set --resource-group $RG --name $UIAPP --settings `
  SCM_DO_BUILD_DURING_DEPLOYMENT=false `
  ENABLE_ORYX_BUILD=false `
  WEBSITE_NODE_DEFAULT_VERSION=~20
```

### 7.4 Capture the API system-assigned MI

```powershell
$MI = az webapp identity show --resource-group $RG --name $APIAPP --query principalId -o tsv
# Update deployments/config/azure.config.json → managedIdentity.appServicePrincipalId
```

> ✅ **Milestone 7**: see [Test 7](#test-7--app-service-shells).

---

## 8. Module — Managed Identities & Federated Credential (GitHub OIDC)

GitHub Actions uses **OpenID Connect** to obtain a federated token, exchanged with Entra for an Azure access token. No long-lived secrets in GitHub.

### 8.1 Create two user-assigned managed identities

```powershell
$RG       = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$LOCATION = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).location

# 1. Used by GitHub Actions for deploys (OIDC subject = repo branch)
az identity create --name gha-foundry-privatevnet-oidc      --resource-group $RG --location $LOCATION

# 2. Used by the API web app at runtime if you prefer UAMI over system-assigned MI
#    (Optional — the API code accepts either; system-assigned is the default in Section 7.)
az identity create --name msi-fdryvnetgwapi-eastus          --resource-group $RG --location $LOCATION
```

> The script names match the defaults in [scripts/bootstrap_github_secrets_and_rbac.ps1](../scripts/bootstrap_github_secrets_and_rbac.ps1). If your customer's naming convention differs, pass `-GithubOidcIdentityName` and `-RuntimeUserAssignedIdentityName` to that script.

### 8.2 Federated identity credential

The federated credential binds `gha-foundry-privatevnet-oidc` to a specific GitHub repo + ref. The bootstrap script in [Section 10](#10-module--configure-github-repository-secrets-vars-rbac) creates it automatically; if you want to do it manually first:

```powershell
$repo = "<YourOrg>/Fabric-IQ-Ontology-Parts-Shortages"
az identity federated-credential create `
  --name github-actions-main `
  --resource-group $RG `
  --identity-name gha-foundry-privatevnet-oidc `
  --issuer "https://token.actions.githubusercontent.com" `
  --subject "repo:${repo}:ref:refs/heads/main" `
  --audiences "api://AzureADTokenExchange"
```

> ✅ **Milestone 8**: see [Test 8](#test-8--managed-identities--oidc).

---

## 9. Module — Microsoft Entra ID App Registrations (API + UI SPA)

Two app registrations are required:

| App | Purpose | Auth flow |
|---|---|---|
| `fabriciq-shortages-api` | Exposes the `access_as_user` delegated scope. API validates Entra tokens with this app's audience. | Bearer token consumer |
| `fabriciq-shortages-ui-spa` | The Angular SPA. Requests the API scope via PKCE. | Auth Code + PKCE |

### 9.1 Run the bootstrap script

This single script creates both app registrations, the API scope, the API client secret, the HS256 OTP signing key, and updates **all** UI/API config files. It is idempotent — re-runnable if any step fails midway.

```powershell
# From C:\fabriciq\Fabric-IQ-Ontology-Parts-Shortages on the VM
pwsh -File scripts\bootstrap_entra_auth.ps1 `
  -SmtpHost smtp.sendgrid.net `
  -SmtpPort 587 `
  -SmtpUsername apikey `
  -SmtpFrom "fabriciq-noreply@<customer-domain>" `
  -SmtpPasswordEnvVar SENDGRID_KEY
```

Before running, set the SMTP password as an env var **on the VM** (never as a script argument — it would end up in command history):

```powershell
$env:SENDGRID_KEY = '<sendgrid-api-key>'
# Or omit -SmtpHost entirely; the API falls back to writing OTP codes to api/data/otp-log.json (dev-only).
```

### 9.2 What the script does

1. Creates `fabriciq-shortages-api` if missing; exposes scope `access_as_user`; mints client secret (1-year expiry).
2. Creates `fabriciq-shortages-ui-spa` if missing; sets SPA redirect URIs (production UI URL + localhost dev URIs); pre-authorizes the UI app to consume the API scope.
3. Generates a 64-byte HS256 key for OTP JWTs (`AUTH_JWT_SIGNING_KEY`).
4. Writes app IDs + URIs back into [api/config/auth.config.json](../api/config/auth.config.json) and all four Angular profiles under `src/config/`.
5. Pushes every `AUTH_*` secret to the GitHub repo via `gh secret set` (unless `-SkipSecretUpload`).

### 9.3 Grant tenant admin consent (manual, one-time)

The script cannot grant tenant-wide admin consent itself — the customer's tenant admin must click the button:

1. [https://entra.microsoft.com](https://entra.microsoft.com) → **App registrations** → `fabriciq-shortages-ui-spa` → **API permissions**.
2. Click **Grant admin consent for &lt;customer-tenant&gt;**.
3. Repeat for `fabriciq-shortages-api` if any new Microsoft Graph permissions were added.

> ✅ **Milestone 9**: see [Test 9](#test-9--entra-app-registrations).

---

## 10. Module — Configure GitHub Repository (Secrets, Vars, RBAC)

### 10.1 Sign in as the customer's repo admin

```powershell
gh auth login --hostname github.com --git-protocol https --web
gh auth status
gh repo view   # verify you're on the right fork
```

### 10.2 Run the consolidated RBAC + secrets bootstrap

```powershell
pwsh -File scripts\bootstrap_github_secrets_and_rbac.ps1
```

This script reads `deployments/config/azure.config.json` and performs **all** of the following in one idempotent pass:

| Step | What | Why |
|---|---|---|
| 1 | Federated credential `github-actions-main` on UAMI `gha-foundry-privatevnet-oidc` | GitHub OIDC token exchange |
| 2 | RBAC: `Contributor` on RG → UAMI | Workflows can deploy ARM/Bicep + app settings |
| 3 | RBAC: `User Access Administrator` on RG → UAMI | Workflow 07 can self-grant Cognitive Services OpenAI User |
| 4 | RBAC: `Cognitive Services OpenAI User` on Foundry project → runtime UAMI | API can call gpt-4.1 |
| 5 | Fabric workspace access: UAMI added as **Admin** | Workflow 03 can deploy notebooks |
| 6 | App Service Regional VNet Integration: API + UI → `snet-appservice` | Same-VNet routing |
| 7 | Private endpoint for API in `snet-private-endpoints` + DNS zone group | API not reachable from public internet (after Section 11) |
| 8 | Locks API to deny public, leaves UI public | Defense in depth |
| 9 | `gh secret set` for every required secret (see table below) | Workflows pick them up automatically |

### 10.3 Complete secret + variable inventory

| Scope | Name | Source | Used by |
|---|---|---|---|
| Secret | `AZURE_CLIENT_ID` | bootstrap script | All workflows (Azure OIDC login) |
| Secret | `AZURE_TENANT_ID` | bootstrap script | All workflows |
| Secret | `AZURE_SUBSCRIPTION_ID` | bootstrap script | All workflows |
| Secret | `AZURE_RESOURCE_GROUP` | bootstrap script | 04, 05 |
| Secret | `AZURE_WEBAPP_NAME` | bootstrap script | 05 (UI deploy) |
| Secret | `AZURE_WEBAPP_PUBLISH_PROFILE` | bootstrap script | 05 (fallback path) |
| Secret | `AZURE_API_WEBAPP_NAME` | bootstrap script | 04 (API deploy) |
| Secret | `AZURE_API_WEBAPP_PUBLISH_PROFILE` | bootstrap script | 04 (fallback path) |
| Secret | `API_PRIVATE_FQDN` | manual: `https://<APIAPP>.privatelink.azurewebsites.net` | 05 — UI proxy target |
| Secret | `FABRIC_API_ENDPOINT` | bootstrap script | 05 — written into UI config |
| Secret | `FABRIC_UI_BASE_URL` | bootstrap script | 05 |
| Secret | `AZURE_FOUNDRY_PROJECT_RESOURCE_ID` | bootstrap script | 07 |
| Secret | `AZURE_FOUNDRY_PRIVATE_ENDPOINT_RESOURCE_ID` | bootstrap script | 07 (optional) |
| Secret | `AZURE_FOUNDRY_PRIVATE_DNS_ZONE_ID` | bootstrap script | 07 (optional) |
| Secret | `AZURE_FOUNDRY_UAMI_PRINCIPAL_ID` | bootstrap script | 07 |
| Secret | `AUTH_JWT_SIGNING_KEY` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_ENTRA_TENANT_ID` | `bootstrap_entra_auth.ps1` | 04, 05 |
| Secret | `AUTH_ENTRA_API_CLIENT_ID` | `bootstrap_entra_auth.ps1` | 04, 05 |
| Secret | `AUTH_ENTRA_API_CLIENT_SECRET` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_ENTRA_API_APP_ID_URI` | `bootstrap_entra_auth.ps1` | 04, 05 |
| Secret | `AUTH_ENTRA_API_SCOPE` | `bootstrap_entra_auth.ps1` | 05 |
| Secret | `AUTH_ENTRA_UI_CLIENT_ID` | `bootstrap_entra_auth.ps1` | 04, 05 |
| Secret | `AUTH_SMTP_HOST` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_SMTP_PORT` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_SMTP_USERNAME` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_SMTP_PASSWORD` | `gh secret set AUTH_SMTP_PASSWORD --body '<key>'` (manual) | 04 |
| Secret | `AUTH_SMTP_FROM` | `bootstrap_entra_auth.ps1` | 04 |
| Secret | `AUTH_COSMOS_ENDPOINT` | `setup_private_networking.ps1` | 04 |
| Secret | `AUTH_COSMOS_DATABASE` | manual: `fabriciq` | 04 |
| Secret | `AUTH_COSMOS_CONTAINER` | manual: `users` | 04 |
| Variable | `FOUNDRY_PROJECT_ENDPOINT` | manual; matches `azure.config.json` | 04 |
| Variable | `FOUNDRY_MODEL_DEPLOYMENT` | manual; `gpt-4.1` | 04 |
| Variable | `FOUNDRY_INFERENCE_ENDPOINT` | manual (optional override) | 04 |
| Variable | `FABRIC_DATAAGENT_CONNECTION_ID` | manual (optional, for Fabric data agent tool) | 07 |

> Set the manual entries with `gh secret set <NAME> --body "<value>"` / `gh variable set <NAME> --body "<value>"`.

### 10.4 RBAC commands at a glance

If you ever need to re-run **only** the RBAC parts of the bootstrap (e.g. after rotating an identity), here are the raw commands:

```powershell
$RG       = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup
$SUB      = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).subscriptionId
$RG_SCOPE = "/subscriptions/$SUB/resourceGroups/$RG"

$oidc    = az identity show -g $RG -n gha-foundry-privatevnet-oidc | ConvertFrom-Json
$runtime = az identity show -g $RG -n msi-fdryvnetgwapi-eastus      | ConvertFrom-Json
$fdryProj= az cognitiveservices account show -g $RG -n fdry-fabriciq-abc1 | ConvertFrom-Json

# Deploy identity
az role assignment create --assignee-object-id $oidc.principalId    --assignee-principal-type ServicePrincipal --role "Contributor"                 --scope $RG_SCOPE
az role assignment create --assignee-object-id $oidc.principalId    --assignee-principal-type ServicePrincipal --role "User Access Administrator"   --scope $RG_SCOPE

# Runtime identity → Foundry
az role assignment create --assignee-object-id $runtime.principalId --assignee-principal-type ServicePrincipal --role "Cognitive Services OpenAI User" --scope $fdryProj.id

# API web app system-assigned MI → Cosmos data plane (added by setup_private_networking.ps1, shown here for reference)
$cosmosId = az cosmosdb show -g $RG -n cosmos-fabriciq-abc1 --query id -o tsv
$apiMi    = az webapp identity show -g $RG -n fabriciq-ps-api-abc1 --query principalId -o tsv
az cosmosdb sql role assignment create `
  --account-name cosmos-fabriciq-abc1 --resource-group $RG `
  --scope $cosmosId `
  --principal-id $apiMi `
  --role-definition-id 00000000-0000-0000-0000-000000000002    # Cosmos DB Built-in Data Contributor
```

> ✅ **Milestone 10**: see [Test 10](#test-10--github-repo-secrets--rbac).

---

## 11. Module — Private Networking Lockdown

Run this **after** the application is verified working end-to-end (i.e. after [Section 13](#13-module--application-deployment-workflows-0108) and Test 13). The script flips public access **off** on the API; if smoke tests don't pass beforehand, you lock yourself out.

```powershell
# 1. First-pass — integrate VNets + create PEs, but leave public access ON.
pwsh -File scripts\setup_private_networking.ps1 -UpgradePlan -SetGitHubSecret

# 2. Verify the UI can reach the API through the VNet (Test 13).

# 3. Final lockdown — disable publicNetworkAccess on the API.
pwsh -File scripts\setup_private_networking.ps1 -DisablePublic
```

What this does (idempotent, each step is gated by an existence check):

1. Upgrades the App Service Plan to **S1** if it was Basic/Free.
2. Adds Regional VNet Integration on UI + API into `snet-appservice`.
3. Creates a Private Endpoint for the API in `snet-private-endpoints` + DNS zone group on `privatelink.azurewebsites.net`.
4. Creates a Private Endpoint for Cosmos DB in `snet-private-endpoints` + DNS zone group on `privatelink.documents.azure.com`.
5. Grants the API web app's system-assigned MI the **Cosmos DB Built-in Data Contributor** role at scope `dbs/fabriciq`.
6. Pushes `AUTH_COSMOS_ENDPOINT` to GitHub repo secrets (so workflow 04 sets it as an App Service app setting on the next deploy).
7. (When `-DisablePublic`) Sets `--public-network-access Disabled` on the API web app and Cosmos account.

Optional — repeat for Foundry private endpoint if the customer requires Foundry-over-private-link:

```powershell
az network private-endpoint create `
  --name pe-foundry-$short `
  --resource-group $RG `
  --vnet-name $VNET --subnet snet-private-endpoints `
  --private-connection-resource-id (az cognitiveservices account show -g $RG -n fdry-fabriciq-$short --query id -o tsv) `
  --group-id account `
  --connection-name "pe-foundry-$short-conn"

az network private-endpoint dns-zone-group create `
  --resource-group $RG --endpoint-name pe-foundry-$short `
  --name foundry-zonegroup `
  --private-dns-zone (az network private-dns zone show -g $RG -n privatelink.services.ai.azure.com --query id -o tsv) `
  --zone-name privatelink-services-ai-azure-com
```

> ✅ **Milestone 11**: see [Test 11](#test-11--private-networking-lockdown).

---

## 12. Module — Foundry Agent Provisioning

Three prompt agents are provisioned in the Foundry project:

| Agent name | Tool | Purpose |
|---|---|---|
| `fabric-data-agent` | Microsoft Fabric data agent (preview) | NL → OneLake queries |
| `foundry-orchestrator` | None (chat only) | Cross-agent coordination |
| `chat-assistant` | None | General business chat over the model |

### 12.1 Provision via workflow (recommended)

```powershell
gh workflow run "07-dataflow-deploy-foundry-agents" --ref main
gh run watch
```

### 12.2 Or provision manually from the VM

```powershell
$env:FOUNDRY_PROJECT_ENDPOINT      = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).foundry.projectEndpoint
$env:FOUNDRY_MODEL_DEPLOYMENT      = "gpt-4.1"
$env:FABRIC_DATAAGENT_CONNECTION_ID = "<optional — full ARM ID of the Fabric data agent connection>"

pwsh -File scripts\provision_foundry_agents.ps1
```

The script is **create-if-missing** — it probes each agent first and skips mutation if it exists. Use `-FailOnError` in CI to surface real provisioning failures.

> ✅ **Milestone 12**: see [Test 12](#test-12--foundry-agents).

---

## 13. Module — Application Deployment (Workflows 01–08)

### 13.1 Trigger the full pipeline

```powershell
# From the deployment VM
git push origin main         # any commit to main triggers 01 → 04 → 05 → 06 on path filters

# Or trigger explicitly:
gh workflow run "04-dataflow-deploy-api"   --ref main
gh workflow run "05-dataflow-deploy-ui"    --ref main
gh workflow run "03-dataflow-deploy-fabric" --ref main
gh workflow run "06-dataflow-smoke-test"   --ref main
gh run list --limit 10
```

### 13.2 Workflow execution order

```
01 — Validate (Angular build, Python compile, YAML lint)
   │
   ├─→ 02 — Model train (only if OneLake extracts exist)
   ├─→ 03 — Deploy Fabric items (notebooks, semantic model, reports)
   ├─→ 04 — Deploy API (vendored Python wheels, Kudu zipdeploy)
   ├─→ 05 — Deploy UI (Angular build, Express host, Kudu zipdeploy)
   └─→ 07 — Provision Foundry agents (manual trigger; see Section 12)
        │
        └─→ 06 — Smoke tests (UI 200, API /health 200, config contract)
             │
             └─→ 08 — Populate Lakehouse from customer CSVs (manual)
```

### 13.3 If GitHub Actions is blocked (no billing)

See [Appendix A](#appendix-a--manual-kudu-deploy-fallback). Every workflow step has a documented manual equivalent runnable from the deployment VM.

> ✅ **Milestone 13**: see [Test 13](#test-13--application-deployment).

---

## 14. Module — Load Customer Data into the Lakehouse

### 14.1 Two data-load paths

| Path | Source | Workflow |
|---|---|---|
| Demo / POC | Synthetic CSVs at `docs/customer-requirements/stellaris_synthetic/` | `08-dataflow-demo-populate-lakehouse.yml` |
| Real customer | Customer-supplied CSVs (must follow 20-table schema) | `08-dataflow-demo-populate-lakehouse.yml` with `customer_csv_directory` override |

```powershell
# Demo data (default)
gh workflow run "08-dataflow-demo-populate-lakehouse" --ref main

# Customer CSVs (drop them under fabric/data/<customer-name>/ then run)
gh workflow run "08-dataflow-demo-populate-lakehouse" --ref main `
  -f customer_csv_directory="fabric/data/contoso"
```

### 14.2 Manual run from the VM

```powershell
pwsh -File fabric\deploy\populate-demo-lakehouse-tables.ps1 `
  -CustomerCsvDirectory "docs\customer-requirements\stellaris_synthetic"
```

> ✅ **Milestone 14**: see [Test 14](#test-14--customer-data-load).

---

## 15. Milestone Test Cases (Per Module)

Each test takes < 2 minutes. Treat failure as a **stop-the-line** event; do not advance until green.

### Test 1 — Deployment workstation
```powershell
az account show --query "{tenant:tenantId,sub:id}" -o table   # tenant must match customer
gh auth status | Select-String "Active account: true"          # must be true
node -v; npm -v; ng version; pwsh -v; python -V; openssl version
```
**Pass:** All commands return without error; tenant ID matches customer.

### Test 2 — Resource group
```powershell
az group show --name Part-Shortages-POC --query "{name:name,location:location,state:properties.provisioningState}" -o table
```
**Pass:** `provisioningState = Succeeded`.

### Test 3 — Microsoft Fabric
```powershell
az fabric capacity show -g Part-Shortages-POC --capacity-name fabriciq-cap-abc1 --query "{state:properties.state,sku:sku.name}"
# Then in the Fabric portal:
# - Workspace exists, attached to capacity
# - Lakehouse "lh_part_shortages" exists
# - Warehouse "wh_part_shortages" exists
```
**Pass:** Capacity state `Active`; all three Fabric items reachable.

### Test 4 — Azure AI Foundry
```powershell
$RG = "Part-Shortages-POC"; $ACC = "fdry-fabriciq-abc1"
az cognitiveservices account show -g $RG -n $ACC --query "{state:properties.provisioningState,host:properties.endpoint}" -o table
az cognitiveservices account deployment list -g $RG -n $ACC --query "[].{name:name,sku:sku.name,capacity:sku.capacity}" -o table
```
**Pass:** Account `Succeeded`; deployment `gpt-4.1` listed.

### Test 5 — Networking shell
```powershell
az network vnet show -g Part-Shortages-POC -n vnet-fabriciq-abc1 --query "subnets[].{name:name,delegations:delegations[].serviceName,pePolicies:privateEndpointNetworkPolicies}"
az network private-dns zone list -g Part-Shortages-POC --query "[].{name:name,records:numberOfRecordSets}" -o table
```
**Pass:** `snet-appservice` shows `Microsoft.Web/serverFarms`; `snet-private-endpoints` shows `pePolicies=Disabled`; 3–4 DNS zones listed.

### Test 6 — Cosmos DB
```powershell
$ACC = "cosmos-fabriciq-abc1"
az cosmosdb show -g Part-Shortages-POC -n $ACC --query "{state:provisioningState,write:writeLocations[0].locationName}"
az cosmosdb sql container show -g Part-Shortages-POC --account-name $ACC --database-name fabriciq --name users --query "resource.partitionKey"
```
**Pass:** Account `Succeeded`; partition key `/email`.

### Test 7 — App Service shells
```powershell
$RG = "Part-Shortages-POC"
az webapp show -g $RG -n fabriciq-ps-api-abc1 --query "{state:state,runtime:siteConfig.linuxFxVersion,mi:identity.principalId}"
az webapp show -g $RG -n fabriciq-ps-ui-abc1  --query "{state:state,runtime:siteConfig.linuxFxVersion,mi:identity.principalId}"
```
**Pass:** Both `state=Running`; runtimes `PYTHON|3.12` and `NODE|20-lts`; MI principal IDs are non-null GUIDs.

### Test 8 — Managed identities + OIDC
```powershell
$RG = "Part-Shortages-POC"
az identity show -g $RG -n gha-foundry-privatevnet-oidc --query "{client:clientId,principal:principalId}"
az identity federated-credential list -g $RG --identity-name gha-foundry-privatevnet-oidc --query "[].{name:name,subject:subject}" -o table
```
**Pass:** UAMI exists; federated credential `github-actions-main` with subject `repo:<org>/<repo>:ref:refs/heads/main`.

### Test 9 — Entra app registrations
```powershell
az ad app list --display-name fabriciq-shortages-api     --query "[0].{id:appId,uri:identifierUris[0]}"
az ad app list --display-name fabriciq-shortages-ui-spa --query "[0].{id:appId,redirects:spa.redirectUris}"
```
**Pass:** Both apps exist; API has `api://<guid>` identifier URI; SPA redirect URIs include production UI URL + localhost dev URIs.

### Test 10 — GitHub repo secrets + RBAC
```powershell
gh secret list                                              # must include every name from Section 10.3
gh variable list                                            # must include FOUNDRY_PROJECT_ENDPOINT, FOUNDRY_MODEL_DEPLOYMENT
$oidc = (az identity show -g Part-Shortages-POC -n gha-foundry-privatevnet-oidc --query principalId -o tsv)
az role assignment list --assignee $oidc --query "[].{role:roleDefinitionName,scope:scope}" -o table
```
**Pass:** All required secrets present; at minimum `Contributor` and `User Access Administrator` on the RG for the OIDC UAMI.

### Test 11 — Private networking lockdown
```powershell
# From the deployment VM (which is inside the VNet, or peered)
nslookup fabriciq-ps-api-abc1.azurewebsites.net           # must return a 10.1.2.x private IP
curl.exe -s -o NUL -w "%{http_code}" https://fabriciq-ps-api-abc1.azurewebsites.net/health   # 200

# From any laptop on the public internet (outside the VNet)
curl.exe -s -o NUL -w "%{http_code}" https://fabriciq-ps-api-abc1.azurewebsites.net/health   # 403 or connection refused
```
**Pass:** Private IP resolves; in-VNet curl returns 200; off-VNet curl is blocked.

### Test 12 — Foundry agents
```powershell
$ENDPOINT = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).foundry.projectEndpoint
$TOKEN    = az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv
$h        = @{ Authorization = "Bearer $TOKEN" }
Invoke-RestMethod -Headers $h -Uri "$ENDPOINT/agents?api-version=2025-05-15-preview" -Method GET |
  Select-Object -ExpandProperty data | Select-Object name, model
```
**Pass:** Three agents listed: `fabric-data-agent`, `foundry-orchestrator`, `chat-assistant`, each bound to `gpt-4.1`.

### Test 13 — Application deployment
```powershell
# Public UI
curl.exe -s -o NUL -w "%{http_code}" https://fabriciq-ps-ui-abc1.azurewebsites.net/                   # 200
# API health via UI proxy
curl.exe -s -o NUL -w "%{http_code}" https://fabriciq-ps-ui-abc1.azurewebsites.net/api/health          # 200
# Auth metadata
curl.exe -s https://fabriciq-ps-ui-abc1.azurewebsites.net/api/auth/meta | ConvertFrom-Json | Select-Object entraTenantId,otpEnabled
# Auth-gated endpoint without a token (must be 401, not 404 — proves the route is registered + protected)
curl.exe -s -o NUL -w "%{http_code}" https://fabriciq-ps-ui-abc1.azurewebsites.net/api/mlops/drift-status   # 401
# OpenAPI route registration
curl.exe -s https://fabriciq-ps-ui-abc1.azurewebsites.net/api/openapi.json | ConvertFrom-Json | Select-Object -ExpandProperty paths | Get-Member -Type NoteProperty | Where-Object Name -like '/mlops/*'
```
**Pass:** All checks return the expected status codes; OpenAPI surfaces the `/mlops/*` routes.

### Test 14 — Customer data load
Open the UI in a browser (logged in as `app_owner`):
1. Navigate to **Shortages Cockpit** → cards render with non-zero counts.
2. **Data Sources → OneLake Tables** → 20 tables listed with row counts > 0.
3. **AI Agents → Fabric Data Agent** → ask "show me the latest 5 shortages for plant US01" → response is sourced from OneLake (not "I don't know").

**Pass:** All three checks succeed.

### Test 15 — Auth flows
1. **External user (OTP):** visit `/login`, enter `external.tester@example.com`, receive email, paste 6-digit code, land on `/home`. Confirm session badge shows external user, role `business_user`.
2. **Internal user (Entra):** visit `/login`, click **Sign in with Microsoft**, complete Entra prompt, land on `/home`. Confirm role from seed (e.g. `app_owner` for `myaacoub@microsoft.com` analogue).
3. **Role guard:** as a `business_user`, attempt `/admin/users` → blocked with redirect to a permitted section.

**Pass:** All three flows complete; no console errors; role chrome reflects each user's permissions.

---

## 16. Customer Sign-Off Checklist

| Area | Item | Owner | Signed |
|---|---|---|---|
| Foundation | Resource group, naming, tags approved | Customer architect | ☐ |
| Foundation | Deployment VM access handed over (RDP or Bastion) | Customer IT | ☐ |
| Fabric | Capacity SKU + workspace + lakehouse + warehouse approved | Customer data lead | ☐ |
| Foundry | gpt-4.1 deployment quota approved & live | Customer AI lead | ☐ |
| Networking | VNet CIDR, DNS zone names approved | Customer net-ops | ☐ |
| Networking | Private endpoints verified (Test 11) | Customer net-ops | ☐ |
| Identity | API + UI app registrations live, admin consent granted | Customer IAM | ☐ |
| Identity | Managed identities + federated credential live | Customer IAM | ☐ |
| Identity | Seed user list (app_owner / admin / business_user / it_user) approved | Customer security | ☐ |
| Data | Customer CSVs loaded, row counts approved (Test 14) | Customer data lead | ☐ |
| Functional | All milestone tests 1–15 green | Customer test lead | ☐ |
| Operational | GitHub secrets rotated to customer-owned values | Customer IT | ☐ |
| Operational | Bootstrap engineer's break-glass account removed | Customer IT | ☐ |
| Operational | Deployment VM tear-down plan documented | Customer IT | ☐ |
| Documentation | This guide handed over with all `<customer-...>` placeholders resolved | Deployment engineer | ☐ |

---

## Appendix A — Manual Kudu Deploy Fallback

Use this when GitHub Actions is unavailable (billing issue, restricted egress, audit hold) and you need to deploy from the VM directly.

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

### A.2 UI (Angular + Express) — POSIX zip via `scripts\_pack_ui_zip.ps1`

```powershell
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
$UIAPP = (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).apps.ui.name
$TOKEN = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
curl.exe -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/zip" `
  --data-binary "@ui-dist\ui-package.zip" --max-time 300 `
  "https://$UIAPP.scm.azurewebsites.net/api/zipdeploy?isAsync=true&clean=true"
```

### A.3 Single-file hot-fix via Kudu VFS

```powershell
$APIAPP = "fabriciq-ps-api-abc1"
$TOKEN  = az account get-access-token --resource https://management.core.windows.net/ --query accessToken -o tsv
$file   = "api\main.py"
$dest   = "https://$APIAPP.scm.azurewebsites.net/api/vfs/site/wwwroot/main.py"

Invoke-RestMethod -Method Put `
  -Uri $dest `
  -Headers @{ Authorization = "Bearer $TOKEN"; "If-Match" = "*" } `
  -ContentType "application/octet-stream" `
  -InFile $file

az webapp restart -g (Get-Content deployments\config\azure.config.json | ConvertFrom-Json).resourceGroup -n $APIAPP
```

---

## Appendix B — GitHub Actions Billing & Operational Notes

- **GitHub Actions requires active billing** on the customer org. If billing fails, all workflow runs queue indefinitely with no clear error in the UI. Confirm at `https://github.com/organizations/<org>/billing` before first deploy.
- Free public-repo minutes do **not** apply if the repo is private and the org's spending limit is set to `$0`.
- **Workaround during a billing outage:** the deployment VM can run every step manually using [Appendix A](#appendix-a--manual-kudu-deploy-fallback) — but you lose the audit trail of workflow runs. Re-run the workflows after billing is restored to capture the canonical history.
- Workflow concurrency is set to **1 per branch** on deploy workflows to prevent racing Kudu deployments. Do not push back-to-back commits to `main` during a deploy.

---

## Appendix C — Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `az login` returns `AADSTS50020` | The user account is not a member of the customer tenant | Use `--use-device-code` and an external user; or have the customer add the deploy account as a guest with the right roles |
| `gh secret set` returns 403 | `gh` token missing `admin:repo_hook` scope | `gh auth refresh -s admin:repo_hook,repo,workflow` |
| Workflow 04 fails with `GLIBC_2.33 not found` | CI runner pulled `manylinux_2_34` wheels (Ubuntu 24.04 default) | Confirm workflow YAML still pins `--platform manylinux_2_28_x86_64` — do not edit |
| Workflow 05 deploys but UI 404s on every route | `index.html` placed flat at wwwroot root (Windows zip bug) | Confirm `scripts\_pack_ui_zip.ps1` (POSIX paths) was used, not `Compress-Archive` |
| API responds 200 on `/health` but 500 on protected routes after lockdown | API web app MI never got Cosmos role | Re-run `setup_private_networking.ps1` — step 5 is idempotent |
| Foundry agent calls return `403 InvalidApiKey` | Runtime MI missing `Cognitive Services OpenAI User` on project scope | Re-run `bootstrap_github_secrets_and_rbac.ps1` |
| `Az webapp deploy --async true` hangs ~11 min then false-fails | Az CLI does a sync warmup probe even in async mode | Use the raw Kudu `curl` in Appendix A.1 (returns 202 in <60s) |
| Fabric workflow 03 cannot reach workspace | "Allow service principals to use Fabric APIs" disabled on tenant | Fabric tenant admin enables it; or downgrades workflow 03 to PAT-based auth |
| UI redirects to `/login` after Entra success | `API_PRIVATE_FQDN` secret is empty/placeholder ("-", "null") | `gh secret set API_PRIVATE_FQDN --body "https://<APIAPP>.privatelink.azurewebsites.net"` then re-deploy UI |

---

**Document version:** 1.0
**Last updated:** alongside this guide's first commit
**Maintained by:** Fabric IQ platform team
**Source of truth for resource names:** [deployments/config/azure.config.json](../deployments/config/azure.config.json)
