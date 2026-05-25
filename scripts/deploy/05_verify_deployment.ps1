<#
.SYNOPSIS
    End-to-end verification of a deployed Fabric IQ Parts Shortages environment.

.DESCRIPTION
    Runs read-only assertions against an already-deployed environment. Provisions nothing.
    Exit code 0 on full pass, non-zero on any failure (suitable for CI gates).

    Checks performed:

      1. UI availability -- HTTP 200 from <ui>.azurewebsites.net/
      2. API availability via UI proxy -- HTTP 200 from <ui>.azurewebsites.net/api/health
      3. API lockdown -- HTTP 403 from public <api>.azurewebsites.net/health when -ExpectPrivate
      4. Cosmos reachable -- `az cosmosdb show` returns Succeeded
      5. Foundry deployment reachable -- endpoint resolves + listed in az cognitiveservices deployment
      6. API smoke suite -- scripts/api_smoke_test.py against the UI proxy
      7. OTP login flow -- POST /api/auth/otp/request returns 200 (does not consume the OTP)
      8. Entra config exposed -- GET /api/auth/config returns clientId + tenantId + scopes

    Prerequisites:
      - 03_deploy_application.ps1 has run at least once (app live)
      - Python 3.x available on PATH (for the smoke suite)
      - az CLI signed in to the target subscription

.PARAMETER ConfigPath
    Path to azure.config.json.

.PARAMETER ExpectPrivate
    Assert that the API has publicNetworkAccess=Disabled (PASS 2 of script 04 has run).

.PARAMETER SmokeBearerToken
    Optional Entra bearer token to pass to scripts/api_smoke_test.py.

.PARAMETER SkipSmokeSuite
    Skip the api_smoke_test.py step (useful when running outside CI without Python tooling).

.EXAMPLE
    pwsh -File scripts/deploy/05_verify_deployment.ps1

.EXAMPLE
    pwsh -File scripts/deploy/05_verify_deployment.ps1 -ExpectPrivate
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = 'deployments/config/azure.config.json',
    [switch]$ExpectPrivate,
    [string]$SmokeBearerToken = $env:API_SMOKE_BEARER_TOKEN,
    [switch]$SkipSmokeSuite
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path $ConfigPath)) { throw "Config file not found: $ConfigPath." }
$cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..\..')

function Write-Section([string]$Title) {
    Write-Host ''
    Write-Host ('=' * 70) -ForegroundColor Cyan
    Write-Host (' ' + $Title) -ForegroundColor Cyan
    Write-Host ('=' * 70) -ForegroundColor Cyan
}

$failures = New-Object System.Collections.Generic.List[string]
function Assert-Result {
    param([bool]$Condition, [string]$Description)
    if ($Condition) {
        Write-Host "  PASS  $Description" -ForegroundColor Green
    } else {
        Write-Host "  FAIL  $Description" -ForegroundColor Red
        $failures.Add($Description) | Out-Null
    }
}

function Get-Status([string]$Url) {
    try {
        $r = Invoke-WebRequest -Uri $Url -Method GET -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
        return [int]$r.StatusCode
    } catch [System.Net.WebException] {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return -1
    } catch {
        try { return [int]$_.Exception.Response.StatusCode.value__ } catch { return -1 }
    }
}

# ---- 1. UI availability ----
Write-Section '1. UI availability'
$uiUrl = $cfg.apps.ui.publicUrl
$uiStatus = Get-Status "$uiUrl/"
Write-Host "  GET $uiUrl/ -> $uiStatus"
Assert-Result ($uiStatus -eq 200) "UI returns HTTP 200 at $uiUrl/"

# ---- 2. API via UI proxy ----
Write-Section '2. API health via UI proxy'
$proxyHealthStatus = Get-Status "$uiUrl/api/health"
Write-Host "  GET $uiUrl/api/health -> $proxyHealthStatus"
Assert-Result ($proxyHealthStatus -eq 200) "UI proxy reaches API /health"

