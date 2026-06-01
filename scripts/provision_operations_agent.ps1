<#
.SYNOPSIS
  Provision (create or overwrite) the Fabric Real-Time Intelligence "Operations Agent"
  named on_part_shortages in the configured workspace.

.DESCRIPTION
  This script reads a deterministic spec file (fabric/operations-agent/operations_agent_spec.json)
  and best-effort pushes it to the Fabric workspace via the public Items REST API.

  Fabric Operations Agents are a PREVIEW Real-Time Intelligence feature. The public REST
  surface for the OperationalAgent item type is not yet fully documented, so this script:

    1. Acquires a Fabric API access token via Azure CLI.
    2. Probes the workspace for the existing item by id.
    3. Attempts updateDefinition under each plausible item type segment
       (operationalAgents / OperationalAgent / operationsAgents / generic items).
    4. On 202 polls the Location header until terminal status.
    5. On 404 / 405 / 501 / NotImplemented / NotFound from every variant it prints a
       structured "manual portal completion" block (with the deep link and copy/paste-ready
       sections for Business Goals, Operational Instructions, Knowledge Source, and Custom Actions)
       so the operator can finish the wire-up from the portal config screen in <2 minutes.

  Either way the canonical spec JSON is the source of truth checked into the repo and the
  portal URL is always printed at the end.

.PARAMETER WorkspaceId
  Fabric workspace id. Defaults to the value embedded in the spec.

.PARAMETER AgentId
  Operations Agent item id (the GUID after /operationalagents/ in the portal config URL).
  Defaults to the value embedded in the spec.

.PARAMETER SpecPath
  Path to the canonical spec JSON. Defaults to fabric/operations-agent/operations_agent_spec.json.

.PARAMETER WhatIfOnly
  If set, validates the spec, prints what would be sent, and exits without calling the REST API.

.PARAMETER FailOnError
  If set, exits with code 1 when every REST variant fails. Default behaviour is to fall back
  gracefully to the "manual portal completion" guidance and exit 0.

.EXAMPLE
  pwsh -File scripts/provision_operations_agent.ps1 -WhatIfOnly

.EXAMPLE
  pwsh -File scripts/provision_operations_agent.ps1

.NOTES
  PowerShell 5.1 compatible. Uses Azure CLI for token acquisition; expects `az login` to have
  been run as a tenant-member identity that is a Member of the target Fabric workspace.
#>

[CmdletBinding()]
param(
  [string]$WorkspaceId,
  [string]$AgentId,
  [string]$SpecPath,
  [switch]$WhatIfOnly,
  [switch]$FailOnError
)

$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"

# Resolve default spec path at runtime (param defaults can't reliably see $PSScriptRoot in PS 5.1).
if ([string]::IsNullOrWhiteSpace($SpecPath)) {
  $scriptDir = $PSScriptRoot
  if ([string]::IsNullOrWhiteSpace($scriptDir)) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
  }
  if ([string]::IsNullOrWhiteSpace($scriptDir)) {
    $scriptDir = (Get-Location).Path
  }
  $SpecPath = Join-Path $scriptDir "..\fabric\operations-agent\operations_agent_spec.json"
}

function Write-Section([string]$title) {
  Write-Host ""
  Write-Host ("=" * 72) -ForegroundColor DarkGray
  Write-Host (" $title ") -ForegroundColor Cyan
  Write-Host ("=" * 72) -ForegroundColor DarkGray
}

function Resolve-SpecPath([string]$path) {
  if (-not (Test-Path -LiteralPath $path)) {
    throw "Spec file not found: $path"
  }
  return (Resolve-Path -LiteralPath $path).Path
}

function Get-FabricToken() {
  Write-Host "Acquiring Fabric API access token via Azure CLI..." -ForegroundColor DarkGray
  $tok = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv 2>$null)
  if ([string]::IsNullOrWhiteSpace($tok)) {
    throw "Failed to acquire Fabric API token. Run 'az login' first."
  }
  return $tok.Trim()
}

function Invoke-FabricRest {
  param(
    [string]$Method,
    [string]$Uri,
    [hashtable]$Headers,
    [string]$Body
  )
  try {
    if ($Body) {
      return Invoke-WebRequest -Method $Method -Uri $Uri -Headers $Headers -Body $Body -UseBasicParsing -ErrorAction Stop
    } else {
      return Invoke-WebRequest -Method $Method -Uri $Uri -Headers $Headers -UseBasicParsing -ErrorAction Stop
    }
  } catch {
    return $_.Exception.Response
  }
}

function Get-StatusCode($response) {
  if ($null -eq $response) { return 0 }
  if ($response.PSObject.Properties.Name -contains "StatusCode") {
    try { return [int]$response.StatusCode } catch { return 0 }
  }
  return 0
}

