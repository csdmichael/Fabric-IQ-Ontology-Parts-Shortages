<#
.SYNOPSIS
    Provisions all Azure infrastructure for a Fabric IQ Parts Shortages deployment.

.DESCRIPTION
    Reads deployments/config/azure.config.json as the single source of truth and provisions
    everything that is NOT a manual prerequisite (RG, Fabric capacity, Foundry account):

      1. Virtual Network + 2 subnets (App Service integration, private endpoints)
      2. 4 private DNS zones (azurewebsites, documents, services.ai, cognitiveservices) + VNet links
      3. App Service plan (Linux B3)
      4. 2 Web Apps (API Python 3.12, UI Node 20 LTS) with system-assigned managed identities
      5. Cosmos DB account (Standard, single region, public for now) + database + 3 containers
             (users, audit, agentchat — see deployments/config/azure.config.json)
      6. 2 User-assigned managed identities (one for GitHub OIDC, one for runtime Foundry access)
      7. Writes the API system-MI principalId back to deployments/config/azure.config.json

    Idempotent: every step checks for existing resources and only creates when missing.

    Prerequisites:
      - az CLI signed in to the target tenant + subscription
      - Resource group, Fabric capacity, and Foundry project already created manually
      - deployments/config/azure.config.json edited with the resource names + tenant/subscription IDs

.PARAMETER ConfigPath
    Path to azure.config.json (default: deployments/config/azure.config.json).

.PARAMETER WhatIf
    Print the resources that would be created without actually creating them.

.PARAMETER RecreateMismatchedContainers
    Cosmos containers cannot have their partition key changed after creation.
    When this switch is set, any existing container whose partition key does
    not match azure.config.json is DELETED and recreated. WARNING: this is
    destructive — all documents in the container are lost. Default is
    warn-only.

.EXAMPLE
    pwsh -File scripts/deploy/01_provision_infra.ps1

.EXAMPLE
    pwsh -File scripts/deploy/01_provision_infra.ps1 -WhatIf
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = 'deployments/config/azure.config.json',
    [switch]$WhatIf,
    [switch]$RecreateMismatchedContainers
)

$ErrorActionPreference = 'Stop'

# ----------------------------------------------------------------------------
# Load + validate config
# ----------------------------------------------------------------------------
if (-not (Test-Path $ConfigPath)) {
    throw "Config file not found: $ConfigPath. Copy azure.config.template.json and edit the placeholders."
}
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json

foreach ($p in @('subscriptionId','tenantId','resourceGroup','location')) {
    if ([string]::IsNullOrWhiteSpace($cfg.$p) -or $cfg.$p -like '<*>') {
        throw "$ConfigPath is missing required field '$p' (or still has a placeholder)."
    }
}
foreach ($p in @('plan','apps','networking','cosmos','identities','foundry')) {
    if (-not $cfg.$p) { throw "$ConfigPath is missing required block '$p'. Refresh from azure.config.template.json." }
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw 'Azure CLI (az) is required. Install from https://aka.ms/installazcli.'
}

# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host (' ' + $Title) -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

function Invoke-Az {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
    if ($WhatIf) {
        Write-Host "[WhatIf] az $($Args -join ' ')" -ForegroundColor Yellow
        return
    }
    Write-Host ">> az $($Args -join ' ')" -ForegroundColor DarkGray
    & az @Args --only-show-errors
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI command failed: az $($Args -join ' ')"
    }
}

function Get-AzJson {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
    $raw = & az @Args --only-show-errors 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $raw) { return $null }
    try { return ($raw | ConvertFrom-Json) } catch { return $null }
}

function Test-Exists {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
    $null = & az @Args --only-show-errors 2>$null
    return ($LASTEXITCODE -eq 0)
}

$rg   = $cfg.resourceGroup
$loc  = $cfg.location
$sub  = $cfg.subscriptionId

Invoke-Az account set --subscription $sub