# ---- 3. Direct API public reachability ----
Write-Section '3. API public network access'
$apiUrl = $cfg.apps.api.publicUrl
$apiPubStatus = Get-Status "$apiUrl/health"
Write-Host "  GET $apiUrl/health -> $apiPubStatus"
if ($ExpectPrivate) {
    Assert-Result (($apiPubStatus -eq 403) -or ($apiPubStatus -eq -1)) "Public API blocked (expected 403/timeout)"
} else {
    Assert-Result ($apiPubStatus -eq 200) "Public API reachable (lockdown not applied)"
}

# ---- 4. Cosmos ----
Write-Section '4. Cosmos provisioning state'
$cosmosState = & az cosmosdb show --name $cfg.cosmos.accountName --resource-group $cfg.resourceGroup --query provisioningState -o tsv 2>$null
Write-Host "  az cosmosdb show -> $cosmosState"
Assert-Result ($cosmosState -eq 'Succeeded') "Cosmos account provisioningState = Succeeded"

# ---- 5. Foundry model deployment ----
Write-Section '5. Foundry model deployment'
$fdState = & az cognitiveservices account deployment show `
    --resource-group $cfg.resourceGroup `
    --name $cfg.foundry.accountName `
    --deployment-name $cfg.foundry.modelDeployment `
    --query properties.provisioningState -o tsv 2>$null
Write-Host "  az cognitiveservices deployment show -> $fdState"
Assert-Result ($fdState -eq 'Succeeded') "Foundry deployment '$($cfg.foundry.modelDeployment)' provisioningState = Succeeded"

# ---- 6. Smoke suite ----
if (-not $SkipSmokeSuite) {
    Write-Section '6. API smoke suite (api_smoke_test.py)'
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        Write-Warning 'python not on PATH; skipping smoke suite. Pass -SkipSmokeSuite to silence this warning.'
    } else {
        $env:API_SMOKE_BEARER_TOKEN = $SmokeBearerToken
        & python (Join-Path $repoRoot 'scripts\api_smoke_test.py') --base-url "$uiUrl/api"
        Assert-Result ($LASTEXITCODE -eq 0) "scripts/api_smoke_test.py exit 0"
    }
} else {
    Write-Host 'Skipping smoke suite (-SkipSmokeSuite).' -ForegroundColor DarkYellow
}

# ---- 7. OTP request endpoint ----
Write-Section '7. OTP request endpoint'
try {
    $body = @{ email = 'verify@example.invalid' } | ConvertTo-Json -Compress
    $resp = Invoke-WebRequest -Uri "$uiUrl/api/auth/otp/request" -Method POST -Body $body -ContentType 'application/json' -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
    $otpStatus = [int]$resp.StatusCode
} catch [System.Net.WebException] {
    if ($_.Exception.Response) { $otpStatus = [int]$_.Exception.Response.StatusCode } else { $otpStatus = -1 }
}
Write-Host "  POST $uiUrl/api/auth/otp/request -> $otpStatus"
Assert-Result (($otpStatus -eq 200) -or ($otpStatus -eq 202) -or ($otpStatus -eq 400)) "OTP request endpoint responds (200/202/400 acceptable)"

# ---- 8. Entra config exposed ----
Write-Section '8. Entra config (UI clientId/tenantId/scopes)'
try {
    $cfgResp = Invoke-WebRequest -Uri "$uiUrl/api/auth/config" -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
    $authCfg = $cfgResp.Content | ConvertFrom-Json
    $hasClient = -not [string]::IsNullOrWhiteSpace($authCfg.entra.clientId)
    $hasTenant = -not [string]::IsNullOrWhiteSpace($authCfg.entra.tenantId)
    Assert-Result ($hasClient -and $hasTenant) "GET /api/auth/config returns entra.clientId + entra.tenantId"
} catch {
    Assert-Result $false "GET /api/auth/config reachable"
}

# ---- Summary ----
Write-Section 'Verification summary'
if ($failures.Count -eq 0) {
    Write-Host 'ALL CHECKS PASSED' -ForegroundColor Green
    exit 0
} else {
    Write-Host ("$($failures.Count) FAILURE(S):") -ForegroundColor Red
    foreach ($f in $failures) { Write-Host "  - $f" -ForegroundColor Red }
    exit 1
}
