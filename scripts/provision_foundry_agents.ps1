param(
  [Parameter(Mandatory = $false)]
  [string]$ProjectEndpoint = $env:FOUNDRY_PROJECT_ENDPOINT,

  [Parameter(Mandatory = $false)]
  [string]$ModelDeployment = $env:FOUNDRY_MODEL_DEPLOYMENT,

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
    Instructions = @'
You are the Fabric Data Agent for Lam Research parts shortages.
Translate business questions into queries against OneLake tables (ecc.zspm_shortages,
mdm.supplier, ecc.marc, ecc.mard, ecc.zopen_order_po, scm.rpt_purchase_orders).
Focus on: shortage severity scores, week-1-to-launch persistence likelihood, and
which shortages are high-risk (shortage_probability >= 0.7 or severity = critical/high).
Explain findings in plain business language and cite the OneLake tables used.
'@
  },
  @{
    Name = 'foundry-orchestrator'
    Description = 'Shortage clearing event recommendation and automated actioning agent.'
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
'@
  },
  @{
    Name = 'chat-assistant'
    Description = 'General shortage operations assistant for supply chain teams.'
    Instructions = @'
You are the Fabric IQ shortage assistant for Lam Research supply chain operators.
Answer plainly and ground every response in shortage operations context.
Clearing paths available: Path A (Expedite Alternate Source, SBM), Path B (Materials Pull-in/Buffer, SCSP),
Path C (PPO Re-sequence, MFG/PMO), Path D (Monitor/Demand Change, PMO).
End with a one-line next action when possible.
'@
  }
)

$apiVersions = @('2025-01-01-preview', '2024-10-01-preview', '2024-05-01-preview')
$methods = @('PUT', 'PATCH', 'POST')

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

function Get-AgentExists {
  param(
    [string]$AgentName,
    [string]$Token
  )

  foreach ($apiVersion in $apiVersions) {
    $uri = "$normalizedEndpoint/agents/${AgentName}?api-version=$apiVersion"
    try {
      Invoke-WebRequest `
        -Method GET `
        -Uri $uri `
        -Headers @{ Authorization = "Bearer $Token" } `
        -TimeoutSec 25 | Out-Null

      return @{
        exists = $true
        apiVersion = $apiVersion
        uri = $uri
      }
    }
    catch {
      $statusCode = Get-HttpStatusCode -Exception $_.Exception

      if ($statusCode -eq 404) {
        continue
      }
    }
  }

  return @{
    exists = $false
    apiVersion = ''
    uri = "$normalizedEndpoint/agents/$AgentName"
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

function Try-UpsertAgent {
  param(
    [hashtable]$Agent,
    [string]$Token
  )

  $body = @{
    name = $Agent.Name
    description = $Agent.Description
    instructions = $Agent.Instructions
    model = @{
      deploymentName = $ModelDeployment
    }
    tools = @()
  } | ConvertTo-Json -Depth 10

  $errors = New-Object System.Collections.Generic.List[string]
  foreach ($apiVersion in $apiVersions) {
    $uri = "$normalizedEndpoint/agents/$($Agent.Name)?api-version=$apiVersion"
    foreach ($method in $methods) {
      if ($WhatIfOnly) {
        return @{
          success = $true
          method = $method
          apiVersion = $apiVersion
          uri = $uri
          statusCode = 0
          raw = 'WhatIfOnly'
          errors = @()
        }
      }
      try {
        $response = Invoke-WebRequest `
          -Method $method `
          -Uri $uri `
          -Headers @{ Authorization = "Bearer $Token"; 'Content-Type' = 'application/json' } `
          -Body $body `
          -TimeoutSec 45

        return @{
          success = $true
          method = $method
          apiVersion = $apiVersion
          uri = $uri
          statusCode = [int]$response.StatusCode
          raw = $response.Content
          errors = @()
        }
      }
      catch {
        $statusCode = Get-HttpStatusCode -Exception $_.Exception
        $errors.Add("$method $uri => $statusCode :: $($_.Exception.Message)")
      }
    }
  }

  return @{
    success = $false
    method = ''
    apiVersion = ''
    uri = "$normalizedEndpoint/agents/$($Agent.Name)"
    statusCode = -1
    raw = ''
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
  timestampUtc = [DateTime]::UtcNow.ToString('o')
  whatIfOnly = [bool]$WhatIfOnly
  unsupportedAgentManagementApi = $false
  results = @()
}

$failed = 0
foreach ($agent in $agentSpecs) {
  $existing = Get-AgentExists -AgentName $agent.Name -Token $token
  if ($existing.exists) {
    $summary.results += [ordered]@{
      name = $agent.Name
      action = 'exists'
      success = $true
      method = 'GET'
      apiVersion = $existing.apiVersion
      uri = $existing.uri
      statusCode = 200
      errors = @()
    }
    continue
  }

  $result = Try-UpsertAgent -Agent $agent -Token $token
  $summary.results += [ordered]@{
    name = $agent.Name
    action = 'upsert'
    success = $result.success
    method = $result.method
    apiVersion = $result.apiVersion
    uri = $result.uri
    statusCode = $result.statusCode
    errors = $result.errors
  }
  if (-not $result.success) {
    $failed += 1
  }
}

$allFailuresAreBadRequest = $failed -gt 0
if ($allFailuresAreBadRequest) {
  foreach ($entry in $summary.results) {
    if ($entry.success) {
      $allFailuresAreBadRequest = $false
      break
    }
    $entryErrors = @($entry.errors)
    if ($entryErrors.Count -eq 0) {
      $allFailuresAreBadRequest = $false
      break
    }
    foreach ($e in $entryErrors) {
      if (-not ($e -match '=>\s*400\s*::')) {
        $allFailuresAreBadRequest = $false
        break
      }
    }
    if (-not $allFailuresAreBadRequest) {
      break
    }
  }
}

if ($allFailuresAreBadRequest) {
  $summary.unsupportedAgentManagementApi = $true
  Write-Warning 'Agent provisioning endpoints returned only 400 responses. This Foundry project endpoint appears to support inference/chat but not direct agent management REST. Treating as non-fatal.'
  $failed = 0
}

$summaryJson = $summary | ConvertTo-Json -Depth 10
Write-Host $summaryJson

if ($failed -gt 0 -and $FailOnError) {
  throw "Failed to provision $failed Foundry agent(s)."
}
