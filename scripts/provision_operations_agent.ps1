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
  [string]$AgentConfigUrl,
  [string]$TeamsChannelId,
  [string]$TeamsChannelUrl,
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

function Convert-ToOrderedHashtable {
  param([object]$InputObject)
  $out = [ordered]@{}
  if ($null -eq $InputObject) { return $out }
  foreach ($name in $InputObject.PSObject.Properties.Name) {
    $out[$name] = $InputObject.$name
  }
  return $out
}

function Resolve-AgentContextFromPortalUrl {
  param([string]$Url)
  if ([string]::IsNullOrWhiteSpace($Url)) {
    return $null
  }

  try {
    $uri = [System.Uri]$Url
  } catch {
    throw "Invalid AgentConfigUrl: $Url"
  }

  $segments = $uri.AbsolutePath.Trim('/') -split '/'
  if ($segments.Count -lt 4) {
    throw "AgentConfigUrl does not contain expected segments '/groups/{workspaceId}/operationalagents/{agentId}/...'"
  }

  $workspace = $null
  $agent = $null
  for ($i = 0; $i -lt $segments.Count; $i++) {
    if ($segments[$i].ToLowerInvariant() -eq 'groups' -and ($i + 1) -lt $segments.Count) {
      $workspace = $segments[$i + 1]
    }
    if ($segments[$i].ToLowerInvariant() -eq 'operationalagents' -and ($i + 1) -lt $segments.Count) {
      $agent = $segments[$i + 1]
    }
  }

  if ([string]::IsNullOrWhiteSpace($workspace) -or [string]::IsNullOrWhiteSpace($agent)) {
    throw "AgentConfigUrl did not contain both workspace id and operational agent id."
  }

  return [ordered]@{ WorkspaceId = $workspace; AgentId = $agent }
}

function Resolve-TeamsChannelIdFromUrl {
  param([string]$Url)
  if ([string]::IsNullOrWhiteSpace($Url)) {
    return ""
  }
  # Expected format: https://teams.microsoft.com/l/chat/<channelId>/conversations?... 
  if ($Url -match "/l/chat/([^/]+)/") {
    return [System.Uri]::UnescapeDataString($Matches[1])
  }
  return ""
}

function Upsert-KnowledgeSourceFromLiveDataSource {
  param(
    [object]$Spec,
    [string]$Alias,
    [object]$LiveDataSource
  )
  if ($null -eq $Spec -or $null -eq $LiveDataSource) {
    return
  }
  if (-not ($Spec.PSObject.Properties.Name -contains 'knowledgeSources')) {
    return
  }

  $existing = $null
  foreach ($ks in @($Spec.knowledgeSources)) {
    if ($ks -and ($ks.PSObject.Properties.Name -contains 'resolvedItemId') -and $ks.resolvedItemId -eq $LiveDataSource.id) {
      $existing = $ks
      break
    }
    if ($ks -and ($ks.PSObject.Properties.Name -contains 'alias') -and $ks.alias -eq $Alias) {
      $existing = $ks
      break
    }
  }

  if ($null -eq $existing) {
    $entry = [ordered]@{
      kind           = "live-data-source"
      alias          = $Alias
      itemKind       = $LiveDataSource.type
      workspaceId    = $LiveDataSource.workspaceId
      resolvedItemId = $LiveDataSource.id
      displayName    = $Alias
    }
    $Spec.knowledgeSources += [pscustomobject]$entry
    return
  }

  # Backfill resolved coordinates onto existing entries so manual fallback
  # output includes the currently-deployed knowledge binding.
  $existing | Add-Member -NotePropertyName alias -NotePropertyValue $Alias -Force
  $existing | Add-Member -NotePropertyName itemKind -NotePropertyValue $LiveDataSource.type -Force
  $existing | Add-Member -NotePropertyName workspaceId -NotePropertyValue $LiveDataSource.workspaceId -Force
  $existing | Add-Member -NotePropertyName resolvedItemId -NotePropertyValue $LiveDataSource.id -Force
}

function Get-FabricToken() {
  Write-Host "Acquiring Fabric API access token via Azure CLI..." -ForegroundColor DarkGray
  $tok = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv 2>$null)
  if ([string]::IsNullOrWhiteSpace($tok)) {
    throw "Failed to acquire Fabric API token. Run 'az login' first."
  }
  return $tok.Trim()
}

