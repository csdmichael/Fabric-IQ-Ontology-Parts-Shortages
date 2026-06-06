# Organize remaining Fabric workspace items (Phase 2).
#
# Folders created (in addition to existing "ML Notebooks" and "old"):
#   - Ontology v1 : v1 ontology (auto-gen graph + lakehouse + SQLEndpoint follow as children)
#   - Ontology v2 : v2 ontology (auto-gen graph + lakehouse + SQLEndpoint follow as children)
#                   + 07_materialize_business_views notebook (operationally tied to v2)
#   - Reporting   : Dashboards (2), Reports (2), SemanticModel (1)
#   - Agents      : DataAgent + OperationsAgent + 2 Reflexes
#
# Also moves the two MLExperiments (ml_design_pipeline, ml_design_smoke) into "old".
#
# Notes learned the hard way:
#  * The auto-generated `*_graph_<ontologyId>` GraphModel, `*_lh_<ontologyId>`
#    Lakehouse, and matching SQLEndpoint are CHILD items of the Ontology.
#    They are NOT independently movable - POST /items/{id}/move returns
#    400 BadRequest for them. They follow the parent Ontology automatically.
#  * Fabric rate-limits item moves aggressively (~5-6 in a burst). Pace each
#    call ~1.5s apart and retry 429 honoring Retry-After.
#
# Auth: requires FAB_TOKEN; falls back to `az account get-access-token`.

[CmdletBinding()]
param(
  [string]$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
  [switch]$WhatIf
)

$ErrorActionPreference = "Stop"

if (-not $env:FAB_TOKEN) {
  Write-Host "Acquiring Fabric token via az CLI..."
  $env:FAB_TOKEN = (& az account get-access-token --resource https://api.fabric.microsoft.com --query accessToken -o tsv 2>$null)
  if (-not $env:FAB_TOKEN) { throw "Could not acquire Fabric token. Run: az login" }
}

$base = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId"
$hdr  = @{ Authorization = "Bearer $($env:FAB_TOKEN)"; "Content-Type" = "application/json" }

function Invoke-Fabric {
  param([string]$Method, [string]$Path, $Body)
  $u = "$base$Path"
  if ($Body) {
    $json = $Body | ConvertTo-Json -Depth 10 -Compress
    return Invoke-RestMethod -Method $Method -Uri $u -Headers $hdr -Body $json
  }
  return Invoke-RestMethod -Method $Method -Uri $u -Headers $hdr
}

function Move-WithRetry {
  param([string]$ItemId, [string]$TargetFolderId, [int]$MaxAttempts = 5)
  $body = (@{ targetFolderId = $TargetFolderId } | ConvertTo-Json -Compress)
  $url  = "$base/items/$ItemId/move"
  for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
    try {
      Invoke-RestMethod -Method POST -Uri $url -Headers $hdr -Body $body | Out-Null
      return $true
    } catch {
      $code = $_.Exception.Response.StatusCode.value__
      if ($code -eq 429) {
        $retryAfter = $_.Exception.Response.Headers["Retry-After"]
        $wait = if ($retryAfter) { [int]$retryAfter } else { 5 * $attempt }
        Write-Host ("    [429]   waiting {0}s (attempt {1}/{2})" -f $wait, $attempt, $MaxAttempts) -ForegroundColor Yellow
        Start-Sleep -Seconds $wait
        continue
      }
      throw
    }
  }
  throw "Move failed after $MaxAttempts attempts (rate-limited)."
}

# ----- Inventory -----
Write-Host "`n[1/3] Inventory..." -ForegroundColor Cyan
$items   = (Invoke-Fabric GET "/items").value
$folders = (Invoke-Fabric GET "/folders").value
Write-Host ("  items={0}  folders={1}" -f $items.Count, $folders.Count)

function Get-FolderId([string]$name) { ($folders | Where-Object { $_.displayName -eq $name } | Select-Object -First 1).id }

# ----- Ensure folders -----
Write-Host "`n[2/3] Folders..." -ForegroundColor Cyan
function Ensure-Folder([string]$name) {
  $fid = Get-FolderId $name
  if ($fid) { Write-Host ("  [exists]  {0,-15} {1}" -f $name, $fid); return $fid }
  if ($WhatIf) { Write-Host ("  [WhatIf]  create {0}" -f $name); return $null }
  $r = Invoke-Fabric POST "/folders" @{ displayName = $name }
  Write-Host ("  [created] {0,-15} {1}" -f $name, $r.id)
  $script:folders += $r
  return $r.id
}

$ontV1Id    = Ensure-Folder "Ontology v1"
$ontV2Id    = Ensure-Folder "Ontology v2"
$reportsId  = Ensure-Folder "Reporting"
$agentsId   = Ensure-Folder "Agents"
$mlFolderId = Get-FolderId "ML Notebooks"   # already exists
$oldId      = Get-FolderId "old"            # already exists

