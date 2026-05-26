<#
.SYNOPSIS
    Configures private networking for the Fabric IQ API and Cosmos DB so the
    UI can reach the API through an App Service-hosted reverse proxy over an
    Azure VNet, and the API can reach Cosmos via a private endpoint.

.DESCRIPTION
    Idempotent script targeting the existing deployment. Runs in Windows
    PowerShell 5.1 (no PowerShell 7 features) and shells out to `az`.

    Operations performed in order (each step is idempotent):

      1. Discover the existing App Service plan SKU. If it is Basic/Free,
         optionally upgrade to Standard S1 (`-UpgradePlan`) because Basic
         does NOT support Regional VNet Integration.

      2. Add Regional VNet Integration on the API web app (and UI web app)
         using the `snet-appservice` subnet that is already delegated to
         Microsoft.Web/serverFarms.

      3. Create a private endpoint for the API in `snet-private-endpoints`
         + a privatelink.azurewebsites.net DNS zone + zone link to the VNet.

      4. Create a private endpoint for the Cosmos DB account in
         `snet-private-endpoints` + a privatelink.documents.azure.com DNS
         zone + zone link.

      5. Grant the API web app's managed identity the
         "Cosmos DB Built-in Data Contributor" role on the account.

      6. Push `AUTH_COSMOS_ENDPOINT` to GitHub repo secrets via `gh`.

      7. Optionally (`-DisablePublic`) flip the API web app to
         publicNetworkAccess=Disabled — only do this AFTER you have verified
         the UI proxy is working, otherwise you will lock yourself out.

    Each step prints what it is about to do and what command it ran so the
    script can be replayed manually if needed.

.PARAMETER SubscriptionId
    Azure subscription ID. Loaded from deployments/config/azure.config.json when omitted.

.PARAMETER ResourceGroup
    Resource group containing the app services + Cosmos account.

.PARAMETER Vnet
    VNet to integrate with. Loaded from deployments/config/azure.config.json
    (networking.vnet.name) when omitted.

.PARAMETER AppServiceSubnet
    Subnet for App Service VNet integration. Must be delegated to
    Microsoft.Web/serverFarms.

.PARAMETER PrivateEndpointSubnet
    Subnet for private endpoints. Must have privateEndpointNetworkPolicies=Disabled.

.PARAMETER ApiAppName
    Name of the API App Service.

.PARAMETER UiAppName
    Name of the UI App Service.

.PARAMETER CosmosAccountName
    Name of the Cosmos DB account.

.PARAMETER UpgradePlan
    Switch. If specified and the plan SKU is Basic/Free, upgrade to S1.

.PARAMETER DisablePublic
    Switch. If specified, disable publicNetworkAccess on the API after the
    private endpoint is wired up. Verify UI→API proxy works first!

.PARAMETER SetGitHubSecret
    Switch. If specified and `gh` CLI is available, push AUTH_COSMOS_ENDPOINT
    to GitHub repo secrets.

.EXAMPLE
    .\scripts\setup_private_networking.ps1 -UpgradePlan -SetGitHubSecret

.EXAMPLE
    .\scripts\setup_private_networking.ps1 -DisablePublic
#>

[CmdletBinding()]
param(
    [string]$SubscriptionId,
    [string]$ResourceGroup,
    [string]$Vnet,
    [string]$AppServiceSubnet,
    [string]$PrivateEndpointSubnet,
    [string]$ApiAppName,
    [string]$UiAppName,
    [string]$CosmosAccountName,
    [string]$AzureConfigPath     = 'deployments/config/azure.config.json',
    [switch]$UpgradePlan,
    [switch]$DisablePublic,
    [switch]$SetGitHubSecret
)

$ErrorActionPreference = 'Stop'