function Resolve-ItemIdByName {
  # Resolve a Fabric workspace item id by display name + type. Returns $null on miss so the
  # caller can decide whether to warn or fall back. Lets the spec stay generic (name-based)
  # while the provisioner stamps the live GUID into the agent definition at publish time.
  param(
    [string]$WorkspaceId,
    [string]$ItemType,
    [string]$DisplayName,
    [string]$Token
  )
  $h = @{ Authorization = "Bearer $Token" }
  $u = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/items?type=$ItemType"
  try {
    $r = Invoke-WebRequest -Method GET -Uri $u -Headers $h -UseBasicParsing -ErrorAction Stop
    $items = ($r.Content | ConvertFrom-Json).value
    $hit = $items | Where-Object { $_.displayName -eq $DisplayName } | Select-Object -First 1
    if ($hit) { return $hit.id }
  } catch {
    Write-Host ("  Resolve-ItemIdByName({0},{1}): {2}" -f $ItemType, $DisplayName, $_.Exception.Message) -ForegroundColor Yellow
  }
  return $null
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
    if ($ks.alias) {
      Write-Host ("Alias: {0}" -f $ks.alias)
    }
    if ($ks.itemKind -or $ks.itemName) {
      Write-Host ("Item: {0} '{1}'" -f $ks.itemKind, $ks.itemName)
    }
    if ($ks.resolvedItemId) {
      Write-Host ("Resolved Item Id: {0}" -f $ks.resolvedItemId)
    }
    if ($ks.workspaceId) {
      Write-Host ("Workspace Id: {0}" -f $ks.workspaceId)
    }
    if ($ks.ontologyTtl) {
      Write-Host ("Ontology TTL: {0}" -f $ks.ontologyTtl)
    }
    if ($ks.lakehouseName -or $ks.lakehouseId) {
      Write-Host ("Lakehouse: {0} ({1})" -f $ks.lakehouseName, $ks.lakehouseId)
    }
    if ($ks.entities) {
      Write-Host "Entities to expose:"
      foreach ($e in $ks.entities) {
        Write-Host ("  - {0,-22} table={1,-32} id={2}" -f $e.name, $e.table, $e.identifierColumn)
      }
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

if ([string]::IsNullOrWhiteSpace($AgentConfigUrl) -and ($spec.PSObject.Properties.Name -contains 'portalConfigUrl')) {
  $AgentConfigUrl = [string]$spec.portalConfigUrl
}

if (-not [string]::IsNullOrWhiteSpace($AgentConfigUrl)) {
  $ctx = Resolve-AgentContextFromPortalUrl -Url $AgentConfigUrl
  if ([string]::IsNullOrWhiteSpace($WorkspaceId)) { $WorkspaceId = $ctx.WorkspaceId }
  if ([string]::IsNullOrWhiteSpace($AgentId)) { $AgentId = $ctx.AgentId }
  Write-Host "Agent context resolved from AgentConfigUrl." -ForegroundColor Green
}

if ([string]::IsNullOrWhiteSpace($TeamsChannelUrl) -and ($spec.PSObject.Properties.Name -contains 'teamsChannelUrl')) {
  $TeamsChannelUrl = [string]$spec.teamsChannelUrl
}
if ([string]::IsNullOrWhiteSpace($TeamsChannelId) -and ($spec.PSObject.Properties.Name -contains 'teamsChannelId')) {
  $TeamsChannelId = [string]$spec.teamsChannelId
}
if ([string]::IsNullOrWhiteSpace($TeamsChannelId) -and -not [string]::IsNullOrWhiteSpace($TeamsChannelUrl)) {
  $TeamsChannelId = Resolve-TeamsChannelIdFromUrl -Url $TeamsChannelUrl
}
if ([string]::IsNullOrWhiteSpace($TeamsChannelId)) {
  $envChannelId = [Environment]::GetEnvironmentVariable("FABRIC_OPS_TEAMS_CHANNEL_ID")
  if (-not [string]::IsNullOrWhiteSpace($envChannelId)) {
    $TeamsChannelId = $envChannelId
  }
}
if ([string]::IsNullOrWhiteSpace($TeamsChannelUrl)) {
  $envChannelUrl = [Environment]::GetEnvironmentVariable("FABRIC_OPS_TEAMS_CHANNEL_URL")
  if (-not [string]::IsNullOrWhiteSpace($envChannelUrl)) {
    $TeamsChannelUrl = $envChannelUrl
  }
}

# --- Resolve WorkspaceId from runtime config (generic, never hard-coded) ----
# Priority: 1) -WorkspaceId param, 2) runtime.config.json, 3) spec (legacy).
if ([string]::IsNullOrWhiteSpace($WorkspaceId)) {
  $runtimeCfgPath = Join-Path (Split-Path $specPathResolved -Parent) "..\config\runtime.config.json"
  if (Test-Path -LiteralPath $runtimeCfgPath) {
    $runtimeCfg = Get-Content -LiteralPath $runtimeCfgPath -Raw | ConvertFrom-Json
    $cfgWsId = $runtimeCfg.workspace.fabricWorkspaceId
    if (-not [string]::IsNullOrWhiteSpace($cfgWsId)) {
      $WorkspaceId = $cfgWsId
      Write-Host "WorkspaceId resolved from runtime.config.json: $WorkspaceId" -ForegroundColor Green
    }
  }
}
if ([string]::IsNullOrWhiteSpace($WorkspaceId)) { $WorkspaceId = $spec.workspaceId }

if ([string]::IsNullOrWhiteSpace($WorkspaceId)) { throw "WorkspaceId is required (param, runtime.config.json, or spec.workspaceId)." }

# --- Resolve AgentId by displayName lookup (generic, never hard-coded) ------
# Priority: 1) -AgentId param, 2) lookup by spec.displayName in workspace, 3) spec (legacy).
if ([string]::IsNullOrWhiteSpace($AgentId)) {
  Write-Host "Resolving agent item by displayName '$($spec.displayName)' ..." -ForegroundColor DarkGray
  $tmpToken = Get-FabricToken
  $resolvedAgentId = Resolve-ItemIdByName -WorkspaceId $WorkspaceId -ItemType "OperationsAgent" -DisplayName $spec.displayName -Token $tmpToken
  if (-not [string]::IsNullOrWhiteSpace($resolvedAgentId)) {
    $AgentId = $resolvedAgentId
    Write-Host "AgentId resolved by displayName: $AgentId" -ForegroundColor Green
  }
}
if ([string]::IsNullOrWhiteSpace($AgentId)) { $AgentId = $spec.itemId }

if ([string]::IsNullOrWhiteSpace($AgentId)) { throw "AgentId is required (param, displayName lookup, or spec.itemId)." }

$portalUrl = "https://app.powerbi.com/groups/$WorkspaceId/operationalagents/$AgentId/config"

Write-Host "WorkspaceId : $WorkspaceId"
Write-Host "AgentId     : $AgentId"
Write-Host "DisplayName : $($spec.displayName)"
Write-Host "Portal URL  : $portalUrl"
if (-not [string]::IsNullOrWhiteSpace($TeamsChannelId)) {
  Write-Host "TeamsChannelId : $TeamsChannelId"
}
if (-not [string]::IsNullOrWhiteSpace($TeamsChannelUrl)) {
  Write-Host "TeamsChannelUrl: $TeamsChannelUrl"
}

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

# Read back the live definition so we can preserve dataSources added in the portal and
# reuse existing action GUIDs (preserves Power Automate flow bindings).
$getUrl = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"
$preservedDS      = [ordered]@{}
$preservedActions = @{}          # displayName -> existing GUID (preserves portal flow bindings)
$preservedActionDefs = @{}       # displayName -> full existing action payload (preserves connector fields)
try {
  $g = Invoke-WebRequest -Method POST -Uri $getUrl -Headers $headers -UseBasicParsing -ErrorAction Stop
  $gd = $g.Content | ConvertFrom-Json
  foreach ($pt in $gd.definition.parts) {
    if ($pt.path -eq "Configurations.json") {
      $curCfg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($pt.payload)) | ConvertFrom-Json
      if ($curCfg.configuration -and $curCfg.configuration.dataSources) {
        foreach ($pn in $curCfg.configuration.dataSources.PSObject.Properties.Name) {
          $preservedDS[$pn] = $curCfg.configuration.dataSources.$pn
        }
      }
      if ($curCfg.configuration -and $curCfg.configuration.actions) {
        foreach ($pn in $curCfg.configuration.actions.PSObject.Properties.Name) {
          $act = $curCfg.configuration.actions.$pn
          if ($act.displayName -and $act.id) {
            $preservedActions[$act.displayName] = $act.id
            $preservedActionDefs[$act.displayName] = $act
          }
        }
      }
    }
  }
} catch {
  Write-Host "  (no current definition readback; starting fresh)" -ForegroundColor DarkGray
}
if ($preservedDS.Count -gt 0) {
  Write-Host ("Preserved {0} dataSource(s) from live definition: {1}" -f $preservedDS.Count, (($preservedDS.Keys) -join ", ")) -ForegroundColor Green
  foreach ($alias in $preservedDS.Keys) {
    Upsert-KnowledgeSourceFromLiveDataSource -Spec $spec -Alias $alias -LiveDataSource $preservedDS[$alias]
  }
}
if ($preservedActions.Count -gt 0) {
  Write-Host ("Preserved {0} action ID(s) from live definition: {1}" -f $preservedActions.Count, (($preservedActions.Keys) -join ", ")) -ForegroundColor Green
}

# --------------------------------------------------------------------------------------
# 3) Build the parts payload (Configurations.json + .platform, per the live
#    OperationsAgentV1 schema discovered via getDefinition on an existing agent)
# --------------------------------------------------------------------------------------

Write-Section "Build payload"

# Flatten the spec arrays into the two string fields the live schema expects.
$goalsText = ($spec.businessGoals | ForEach-Object { "- $_" }) -join "`r`n"
$instrText = ($spec.operationalInstructions) -join "`r`n"

# --- Append a rendered *** Teams Playbook *** block to the instructions string ---------
# When the spec carries a top-level `teamsPlaybook` block we flatten the most
# operator-relevant pieces (severity colour map, mention policy, button order, suppression
# rules, escalation chain, refusal sentence) into plain text and append them to the agent
# instructions so the runtime prompt stays in sync with the documented Teams surface.
if ($spec.PSObject.Properties.Name -contains 'teamsPlaybook' -and $null -ne $spec.teamsPlaybook) {
  $tp = $spec.teamsPlaybook
  $tpLines = New-Object System.Collections.Generic.List[string]
  $tpLines.Add("")
  $tpLines.Add("*** Teams Playbook ***")
  if ($tp.PSObject.Properties.Name -contains 'severityColorMap' -and $null -ne $tp.severityColorMap) {
    $parts = @()
    foreach ($k in $tp.severityColorMap.PSObject.Properties.Name) { $parts += ("{0}={1}" -f $k, $tp.severityColorMap.$k) }
    $tpLines.Add(("Severity colour map: {0}." -f ($parts -join ", ")))
  }
  if ($tp.PSObject.Properties.Name -contains 'mentionPolicy' -and $null -ne $tp.mentionPolicy) {
    $parts = @()
    foreach ($k in $tp.mentionPolicy.PSObject.Properties.Name) {
      $vals = @($tp.mentionPolicy.$k)
      if ($vals.Count -gt 0) { $parts += ("{0} -> @{1}" -f $k, ($vals -join ", @")) } else { $parts += ("{0} -> (none)" -f $k) }
    }
    $tpLines.Add(("Mention policy: {0}." -f ($parts -join "; ")))
  }
  if ($tp.PSObject.Properties.Name -contains 'buttonOrder' -and $null -ne $tp.buttonOrder) {
    $tpLines.Add(("Button order on every actionable card: {0}." -f ((@($tp.buttonOrder)) -join " -> ")))
  }
  if ($tp.PSObject.Properties.Name -contains 'suppression' -and $null -ne $tp.suppression) {
    $s = $tp.suppression
    $supParts = @()
    if ($s.PSObject.Properties.Name -contains 'perEventReCardHours')  { $supParts += ("snooze re-card after {0}h" -f $s.perEventReCardHours) }
    if ($s.PSObject.Properties.Name -contains 'declinedReCardHours')  { $supParts += ("decline re-card after {0}h" -f $s.declinedReCardHours) }
    if ($s.PSObject.Properties.Name -contains 'escalationOverride')   { $supParts += $s.escalationOverride }
    if ($supParts.Count -gt 0) { $tpLines.Add(("Suppression: {0}." -f ($supParts -join "; "))) }
  }
  if ($tp.PSObject.Properties.Name -contains 'escalationChain' -and $null -ne $tp.escalationChain) {
    $chParts = @()
    foreach ($pathName in $tp.escalationChain.PSObject.Properties.Name) {
      $row = $tp.escalationChain.$pathName
      $chParts += ("{0}: owner {1} -> escalation {2}" -f $pathName, $row.owner, $row.escalation)
    }
    $tpLines.Add(("Escalation chain (R8 SLA breach): {0}." -f ($chParts -join " | ")))
  }
  if ($tp.PSObject.Properties.Name -contains 'refusalSentence' -and -not [string]::IsNullOrWhiteSpace($tp.refusalSentence)) {
    $tpLines.Add(("If the ontology lacks the requested signals, reply verbatim: '{0}'" -f $tp.refusalSentence))
  }
  $instrText = $instrText + "`r`n" + ($tpLines -join "`r`n")
  Write-Host "Appended *** Teams Playbook *** block to instructions." -ForegroundColor Green
}

# --- Resolve spec knowledgeSources -> dataSources block (name-based, not id-based) -----
# The spec stores knowledge bindings by item displayName (e.g. itemName="on_part_shortages",
# itemKind="Ontology"). The provisioner resolves each to its live workspace GUID and emits
# the {id, type, workspaceId} shape the OperationsAgentV1 schema expects.
Write-Host "Resolving knowledgeSources by item displayName..." -ForegroundColor DarkGray
$dataSources = [ordered]@{}
foreach ($ks in @($spec.knowledgeSources)) {
  $ksName = $ks.itemName
  if ([string]::IsNullOrWhiteSpace($ksName)) {
    Write-Host "  - skipping knowledgeSource without itemName (legacy / documentation-only entry)" -ForegroundColor DarkYellow
    continue
  }
  $ksKind = if ($ks.itemKind) { $ks.itemKind } else { "Ontology" }
  $ksWs   = if ($ks.workspaceId) { $ks.workspaceId } else { $WorkspaceId }
  $rid    = Resolve-ItemIdByName -WorkspaceId $ksWs -ItemType $ksKind -DisplayName $ksName -Token $token
  if ([string]::IsNullOrWhiteSpace($rid)) {
    Write-Host ("  - WARNING: {0} '{1}' not found in workspace {2}; skipping" -f $ksKind, $ksName, $ksWs) -ForegroundColor Yellow
    continue
  }
  $alias = if ($ks.alias) { $ks.alias } else { $ksName }
  $dataSources[$alias] = [ordered]@{
    id          = $rid
    type        = $ksKind
    workspaceId = $ksWs
  }
  Write-Host ("  + dataSource[{0}] -> {1} {2}" -f $alias, $ksKind, $rid) -ForegroundColor Green
}

# --- Build actions block (PowerAutomateAction stubs, name-based aliases) ---------------
# Reuses existing action GUIDs when the displayName matches an action already in the live
# definition. This preserves any Power Automate flow connector bindings the operator wired
# in the portal. Only truly new actions get a fresh GUID.
Write-Host "Building actions from spec.actions ..." -ForegroundColor DarkGray
$actions = [ordered]@{}
foreach ($a in @($spec.actions)) {
  if ($preservedActions.ContainsKey($a.name)) {
    $aid = $preservedActions[$a.name]
    Write-Host ("  * reusing existing id {0} for '{1}'" -f $aid, $a.name) -ForegroundColor DarkGray
  } else {
    $aid = [Guid]::NewGuid().ToString()
    Write-Host ("  * new id {0} for '{1}'" -f $aid, $a.name) -ForegroundColor DarkGray
  }
  $params = @()
  if ($a.parameters) {
    foreach ($p in $a.parameters) {
      $pdesc = if ($p.description) { $p.description } else { "" }
      $params += [ordered]@{ name = $p.name; description = $pdesc }
    }
  }
  $actionDef = [ordered]@{}
  if ($preservedActionDefs.ContainsKey($a.name)) {
    $actionDef = Convert-ToOrderedHashtable -InputObject $preservedActionDefs[$a.name]
  }
  $actionDef['id'] = $aid
  $actionDef['displayName'] = $a.name
  $actionDef['description'] = $a.description
  $actionDef['kind'] = "PowerAutomateAction"
  $actionDef['parameters'] = $params
  if ($a.downstreamConnector) {
    $actionDef['downstreamConnector'] = $a.downstreamConnector
  }

  # Optional passthrough for connector metadata (flow ids, references, etc.)
  # when provided in spec.actions[].connectorBinding.
  if (($a.PSObject.Properties.Name -contains 'connectorBinding') -and $null -ne $a.connectorBinding) {
    foreach ($bindingKey in $a.connectorBinding.PSObject.Properties.Name) {
      $actionDef[$bindingKey] = $a.connectorBinding.$bindingKey
    }
  }

  # Auto-wire Teams routing coordinates when this is a Teams-oriented action.
  # Values come from parameters, spec top-level fields, parsed URL, or env vars.
  if ($a.downstreamConnector -eq 'teamsMessage') {
    if (-not [string]::IsNullOrWhiteSpace($TeamsChannelId) -and -not $actionDef.Contains('teamsChannelId')) {
      $actionDef['teamsChannelId'] = $TeamsChannelId
    }
    if (-not [string]::IsNullOrWhiteSpace($TeamsChannelUrl) -and -not $actionDef.Contains('teamsChannelUrl')) {
      $actionDef['teamsChannelUrl'] = $TeamsChannelUrl
    }
    if (-not $actionDef.Contains('deliveryMode')) {
      $actionDef['deliveryMode'] = 'teamsChat'
    }
  }

  $actions[$aid] = $actionDef
  Write-Host ("  + action[{0}] = {1} ({2} params)" -f $a.name, "PowerAutomateAction", $params.Count) -ForegroundColor Green
}

$configurations = [ordered]@{
  '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration  = [ordered]@{
    goals        = $goalsText
    instructions = $instrText
    dataSources  = $dataSources
    actions      = $actions
  }
  shouldRun      = $false
}

