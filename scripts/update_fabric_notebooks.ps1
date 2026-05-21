# Updates the 3 ML notebook items in the Fabric workspace from their local .ipynb files.
# Re-uses the helpers defined in fabric/deploy/deploy-fabric-components.ps1 without invoking
# the full deploy flow (ontology / semantic model / reports / dashboards stay untouched).

[CmdletBinding()]
param(
    [string]$TargetConfigPath = "deployments/config/deployment.target.json",
    [string[]]$NotebookNames = @(
        "01_forecasting_pipeline",
        "02_risk_classification_pipeline",
        "03_action_recommender_pipeline"
    ),
    [switch]$WhatIf
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$deployScript = Join-Path $repoRoot "fabric/deploy/deploy-fabric-components.ps1"
if (-not (Test-Path -Path $deployScript)) {
    throw "Cannot locate deploy script: $deployScript"
}

# Read the deploy script source and extract only the helper functions (skip the param block
# and main execution flow so dot-sourcing does not trigger a full deploy).
$scriptText = Get-Content -Raw -Path $deployScript
$functionPattern = '(?s)(?<=^|\n)function\s+[A-Za-z][A-Za-z0-9_\-]+\s*\{.*?\n\}'
$functions = [regex]::Matches($scriptText, $functionPattern) | ForEach-Object { $_.Value }
if (-not $functions -or $functions.Count -eq 0) {
    throw "Failed to extract helper functions from $deployScript"
}

$helperBlock = ($functions -join "`n`n")
Invoke-Expression $helperBlock

$targetFullPath = if ([System.IO.Path]::IsPathRooted($TargetConfigPath)) { $TargetConfigPath } else { Join-Path $repoRoot $TargetConfigPath }
$target = Get-JsonFile -Path $targetFullPath
$workspaceId = $null
if ($target.PSObject.Properties.Name -contains "workspaceId") {
    $workspaceId = [string]$target.workspaceId
}
if ([string]::IsNullOrWhiteSpace($workspaceId) -and ($target.PSObject.Properties.Name -contains "fabricItems") -and ($target.fabricItems.PSObject.Properties.Name -contains "workspaceId")) {
    $workspaceId = [string]$target.fabricItems.workspaceId
}
if ([string]::IsNullOrWhiteSpace($workspaceId)) {
    throw "Could not read workspaceId from $targetFullPath"
}

Write-Host "Workspace: $workspaceId" -ForegroundColor Cyan

$tokenJson = & az account get-access-token --resource "https://api.fabric.microsoft.com" --output json 2>$null
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($tokenJson)) {
    throw "az account get-access-token failed. Run 'az login' first."
}
$token = ($tokenJson | ConvertFrom-Json).accessToken

$notebookDir = Join-Path $repoRoot "fabric/notebooks"
$failures = @()
foreach ($name in $NotebookNames) {
    $path = Join-Path $notebookDir "$name.ipynb"
    if (-not (Test-Path -Path $path)) {
        Write-Warning "Skipping '$name' - file not found: $path"
        $failures += $name
        continue
    }

    Write-Host "`n--- $name ---" -ForegroundColor Yellow
    $ok = Try-Ensure-NotebookItemFromIpynb -WorkspaceId $workspaceId -NotebookName $name -NotebookPath $path -Token $token -DryRun:([bool]$WhatIf) -UpdateIfExists:$true
    if (-not $ok) {
        $failures += $name
    }
}

if ($failures.Count -gt 0) {
    Write-Warning "Failed: $($failures -join ', ')"
    exit 1
}

Write-Host "`nAll notebooks updated." -ForegroundColor Green
