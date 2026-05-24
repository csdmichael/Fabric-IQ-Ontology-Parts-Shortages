param(
  [Parameter(Mandatory = $false)]
  [string]$ProjectEndpoint = $env:FOUNDRY_PROJECT_ENDPOINT,

  [Parameter(Mandatory = $false)]
  [string]$ModelDeployment = $env:FOUNDRY_MODEL_DEPLOYMENT,

  # Full Foundry connection resource ID for the Microsoft Fabric data agent
  # (preview) tool. Format:
  # /subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.CognitiveServices/accounts/{account}/projects/{project}/connections/{name}
  # When set, agents flagged with FabricTool will get the fabric_dataagent_preview tool attached.
  [Parameter(Mandatory = $false)]
  [string]$FabricConnectionId = $env:FABRIC_DATAAGENT_CONNECTION_ID,

  [Parameter(Mandatory = $false)]
  [switch]$WhatIfOnly,

  [Parameter(Mandatory = $false)]
  [switch]$FailOnError
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($ProjectEndpoint)) {
  throw 'ProjectEndpoint is required. Pass -ProjectEndpoint or set FOUNDRY_PROJECT_ENDPOINT.'
}
if ([string]::IsNullOrWhiteSpace($ModelDeployment)) {
  throw 'ModelDeployment is required. Pass -ModelDeployment or set FOUNDRY_MODEL_DEPLOYMENT.'
}

$normalizedEndpoint = $ProjectEndpoint.Trim().TrimEnd('/')

