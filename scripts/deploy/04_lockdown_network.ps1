<#
.SYNOPSIS
    Locks down the API to private networking and grants Cosmos data-plane RBAC.

.DESCRIPTION
    Two-pass wrapper around scripts/setup_private_networking.ps1:

      PASS 1 (wiring): runs without -DisablePublic so VNet integration + private endpoint + Cosmos
                       PE + Cosmos data-plane RBAC come online while the API is still
                       publicly reachable. This lets you verify the UI proxy still works.

      PASS 2 (deny):   if -ApplyDeny is provided, re-runs with -DisablePublic to set
                       publicNetworkAccess=Disabled on the API. After this, the API is only
                       reachable through the VNet (UI proxy or deployment VM).

    The script also pushes AUTH_COSMOS_ENDPOINT to GitHub secrets so the API picks up the new
    endpoint on next deploy.

    Prerequisites:
      - 01_provision_infra.ps1 + 02_bootstrap_identity.ps1 completed
      - 03_deploy_application.ps1 has shipped the UI proxy at least once (otherwise the
        operator-facing UI will break when the API goes private)

.PARAMETER ConfigPath
    Path to azure.config.json.

.PARAMETER ApplyDeny
    If set, perform PASS 2 (sets publicNetworkAccess=Disabled on the API). Without this flag,
    only PASS 1 (wiring) runs -- safe to re-run.

.EXAMPLE
    pwsh -File scripts/deploy/04_lockdown_network.ps1                  # PASS 1 only (wiring)

.EXAMPLE
    pwsh -File scripts/deploy/04_lockdown_network.ps1 -ApplyDeny       # PASS 1 + PASS 2 (full lockdown)
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = 'deployments/config/azure.config.json',
    [switch]$ApplyDeny
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $ConfigPath)) { throw "Config file not found: $ConfigPath." }
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..\..')
Push-Location $repoRoot

function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host (' ' + $Title) -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

# Build the common arg block from azure.config.json. setup_private_networking.ps1
# reads SubscriptionId / ResourceGroup / ApiAppName / UiAppName from the config too,
# but it still defaults Vnet + Cosmos account name to dev values -- override explicitly.
$commonArgs = @(
    '-AzureConfigPath', $ConfigPath,
    '-Vnet',            $cfg.networking.vnet.name,
    '-AppServiceSubnet', $cfg.networking.subnets.appservice.name,
    '-PrivateEndpointSubnet', $cfg.networking.subnets.privateEndpoints.name,
    '-CosmosAccountName', $cfg.cosmos.accountName
)

try {
    # ---- PASS 1 ----
    Write-Section '04_lockdown_network -- PASS 1 (VNet + PE wiring, public still on)'
    $args1 = @() + $commonArgs + @('-UpgradePlan', '-SetGitHubSecret')
    & pwsh -NoProfile -File scripts/setup_private_networking.ps1 @args1
    if ($LASTEXITCODE -ne 0) {
        throw "setup_private_networking.ps1 (PASS 1) failed (exit $LASTEXITCODE)."
    }

    Write-Host ''
    Write-Host 'PASS 1 complete. Smoke check before PASS 2:' -ForegroundColor Yellow
    Write-Host "  curl -sI $($cfg.apps.ui.publicUrl)/api/health    # via UI proxy through VNet integration"
    Write-Host ''

    # ---- PASS 2 ----
    if ($ApplyDeny) {
        Write-Section '04_lockdown_network -- PASS 2 (publicNetworkAccess=Disabled on API)'
        $args2 = @() + $commonArgs + @('-DisablePublic')
        & pwsh -NoProfile -File scripts/setup_private_networking.ps1 @args2
        if ($LASTEXITCODE -ne 0) {
            throw "setup_private_networking.ps1 (PASS 2) failed (exit $LASTEXITCODE)."
        }
    } else {
        Write-Host 'PASS 2 skipped. Re-run with -ApplyDeny to set publicNetworkAccess=Disabled on the API.' -ForegroundColor DarkYellow
    }
} finally {
    Pop-Location
}

$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
Write-Section 'DONE -- Network configured'
Write-Host 'Smoke tests:' -ForegroundColor Green
Write-Host "  # From your laptop (outside the VNet) -- after PASS 2 should be 403"
Write-Host "  curl -sI $($cfg.apps.api.publicUrl)/health"
Write-Host ''
Write-Host "  # From the deployment VM (inside VNet) or via UI proxy -- should be 200"
Write-Host "  curl -sI $($cfg.apps.ui.publicUrl)/api/health"
Write-Host ''
Write-Host "  az webapp show --name $($cfg.apps.api.name) --resource-group $($cfg.resourceGroup) --query publicNetworkAccess -o tsv"
Write-Host '  # expect: Disabled (after PASS 2) | Enabled (PASS 1 only)'
Write-Host ''
Write-Host 'Next: scripts/deploy/05_verify_deployment.ps1' -ForegroundColor Cyan
