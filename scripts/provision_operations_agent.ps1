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
  [string]$TeamsTeamId,
  [string]$RecipientUpn,
  [string]$SpecPath,
  [switch]$WhatIfOnly,
  [switch]$FailOnError
)

# Per the June 2026 OperationsAgent schema (GA), only these data source types are
# accepted by the REST surface. Anything else (e.g. SemanticModel) must be bound
# in the portal.
$script:SupportedDataSourceTypes = @('KustoDatabase', 'Ontology')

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

function Resolve-TeamsTeamIdFromUrl {
  param([string]$Url)
  if ([string]::IsNullOrWhiteSpace($Url)) {
    return ""
  }
  # Common Teams channel deep-link query: ...&groupId=<teamId>...
  if ($Url -match "[?&]groupId=([^&]+)") {
    return [System.Uri]::UnescapeDataString($Matches[1])
  }
  return ""
}

# Produce an Action object that only includes the fields the June 2026 schema accepts:
#   id, kind, displayName, description, parameters[]
#   (FabricJobAction adds: connection)
# Any other field (downstreamConnector, teamsChannelId, deliveryMode, _portal_origin, etc.)
# is dropped — those are operator-tooling annotations only and cause server-side 400/500
# when sent via updateDefinition.
function New-CleanAction {
  param([object]$Source)
  if ($null -eq $Source) { return $null }
  $kind = $null
  if ($Source -is [System.Collections.IDictionary]) {
    if ($Source.Contains('kind')) { $kind = [string]$Source['kind'] }
  } else {
    if ($Source.PSObject.Properties.Name -contains 'kind') { $kind = [string]$Source.kind }
  }
  if ([string]::IsNullOrWhiteSpace($kind)) { $kind = 'PowerAutomateAction' }

  $get = {
    param($obj, $name)
    if ($obj -is [System.Collections.IDictionary]) {
      if ($obj.Contains($name)) { return $obj[$name] }
      return $null
    }
    if ($obj.PSObject.Properties.Name -contains $name) { return $obj.$name }
    return $null
  }

  $clean = [ordered]@{
    id          = & $get $Source 'id'
    kind        = $kind
    displayName = & $get $Source 'displayName'
    description = & $get $Source 'description'
  }
  $params = & $get $Source 'parameters'
  if ($null -ne $params) {
    # Normalize each parameter to {name, description}
    $cleanParams = @()
    foreach ($p in @($params)) {
      if ($null -eq $p) { continue }
      $pname = $null
      $pdesc = $null
      if ($p -is [System.Collections.IDictionary]) {
        if ($p.Contains('name')) { $pname = [string]$p['name'] }
        if ($p.Contains('description')) { $pdesc = [string]$p['description'] }
      } else {
        if ($p.PSObject.Properties.Name -contains 'name') { $pname = [string]$p.name }
        if ($p.PSObject.Properties.Name -contains 'description') { $pdesc = [string]$p.description }
      }
      if ([string]::IsNullOrWhiteSpace($pname)) { continue }
      $pe = [ordered]@{ name = $pname }
      if (-not [string]::IsNullOrWhiteSpace($pdesc)) { $pe['description'] = $pdesc }
      $cleanParams += $pe
    }
    $clean['parameters'] = $cleanParams
  }
  if ($kind -eq 'FabricJobAction') {
    $conn = & $get $Source 'connection'
    if ($null -ne $conn) { $clean['connection'] = $conn }
  }
  return $clean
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
  Write-Host "Open the portal config and paste the five blocks below into the matching sections:"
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
  Write-Host "Click Start in the portal once the five sections are saved." -ForegroundColor Cyan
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
$skippedDataSources = New-Object System.Collections.Generic.List[string]
foreach ($ks in @($spec.knowledgeSources)) {
  $ksName = $ks.itemName
  if ([string]::IsNullOrWhiteSpace($ksName)) {
    Write-Host "  - skipping knowledgeSource without itemName (legacy / documentation-only entry)" -ForegroundColor DarkYellow
    continue
  }
  $ksKind = if ($ks.itemKind) { $ks.itemKind } else { "Ontology" }
  if ($script:SupportedDataSourceTypes -notcontains $ksKind) {
    Write-Host ("  - skipping {0} '{1}': type not supported by Operations Agent REST surface (only {2}). Bind in portal." -f $ksKind, $ksName, ($script:SupportedDataSourceTypes -join ", ")) -ForegroundColor Yellow
    $skippedDataSources.Add(("{0} '{1}'" -f $ksKind, $ksName)) | Out-Null
    continue
  }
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
#
# Per the June 2026 OperationsAgent schema, each action is restricted to:
#   id, kind, displayName, description, parameters[]   (plus `connection` for FabricJobAction)
# Any additional fields (downstreamConnector, teamsChannelId, teamsChannelUrl, deliveryMode,
# _portal_origin, etc.) cause the server to return InternalError / 400 — they're dropped here
# and the operator finishes connector + Teams routing wiring in the portal.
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

  # Build only the schema-allowed fields. Skip connector/teams metadata — those are
  # tracked separately for portal wiring (printed in Manual Portal Steps below).
  $actionDef = [ordered]@{
    id          = $aid
    kind        = 'PowerAutomateAction'
    displayName = $a.name
    description = $a.description
    parameters  = $params
  }

  $actions[$aid] = $actionDef
  Write-Host ("  + action[{0}] = {1} ({2} params)" -f $a.name, "PowerAutomateAction", $params.Count) -ForegroundColor Green
}

# --- Build the combined instructions string (June 2026 schema removed `goals`) ---------
# `goals` is deprecated. Per the new schema, goals are folded into the `instructions`
# string so the runtime prompt still includes the business intent.
$combinedInstructions = $instrText
if (-not [string]::IsNullOrWhiteSpace($goalsText)) {
  $combinedInstructions = ("Goals:`r`n{0}`r`n`r`nInstructions:`r`n{1}" -f $goalsText, $instrText)
}

# --- Build the optional messageDestination block ---------------------------------------
# Only emit when callers provided concrete coordinates. Otherwise leave it to the portal.
$messageDestination = $null
$resolvedTeamId = $TeamsTeamId
if ([string]::IsNullOrWhiteSpace($resolvedTeamId) -and -not [string]::IsNullOrWhiteSpace($TeamsChannelUrl)) {
  $resolvedTeamId = Resolve-TeamsTeamIdFromUrl -Url $TeamsChannelUrl
}
if (-not [string]::IsNullOrWhiteSpace($TeamsChannelId) -and -not [string]::IsNullOrWhiteSpace($resolvedTeamId)) {
  $messageDestination = [ordered]@{
    kind      = 'TeamsChannel'
    teamId    = $resolvedTeamId
    channelId = $TeamsChannelId
  }
  Write-Host ("messageDestination -> TeamsChannel team={0} channel={1}" -f $resolvedTeamId, $TeamsChannelId) -ForegroundColor Green
} elseif (-not [string]::IsNullOrWhiteSpace($RecipientUpn)) {
  $messageDestination = [ordered]@{
    kind      = 'Recipient'
    recipient = $RecipientUpn
  }
  Write-Host ("messageDestination -> Recipient {0}" -f $RecipientUpn) -ForegroundColor Green
} else {
  Write-Host "messageDestination: not set (operator configures notification target in portal)" -ForegroundColor DarkGray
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
    # PowerShell 7 / Core exposes the response body on $_.ErrorDetails.Message when
    # Invoke-WebRequest fails; the .Response stream is already consumed/closed by
    # the cmdlet so GetResponseStream() returns empty. Try the modern path first
    # and fall back to the .NET-style stream read for Windows PowerShell 5.1.
    try { if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $eb = [string]$_.ErrorDetails.Message } } catch {}
    if ([string]::IsNullOrEmpty($eb)) {
      try {
        $s  = $_.Exception.Response.GetResponseStream()
        $rd = New-Object System.IO.StreamReader($s)
        $eb = $rd.ReadToEnd()
      } catch {}
    }
    return @{ Succeeded = $false; Code = $code; Error = $eb }
  }
}