if (Test-Path $AzureConfigPath) {
    try {
        $azCfg = Get-Content $AzureConfigPath -Raw | ConvertFrom-Json
        if (-not $SubscriptionId        -and $azCfg.subscriptionId)                          { $SubscriptionId        = $azCfg.subscriptionId }
        if (-not $ResourceGroup         -and $azCfg.resourceGroup)                           { $ResourceGroup         = $azCfg.resourceGroup }
        if (-not $ApiAppName            -and $azCfg.apps.api.name)                           { $ApiAppName            = $azCfg.apps.api.name }
        if (-not $UiAppName             -and $azCfg.apps.ui.name)                            { $UiAppName             = $azCfg.apps.ui.name }
        if (-not $Vnet                  -and $azCfg.networking.vnet.name)                    { $Vnet                  = $azCfg.networking.vnet.name }
        if (-not $AppServiceSubnet      -and $azCfg.networking.subnets.appservice.name)      { $AppServiceSubnet      = $azCfg.networking.subnets.appservice.name }
        if (-not $PrivateEndpointSubnet -and $azCfg.networking.subnets.privateEndpoints.name) { $PrivateEndpointSubnet = $azCfg.networking.subnets.privateEndpoints.name }
        if (-not $CosmosAccountName     -and $azCfg.cosmos.accountName)                      { $CosmosAccountName     = $azCfg.cosmos.accountName }
    } catch {
        throw "Failed to parse ${AzureConfigPath}: $_"
    }
}

foreach ($required in @('SubscriptionId','ResourceGroup','ApiAppName','UiAppName','Vnet','AppServiceSubnet','PrivateEndpointSubnet','CosmosAccountName')) {
    if ([string]::IsNullOrWhiteSpace((Get-Variable -Name $required -ValueOnly))) {
        throw "Missing required parameter '$required'. Pass it explicitly or populate $AzureConfigPath."
    }
}

function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host (' ' + $Title) -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

function Invoke-Az {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
    Write-Host ">> az $($Args -join ' ')" -ForegroundColor DarkGray
    & az @Args
    if ($LASTEXITCODE -ne 0) {
        throw "Azure CLI command failed with exit code $LASTEXITCODE."
    }
}

function Get-AzJson {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
    Write-Host ">> az $($Args -join ' ')" -ForegroundColor DarkGray
    $raw = & az @Args 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $raw) {
        return $null
    }
    return ($raw | ConvertFrom-Json)
}

Write-Section 'Setting subscription'
Invoke-Az account set --subscription $SubscriptionId

# -----------------------------------------------------------------------------
# 1. Plan SKU check / optional upgrade
# -----------------------------------------------------------------------------
Write-Section '1. App Service plan SKU'
$apiSiteResource = Get-AzJson webapp show --name $ApiAppName --resource-group $ResourceGroup
if (-not $apiSiteResource) { throw "Web app $ApiAppName not found in $ResourceGroup." }
$planId   = $apiSiteResource.serverFarmId
$planName = Split-Path $planId -Leaf
Write-Host "API web app is on plan: $planName"

$planSku = Get-AzJson appservice plan show --name $planName --resource-group $ResourceGroup
$skuTier = $planSku.sku.tier
$skuName = $planSku.sku.name
Write-Host ("Current SKU: {0} ({1})" -f $skuTier, $skuName)

# Tiers that do NOT support Regional VNet Integration. Basic tier (B1/B2/B3)
# supports VNet integration since 2023, so it is intentionally NOT included.
$unsupportedTiers = @('Free','Shared')
$basicSmallSkus   = @('B1','B2')
if ($unsupportedTiers -contains $skuTier -or $basicSmallSkus -contains $skuName) {
    if ($UpgradePlan) {
        Write-Host 'Upgrading plan to Basic B3 (required for adequate VNet integration capacity)...'
        Invoke-Az appservice plan update --name $planName --resource-group $ResourceGroup --sku B3
    } else {
        Write-Warning "Plan SKU $skuTier/$skuName is too small for this workload."
        Write-Warning "Re-run with -UpgradePlan to upgrade to Basic B3, or upgrade manually."
        Write-Warning "Skipping VNet integration steps."
        return
    }
} else {
    Write-Host 'Plan SKU supports VNet integration. No upgrade needed.'
}

# -----------------------------------------------------------------------------
# 2. Regional VNet Integration for API + UI web apps
# -----------------------------------------------------------------------------
Write-Section '2. Regional VNet Integration'

function Add-VNetIntegration([string]$AppName) {
    $integration = Get-AzJson webapp vnet-integration list --name $AppName --resource-group $ResourceGroup
    if ($integration -and ($integration | Where-Object { $_.vnetResourceId -like "*/$Vnet/subnets/$AppServiceSubnet" })) {
        Write-Host "$AppName already integrated with $Vnet/$AppServiceSubnet"
        return
    }
    Write-Host "Adding VNet integration on $AppName ..."
    Invoke-Az webapp vnet-integration add `
        --name $AppName `
        --resource-group $ResourceGroup `
        --vnet $Vnet `
        --subnet $AppServiceSubnet
}