# ----- Move plan -----
Write-Host "`n[3/3] Moves..." -ForegroundColor Cyan

function Find-Item([string]$type, [scriptblock]$pred) {
  $items | Where-Object { $_.type -eq $type -and (& $pred $_) }
}

$plan = @()

# --- Ontology v1 (graph + lakehouse + SQLEndpoint follow the Ontology as children)
$plan += [pscustomobject]@{ Folder="Ontology v1"; FolderId=$ontV1Id;   Item=(Find-Item "Ontology"   { param($x) $x.displayName -eq "on_part_shortages" }) }

# --- Ontology v2 (graph + lakehouse + SQLEndpoint follow the Ontology as children)
$plan += [pscustomobject]@{ Folder="Ontology v2"; FolderId=$ontV2Id;   Item=(Find-Item "Ontology"   { param($x) $x.displayName -eq "on_part_shortages_business" }) }
$plan += [pscustomobject]@{ Folder="Ontology v2"; FolderId=$ontV2Id;   Item=(Find-Item "Notebook"   { param($x) $x.displayName -eq "07_materialize_business_views" }) }

# --- Reporting
$plan += [pscustomobject]@{ Folder="Reporting";   FolderId=$reportsId; Item=(Find-Item "Dashboard"     { param($x) $x.displayName -eq "Shortages Executive Dashboard" }) }
$plan += [pscustomobject]@{ Folder="Reporting";   FolderId=$reportsId; Item=(Find-Item "Dashboard"     { param($x) $x.displayName -eq "SPM Feedback and Resolution Dashboard" }) }
$plan += [pscustomobject]@{ Folder="Reporting";   FolderId=$reportsId; Item=(Find-Item "Report"        { param($x) $x.displayName -eq "shortages-executive-report" }) }
$plan += [pscustomobject]@{ Folder="Reporting";   FolderId=$reportsId; Item=(Find-Item "Report"        { param($x) $x.displayName -eq "spm-feedback-and-resolution-report" }) }
$plan += [pscustomobject]@{ Folder="Reporting";   FolderId=$reportsId; Item=(Find-Item "SemanticModel" { param($x) $x.displayName -eq "sm_part_shortages" }) }

# --- Agents
$plan += [pscustomobject]@{ Folder="Agents";      FolderId=$agentsId;  Item=(Find-Item "DataAgent"       { param($x) $x.displayName -eq "agent_part_shortages" }) }
$plan += [pscustomobject]@{ Folder="Agents";      FolderId=$agentsId;  Item=(Find-Item "OperationsAgent" { param($x) $x.displayName -eq "opsAgent_part_shortages" }) }
$plan += [pscustomobject]@{ Folder="Agents";      FolderId=$agentsId;  Item=(Find-Item "Reflex"          { param($x) $x.displayName -eq "ApproveClearingPath" }) }
$plan += [pscustomobject]@{ Folder="Agents";      FolderId=$agentsId;  Item=(Find-Item "Reflex"          { param($x) $x.displayName -eq "DailyBrief" }) }

# --- MLExperiments -> old
$plan += [pscustomobject]@{ Folder="old";         FolderId=$oldId;     Item=(Find-Item "MLExperiment"    { param($x) $x.displayName -eq "ml_design_pipeline" }) }
$plan += [pscustomobject]@{ Folder="old";         FolderId=$oldId;     Item=(Find-Item "MLExperiment"    { param($x) $x.displayName -eq "ml_design_smoke" }) }

foreach ($p in $plan) {
  $it = $p.Item
  if (-not $it) { Write-Host ("  [missing] target item for {0} folder" -f $p.Folder) -ForegroundColor Yellow; continue }
  if (-not $p.FolderId) { Write-Host ("  [skip]    {0} (no folder id)" -f $it.displayName); continue }
  if ($it.folderId -eq $p.FolderId) { Write-Host ("  [already] {0,-50} -> {1}" -f $it.displayName, $p.Folder); continue }
  if ($WhatIf) {
    Write-Host ("  [WhatIf]  {0,-15} {1,-50} -> {2}" -f $it.type, $it.displayName, $p.Folder)
    continue
  }
  try {
    Move-WithRetry -ItemId $it.id -TargetFolderId $p.FolderId | Out-Null
    Write-Host ("  [moved]   {0,-15} {1,-50} -> {2}" -f $it.type, $it.displayName, $p.Folder)
  } catch {
    Write-Host ("  [error]   {0}: {1}" -f $it.displayName, $_.Exception.Message) -ForegroundColor Yellow
  }
  Start-Sleep -Milliseconds 1500   # pace to avoid Fabric move rate limit
}

Write-Host "`nDone." -ForegroundColor Green