# Ensure resource group exists (manual prerequisite -- but create if missing for convenience).
if (-not (Test-Exists group show --name $rg)) {
    Write-Host "Resource group '$rg' does not exist -- creating in $loc..." -ForegroundColor Yellow
    Invoke-Az group create --name $rg --location $loc
} else {
    Write-Host "Resource group '$rg' exists." -ForegroundColor DarkGray
}

# ----------------------------------------------------------------------------
# 1. VNet + subnets
# ----------------------------------------------------------------------------
Write-Section '1. VNet + subnets'

$vnetName     = $cfg.networking.vnet.name
$vnetPrefix   = $cfg.networking.vnet.addressPrefix
$appSubnet    = $cfg.networking.subnets.appservice.name
$appSubnetCidr= $cfg.networking.subnets.appservice.addressPrefix
$peSubnet     = $cfg.networking.subnets.privateEndpoints.name
$peSubnetCidr = $cfg.networking.subnets.privateEndpoints.addressPrefix

if (-not (Test-Exists network vnet show --name $vnetName --resource-group $rg)) {
    Invoke-Az network vnet create --resource-group $rg --name $vnetName --address-prefix $vnetPrefix --location $loc
} else {
    Write-Host "VNet '$vnetName' exists." -ForegroundColor DarkGray
}

# App Service integration subnet (delegated to Microsoft.Web/serverFarms).
if (-not (Test-Exists network vnet subnet show --vnet-name $vnetName --resource-group $rg --name $appSubnet)) {
    Invoke-Az network vnet subnet create `
        --vnet-name $vnetName --resource-group $rg `
        --name $appSubnet --address-prefix $appSubnetCidr `
        --delegations Microsoft.Web/serverFarms
} else {
    Write-Host "Subnet '$appSubnet' exists." -ForegroundColor DarkGray
}

# Private endpoint subnet (privateEndpointNetworkPolicies must be Disabled).
if (-not (Test-Exists network vnet subnet show --vnet-name $vnetName --resource-group $rg --name $peSubnet)) {
    Invoke-Az network vnet subnet create `
        --vnet-name $vnetName --resource-group $rg `
        --name $peSubnet --address-prefix $peSubnetCidr `
        --disable-private-endpoint-network-policies true
} else {
    Write-Host "Subnet '$peSubnet' exists." -ForegroundColor DarkGray
    Invoke-Az network vnet subnet update --vnet-name $vnetName --resource-group $rg --name $peSubnet --disable-private-endpoint-network-policies true
}

# ----------------------------------------------------------------------------
# 2. Private DNS zones + VNet links
# ----------------------------------------------------------------------------
Write-Section '2. Private DNS zones'

foreach ($zone in $cfg.networking.privateDnsZones) {
    if (-not (Test-Exists network private-dns zone show --resource-group $rg --name $zone)) {
        Invoke-Az network private-dns zone create --resource-group $rg --name $zone
    } else {
        Write-Host "Private DNS zone '$zone' exists." -ForegroundColor DarkGray
    }

    $linkName = ($zone -replace '\.', '-') + '-link'
    if (-not (Test-Exists network private-dns link vnet show --resource-group $rg --zone-name $zone --name $linkName)) {
        Invoke-Az network private-dns link vnet create `
            --resource-group $rg --zone-name $zone --name $linkName `
            --virtual-network $vnetName --registration-enabled false
    } else {
        Write-Host "Zone link '$linkName' exists." -ForegroundColor DarkGray
    }
}

# ----------------------------------------------------------------------------
# 3. App Service plan (Linux B3)
# ----------------------------------------------------------------------------
Write-Section '3. App Service plan'

$planName = $cfg.plan.name
$planSku  = $cfg.plan.sku

if (-not (Test-Exists appservice plan show --name $planName --resource-group $rg)) {
    $planArgs = @('appservice','plan','create','--resource-group',$rg,'--name',$planName,'--sku',$planSku,'--location',$loc)
    if ($cfg.plan.linux) { $planArgs += '--is-linux' }
    Invoke-Az @planArgs
} else {
    Write-Host "App Service plan '$planName' exists." -ForegroundColor DarkGray
}

