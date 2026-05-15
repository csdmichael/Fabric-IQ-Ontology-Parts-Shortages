param(
    [string]$TargetConfigPath = "fabric/config/deployment.target.json",
    [string]$RuntimeConfigPath = "fabric/config/runtime.config.json",
    [switch]$WhatIf
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-JsonFile {
    param([string]$Path)
    if (-not (Test-Path -Path $Path)) {
        throw "Configuration file not found: $Path"
    }

    return Get-Content -Path $Path -Raw | ConvertFrom-Json
}

function Invoke-PowerBiApi {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Token,
        [object]$Body = $null
    )

    $headers = @{ Authorization = "Bearer $Token" }
    if ($null -eq $Body) {
        return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers
    }

    return Invoke-RestMethod -Method $Method -Uri $Url -Headers $headers -Body ($Body | ConvertTo-Json -Depth 10) -ContentType "application/json"
}

function Get-FabricItemByName {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Token
    )

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $response = Invoke-PowerBiApi -Method "GET" -Url $url -Token $Token
    return $response.value | Where-Object { $_.displayName -eq $DisplayName } | Select-Object -First 1
}

function Ensure-FabricItem {
    param(
        [string]$WorkspaceId,
        [string]$DisplayName,
        [string]$Type,
        [string]$Token,
        [bool]$DryRun
    )

    $existing = Get-FabricItemByName -WorkspaceId $WorkspaceId -DisplayName $DisplayName -Token $Token
    if ($null -ne $existing) {
        Write-Host "Exists: $Type '$DisplayName' (id: $($existing.id))" -ForegroundColor Green
        return $existing
    }

    if ($DryRun) {
        Write-Host "[WhatIf] Would create $Type '$DisplayName'" -ForegroundColor Yellow
        return $null
    }

    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items"
    $body = @{
        displayName = $DisplayName
        type = $Type
    }

    $created = Invoke-PowerBiApi -Method "POST" -Url $url -Token $Token -Body $body
    Write-Host "Created: $Type '$DisplayName'" -ForegroundColor Cyan
    return $created
}

$target = Get-JsonFile -Path $TargetConfigPath
$runtime = Get-JsonFile -Path $RuntimeConfigPath

if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
    throw "Azure CLI not found. Install Azure CLI and sign in before deployment."
}

Write-Host "Setting Azure subscription context..." -ForegroundColor Cyan
az account set --subscription $target.subscriptionId | Out-Null

Write-Host "Requesting Power BI/Fabric access token..." -ForegroundColor Cyan
$token = az account get-access-token --resource "https://analysis.windows.net/powerbi/api" --query accessToken -o tsv
if (-not $token) {
    throw "Unable to acquire access token. Run 'az login --tenant $($target.tenantId)' and retry."
}

Write-Host "Validating workspace access..." -ForegroundColor Cyan
$workspace = Invoke-PowerBiApi -Method "GET" -Url "https://api.powerbi.com/v1.0/myorg/groups/$($target.workspaceId)" -Token $token
if ($workspace.id -ne $target.workspaceId) {
    throw "Workspace validation failed for $($target.workspaceId)."
}

Write-Host "Workspace resolved: $($workspace.name)" -ForegroundColor Green
Write-Host "Power BI URL: $($target.powerBiUrl)" -ForegroundColor DarkGray

$dryRun = [bool]$WhatIf

Write-Host "Ensuring Fabric core items..." -ForegroundColor Cyan
Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.lakehouse -Type "Lakehouse" -Token $token -DryRun $dryRun | Out-Null
Ensure-FabricItem -WorkspaceId $target.workspaceId -DisplayName $runtime.workspace.warehouse -Type "Warehouse" -Token $token -DryRun $dryRun | Out-Null

$artifactRoot = Resolve-Path "fabric"
$packagePath = Join-Path $artifactRoot "deploy/fabric-components-package.zip"

if ($dryRun) {
    Write-Host "[WhatIf] Would package deployment artifacts to $packagePath" -ForegroundColor Yellow
} else {
    if (Test-Path $packagePath) {
        Remove-Item -Path $packagePath -Force
    }

    Push-Location $artifactRoot
    try {
        tar.exe -acf "$packagePath" "sql" "ontology" "notebooks" "config"
    } finally {
        Pop-Location
    }

    Write-Host "Packaged artifacts: $packagePath" -ForegroundColor Green
}

Write-Host "Deployment bootstrap complete." -ForegroundColor Green
Write-Host "Next: Execute SQL in warehouse using fabric/sql/create_lakehouse_tables.sql and run notebooks under fabric/notebooks." -ForegroundColor White
