<#
.SYNOPSIS
    Deploy (and optionally run) the 6 ML notebooks to Microsoft Fabric.
    Multi-select by task: classification, recommender, forecast.

.DESCRIPTION
    Thin PowerShell wrapper around scripts/publish_fabric_notebooks.py and
    scripts/run_ml_notebooks_pipeline.py.

    Each ML task owns 2 notebooks (design + prediction):
      - classification : 01_ml_design_risk_classifier      + 04_ml_prediction_risk_classifier
      - recommender    : 02_ml_design_action_recommender   + 05_ml_prediction_action_recommender
      - forecast       : 03_ml_design_demand_forecast      + 06_ml_prediction_demand_forecast

    With no -Tasks, all 6 are published AND the publisher's legacy-notebook
    cleanup runs. With -Tasks, only the matching design+prediction notebooks
    are republished and legacy cleanup is skipped (handled by the Python flag
    --skip-delete-legacy that --tasks implies).

.PARAMETER Tasks
    Comma-separated list. Choose any combination of: classification,
    recommender, forecast. Omit to publish all 6 notebooks.

.PARAMETER RunAfterDeploy
    After publish completes, also kick off scripts/run_ml_notebooks_pipeline.py
    which executes the DAG (Phase 1 design parallel, Phase 2 prediction
    parallel, Phase 3 demand-forecast prediction last because it rebuilds
    ml.pred_shortage_insights).

.PARAMETER WaitMinutes
    Per-notebook wait budget passed to run_ml_notebooks_pipeline.py.
    Default 90.

.PARAMETER PollSeconds
    Status poll interval passed to run_ml_notebooks_pipeline.py.
    Default 30.

.PARAMETER WorkspaceId
.PARAMETER LakehouseId
.PARAMETER LakehouseName
    Optional overrides; default to deployments/config/deployment.target.json.

.PARAMETER DryRun
    Pass --dry-run to the publisher (re-injects lakehouse header on disk,
    no Fabric REST calls).

.EXAMPLE
    .\deploy_ml_notebooks.ps1
        Publish all 6 notebooks. Delete legacy notebooks. Do not run.

.EXAMPLE
    .\deploy_ml_notebooks.ps1 -Tasks forecast
        Republish only 03 + 06. Skip legacy cleanup.

.EXAMPLE
    .\deploy_ml_notebooks.ps1 -Tasks classification,recommender -RunAfterDeploy
        Republish 01,02,04,05; then run the DAG (which will phase
        correctly: 01+02 parallel -> 04+05 parallel; skips 03 + 06).

.EXAMPLE
    .\deploy_ml_notebooks.ps1 -RunAfterDeploy -WaitMinutes 120
        Full 6-notebook deploy + full DAG run with 2-hour per-notebook
        budget.

.NOTES
    Requires: az login already done; DefaultAzureCredential resolvable
    to a principal that holds Fabric Workspace 'Contributor' or higher.
#>
[CmdletBinding()]
param(
    [ValidateSet('classification', 'recommender', 'forecast')]
    [string[]]$Tasks,

    [switch]$RunAfterDeploy,
    [int]$WaitMinutes = 90,
    [int]$PollSeconds = 30,

    [string]$WorkspaceId,
    [string]$LakehouseId,
    [string]$LakehouseName,

    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot   = Resolve-Path (Join-Path $scriptRoot '..')

# ---------------------------------------------------------------------------
# Resolve python (PS 5.1 compatible — no ?. operator)
# ---------------------------------------------------------------------------
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
$python = if ($pyCmd) { $pyCmd.Source } else { $null }
if (-not $python) {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    $python = if ($pyCmd) { $pyCmd.Source } else { $null }
}
if (-not $python) {
    Write-Error 'python (or py) not found on PATH. Install Python 3.10+ and rerun.'
    exit 2
}
Write-Host "[deploy_ml_notebooks] python      : $python"
Write-Host "[deploy_ml_notebooks] repo root   : $repoRoot"

# ---------------------------------------------------------------------------
# Publish step
# ---------------------------------------------------------------------------
$publishArgs = @((Join-Path $scriptRoot 'publish_fabric_notebooks.py'))
if ($WorkspaceId)    { $publishArgs += @('--workspace-id',   $WorkspaceId) }
if ($LakehouseId)    { $publishArgs += @('--lakehouse-id',   $LakehouseId) }
if ($LakehouseName)  { $publishArgs += @('--lakehouse-name', $LakehouseName) }
if ($DryRun)         { $publishArgs += '--dry-run' }
if ($Tasks)          { $publishArgs += @('--tasks', ($Tasks -join ',')) }

if ($Tasks) {
    Write-Host ("[deploy_ml_notebooks] tasks      : {0}" -f ($Tasks -join ', '))
} else {
    Write-Host '[deploy_ml_notebooks] tasks      : ALL 6 notebooks (+ legacy cleanup)'
}

Push-Location $repoRoot
try {
    Write-Host ''
    Write-Host '[deploy_ml_notebooks] === publish ==='
    & $python @publishArgs
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}

if ($rc -ne 0) {
    Write-Host ''
    Write-Host "[deploy_ml_notebooks] FAILED publish (exit=$rc)"
    exit $rc
}

if (-not $RunAfterDeploy) {
    Write-Host ''
    Write-Host '[deploy_ml_notebooks] DONE (publish only). Re-run with -RunAfterDeploy to execute the DAG.'
    exit 0
}

# ---------------------------------------------------------------------------
# Run-after-deploy step
# ---------------------------------------------------------------------------
# Map -Tasks selection onto run_ml_notebooks_pipeline.py's --skip flag.
# Skip the design+prediction pair for every task the user did NOT select.
$allTasks = @('classification', 'recommender', 'forecast')
$skipNotebooks = @()
if ($Tasks) {
    $unselected = $allTasks | Where-Object { $_ -notin $Tasks }
    foreach ($t in $unselected) {
        switch ($t) {
            'classification' {
                $skipNotebooks += '01_ml_design_risk_classifier'
                $skipNotebooks += '04_ml_prediction_risk_classifier'
            }
            'recommender' {
                $skipNotebooks += '02_ml_design_action_recommender'
                $skipNotebooks += '05_ml_prediction_action_recommender'
            }
            'forecast' {
                $skipNotebooks += '03_ml_design_demand_forecast'
                $skipNotebooks += '06_ml_prediction_demand_forecast'
            }
        }
    }
}

$runArgs = @(
    (Join-Path $scriptRoot 'run_ml_notebooks_pipeline.py'),
    '--wait-minutes', $WaitMinutes,
    '--poll-seconds', $PollSeconds
)
if ($WorkspaceId) { $runArgs += @('--workspace-id', $WorkspaceId) }
if ($skipNotebooks.Count -gt 0) {
    $runArgs += @('--skip', ($skipNotebooks -join ','))
}

Push-Location $repoRoot
try {
    Write-Host ''
    Write-Host '[deploy_ml_notebooks] === run DAG ==='
    if ($skipNotebooks.Count -gt 0) {
        Write-Host ("[deploy_ml_notebooks] skipping    : {0}" -f ($skipNotebooks -join ', '))
    }
    & $python @runArgs
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}

Write-Host ''
if ($rc -eq 0) {
    Write-Host '[deploy_ml_notebooks] SUCCESS (publish + DAG run complete)'
} else {
    Write-Host "[deploy_ml_notebooks] FAILED DAG run (exit=$rc)"
}
exit $rc