# ----------------------------------------------------------------------------
# 4. Web apps (API + UI) with system-assigned MIs
# ----------------------------------------------------------------------------
Write-Section '4. Web Apps'

function Set-WebAppResource {
    param([string]$Name, [string]$Runtime)
    if (-not (Test-Exists webapp show --name $Name --resource-group $rg)) {
        Invoke-Az webapp create --resource-group $rg --plan $planName --name $Name --runtime $Runtime
    } else {
        Write-Host "Web app '$Name' exists." -ForegroundColor DarkGray
    }
    # Ensure system-assigned MI is enabled (no-op if already on).
    Invoke-Az webapp identity assign --resource-group $rg --name $Name
}

Set-WebAppResource -Name $cfg.apps.api.name -Runtime $cfg.apps.api.runtime
Set-WebAppResource -Name $cfg.apps.ui.name  -Runtime $cfg.apps.ui.runtime

# ----------------------------------------------------------------------------
# 4b. Observability: Log Analytics workspace + Application Insights
#     Backs agent tracing + per-user usage telemetry (api/telemetry.py). The
#     API emits one AppTraces row + one AppDependencies span per /agents/chat
#     call, tagged with the caller's user id, so usage can be reported by user
#     in KQL / Power BI (deployments/kql/agent-usage-by-user.kql).
# ----------------------------------------------------------------------------
Write-Section '4b. Observability (Log Analytics + App Insights)'

$appInsightsConnStr = ''
if ($cfg.observability -and $cfg.observability.logAnalyticsWorkspace -and $cfg.observability.applicationInsights) {
    $lawName = $cfg.observability.logAnalyticsWorkspace
    $aiName  = $cfg.observability.applicationInsights

    # The app-insights commands live in an az CLI extension; install on demand.
    if (-not (Test-Exists extension show --name application-insights)) {
        Invoke-Az extension add --name application-insights
    }

    # Log Analytics workspace (backs the workspace-based App Insights component).
    if (-not (Test-Exists monitor log-analytics workspace show --resource-group $rg --workspace-name $lawName)) {
        Invoke-Az monitor log-analytics workspace create --resource-group $rg --workspace-name $lawName --location $loc
    } else {
        Write-Host "Log Analytics workspace '$lawName' exists." -ForegroundColor DarkGray
    }

    $lawId = ''
    $lawJson = Get-AzJson monitor log-analytics workspace show --resource-group $rg --workspace-name $lawName
    if ($lawJson -and $lawJson.id) { $lawId = $lawJson.id }

    # Workspace-based Application Insights component.
    if (-not (Test-Exists monitor app-insights component show --app $aiName --resource-group $rg)) {
        $aiArgs = @('monitor','app-insights','component','create','--app',$aiName,'--location',$loc,'--resource-group',$rg,'--application-type','web')
        if ($lawId) { $aiArgs += @('--workspace', $lawId) }
        Invoke-Az @aiArgs
    } else {
        Write-Host "Application Insights '$aiName' exists." -ForegroundColor DarkGray
    }

    $aiJson = Get-AzJson monitor app-insights component show --app $aiName --resource-group $rg
    if ($aiJson -and $aiJson.connectionString) { $appInsightsConnStr = $aiJson.connectionString }
} else {
    Write-Host "No 'observability' block in config; skipping App Insights provisioning." -ForegroundColor DarkGray
}