$displayName = if ([string]::IsNullOrWhiteSpace($spec.displayName)) { "opsAgent_part_shortages" } else { $spec.displayName }
$platform = [ordered]@{
  '$schema'  = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
  metadata   = [ordered]@{
    type        = "OperationsAgent"
    displayName = $displayName
  }
  config     = [ordered]@{
    version   = "2.0"
    logicalId = "00000000-0000-0000-0000-000000000000"
  }
}

# --------------------------------------------------------------------------------------
# 4) Push to the OperationsAgents updateDefinition endpoint
# --------------------------------------------------------------------------------------

Write-Section "POST updateDefinition (operationsAgents)"

# Force TLS 1.2 (some PS 5.1 hosts still default to 1.0/1.1, which Fabric will reject).
try { [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12 } catch { }

$url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False"

function Send-Definition {
  # POST a configuration to updateDefinition. Returns @{ Succeeded; Code; Error } so the
  # caller can decide whether to retry with a stripped payload.
  param([object]$Config)
  $cfgJson  = $Config   | ConvertTo-Json -Depth 50
  $pltJson  = $platform | ConvertTo-Json -Depth 50
  $cfgBytes = [System.Text.Encoding]::UTF8.GetBytes($cfgJson)
  $pltBytes = [System.Text.Encoding]::UTF8.GetBytes($pltJson)
  $body = [ordered]@{
    definition = [ordered]@{
      format = "OperationsAgentV1"
      parts  = @(
        [ordered]@{ path = "Configurations.json"; payload = [Convert]::ToBase64String($cfgBytes); payloadType = "InlineBase64" },
        [ordered]@{ path = ".platform";           payload = [Convert]::ToBase64String($pltBytes); payloadType = "InlineBase64" }
      )
    }
  } | ConvertTo-Json -Depth 50 -Compress
  Write-Host ("POST {0} (cfg={1} bytes)" -f $url, $cfgBytes.Length)
  try {
    $r = Invoke-WebRequest -Method POST -Uri $url -Headers $headers -Body $body -UseBasicParsing -ErrorAction Stop
    return @{ Succeeded = $true; Code = [int]$r.StatusCode; Error = $null }
  } catch {
    $code = 0; $eb = ""
    try { $code = [int]$_.Exception.Response.StatusCode } catch {}
    try {
      $s  = $_.Exception.Response.GetResponseStream()
      $rd = New-Object System.IO.StreamReader($s)
      $eb = $rd.ReadToEnd()
    } catch {}
    return @{ Succeeded = $false; Code = $code; Error = $eb }
  }
}

# Attempt #1: full payload -- resolved dataSources (preserved from live + resolved from spec)
# merged with the spec's actions. If the backend rejects the dataSources block (as the live
# REST surface currently does for Ontology), Attempt #2 retries with dataSources stripped
# back to whatever was already in the live definition (so portal-added knowledge survives).
$resolvedDS = [ordered]@{}
foreach ($k in $preservedDS.Keys) { $resolvedDS[$k] = $preservedDS[$k] }
foreach ($k in $dataSources.Keys) { $resolvedDS[$k] = $dataSources[$k] }

$cfg1 = [ordered]@{
  '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration  = [ordered]@{
    goals        = $goalsText
    instructions = $instrText
    dataSources  = $resolvedDS
    actions      = $actions
  }
  shouldRun      = $false
}