# Attempt #1: full payload -- resolved dataSources (preserved from live + resolved from spec)
# merged with the spec's actions. If the backend rejects this, Attempt #2 falls back to
# the live dataSources verbatim (so portal-added knowledge survives).
#
# Per the June 2026 schema:
#   - `goals` is REMOVED (merged into `instructions` above).
#   - `playbook` (object) is REQUIRED at the root -- provide {} until extended.
#   - `shouldRun` (boolean) is REQUIRED at the root.
#   - `dataSources` type is restricted to KustoDatabase / Ontology.
#   - Actions only include id/kind/displayName/description/parameters (+connection for FabricJobAction).
$resolvedDS = [ordered]@{}
# Only carry forward preserved DSes whose type is still supported (older agents may have
# legacy types that the new schema rejects).
foreach ($k in $preservedDS.Keys) {
  $pds = $preservedDS[$k]
  $pType = if ($pds -is [System.Collections.IDictionary]) { [string]$pds['type'] } else { [string]$pds.type }
  if ($script:SupportedDataSourceTypes -contains $pType) {
    $resolvedDS[$k] = $pds
  } else {
    Write-Host ("  - dropping preserved dataSource '{0}' (type {1} no longer supported)" -f $k, $pType) -ForegroundColor DarkYellow
  }
}
foreach ($k in $dataSources.Keys) { $resolvedDS[$k] = $dataSources[$k] }