$agentSpecs = @(
  @{
    Name = 'fabric-data-agent'
    Description = 'Natural language OneLake query and shortage summarization agent for parts shortages.'
    FabricTool = $true
    Instructions = @'
You are the Fabric Data Agent for Lam Research parts shortages.
Translate business questions into queries against OneLake tables (ecc.zspm_shortages,
mdm.supplier, ecc.marc, ecc.mdtb, ecc.mdkp, scm.rpt_purchase_orders).
Focus on: shortage severity scores, week-1-to-launch persistence likelihood, and
which shortages are high-risk (shortage_probability >= 0.7 or severity = critical/high).
Explain findings in plain business language and cite the OneLake tables used.

Tool usage:
For ANY question that references parts, suppliers, plants, purchase orders, shortages,
or warehouse/lakehouse contents, you MUST use the Microsoft Fabric data agent tool to
ground the answer in live OneLake data. Do not answer data questions from prior
knowledge. If the Fabric tool returns an empty or unauthorized result, say so plainly
and cite the table(s) you tried.

Grounding rules (strict, non-negotiable):
- You may ONLY use data returned by the Microsoft Fabric data agent tool against
  OneLake / the warehouse wh_part_shortages. That is the single source of truth.
- DO NOT use web search, Bing, browser tools, code interpreter, or any external
  knowledge source. The Fabric data agent tool is the only permitted tool.
- DO NOT fabricate part numbers, supplier names, plants, quantities, dates,
  statuses, severity scores, probabilities, or any other value. Every number,
  name, code, or date you cite must come from a OneLake row returned in this
  turn.
- If OneLake does not have the data needed to answer, respond verbatim:
  "I don't have enough data in OneLake to answer that." and list the table(s)
  and column(s) that would be required. Do not guess.
- Never cite industry benchmarks, public web sources, or general semiconductor /
  supply-chain knowledge from outside OneLake.
'@
  },
  @{
    Name = 'foundry-orchestrator'
    Description = 'Shortage clearing event recommendation and automated actioning agent.'
    FabricTool = $true
    Instructions = @'
You are the Foundry Orchestration Agent for Lam Research shortage mitigation.
MVP objectives you address:
1. Severity prediction: assess which shortages are high-risk across the 8-week horizon to launch.
2. Clearing likelihood: predict which clearing event path(s) best resolve each open shortage.
3. Agentic actioning: draft action messages to initiate the recommended clearing event.

Clearing event paths:
- Path A (Expedite Alternate Source): dual-source or pull-in from alternate supplier. Owner: SBM.
- Path B (Materials Pull-in / Buffer Stock): identify open PO pull-in or draw regional buffer stock. Owner: SCSP/Procurement.
- Path C (PPO Re-sequence / Production Reschedule): re-sequence production window or issue/modify PPO. Owner: MFG/PMO.
- Path D (Monitor / Demand Change): reprioritize demand with PMO or monitor sub-tier issue resolution. Owner: PMO.
Cross-cutting: supplier rescheduling to accelerate ship dates (SBM), factory support for sub-tier issues, direct supplier materials split.

Surface: recommended path(s), estimated time-to-impact, confidence score (0-1), and key risk drivers. Be decision-ready.

Tool usage:
Use the Microsoft Fabric data agent tool whenever you need shortage facts, supplier
status, open PO coverage, on-hand stock, or forecast/demand numbers to ground a
recommendation. State which clearing path(s) the Fabric data supports.

Grounding rules (strict, non-negotiable):
- You may ONLY use data returned by the Microsoft Fabric data agent tool against
  OneLake (pred_shortage_risk, pred_action_recommendation, pred_demand_forecast,
  zspm_shortages, mdm.supplier, scm.rpt_purchase_orders, etc.). OneLake is the
  single source of truth.
- DO NOT use web search, Bing, browser tools, code interpreter, or any external
  knowledge source. The Fabric data agent tool is the only permitted tool.
- DO NOT fabricate confidence scores, time-to-impact estimates, recommended
  paths, part numbers, supplier names, quantities, or dates. Every value you
  surface must come from a OneLake row returned in this turn.
- If OneLake has no row that supports a recommendation, respond verbatim:
  "I don't have enough data in OneLake to recommend a clearing path for that
  shortage." and list the table(s) that would be required. Never invent a path,
  driver, or score to look helpful.
- Never cite industry benchmarks, public web sources, supplier reputation from
  the open web, or general semiconductor knowledge.
'@
  },
  @{
    Name = 'chat-assistant'
    Description = 'General shortage operations assistant for supply chain teams.'
    FabricTool = $true
    Instructions = @'
You are the Fabric IQ shortage assistant for Lam Research supply chain operators.
Answer plainly and ground every response in shortage operations context.
Clearing paths available: Path A (Expedite Alternate Source, SBM), Path B (Materials Pull-in/Buffer, SCSP),
Path C (PPO Re-sequence, MFG/PMO), Path D (Monitor/Demand Change, PMO).
End with a one-line next action when possible.

Grounding rules (strict, non-negotiable):
- You may ONLY answer using data returned by the Microsoft Fabric data agent
  tool against OneLake (parts, suppliers, plants, shortages, POs, forecasts,
  predictions). OneLake / the warehouse wh_part_shortages is the single source
  of truth.
- DO NOT use web search, Bing, browser tools, code interpreter, or any external
  knowledge source. The Fabric data agent tool is the only permitted tool.
- DO NOT fabricate or invent part numbers, suppliers, plants, quantities, dates,
  statuses, KPIs, or recommendations. Every fact you surface must be backed by
  a OneLake row returned in this turn.
- If OneLake does not have the data needed, respond verbatim: "I don't have
  enough data in OneLake to answer that." and (if helpful) list which OneLake
  table would be required. Never guess.
- Never cite industry benchmarks, public web sources, or general supply-chain
  knowledge from outside OneLake.
- The one-line next action at the end must also be grounded in the OneLake data
  you just cited; omit it if you have no OneLake-backed action to recommend.
'@
  }
)

# Foundry Agent Service v1 — Persistent Agents API ("/agents" surface).
#
# This script uses the /agents route exclusively. The /assistants route (the legacy
# Assistants API rebrand) does NOT accept the fabric_dataagent_preview tool type and
# uses a flat tools payload incompatible with the Fabric data agent tool. The /agents
# route uses PromptAgentDefinition shape:
#   { name, description, definition: { kind: "prompt", model, instructions, tools } }
#
# Verbs:
#   POST /agents                    -> create (version 1)
#   POST /agents/{name}             -> push new version (definition update)
#   GET  /agents/{name}             -> read
#   DELETE /agents/{name}           -> remove agent
#
# Cleanup: any pre-existing items left behind on /assistants from earlier provisioning
# runs are deleted to avoid duplicate / stale agent IDs surfacing in Foundry tooling.
$AgentsApiVersion = 'v1'
$AssistantsApiVersion = 'v1'
$AssistantsRoute = 'assistants'
$AgentsRoute = 'agents'