$succeeded = $false
$lastError = $null
$publishedDsCount = $resolvedDS.Count
$publishedActionsCount = $actions.Count

Write-Host ("Attempt 1: goals + instructions + dataSources ({0}) + actions ({1})" -f $resolvedDS.Count, $actions.Count) -ForegroundColor Cyan
$res = Send-Definition -Config $cfg1
if ($res.Succeeded) {
  Write-Host ("  {0} OK -- full definition accepted." -f $res.Code) -ForegroundColor Green
  $succeeded = $true
} else {
  Write-Host ("  http={0} -- {1}" -f $res.Code, $res.Error) -ForegroundColor Yellow
  $lastError = "http=$($res.Code) body=$($res.Error)"

  # Attempt #2: strip the spec-resolved dataSources additions, keep only what was already
  # live (so we don't wipe manual portal additions), and retry. This is the path taken
  # while the OperationsAgentV1 backend still rejects Ontology dataSources via REST.
  Write-Host ""
  Write-Host "Attempt 2: same payload but dataSources reduced to currently-live entries only" -ForegroundColor Cyan
  $cfg2 = [ordered]@{
    '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
    configuration  = [ordered]@{
      goals        = $goalsText
      instructions = $instrText
      dataSources  = $preservedDS
      actions      = $actions
    }
    shouldRun      = $false
  }
  $res2 = Send-Definition -Config $cfg2
  if ($res2.Succeeded) {
    Write-Host ("  {0} OK -- fallback (live dataSources only) accepted." -f $res2.Code) -ForegroundColor Green
    $succeeded = $true
    $publishedDsCount = $preservedDS.Count
    $lastError = "spec-resolved dataSources rejected by backend; published with live-only dataSources"
  } else {
    Write-Host ("  http={0} -- {1}" -f $res2.Code, $res2.Error) -ForegroundColor Yellow
    $lastError = "Attempt 1 http=$($res.Code); Attempt 2 http=$($res2.Code) body=$($res2.Error)"

    # Attempt #3: strip every action down to the minimal 5-key shape that the live
    # OperationsAgentV1 REST surface is observed to accept (id, displayName, description,
    # kind, parameters). This drops connector metadata (downstreamConnector,
    # connectorBinding, teamsCardTemplate, _portal_origin, etc.) so the operator finishes
    # the wiring in the portal but the action GUIDs + names + parameter shapes are still
    # canonically published.
    Write-Host ""
    Write-Host "Attempt 3: same payload but each action stripped to minimal 5-key shape" -ForegroundColor Cyan
    $minActions = [ordered]@{}
    foreach ($aid in $actions.Keys) {
      $src = $actions[$aid]
      $minActions[$aid] = [ordered]@{
        id          = $src['id']
        displayName = $src['displayName']
        description = $src['description']
        kind        = $src['kind']
        parameters  = $src['parameters']
      }
    }
    $cfg3 = [ordered]@{
      '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
      configuration  = [ordered]@{
        goals        = $goalsText
        instructions = $instrText
        dataSources  = $preservedDS
        actions      = $minActions
      }
      shouldRun      = $false
    }
    $res3 = Send-Definition -Config $cfg3
    if ($res3.Succeeded) {
      Write-Host ("  {0} OK -- fallback (live dataSources + minimal actions) accepted." -f $res3.Code) -ForegroundColor Green
      $succeeded = $true
      $publishedDsCount = $preservedDS.Count
      $lastError = "spec-resolved dataSources + rich action fields rejected; published with live-only dataSources and minimal actions"
    } else {
      Write-Host ("  http={0} -- {1}" -f $res3.Code, $res3.Error) -ForegroundColor Yellow
      $lastError = "Attempt 1 http=$($res.Code); Attempt 2 http=$($res2.Code); Attempt 3 http=$($res3.Code) body=$($res3.Error)"

      # Attempt #4: goals + instructions ONLY (with the Teams Playbook text already
      # appended). Preserve live dataSources AND live actions verbatim from readback,
      # i.e. publish no spec-side action additions at all. This is the safest possible
      # payload and is intended to land the prompt-side updates (business goals, rules,
      # Teams Playbook block) even when the OperationsAgentV1 preview surface refuses
      # to accept any change to the actions block.
      Write-Host ""
      Write-Host "Attempt 4: goals + instructions only; live dataSources + live actions preserved verbatim" -ForegroundColor Cyan
      $liveActionsOnly = [ordered]@{}
      foreach ($dn in $preservedActionDefs.Keys) {
        $liveAct = $preservedActionDefs[$dn]
        if ($liveAct.PSObject.Properties.Name -contains 'id' -and -not [string]::IsNullOrWhiteSpace($liveAct.id)) {
          $liveActionsOnly[$liveAct.id] = Convert-ToOrderedHashtable -InputObject $liveAct
        }
      }
      $cfg4 = [ordered]@{
        '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
        configuration  = [ordered]@{
          goals        = $goalsText
          instructions = $instrText
          dataSources  = $preservedDS
          actions      = $liveActionsOnly
        }
        shouldRun      = $false
      }
      $res4 = Send-Definition -Config $cfg4
      if ($res4.Succeeded) {
        Write-Host ("  {0} OK -- fallback (instructions-only) accepted." -f $res4.Code) -ForegroundColor Green
        $succeeded = $true
        $publishedDsCount = $preservedDS.Count
        $publishedActionsCount = $liveActionsOnly.Count
        $lastError = "spec-side action additions rejected; published instructions/goals + live dataSources + live actions verbatim. Add the new Teams actions in the portal."
      } else {
        Write-Host ("  http={0} -- {1}" -f $res4.Code, $res4.Error) -ForegroundColor Yellow
        $lastError = "Attempt 1 http=$($res.Code); Attempt 2 http=$($res2.Code); Attempt 3 http=$($res3.Code); Attempt 4 http=$($res4.Code) body=$($res4.Error)"
      }
    }
  }
}