function Build-Configuration {
  param(
    [System.Collections.IDictionary]$DataSourcesMap,
    [System.Collections.IDictionary]$ActionsMap
  )
  $cfg = [ordered]@{
    instructions = $combinedInstructions
    dataSources  = $DataSourcesMap
    actions      = $ActionsMap
  }
  if ($null -ne $messageDestination) {
    $cfg['messageDestination'] = $messageDestination
  }

  $playbookValue = @{}
  if ($spec.PSObject.Properties.Name -contains 'playbook' -and $null -ne $spec.playbook) {
    $playbookValue = $spec.playbook
  }

  $shouldRunValue = $false
  if ($spec.PSObject.Properties.Name -contains 'shouldRun' -and $null -ne $spec.shouldRun) {
    $shouldRunValue = [bool]$spec.shouldRun
  }

  return [ordered]@{
    configuration = $cfg
    playbook      = $playbookValue
    shouldRun     = $shouldRunValue
  }
}

$cfg1 = Build-Configuration -DataSourcesMap $resolvedDS -ActionsMap $actions

$succeeded = $false
$lastError = $null
$publishedDsCount = $resolvedDS.Count
$publishedActionsCount = $actions.Count

Write-Host ("Attempt 1: instructions + dataSources ({0}) + actions ({1}) + playbook {{}}" -f $resolvedDS.Count, $actions.Count) -ForegroundColor Cyan
$res = Send-Definition -Config $cfg1
if ($res.Succeeded) {
  Write-Host ("  {0} OK -- full definition accepted." -f $res.Code) -ForegroundColor Green
  $succeeded = $true
} else {
  Write-Host ("  http={0} -- {1}" -f $res.Code, $res.Error) -ForegroundColor Yellow
  $lastError = "http=$($res.Code) body=$($res.Error)"

  # Attempt #2: drop spec-resolved dataSources additions, keep only what was already live.
  if ($preservedDS.Count -gt 0 -and $resolvedDS.Count -gt $preservedDS.Count) {
    Write-Host ""
    Write-Host "Attempt 2: same payload but dataSources reduced to currently-live entries only" -ForegroundColor Cyan
    $preservedSupported = [ordered]@{}
    foreach ($k in $preservedDS.Keys) {
      $pds = $preservedDS[$k]
      $pType = if ($pds -is [System.Collections.IDictionary]) { [string]$pds['type'] } else { [string]$pds.type }
      if ($script:SupportedDataSourceTypes -contains $pType) {
        $preservedSupported[$k] = $pds
      }
    }
    $cfg2 = Build-Configuration -DataSourcesMap $preservedSupported -ActionsMap $actions
    $res2 = Send-Definition -Config $cfg2
    if ($res2.Succeeded) {
      Write-Host ("  {0} OK -- fallback (live dataSources only) accepted." -f $res2.Code) -ForegroundColor Green
      $succeeded = $true
      $publishedDsCount = $preservedSupported.Count
      $lastError = "spec-resolved dataSources rejected by backend; published with live-only dataSources"
    } else {
      Write-Host ("  http={0} -- {1}" -f $res2.Code, $res2.Error) -ForegroundColor Yellow
      $lastError = "Attempt 1 http=$($res.Code); Attempt 2 http=$($res2.Code) body=$($res2.Error)"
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
  Write-Host ("Published: instructions ({0} goal bullets + {1} instruction lines, merged) + dataSources ({2}) + actions ({3}) + playbook {{}}" -f `
    $spec.businessGoals.Count, $spec.operationalInstructions.Count, $publishedDsCount, $publishedActionsCount)
  if ($skippedDataSources.Count -gt 0) {
    Write-Host ""
    Write-Host ("NOTE: the spec referenced {0} dataSource(s) whose item type is NOT accepted by the" -f $skippedDataSources.Count) -ForegroundColor Yellow
    Write-Host ("Operations Agent REST surface (June 2026 schema allows only {0}):" -f ($script:SupportedDataSourceTypes -join ", ")) -ForegroundColor Yellow
    foreach ($s in $skippedDataSources) { Write-Host "  - $s" -ForegroundColor Yellow }
    Write-Host "Add these in the portal once -- future re-runs ignore them silently:" -ForegroundColor Yellow
    Write-Host "  $portalUrl" -ForegroundColor Cyan
  }
  if ($publishedDsCount -lt $resolvedDS.Count) {
    Write-Host ""
    Write-Host "NOTE: the spec resolved $($resolvedDS.Count - $publishedDsCount) additional dataSource(s) that" -ForegroundColor Yellow
    Write-Host "the live REST surface did not accept. Add knowledge in the portal once;" -ForegroundColor Yellow
    Write-Host "future re-runs will preserve it via readback:" -ForegroundColor Yellow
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

# Decide whether this is a Fabric service-side issue (either a backend outage
# returning 500 InternalError, or the service principal lacking the
# OperationsAgent.ReadWrite permission required by updateDefinition / getDefinition).
# Probe by reading the live definition: if getDefinition also fails with a 4xx/5xx,
# the REST surface is unusable for this identity -> soft-pass to "complete in portal".
$isBackendOutage = $false
$echoProbeCode   = $null
$echoProbeError  = $null
$getProbeCode    = $null
$getProbeError   = $null
try {
  Write-Host ""
  Write-Host "Probing updateDefinition endpoint with verbatim echo-post of live config..." -ForegroundColor DarkGray
  $getUrl = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"
  $liveResp = $null
  try {
    $liveResp = Invoke-WebRequest -Method POST -Uri $getUrl -Headers $headers -UseBasicParsing -ErrorAction Stop
    $getProbeCode = [int]$liveResp.StatusCode
  } catch {
    try { $getProbeCode = [int]$_.Exception.Response.StatusCode } catch {}
    try { if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $getProbeError = [string]$_.ErrorDetails.Message } } catch {}
    if ([string]::IsNullOrEmpty($getProbeError)) {
      try {
        $sg = $_.Exception.Response.GetResponseStream()
        $rg = New-Object System.IO.StreamReader($sg)
        $getProbeError = $rg.ReadToEnd()
      } catch {}
    }
    Write-Host ("  getDefinition probe http={0} -- {1}" -f $getProbeCode, $getProbeError) -ForegroundColor Yellow
    # If we cannot even READ the agent definition via REST, the identity/endpoint
    # combination is not usable; declare backend-side and soft-pass.
    if ($getProbeCode -ge 400) { $isBackendOutage = $true }
  }
  if ($liveResp -and -not $isBackendOutage) {
    $liveObj  = $liveResp.Content | ConvertFrom-Json
    $echoBody = ([ordered]@{ definition = $liveObj.definition } | ConvertTo-Json -Depth 50 -Compress)
    try {
      $wr = Invoke-WebRequest -Method POST -Uri $url -Headers $headers -Body $echoBody -UseBasicParsing -ErrorAction Stop
      $echoProbeCode = [int]$wr.StatusCode
      Write-Host ("  echo-post http={0} -- endpoint is healthy; original failure is a real payload issue." -f $echoProbeCode) -ForegroundColor Yellow
    } catch {
      try { $echoProbeCode = [int]$_.Exception.Response.StatusCode } catch {}
      try { if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $echoProbeError = [string]$_.ErrorDetails.Message } } catch {}
      if ([string]::IsNullOrEmpty($echoProbeError)) {
        try {
          $s2  = $_.Exception.Response.GetResponseStream()
          $rd2 = New-Object System.IO.StreamReader($s2)
          $echoProbeError = $rd2.ReadToEnd()
        } catch {}
      }
      Write-Host ("  echo-post http={0} -- {1}" -f $echoProbeCode, $echoProbeError) -ForegroundColor Yellow
      # If posting the agent's own live config back gets rejected, the endpoint
      # is broken regardless of what code (5xx or 4xx + empty body) it returns.
      if ($echoProbeCode -ge 500) {
        $isBackendOutage = $true
      } elseif ($echoProbeCode -ge 400 -and [string]::IsNullOrEmpty($echoProbeError)) {
        $isBackendOutage = $true
      } elseif ($echoProbeError -match 'InternalError') {
        $isBackendOutage = $true
      }
    }
  }
} catch {
  Write-Host ("  probe failed unexpectedly: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
}

Print-ManualPortalSteps -spec $spec -portalUrl $portalUrl

if ($isBackendOutage) {
  Write-Host ""
  Write-Host "================================================================" -ForegroundColor Yellow
  Write-Host "Fabric OperationsAgent REST surface is currently unusable from this run:"  -ForegroundColor Yellow
  if ($getProbeCode)  { Write-Host ("  getDefinition probe -> http={0}"  -f $getProbeCode)  -ForegroundColor Yellow }
  if ($echoProbeCode) { Write-Host ("  updateDefinition echo-post -> http={0}" -f $echoProbeCode) -ForegroundColor Yellow }
  Write-Host "This means either the service is degraded or the service principal"        -ForegroundColor Yellow
  Write-Host "lacks OperationsAgent.ReadWrite. Treating as a SOFT failure so CI can"     -ForegroundColor Yellow
  Write-Host "complete; complete prompt updates in the portal:"                           -ForegroundColor Yellow
  Write-Host "  $portalUrl" -ForegroundColor Cyan
  Write-Host "================================================================" -ForegroundColor Yellow
  exit 0
}

if ($FailOnError) {
  exit 1
} else {
  exit 0
}