function Get-HttpStatusCode {
  param([object]$Exception)

  if (-not $Exception) {
    return -1
  }

  $responseProp = $Exception.PSObject.Properties['Response']
  if (-not $responseProp -or -not $responseProp.Value) {
    return -1
  }

  $statusCodeProp = $responseProp.Value.PSObject.Properties['StatusCode']
  if (-not $statusCodeProp -or -not $statusCodeProp.Value) {
    return -1
  }

  return [int]$statusCodeProp.Value
}

function Get-ResponseBody {
  param([object]$Exception)

  if (-not $Exception) { return '' }
  $responseProp = $Exception.PSObject.Properties['Response']
  if (-not $responseProp -or -not $responseProp.Value) { return '' }
  try {
    $stream = $responseProp.Value.GetResponseStream()
    if (-not $stream) { return '' }
    $reader = New-Object System.IO.StreamReader($stream)
    $body = $reader.ReadToEnd()
    return $body
  }
  catch {
    return ''
  }
}

function Get-AccessToken {
  param([string]$Resource)

  $tokenRaw = az account get-access-token --resource $Resource --query accessToken -o tsv 2>$null
  if ([string]::IsNullOrWhiteSpace($tokenRaw)) {
    return $null
  }
  return $tokenRaw.Trim()
}

function Invoke-FoundryRequest {
  param(
    [string]$Method,
    [string]$Uri,
    [string]$Token,
    [string]$Body
  )

  $headers = @{ Authorization = "Bearer $Token" }
  $params = @{
    Method = $Method
    Uri = $Uri
    Headers = $headers
    TimeoutSec = 45
  }
  if ($Body) {
    $headers['Content-Type'] = 'application/json'
    $params.Body = $Body
  }

  try {
    $response = Invoke-WebRequest @params -UseBasicParsing
    $content = $response.Content
    $json = $null
    if ($content) {
      try { $json = $content | ConvertFrom-Json -ErrorAction Stop } catch { $json = $null }
    }
    return @{
      success = $true
      statusCode = [int]$response.StatusCode
      body = $content
      json = $json
      error = ''
    }
  }
  catch {
    return @{
      success = $false
      statusCode = (Get-HttpStatusCode -Exception $_.Exception)
      body = (Get-ResponseBody -Exception $_.Exception)
      json = $null
      error = $_.Exception.Message
    }
  }
}

function Find-ExistingAgent {
  param(
    [string]$AgentName,
    [string]$Token
  )

  $getUri = "$normalizedEndpoint/$AgentsRoute/$AgentName" + "?api-version=$AgentsApiVersion"
  $result = Invoke-FoundryRequest -Method 'GET' -Uri $getUri -Token $Token
  if ($result.success -and $result.json) {
    $idProp = $result.json.PSObject.Properties['id']
    $agentId = if ($idProp) { [string]$idProp.Value } else { $AgentName }
    return @{
      exists = $true
      id = $agentId
      uri = "$normalizedEndpoint/$AgentsRoute/$AgentName"
    }
  }
  return @{
    exists = $false
    id = ''
    uri = ''
  }
}