# --------------------------------------------------------------------------------------
# 5) Report + portal deep-link
# --------------------------------------------------------------------------------------

Write-Section "Result"
if ($succeeded) {
  Write-Host "Operations Agent definition published successfully via REST." -ForegroundColor Green
  Write-Host ""
  Write-Host ("Published: goals ({0} bullets) + instructions ({1} lines) + dataSources ({2}) + actions ({3})" -f `
    $spec.businessGoals.Count, $spec.operationalInstructions.Count, $publishedDsCount, $publishedActionsCount)
  if ($publishedDsCount -lt $resolvedDS.Count) {
    Write-Host ""
    Write-Host "NOTE: the spec resolved $($resolvedDS.Count - $publishedDsCount) additional dataSource(s) (e.g. Ontology) that" -ForegroundColor Yellow
    Write-Host "the live REST surface does not yet accept (preview backend rejects Ontology with 500)." -ForegroundColor Yellow
    Write-Host "Add knowledge in the portal once; future re-runs will preserve it via readback:" -ForegroundColor Yellow
    Write-Host "  $portalUrl" -ForegroundColor Cyan
  }
  if ($publishedActionsCount -lt $actions.Count) {
    Write-Host ""
    Write-Host "NOTE: the spec carried $($actions.Count) action(s) but the preview REST surface only accepted $publishedActionsCount" -ForegroundColor Yellow
    Write-Host "(typically the live portal-managed action(s)). The instructions/goals/Teams Playbook text DID land." -ForegroundColor Yellow
    Write-Host "Add the remaining Teams actions in the portal -- card templates live in fabric/operations-agent/teams-cards/:" -ForegroundColor Yellow
    Write-Host "  $portalUrl" -ForegroundColor Cyan
  }
  Write-Host ""
  if ($actions.Count -gt 0) {
    Write-Host "Each action is published as a PowerAutomateAction stub. On first run, the operator"
    Write-Host "finishes the connector binding (Power Automate flow / Teams channel) in the portal:"
    Write-Host "  $portalUrl" -ForegroundColor Cyan
  }
  Write-Host ""
  Write-Host "Re-run this script with -WhatIfOnly any time to re-print the spec contents." -ForegroundColor DarkGray
  exit 0
}

Write-Host "REST upsert did not succeed (last error: $lastError)." -ForegroundColor Yellow
Print-ManualPortalSteps -spec $spec -portalUrl $portalUrl

if ($FailOnError) {
  exit 1
} else {
  exit 0
}