function Print-ManualPortalSteps {
  param([object]$spec, [string]$portalUrl)
  Write-Section "Manual portal completion (REST upsert was not available)"
  Write-Host "The Fabric Operations Agent REST surface returned a non-success code for every"
  Write-Host "tried item-type variant. This is expected today: the OperationalAgent item type"
  Write-Host "is preview-only and not yet fully exposed via the public Items API."
  Write-Host ""
  Write-Host "Open the portal config and paste the four blocks below into the matching sections:"
  Write-Host ""
  Write-Host "  $portalUrl" -ForegroundColor Yellow
  Write-Host ""

  Write-Host "-- BUSINESS GOALS ------------------------------------------------------" -ForegroundColor Green
  foreach ($g in $spec.businessGoals) { Write-Host "* $g" }

  Write-Host ""
  Write-Host "-- OPERATIONAL INSTRUCTIONS -------------------------------------------" -ForegroundColor Green
  foreach ($line in $spec.operationalInstructions) { Write-Host $line }

  Write-Host ""
  Write-Host "-- KNOWLEDGE SOURCE ---------------------------------------------------" -ForegroundColor Green
  foreach ($ks in $spec.knowledgeSources) {
    Write-Host ("Kind: {0}" -f $ks.kind)
    Write-Host ("Ontology TTL: {0}" -f $ks.ontologyTtl)
    Write-Host ("Lakehouse: {0} ({1})" -f $ks.lakehouseName, $ks.lakehouseId)
    Write-Host "Entities to expose:"
    foreach ($e in $ks.entities) {
      Write-Host ("  - {0,-22} table={1,-32} id={2}" -f $e.name, $e.table, $e.identifierColumn)
    }
  }

  Write-Host ""
  Write-Host "-- CUSTOM ACTIONS -----------------------------------------------------" -ForegroundColor Green
  foreach ($a in $spec.actions) {
    Write-Host ("* {0} -- connector={1}" -f $a.name, $a.downstreamConnector)
    Write-Host ("    {0}" -f $a.description)
    if ($a.parameters) {
      Write-Host "    parameters:"
      foreach ($p in $a.parameters) {
        $req = if ($p.required) { "required" } else { "optional" }
        Write-Host ("      - {0,-22} {1,-8} ({2})" -f $p.name, $p.type, $req)
      }
    }
  }
  Write-Host ""
  Write-Host "Click Start in the portal once the four sections are saved." -ForegroundColor Cyan
}

# --------------------------------------------------------------------------------------
# 1) Load and validate the spec
# --------------------------------------------------------------------------------------

Write-Section "Load spec"
$specPathResolved = Resolve-SpecPath $SpecPath
Write-Host "Spec: $specPathResolved"

$specText = Get-Content -LiteralPath $specPathResolved -Raw
$spec     = $specText | ConvertFrom-Json

if (-not $WorkspaceId) { $WorkspaceId = $spec.workspaceId }
if (-not $AgentId)     { $AgentId     = $spec.itemId }

if ([string]::IsNullOrWhiteSpace($WorkspaceId)) { throw "WorkspaceId is required (param or spec.workspaceId)." }
if ([string]::IsNullOrWhiteSpace($AgentId))     { throw "AgentId is required (param or spec.itemId)." }

$portalUrl = $spec.portalConfigUrl
if ([string]::IsNullOrWhiteSpace($portalUrl)) {
  $portalUrl = "https://app.powerbi.com/groups/$WorkspaceId/operationalagents/$AgentId/config"
}

Write-Host "WorkspaceId : $WorkspaceId"
Write-Host "AgentId     : $AgentId"
Write-Host "DisplayName : $($spec.displayName)"
Write-Host "Portal URL  : $portalUrl"

# Basic shape validation
foreach ($field in @("businessGoals","operationalInstructions","knowledgeSources","actions","playbook")) {
  if (-not $spec.PSObject.Properties.Name -contains $field) {
    throw "Spec is missing required field: $field"
  }
}
if ($spec.businessGoals.Count -lt 1)           { throw "Spec.businessGoals must have at least 1 entry." }
if ($spec.operationalInstructions.Count -lt 1) { throw "Spec.operationalInstructions must have at least 1 entry." }
if ($spec.actions.Count -lt 1)                 { throw "Spec.actions must have at least 1 entry." }
Write-Host "Spec validation: OK" -ForegroundColor Green

if ($WhatIfOnly) {
  Write-Section "What-if only -- no REST call will be made"
  Print-ManualPortalSteps -spec $spec -portalUrl $portalUrl
  Write-Host ""
  Write-Host "WhatIfOnly complete. Re-run without -WhatIfOnly to attempt the REST upsert." -ForegroundColor Cyan
  exit 0
}

