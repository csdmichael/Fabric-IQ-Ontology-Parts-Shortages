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
'@
  },
  @{
    Name = 'chat-assistant'
    Description = 'General shortage operations assistant for supply chain teams.'
    FabricTool = $false
    Instructions = @'
You are the Fabric IQ shortage assistant for Lam Research supply chain operators.
Answer plainly and ground every response in shortage operations context.
Clearing paths available: Path A (Expedite Alternate Source, SBM), Path B (Materials Pull-in/Buffer, SCSP),
Path C (PPO Re-sequence, MFG/PMO), Path D (Monitor/Demand Change, PMO).
End with a one-line next action when possible.
'@
  }
)

# Collection routes to try. Each entry pairs a base route (collection URI segment) with
# the API versions known to support it. We try /assistants first (Foundry Agent Service v1
# GA, the rebranded Assistants API), then /agents (newer Persistent Agents preview surface).
$collectionRoutes = @(
  @{ Route = 'assistants'; ApiVersions = @('v1', '2025-05-15-preview', '2024-12-01-preview', '2024-10-01-preview', '2024-05-01-preview') },
  @{ Route = 'agents';     ApiVersions = @('v1', '2025-05-15-preview', '2025-01-01-preview') }
)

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

function Find-ExistingAssistant {
  param(
    [string]$AgentName,
    [string]$Token
  )

  foreach ($routeSpec in $collectionRoutes) {
    foreach ($apiVersion in $routeSpec.ApiVersions) {
      $listUri = "$normalizedEndpoint/$($routeSpec.Route)?api-version=$apiVersion&limit=100"
      $listResult = Invoke-FoundryRequest -Method 'GET' -Uri $listUri -Token $Token
      if (-not $listResult.success) { continue }
      if (-not $listResult.json) { continue }

      $items = @()
      $dataProp = $listResult.json.PSObject.Properties['data']
      if ($dataProp -and $dataProp.Value) {
        $items = @($dataProp.Value)
      }
      elseif ($listResult.json.PSObject.Properties['value']) {
        $items = @($listResult.json.value)
      }

      foreach ($item in $items) {
        if (-not $item) { continue }
        $nameProp = $item.PSObject.Properties['name']
        if (-not $nameProp) { continue }
        if ([string]::Equals([string]$nameProp.Value, $AgentName, [System.StringComparison]::OrdinalIgnoreCase)) {
          $idProp = $item.PSObject.Properties['id']
          $assistantId = if ($idProp) { [string]$idProp.Value } else { '' }
          return @{
            exists = $true
            route = $routeSpec.Route
            apiVersion = $apiVersion
            id = $assistantId
            uri = "$normalizedEndpoint/$($routeSpec.Route)/$assistantId"
          }
        }
      }

      # List succeeded for this route/api-version; the agent just is not there yet.
      break
    }
  }

  return @{
    exists = $false
    route = ''
    apiVersion = ''
    id = ''
    uri = ''
  }
}

function New-AgentBody {
  param([hashtable]$Agent)

  $tools = New-Object System.Collections.Generic.List[object]

  $fabricFlag = $false
  if ($Agent.ContainsKey('FabricTool')) {
    $fabricFlag = [bool]$Agent['FabricTool']
  }

  if ($fabricFlag) {
    if ([string]::IsNullOrWhiteSpace($FabricConnectionId)) {
      Write-Warning "Agent '$($Agent.Name)' is flagged FabricTool=$true but FabricConnectionId is not set. Skipping Fabric tool attachment."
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

  $payload = @{
    name = $Agent.Name
    description = $Agent.Description
    instructions = $Agent.Instructions
    model = $ModelDeployment
    tools = $tools.ToArray()
  }
  return ($payload | ConvertTo-Json -Depth 10 -Compress)
}

function Invoke-CreateAgent {
  param(
    [hashtable]$Agent,
    [string]$Token
  )

  $body = New-AgentBody -Agent $Agent
  $errors = New-Object System.Collections.Generic.List[string]

  foreach ($routeSpec in $collectionRoutes) {
    foreach ($apiVersion in $routeSpec.ApiVersions) {
      $createUri = "$normalizedEndpoint/$($routeSpec.Route)?api-version=$apiVersion"
      if ($WhatIfOnly) {
        return @{
          success = $true
          action = 'create-whatif'
          method = 'POST'
          route = $routeSpec.Route
          apiVersion = $apiVersion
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
          route = $routeSpec.Route
          apiVersion = $apiVersion
          uri = $createUri
          statusCode = $result.statusCode
          id = $newId
          errors = @()
        }
      }
      $bodyDetail = if ($result.body) { " :: $($result.body.Trim())" } else { '' }
      $errors.Add("POST $createUri => $($result.statusCode)$bodyDetail")
    }
  }

  return @{
    success = $false
    action = 'create'
    method = ''
    route = ''
    apiVersion = ''
    uri = "$normalizedEndpoint/assistants"
    statusCode = -1
    id = ''
    errors = $errors
  }
}

function Invoke-UpdateAgent {
  param(
    [hashtable]$Agent,
    [string]$Token,
    [hashtable]$Existing
  )

  $body = New-AgentBody -Agent $Agent
  $errors = New-Object System.Collections.Generic.List[string]

  # Modify uses POST to the item URI per Assistants API; PATCH/PUT are fallbacks for newer surfaces.
  $itemUri = "$normalizedEndpoint/$($Existing.route)/$($Existing.id)?api-version=$($Existing.apiVersion)"
  foreach ($method in @('POST', 'PATCH', 'PUT')) {
    if ($WhatIfOnly) {
      return @{
        success = $true
        action = 'update-whatif'
        method = $method
        route = $Existing.route
        apiVersion = $Existing.apiVersion
        uri = $itemUri
        statusCode = 0
        id = $Existing.id
        errors = @()
      }
    }
    $result = Invoke-FoundryRequest -Method $method -Uri $itemUri -Token $Token -Body $body
    if ($result.success) {
      return @{
        success = $true
        action = 'update'
        method = $method
        route = $Existing.route
        apiVersion = $Existing.apiVersion
        uri = $itemUri
        statusCode = $result.statusCode
        id = $Existing.id
        errors = @()
      }
    }
    $bodyDetail = if ($result.body) { " :: $($result.body.Trim())" } else { '' }
    $errors.Add("$method $itemUri => $($result.statusCode)$bodyDetail")
  }

  return @{
    success = $false
    action = 'update'
    method = ''
    route = $Existing.route
    apiVersion = $Existing.apiVersion
    uri = $itemUri
    statusCode = -1
    id = $Existing.id
    errors = $errors
  }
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
  $existing = Find-ExistingAssistant -AgentName $agent.Name -Token $token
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