Add-VNetIntegration -AppName $ApiAppName
Add-VNetIntegration -AppName $UiAppName

# UI needs to route /api/* calls through the VNet to reach the API's private
# endpoint, so force outbound traffic into the VNet.
Write-Host 'Setting WEBSITE_VNET_ROUTE_ALL=1 on UI web app...'
Invoke-Az webapp config appsettings set `
    --name $UiAppName `
    --resource-group $ResourceGroup `
    --settings WEBSITE_VNET_ROUTE_ALL=1

# -----------------------------------------------------------------------------
# 3. Private endpoint for the API
# -----------------------------------------------------------------------------
Write-Section '3. Private endpoint for API'

$apiPeName  = "$ApiAppName-pe"
$apiPe      = Get-AzJson network private-endpoint show --name $apiPeName --resource-group $ResourceGroup
if ($apiPe) {
    Write-Host "Private endpoint $apiPeName already exists."
} else {
    $apiSiteId = $apiSiteResource.id
    $apiConnName = "$ApiAppName-conn"
    Invoke-Az network private-endpoint create `
        --name $apiPeName `
        --resource-group $ResourceGroup `
        --vnet-name $Vnet `
        --subnet $PrivateEndpointSubnet `
        --private-connection-resource-id $apiSiteId `
        --group-id sites `
        --connection-name $apiConnName
}

function Ensure-PrivateDnsZone([string]$ZoneName) {
    $zone = Get-AzJson network private-dns zone show --name $ZoneName --resource-group $ResourceGroup
    if ($zone) {
        Write-Host "Private DNS zone $ZoneName already present."
        return
    }
    Invoke-Az network private-dns zone create --name $ZoneName --resource-group $ResourceGroup
}

function Ensure-PrivateDnsLink([string]$ZoneName, [string]$LinkName) {
    $link = Get-AzJson network private-dns link vnet show --name $LinkName --resource-group $ResourceGroup --zone-name $ZoneName
    if ($link) {
        Write-Host "Private DNS link $LinkName already present for $ZoneName."
        return
    }
    Invoke-Az network private-dns link vnet create `
        --name $LinkName `
        --resource-group $ResourceGroup `
        --zone-name $ZoneName `
        --virtual-network $Vnet `
        --registration-enabled false
}

Ensure-PrivateDnsZone -ZoneName 'privatelink.azurewebsites.net'
Ensure-PrivateDnsLink -ZoneName 'privatelink.azurewebsites.net' -LinkName "$Vnet-link"

# Attach DNS zone group to PE so the privatelink.azurewebsites.net A record
# is auto-managed.
$dnsGroupName = 'default'
$existingDnsGroup = Get-AzJson network private-endpoint dns-zone-group show `
    --resource-group $ResourceGroup --endpoint-name $apiPeName --name $dnsGroupName
if (-not $existingDnsGroup) {
    Invoke-Az network private-endpoint dns-zone-group create `
        --resource-group $ResourceGroup `
        --endpoint-name $apiPeName `
        --name $dnsGroupName `
        --private-dns-zone privatelink.azurewebsites.net `
        --zone-name azurewebsites
}

# -----------------------------------------------------------------------------
# 4. Private endpoint for Cosmos DB
# -----------------------------------------------------------------------------
Write-Section '4. Private endpoint for Cosmos DB'

$cosmosAccount = Get-AzJson cosmosdb show --name $CosmosAccountName --resource-group $ResourceGroup
if (-not $cosmosAccount) { throw "Cosmos account $CosmosAccountName not found in $ResourceGroup." }
$cosmosId = $cosmosAccount.id

$cosmosPeName = "$CosmosAccountName-pe"
$cosmosPe = Get-AzJson network private-endpoint show --name $cosmosPeName --resource-group $ResourceGroup
if ($cosmosPe) {
    Write-Host "Private endpoint $cosmosPeName already exists."
} else {
    Invoke-Az network private-endpoint create `
        --name $cosmosPeName `
        --resource-group $ResourceGroup `
        --vnet-name $Vnet `
        --subnet $PrivateEndpointSubnet `
        --private-connection-resource-id $cosmosId `
        --group-id Sql `
        --connection-name "$CosmosAccountName-conn"
}

Ensure-PrivateDnsZone -ZoneName 'privatelink.documents.azure.com'
Ensure-PrivateDnsLink -ZoneName 'privatelink.documents.azure.com' -LinkName "$Vnet-cosmos-link"

$cosmosDnsGroup = Get-AzJson network private-endpoint dns-zone-group show `
    --resource-group $ResourceGroup --endpoint-name $cosmosPeName --name $dnsGroupName
if (-not $cosmosDnsGroup) {
    Invoke-Az network private-endpoint dns-zone-group create `
        --resource-group $ResourceGroup `
        --endpoint-name $cosmosPeName `
        --name $dnsGroupName `
        --private-dns-zone privatelink.documents.azure.com `
        --zone-name documents
}