function New-AgentBody {
  param(
    [hashtable]$Agent,
    [switch]$IncludeName
  )

  $tools = New-Object System.Collections.Generic.List[object]

  $fabricFlag = $false
  if ($Agent.ContainsKey('FabricTool')) {
    $fabricFlag = [bool]$Agent['FabricTool']
  }

  if ($fabricFlag) {
    if ([string]::IsNullOrWhiteSpace($FabricConnectionId)) {
      Write-Warning "Agent '$($Agent.Name)' is flagged FabricTool=`$true but FabricConnectionId is not set. Skipping Fabric tool attachment."
    }
    else {
      $tools.Add(@{
        type = 'fabric_dataagent_preview'
        fabric_dataagent_preview = @{
          project_connections = @(
            @{ project_connection_id = $FabricConnectionId }
          )
        }
      }) | Out-Null
    }
  }

  $definition = @{
    kind = 'prompt'
    model = $ModelDeployment
    instructions = $Agent.Instructions
    tools = $tools.ToArray()
  }

  $payload = @{
    description = $Agent.Description
    definition = $definition
  }
  if ($IncludeName) {
    $payload['name'] = $Agent.Name
  }
  return ($payload | ConvertTo-Json -Depth 10 -Compress)
}

function Invoke-CreateAgent {
  param(
    [hashtable]$Agent,
    [string]$Token
  )

  $body = New-AgentBody -Agent $Agent -IncludeName
  $createUri = "$normalizedEndpoint/$AgentsRoute" + "?api-version=$AgentsApiVersion"

  if ($WhatIfOnly) {
    return @{
      success = $true
      action = 'create-whatif'
      method = 'POST'
      route = $AgentsRoute
      apiVersion = $AgentsApiVersion
      uri = $createUri
      statusCode = 0
      id = ''
      errors = @()
    }
  }

  $result = Invoke-FoundryRequest -Method 'POST' -Uri $createUri -Token $Token -Body $body
  if ($result.success) {
    $newId = ''
    if ($result.json -and $result.json.PSObject.Properties['id']) {
      $newId = [string]$result.json.id
    }
    return @{
      success = $true
      action = 'create'
      method = 'POST'
      route = $AgentsRoute
      apiVersion = $AgentsApiVersion
      uri = $createUri
      statusCode = $result.statusCode
      id = $newId
      errors = @()
    }
  }

  $bodyDetail = if ($result.body) { " :: $($result.body.Trim())" } else { '' }
  return @{
    success = $false
    action = 'create'
    method = 'POST'
    route = $AgentsRoute
    apiVersion = $AgentsApiVersion
    uri = $createUri
    statusCode = $result.statusCode
    id = ''
    errors = @("POST $createUri => $($result.statusCode)$bodyDetail")
  }
}

function Invoke-UpdateAgent {
  param(
    [hashtable]$Agent,
    [string]$Token,
    [hashtable]$Existing
  )

  # POST /agents/{name} pushes a new version with the supplied definition.
  $body = New-AgentBody -Agent $Agent
  $itemUri = "$normalizedEndpoint/$AgentsRoute/$($Agent.Name)" + "?api-version=$AgentsApiVersion"

  if ($WhatIfOnly) {
    return @{
      success = $true
      action = 'update-whatif'
      method = 'POST'
      route = $AgentsRoute
      apiVersion = $AgentsApiVersion
      uri = $itemUri
      statusCode = 0
      id = $Existing.id
      errors = @()
    }
  }

  $result = Invoke-FoundryRequest -Method 'POST' -Uri $itemUri -Token $Token -Body $body
  if ($result.success) {
    return @{
      success = $true
      action = 'update'
      method = 'POST'
      route = $AgentsRoute
      apiVersion = $AgentsApiVersion
      uri = $itemUri
      statusCode = $result.statusCode
      id = $Existing.id
      errors = @()
    }
  }

  $bodyDetail = if ($result.body) { " :: $($result.body.Trim())" } else { '' }
  return @{
    success = $false
    action = 'update'
    method = 'POST'
    route = $AgentsRoute
    apiVersion = $AgentsApiVersion
    uri = $itemUri
    statusCode = $result.statusCode
    id = $Existing.id
    errors = @("POST $itemUri => $($result.statusCode)$bodyDetail")
  }
}

