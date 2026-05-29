<#
.SYNOPSIS
    Idempotently create every non-customer-input OneLake Delta table the
    Fabric-IQ ML pipeline writes (4 pred_* + 7 ml_* tables, optionally 4
    ml_config_* tables).

.DESCRIPTION
    Customer-input tables (zspm_shortages, supplier, marc, mbew, ...,
    rpt_purchase_orders, zt_iplm_*) are EXPLICITLY NOT created here -- those
    must be supplied by the customer. This script only ensures the ML
    output (mlout) and optionally ML config (mlcfg) tables exist with the
    correct typed schemas so the first training run can write to them
    without errors.

    All work is delegated to scripts/ensure_ml_output_tables.py which uses
    deltalake.write_deltalake -- the same primitive the runtime pipeline
    uses -- so the on-disk format is guaranteed identical. PowerShell here
    handles: authentication preflight, dependency installation,
    parameter wiring, and exit-code propagation.

.PARAMETER WorkspaceId
    Fabric workspace GUID. Defaults to the value in
    deployments/config/deployment.target.json.

.PARAMETER LakehouseId
    Lakehouse GUID. Defaults to the value in deployment.target.json.

.PARAMETER LakehouseName
    Friendly lakehouse name. Used if the GUID is missing. Defaults to the
    value in deployment.target.json.

.PARAMETER Schema
    OneLake schema for output tables. 'dbo' (default) works on flat
    lakehouses. 'mlout' (or similar) only works on schema-enabled
    lakehouses.

.PARAMETER ConfigSchema
    Schema for ml_config_* when -IncludeConfig is set. Ignored on flat
    lakehouses (falls back to dbo automatically).

.PARAMETER IncludeConfig
    Also ensure the 4 ml_config_* tables (model_selection,
    feature_engineering, action_paths, training_params). By default
    config lives in Cosmos only, so this is OFF.

.PARAMETER DryRun
    Print the dispatch list without writing any Delta tables.

.PARAMETER SkipInstall
    Skip the `pip install` preflight (assume deltalake + azure-identity
    are already on PATH for the active Python).

.EXAMPLE
    .\ensure_ml_output_tables.ps1

    Ensure pred_* + ml_* exist under dbo. Reads workspace/lakehouse from
    deployment.target.json.

.EXAMPLE
    .\ensure_ml_output_tables.ps1 -Schema mlout -IncludeConfig

    Schema-enabled lakehouse: create mlout.pred_* + mlout.ml_* +
    mlcfg.ml_config_*.

.NOTES
    Requires:
      * Azure CLI logged in (az login) OR DefaultAzureCredential resolvable
        via env vars / Managed Identity. The acquired token targets
        https://storage.azure.com/.default.
      * RBAC: Contributor (or higher) on the target Lakehouse item.
      * Python 3.10+ on PATH with the standard scientific stack already
        present (pandas, pyarrow). The script installs `deltalake` and
        `azure-identity` if missing.
#>
[CmdletBinding()]
param(
    [string]$WorkspaceId,
    [string]$LakehouseId,
    [string]$LakehouseName,
    [string]$Schema = 'dbo',
    [string]$ConfigSchema = 'mlcfg',
    [switch]$IncludeConfig,
    [switch]$DryRun,
    [switch]$SkipInstall
)

$ErrorActionPreference = 'Stop'

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptRoot '..')

Write-Host "[ensure_ml_output_tables] repo root: $repoRoot"
Write-Host "[ensure_ml_output_tables] script   : $scriptRoot\ensure_ml_output_tables.py"

# ---------------------------------------------------------------------------
# Preflight: Python + pip dependencies
# ---------------------------------------------------------------------------
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
$python = if ($pythonCmd) { $pythonCmd.Source } else { $null }
if (-not $python) {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) { $python = $pyCmd.Source }
}
if (-not $python) {
    Write-Error "python (or py) not found on PATH. Install Python 3.10+ and rerun."
    exit 2
}
Write-Host "[ensure_ml_output_tables] python   : $python"

if (-not $SkipInstall) {
    Write-Host "[ensure_ml_output_tables] checking deltalake + azure-identity ..."
    $probe = & $python -c "import deltalake, azure.identity, pyarrow; print('ok')" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ensure_ml_output_tables] installing required packages ..."
        & $python -m pip install --quiet --upgrade `
            'deltalake>=0.18' 'azure-identity>=1.17' 'pyarrow>=15'
        if ($LASTEXITCODE -ne 0) {
            Write-Error "pip install failed. Re-run with -SkipInstall after fixing deps manually."
            exit 3
        }
    }
}

# ---------------------------------------------------------------------------
# Preflight: AAD token
# ---------------------------------------------------------------------------
Write-Host "[ensure_ml_output_tables] verifying AAD context ..."
$azCmd = Get-Command az -ErrorAction SilentlyContinue
if ($azCmd) {
    $acct = & az account show --output json 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $acct) {
        Write-Warning "az account show failed -- run 'az login' first or rely on Managed Identity / env vars."
    } else {
        $acctObj = $acct | ConvertFrom-Json
        Write-Host ("[ensure_ml_output_tables] az tenant : {0}" -f $acctObj.tenantId)
        Write-Host ("[ensure_ml_output_tables] az user   : {0}" -f $acctObj.user.name)
    }
} else {
    Write-Warning "Azure CLI not found -- DefaultAzureCredential will fall back to env vars / Managed Identity."
}

# ---------------------------------------------------------------------------
# Build argument list for the Python sidecar
# ---------------------------------------------------------------------------
$pyArgs = @((Join-Path $scriptRoot 'ensure_ml_output_tables.py'))
if ($WorkspaceId)    { $pyArgs += @('--workspace-id', $WorkspaceId) }
if ($LakehouseId)    { $pyArgs += @('--lakehouse-id', $LakehouseId) }
if ($LakehouseName)  { $pyArgs += @('--lakehouse-name', $LakehouseName) }
$pyArgs += @('--schema', $Schema)
$pyArgs += @('--config-schema', $ConfigSchema)
if ($IncludeConfig)  { $pyArgs += '--include-config' }
if ($DryRun)         { $pyArgs += '--dry-run' }

Write-Host ""
Write-Host "[ensure_ml_output_tables] invoking sidecar ..."
Write-Host ("[ensure_ml_output_tables] cmd: {0} {1}" -f $python, ($pyArgs -join ' '))
Write-Host ""

Push-Location $repoRoot
try {
    & $python @pyArgs
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}

Write-Host ""
if ($rc -eq 0) {
    Write-Host "[ensure_ml_output_tables] SUCCESS"
} else {
    Write-Host "[ensure_ml_output_tables] FAILED (exit=$rc)"
}
exit $rc
