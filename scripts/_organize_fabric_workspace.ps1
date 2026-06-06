# Organize Fabric workspace:
#   1. Create folders "ML Notebooks" and "old"
#   2. Move 6 ML notebooks (01-06) -> "ML Notebooks"
#   3. Move lh_part_shortages_old (SQLEndpoint follows as child) -> "old"
#   4. Delete 4 orphan GraphModels and 4 orphan Lakehouses from prior ontology deploys
#
# Auth: requires FAB_TOKEN env var (Bearer token for api.fabric.microsoft.com).
# Workspace: 2b2c447d-86e1-4982-a5b6-09d2e0f3482d
#
# This script is intentionally idempotent for folder creation (skips on
# FolderDisplayNameAlreadyInUse) but DESTRUCTIVE for delete operations.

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
  } else {
    return Invoke-RestMethod -Method $Method -Uri $u -Headers $hdr
  }
}

# ----- 1. Inventory items + existing folders -----
Write-Host "`n[1/4] Inventory..." -ForegroundColor Cyan
$items = (Invoke-Fabric GET "/items").value
$folders = @()
try { $folders = (Invoke-Fabric GET "/folders").value } catch { Write-Host "  (no folders endpoint response, continuing)" }

Write-Host ("  items:   {0}" -f $items.Count)
Write-Host ("  folders: {0}" -f $folders.Count)

# Active ontology IDs (stripped hyphens, lowercase, for matching artifact-name suffixes)
$activeOntologyIds = @(
  "81ddb082-ec37-475b-bba2-3cb159657a07",   # v1 on_part_shortages
  "1e193af2-35c2-4193-b0a5-f6b5ca8c9473"    # v2 on_part_shortages_business
)
$activeHashes = $activeOntologyIds | ForEach-Object { ($_ -replace '-','').ToLower() }

# ----- 2. Create folders if missing -----
Write-Host "`n[2/4] Folders..." -ForegroundColor Cyan
function Ensure-Folder([string]$name) {
  $existing = $folders | Where-Object { $_.displayName -eq $name }
  if ($existing) {
    Write-Host ("  [exists]  {0} id={1}" -f $name, $existing.id)
    return $existing.id
  }
  if ($WhatIf) {
    Write-Host ("  [WhatIf]  create folder '{0}'" -f $name)
    return $null
  }
  $r = Invoke-Fabric POST "/folders" @{ displayName = $name }
  Write-Host ("  [created] {0} id={1}" -f $name, $r.id)
  return $r.id
}
$mlFolderId  = Ensure-Folder "ML Notebooks"
$oldFolderId = Ensure-Folder "old"

# ----- 3. Move items -----
Write-Host "`n[3/4] Moves..." -ForegroundColor Cyan
function Move-Item-ToFolder([object]$item, [string]$folderId, [string]$folderName) {
  if (-not $folderId) { Write-Host ("  [skip]    {0} (no folder id)" -f $item.displayName); return }
  if ($item.folderId -eq $folderId) {
    Write-Host ("  [already] {0} -> {1}" -f $item.displayName, $folderName)
    return
  }
  if ($WhatIf) {
    Write-Host ("  [WhatIf]  move {0} ({1}) -> {2}" -f $item.displayName, $item.type, $folderName)
    return
  }
  try {
    Invoke-Fabric POST ("/items/{0}/move" -f $item.id) @{ targetFolderId = $folderId } | Out-Null
    Write-Host ("  [moved]   {0} ({1}) -> {2}" -f $item.displayName, $item.type, $folderName)
  } catch {
    Write-Host ("  [error]   move {0}: {1}" -f $item.displayName, $_.Exception.Message) -ForegroundColor Yellow
  }
}

# ML notebooks 01-06 (ml_design + ml_prediction)
$mlNbPattern = '^0[1-6]_ml_(design|prediction)_'
$items | Where-Object { $_.type -eq "Notebook" -and $_.displayName -match $mlNbPattern } |
  ForEach-Object { Move-Item-ToFolder $_ $mlFolderId "ML Notebooks" }

# Old lakehouse (SQLEndpoint will follow automatically as a child item)
$items | Where-Object { $_.type -eq "Lakehouse" -and $_.displayName -eq "lh_part_shortages_old" } |
  ForEach-Object { Move-Item-ToFolder $_ $oldFolderId "old" }

# ----- 4. Delete orphan auto-generated artifacts from prior ontology deploys -----
Write-Host "`n[4/4] Delete orphans..." -ForegroundColor Cyan

# Match name suffix _<32hex> where 32hex matches an OLD (deleted) ontology id
$orphans = $items | Where-Object {
  ($_.type -in @("GraphModel","Lakehouse")) -and
  ($_.displayName -match '_([0-9a-f]{32})$')
} | ForEach-Object {
  $hash = $Matches[1].ToLower()
  if ($activeHashes -notcontains $hash) { $_ }
}

Write-Host ("  orphans found: {0}" -f $orphans.Count)
foreach ($it in ($orphans | Sort-Object type, displayName)) {
  if ($WhatIf) {
    Write-Host ("  [WhatIf]  delete {0,-12} {1}" -f $it.type, $it.displayName)
    continue
  }
  try {
    Invoke-Fabric DELETE ("/items/{0}" -f $it.id) | Out-Null
    Write-Host ("  [deleted] {0,-12} {1}" -f $it.type, $it.displayName)
  } catch {
    Write-Host ("  [error]   delete {0}: {1}" -f $it.displayName, $_.Exception.Message) -ForegroundColor Yellow
  }
}

Write-Host "`nDone." -ForegroundColor Green