# Apply baseline app settings the API needs even before bootstrap_entra.
$cosmosEndpoint = "https://$($cfg.cosmos.accountName).documents.azure.com:443/"
$apiSettings = @(
    "SCM_DO_BUILD_DURING_DEPLOYMENT=false",
    "ENABLE_ORYX_BUILD=false",
    "WEBSITES_CONTAINER_START_TIME_LIMIT=600",
    "PYTHONPATH=/home/site/wwwroot:/home/site/wwwroot/.python_packages/lib/site-packages",
    "FOUNDRY_PROJECT_ENDPOINT=$($cfg.foundry.projectEndpoint)",
    "FOUNDRY_MODEL_DEPLOYMENT=$($cfg.foundry.modelDeployment)",
    "AUTH_COSMOS_ENDPOINT=$cosmosEndpoint",
    "AUTH_COSMOS_DATABASE=$($cfg.cosmos.databaseName)"
)
if ($appInsightsConnStr) {
    # Enables api/telemetry.py to export agent traces + usage logs to Log Analytics.
    $apiSettings += "APPLICATIONINSIGHTS_CONNECTION_STRING=$appInsightsConnStr"
}
Invoke-Az webapp config appsettings set --resource-group $rg --name $cfg.apps.api.name --settings @apiSettings

$uiSettings = @(
    "SCM_DO_BUILD_DURING_DEPLOYMENT=false",
    "WEBSITES_NODE_DEFAULT_VERSION=~20",
    "WEBSITE_VNET_ROUTE_ALL=1"
)
Invoke-Az webapp config appsettings set --resource-group $rg --name $cfg.apps.ui.name --settings @uiSettings

# Capture the API system-MI principalId so downstream scripts can grant data-plane RBAC.
$apiPrincipal = ''
if (-not $WhatIf) {
    $apiSite = Get-AzJson webapp show --name $cfg.apps.api.name --resource-group $rg
    if ($apiSite -and $apiSite.identity -and $apiSite.identity.principalId) {
        $apiPrincipal = $apiSite.identity.principalId
        Write-Host "API system-MI principalId: $apiPrincipal"
    }
}

# ----------------------------------------------------------------------------
# 5. Cosmos DB account + database + containers
# ----------------------------------------------------------------------------
Write-Section '5. Cosmos DB'

$cosmosName = $cfg.cosmos.accountName
$cosmosDb   = $cfg.cosmos.databaseName

if (-not (Test-Exists cosmosdb show --name $cosmosName --resource-group $rg)) {
    Invoke-Az cosmosdb create --resource-group $rg --name $cosmosName --locations regionName=$loc failoverPriority=0 isZoneRedundant=False --default-consistency-level Session --kind GlobalDocumentDB
} else {
    Write-Host "Cosmos account '$cosmosName' exists." -ForegroundColor DarkGray
}

if (-not (Test-Exists cosmosdb sql database show --account-name $cosmosName --resource-group $rg --name $cosmosDb)) {
    Invoke-Az cosmosdb sql database create --account-name $cosmosName --resource-group $rg --name $cosmosDb
} else {
    Write-Host "Cosmos database '$cosmosDb' exists." -ForegroundColor DarkGray
}

foreach ($container in $cfg.cosmos.containers) {
    $desiredPk = $container.partitionKey
    $existing = (Get-AzJson cosmosdb sql container show `
        --account-name $cosmosName --resource-group $rg `
        --database-name $cosmosDb --name $container.name 2>$null)
    if (-not $existing) {
        Invoke-Az cosmosdb sql container create `
            --account-name $cosmosName --resource-group $rg --database-name $cosmosDb `
            --name $container.name --partition-key-path $desiredPk --throughput 400
        continue
    }

    $actualPk = $null
    try {
        $pkPaths = $existing.resource.partitionKey.paths
        if ($pkPaths -and $pkPaths.Count -gt 0) { $actualPk = $pkPaths[0] }
    } catch { $actualPk = $null }

    if ($actualPk -ne $desiredPk) {
        $msg = "Cosmos container '$($container.name)' has partitionKey '$actualPk' but config wants '$desiredPk'."
        if ($RecreateMismatchedContainers) {
            Write-Host "$msg -- recreating (DESTRUCTIVE; -RecreateMismatchedContainers was set)." -ForegroundColor Yellow
            Invoke-Az cosmosdb sql container delete `
                --account-name $cosmosName --resource-group $rg --database-name $cosmosDb `
                --name $container.name --yes
            Invoke-Az cosmosdb sql container create `
                --account-name $cosmosName --resource-group $rg --database-name $cosmosDb `
                --name $container.name --partition-key-path $desiredPk --throughput 400
        } else {
            Write-Host "$msg Skipping; re-run with -RecreateMismatchedContainers to drop+recreate." -ForegroundColor Yellow
        }
    } else {
        Write-Host "Cosmos container '$($container.name)' exists (PK $actualPk)." -ForegroundColor DarkGray
    }
}