# --------------------------------------------------------------------------------------
# 2) Acquire token and probe existing item
# --------------------------------------------------------------------------------------

Write-Section "Acquire token + probe item"
$token   = Get-FabricToken
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

$probeUrl = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items/$AgentId"
Write-Host "GET $probeUrl"
$probe = Invoke-FabricRest -Method GET -Uri $probeUrl -Headers $headers
$probeStatus = Get-StatusCode $probe
Write-Host "Probe status: $probeStatus"

if ($probeStatus -eq 200) {
  Write-Host "Item exists. Will overwrite definition." -ForegroundColor Green
} elseif ($probeStatus -eq 404) {
  Write-Host "Item does not exist yet. updateDefinition would create it on a supported type." -ForegroundColor Yellow
} else {
  Write-Host "Probe returned an unexpected status. Continuing anyway."
}

# --------------------------------------------------------------------------------------
# 3) Build the parts payload (definition.json with the full spec base64-encoded)
# --------------------------------------------------------------------------------------

Write-Section "Build payload"
$bytes   = [Text.Encoding]::UTF8.GetBytes($specText)
$payload = [Convert]::ToBase64String($bytes)
$parts   = @(
  @{ path = "definition.json"; payload = $payload; payloadType = "InlineBase64" }
)
$body = @{ definition = @{ parts = $parts } } | ConvertTo-Json -Depth 30 -Compress
Write-Host "Payload size (bytes): $($bytes.Length)"
Write-Host "Parts: definition.json"

# --------------------------------------------------------------------------------------
# 4) Try every plausible updateDefinition URL variant
# --------------------------------------------------------------------------------------

Write-Section "Attempt updateDefinition (best-effort)"
$variants = @(
  "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationalAgents/$AgentId/updateDefinition?updateMetadata=False",
  "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/OperationalAgent/$AgentId/updateDefinition?updateMetadata=False",
  "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False",
  "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items/$AgentId/updateDefinition?updateMetadata=False"
)

$succeeded = $false
$lastError = $null

foreach ($url in $variants) {
  Write-Host ""
  Write-Host "POST $url"
  $resp = Invoke-FabricRest -Method POST -Uri $url -Headers $headers -Body $body
  $code = Get-StatusCode $resp

  if ($code -eq 200) {
    Write-Host "200 OK -- definition accepted." -ForegroundColor Green
    $succeeded = $true
    break
  } elseif ($code -eq 202) {
    Write-Host "202 Accepted -- polling Location header..." -ForegroundColor Green
    $loc = $null
    try { $loc = $resp.Headers["Location"] } catch { }
    if (-not $loc) {
      Write-Host "No Location header on 202; treating as succeeded." -ForegroundColor Yellow
      $succeeded = $true
      break
    }
    $attempt = 0
    do {
      Start-Sleep -Seconds 4
      $attempt++
      $pollResp = Invoke-FabricRest -Method GET -Uri $loc -Headers $headers
      $pollCode = Get-StatusCode $pollResp
      $pollBody = $null
      try { $pollBody = ($pollResp.Content | ConvertFrom-Json) } catch { }
      $st = if ($pollBody -and $pollBody.status) { $pollBody.status } else { "Unknown" }
      Write-Host ("  attempt {0}: http={1} status={2}" -f $attempt, $pollCode, $st)
      if ($attempt -ge 60) {
        Write-Host "  Polling timeout after 60 attempts; abandoning this variant." -ForegroundColor Yellow
        break
      }
    } while ($st -in @("Running","NotStarted","InProgress"))

    if ($st -eq "Succeeded") {
      Write-Host "Async operation Succeeded." -ForegroundColor Green
      $succeeded = $true
      break
    } else {
      Write-Host "Async operation did not succeed (status=$st). Trying next variant." -ForegroundColor Yellow
      $lastError = "Async status=$st"
    }
  } else {
    Write-Host ("Variant returned http={0}. Trying next." -f $code) -ForegroundColor Yellow
    $lastError = "http=$code"
  }
}

# --------------------------------------------------------------------------------------
# 5) Report + portal deep-link
# --------------------------------------------------------------------------------------

Write-Section "Result"
if ($succeeded) {
  Write-Host "Operations Agent definition pushed successfully." -ForegroundColor Green
  Write-Host "Open the agent in the portal to verify and click Start:"
  Write-Host "  $portalUrl" -ForegroundColor Cyan
  exit 0
}

Write-Host "REST upsert did not succeed via any tried variant (last error: $lastError)." -ForegroundColor Yellow
Print-ManualPortalSteps -spec $spec -portalUrl $portalUrl

if ($FailOnError) {
  exit 1
} else {
  exit 0
}