# -----------------------------------------------------------------------------
# 5. Cosmos data-plane RBAC for the API web app
# -----------------------------------------------------------------------------
Write-Section '5. Cosmos data-plane RBAC'

# Ensure the API has a system-assigned managed identity.
$apiIdentity = $apiSiteResource.identity
if (-not $apiIdentity -or -not $apiIdentity.principalId) {
    Write-Host 'Enabling system-assigned managed identity on API web app...'
    Invoke-Az webapp identity assign --name $ApiAppName --resource-group $ResourceGroup
    $apiSiteResource = Get-AzJson webapp show --name $ApiAppName --resource-group $ResourceGroup
    $apiIdentity = $apiSiteResource.identity
}
$principalId = $apiIdentity.principalId
Write-Host "API managed identity principalId: $principalId"

# Built-in "Cosmos DB Built-in Data Contributor" data-plane role.
$cosmosRoleId = '00000000-0000-0000-0000-000000000002'
$scope = "$cosmosId/dbs/fabriciq"

$existingAssignments = Get-AzJson cosmosdb sql role assignment list `
    --account-name $CosmosAccountName --resource-group $ResourceGroup
$alreadyAssigned = $false
if ($existingAssignments) {
    foreach ($a in $existingAssignments) {
        if ($a.principalId -eq $principalId -and $a.roleDefinitionId -like "*$cosmosRoleId") {
            $alreadyAssigned = $true
            break
        }
    }
}

if ($alreadyAssigned) {
    Write-Host 'Cosmos data-plane role already assigned to API identity.'
} else {
    Invoke-Az cosmosdb sql role assignment create `
        --account-name $CosmosAccountName `
        --resource-group $ResourceGroup `
        --role-definition-id $cosmosRoleId `
        --principal-id $principalId `
        --scope $scope
}

# Push the endpoint into the API's app settings so DefaultAzureCredential knows
# where to connect (without a connection string).
$cosmosEndpoint = "https://$CosmosAccountName.documents.azure.com:443/"
Invoke-Az webapp config appsettings set `
    --name $ApiAppName `
    --resource-group $ResourceGroup `
    --settings AUTH_COSMOS_ENDPOINT=$cosmosEndpoint AUTH_COSMOS_DATABASE=fabriciq AUTH_COSMOS_CONTAINER=users

# -----------------------------------------------------------------------------
# 6. Optional: GitHub repo secret for the deploy workflow
# -----------------------------------------------------------------------------
if ($SetGitHubSecret) {
    Write-Section '6. GitHub repo secret'
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    if (-not $gh) {
        Write-Warning 'gh CLI not found on PATH. Skipping GitHub secret push.'
    } else {
        Write-Host 'Pushing AUTH_COSMOS_ENDPOINT to GitHub secrets...'
        $cosmosEndpoint | & gh secret set AUTH_COSMOS_ENDPOINT
        'fabriciq' | & gh secret set AUTH_COSMOS_DATABASE
        'users'    | & gh secret set AUTH_COSMOS_CONTAINER
    }
}

# -----------------------------------------------------------------------------
# 7. Optional hardening: disable public network access on the API
# -----------------------------------------------------------------------------
if ($DisablePublic) {
    Write-Section '7. Disable public network access on API'
    Write-Warning 'After this point, the API is reachable ONLY through the UI proxy / VNet.'
    Invoke-Az webapp update `
        --name $ApiAppName `
        --resource-group $ResourceGroup `
        --set publicNetworkAccess=Disabled
}

Write-Section 'DONE'
Write-Host 'Verify with:' -ForegroundColor Green
Write-Host "  az webapp show --name $ApiAppName  --resource-group $ResourceGroup --query 'publicNetworkAccess'"
Write-Host "  az network private-endpoint list   --resource-group $ResourceGroup --query '[].{name:name,subnet:subnet.id}' -o table"
Write-Host "  curl https://$UiAppName.azurewebsites.net/healthz"