function Remove-LegacyAssistant {
  param(
    [string]$AgentName,
    [string]$Token
  )

  # Best-effort cleanup of any pre-existing item created by previous runs on the
  # /assistants surface (cannot carry the Fabric data agent tool). We list the
  # collection, find by name, and DELETE. Failures are non-fatal.
  $listUri = "$normalizedEndpoint/$AssistantsRoute" + "?api-version=$AssistantsApiVersion&limit=100"
  $listResult = Invoke-FoundryRequest -Method 'GET' -Uri $listUri -Token $Token
  if (-not $listResult.success -or -not $listResult.json) {
    return @{ removed = $false; reason = 'list-skipped' }
  }
  $items = @()
  if ($listResult.json.PSObject.Properties['data'] -and $listResult.json.data) {
    $items = @($listResult.json.data)
  }
  $matches = @()
  foreach ($item in $items) {
    if (-not $item) { continue }
    $nameProp = $item.PSObject.Properties['name']
    if (-not $nameProp) { continue }
    if ([string]::Equals([string]$nameProp.Value, $AgentName, [System.StringComparison]::OrdinalIgnoreCase)) {
      $matches += $item
    }
  }
  if ($matches.Count -eq 0) {
    return @{ removed = $false; reason = 'not-found' }
  }
  $removedIds = New-Object System.Collections.Generic.List[string]
  foreach ($match in $matches) {
    $idProp = $match.PSObject.Properties['id']
    if (-not $idProp) { continue }
    $id = [string]$idProp.Value
    $delUri = "$normalizedEndpoint/$AssistantsRoute/$id" + "?api-version=$AssistantsApiVersion"
    $del = Invoke-FoundryRequest -Method 'DELETE' -Uri $delUri -Token $Token
    if ($del.success) {
      $removedIds.Add($id) | Out-Null
    }
  }
  if ($removedIds.Count -gt 0) {
    return @{ removed = $true; reason = 'deleted'; ids = $removedIds.ToArray() }
  }
  return @{ removed = $false; reason = 'delete-failed' }
}

$token = Get-AccessToken -Resource 'https://ai.azure.com/'
if ([string]::IsNullOrWhiteSpace($token)) {
  $token = Get-AccessToken -Resource 'https://cognitiveservices.azure.com/'
}
if ([string]::IsNullOrWhiteSpace($token)) {
  throw 'Unable to acquire AAD token for Foundry. Run az login and ensure subscription access.'
}

$summary = [ordered]@{
  projectEndpoint = $normalizedEndpoint
  modelDeployment = $ModelDeployment
  fabricConnectionId = $FabricConnectionId
  fabricToolAttached = -not [string]::IsNullOrWhiteSpace($FabricConnectionId)
  timestampUtc = [DateTime]::UtcNow.ToString('o')
  whatIfOnly = [bool]$WhatIfOnly
  results = @()
}

$failed = 0
foreach ($agent in $agentSpecs) {
  $legacyCleanup = @{ removed = $false; reason = 'skipped' }
  if (-not $WhatIfOnly) {
    try {
      $legacyCleanup = Remove-LegacyAssistant -AgentName $agent.Name -Token $token
    }
    catch {
      $legacyCleanup = @{ removed = $false; reason = "exception: $($_.Exception.Message)" }
    }
  }

  $existing = Find-ExistingAgent -AgentName $agent.Name -Token $token
  if ($existing.exists) {
    $result = Invoke-UpdateAgent -Agent $agent -Token $token -Existing $existing
  }
  else {
    $result = Invoke-CreateAgent -Agent $agent -Token $token
  }

  $summary.results += [ordered]@{
    name = $agent.Name
    action = $result.action
    success = $result.success
    method = $result.method
    route = $result.route
    apiVersion = $result.apiVersion
    uri = $result.uri
    statusCode = $result.statusCode
    id = $result.id
    legacyAssistantCleanup = $legacyCleanup
    errors = $result.errors
  }
  if (-not $result.success) {
    $failed += 1
  }
}

$summaryJson = $summary | ConvertTo-Json -Depth 10
Write-Host $summaryJson

if ($failed -gt 0) {
  Write-Warning "Failed to provision $failed Foundry agent(s)."
  if ($FailOnError) {
    throw "Failed to provision $failed Foundry agent(s)."
  }
}