# ----------------------------------------------------------------------------
# 6. User-assigned managed identities
# ----------------------------------------------------------------------------
Write-Section '6. User-Assigned Managed Identities'

function Set-UamiResource([string]$Name) {
    if (-not (Test-Exists identity show --name $Name --resource-group $rg)) {
        Invoke-Az identity create --resource-group $rg --name $Name --location $loc
    } else {
        Write-Host "UAMI '$Name' exists." -ForegroundColor DarkGray
    }
}

Set-UamiResource -Name $cfg.identities.githubOidc.name
Set-UamiResource -Name $cfg.identities.runtime.name

# Attach the runtime UAMI to the API web app so the API can mint Foundry tokens.
if (-not $WhatIf) {
    $runtimeId = (Get-AzJson identity show --resource-group $rg --name $cfg.identities.runtime.name).id
    Invoke-Az webapp identity assign --resource-group $rg --name $cfg.apps.api.name --identities $runtimeId
}

# ----------------------------------------------------------------------------
# 7. Persist API system-MI principalId back to azure.config.json
# ----------------------------------------------------------------------------
if (-not $WhatIf -and $apiPrincipal) {
    Write-Section '7. Updating azure.config.json with API managed identity'
    $live = Get-Content $ConfigPath -Raw | ConvertFrom-Json
    if (-not $live.managedIdentity) {
        $live | Add-Member -NotePropertyName managedIdentity -NotePropertyValue ([pscustomobject]@{})
    }
    $live.managedIdentity | Add-Member -NotePropertyName appServicePrincipalId -NotePropertyValue $apiPrincipal -Force
    $live | ConvertTo-Json -Depth 12 | Set-Content -Path $ConfigPath -Encoding UTF8
    Write-Host "Wrote managedIdentity.appServicePrincipalId = $apiPrincipal"
}

# ----------------------------------------------------------------------------
# Summary + smoke checks
# ----------------------------------------------------------------------------
Write-Section 'DONE -- Infrastructure provisioned'
Write-Host "  Resource group : $rg"
Write-Host "  Location       : $loc"
Write-Host "  VNet           : $vnetName ($vnetPrefix)"
Write-Host "  Plan           : $planName ($planSku Linux)"
Write-Host "  API web app    : $($cfg.apps.api.name)"
Write-Host "  UI web app     : $($cfg.apps.ui.name)"
Write-Host "  Cosmos         : $cosmosName / $cosmosDb"
Write-Host "  OIDC UAMI      : $($cfg.identities.githubOidc.name)"
Write-Host "  Runtime UAMI   : $($cfg.identities.runtime.name)"
Write-Host ''
Write-Host 'Smoke tests:' -ForegroundColor Green
Write-Host "  az webapp show --name $($cfg.apps.api.name) --resource-group $rg --query state -o tsv   # expect: Running"
Write-Host "  az webapp show --name $($cfg.apps.ui.name)  --resource-group $rg --query state -o tsv   # expect: Running"
Write-Host "  az cosmosdb show --name $cosmosName --resource-group $rg --query provisioningState -o tsv  # expect: Succeeded"
Write-Host "  curl -sI https://$($cfg.apps.ui.name).azurewebsites.net/  # expect HTTP 200 or 403 (no app yet)"
Write-Host ''
Write-Host 'Next: scripts/deploy/02_bootstrap_identity.ps1' -ForegroundColor Cyan
