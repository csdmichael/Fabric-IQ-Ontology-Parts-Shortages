# Diagnostic: try a battery of ALTERNATIVE deployment paths for the Operations Agent
# when the canonical OperationsAgentV1 updateDefinition endpoint is returning 500.
#
# For each strategy we (a) record HTTP code, (b) capture the response body so the operator
# can see the exact error class (NotFound / NotImplemented / InternalError / etc.),
# and (c) summarize at the end which (if any) succeeded. This script does NOT mutate the
# agent on success -- every variant either echoes the live definition back (no change)
# or sends an explicit no-op payload, so it's safe to run repeatedly.
#
# Why: the canonical POST /v1/workspaces/{ws}/operationsAgents/{id}/updateDefinition is
# currently broken (500 InternalError on every body including an exact roundtrip of
# getDefinition -- see _probe_opsagent_echo.ps1). The Fabric platform exposes the same
# underlying item under several REST surfaces -- the generic Items API, item Definitions
# API, and the LRO pattern. One of them may bypass the broken handler.

$ErrorActionPreference = "Stop"
$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$AgentId     = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"
$BaseUrl     = "https://api.fabric.microsoft.com"

Write-Host "Acquiring Fabric token ..." -ForegroundColor DarkGray
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv)
$baseHeaders = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }
try { [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12 } catch { }

# Get live definition once so we can echo it back unchanged in mutation attempts.
$getUrl = "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"
Write-Host "POST $getUrl" -ForegroundColor DarkGray
$g  = Invoke-WebRequest -Method POST -Uri $getUrl -Headers $baseHeaders -UseBasicParsing -ErrorAction Stop
$gd = $g.Content | ConvertFrom-Json
Write-Host ("getDefinition OK -- format={0}, parts={1}" -f $gd.definition.format, $gd.definition.parts.Count) -ForegroundColor Green
$echoBody = @{ definition = $gd.definition } | ConvertTo-Json -Depth 50 -Compress

$results = New-Object System.Collections.Generic.List[object]
function Try-Strategy {
  param(
    [string]$Name,
    [string]$Method,
    [string]$Url,
    [hashtable]$ExtraHeaders = @{},
    [string]$Body = $null
  )
  $h = @{}
  foreach ($k in $baseHeaders.Keys) { $h[$k] = $baseHeaders[$k] }
  foreach ($k in $ExtraHeaders.Keys) { $h[$k] = $ExtraHeaders[$k] }
  $hdrSummary = ($ExtraHeaders.Keys | ForEach-Object { "$_=$($ExtraHeaders[$_])" }) -join "; "
  if ($hdrSummary) { $hdrSummary = " [$hdrSummary]" }
  Write-Host ""
  Write-Host ("--- {0}" -f $Name) -ForegroundColor Cyan
  Write-Host ("    {0} {1}{2}" -f $Method, $Url, $hdrSummary) -ForegroundColor DarkGray
  try {
    # Hard 30s timeout per call so a hung Prefer:respond-async LRO probe can't stall the suite.
    if ($Body) {
      $r = Invoke-WebRequest -Method $Method -Uri $Url -Headers $h -Body $Body -TimeoutSec 30 -UseBasicParsing -ErrorAction Stop
    } else {
      $r = Invoke-WebRequest -Method $Method -Uri $Url -Headers $h -TimeoutSec 30 -UseBasicParsing -ErrorAction Stop
    }
    $code = [int]$r.StatusCode
    $loc  = $r.Headers["Location"]
    Write-Host ("    [{0}] OK{1}" -f $code, $(if ($loc) { " -> Location=$loc" } else { "" })) -ForegroundColor Green
    $results.Add([pscustomobject]@{ Name=$Name; Code=$code; Status="OK"; Detail=$loc; }) | Out-Null
  } catch {
    $code = 0; $eb = ""; $err = ""
    try { $code = [int]$_.Exception.Response.StatusCode } catch {}
    try { $s = $_.Exception.Response.GetResponseStream(); $rd = New-Object System.IO.StreamReader($s); $eb = $rd.ReadToEnd() } catch {}
    if ($eb) {
      try { $err = ($eb | ConvertFrom-Json).errorCode } catch { $err = "" }
    }
    Write-Host ("    [{0}] FAIL -- {1}" -f $code, $(if ($err) { $err } else { $eb.Substring(0,[Math]::Min(200,$eb.Length)) })) -ForegroundColor Yellow
    $results.Add([pscustomobject]@{ Name=$Name; Code=$code; Status=$err; Detail=$eb.Substring(0,[Math]::Min(160,$eb.Length)); }) | Out-Null
  }
}

# Strategy 1: Generic Items API -- getDefinition (read sanity)
Try-Strategy -Name "Items API getDefinition" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/items/$AgentId/getDefinition"

# Strategy 2: Generic Items API -- updateDefinition (echo)
Try-Strategy -Name "Items API updateDefinition (echo)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/items/$AgentId/updateDefinition?updateMetadata=False" `
  -Body $echoBody

# Strategy 3: Generic Items API -- updateDefinition (echo + Prefer respond-async LRO)
Try-Strategy -Name "Items API updateDefinition (LRO echo)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/items/$AgentId/updateDefinition?updateMetadata=False" `
  -ExtraHeaders @{ "Prefer" = "respond-async" } `
  -Body $echoBody

# Strategy 4: operationsAgents updateDefinition w/o updateMetadata query
Try-Strategy -Name "operationsAgents updateDefinition (no query)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition" `
  -Body $echoBody

# Strategy 5: operationsAgents updateDefinition w/ updateMetadata=True (opposite default)
Try-Strategy -Name "operationsAgents updateDefinition (updateMetadata=True)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=True" `
  -Body $echoBody

# Strategy 6: operationsAgents updateDefinition w/ Prefer respond-async (LRO)
Try-Strategy -Name "operationsAgents updateDefinition (LRO echo)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False" `
  -ExtraHeaders @{ "Prefer" = "respond-async" } `
  -Body $echoBody

# Strategy 7: GET the item via generic Items API (read sanity, no mutation)
Try-Strategy -Name "Items API GET item" -Method GET `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/items/$AgentId"

# Strategy 8: PATCH metadata (displayName/description only -- no definition body)
$patchBody = (@{ displayName = "opsAgent_part_shortages"; description = "Operations Agent for on-call ops monitoring part shortages." } | ConvertTo-Json -Compress)
Try-Strategy -Name "Items API PATCH metadata" -Method PATCH `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/items/$AgentId" `
  -Body $patchBody

# Strategy 9: operationsAgents getDefinition with format=OperationsAgentV1 query
Try-Strategy -Name "operationsAgents getDefinition (?format=OperationsAgentV1)" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition?format=OperationsAgentV1"

# Strategy 10: lowercase operationsagents path
Try-Strategy -Name "operationsagents (lowercase) updateDefinition" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/operationsagents/$AgentId/updateDefinition?updateMetadata=False" `
  -Body $echoBody

# Strategy 11: AI-skill style path (Operations Agents are sometimes routed under aiskill)
Try-Strategy -Name "aiSkills updateDefinition" -Method POST `
  -Url "$BaseUrl/v1/workspaces/$WorkspaceId/aiSkills/$AgentId/updateDefinition?updateMetadata=False" `
  -Body $echoBody

Write-Host ""
Write-Host "=================================================================" -ForegroundColor DarkGray
Write-Host " SUMMARY" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor DarkGray
$results | Format-Table -AutoSize Name, Code, Status, Detail

$ok = $results | Where-Object { $_.Code -ge 200 -and $_.Code -lt 300 }
$lro = $results | Where-Object { $_.Code -eq 202 }
$accepted = $results | Where-Object { $_.Code -in @(200, 201, 202) }
Write-Host ""
if ($accepted) {
  Write-Host ("ACCEPTED strategies ({0}):" -f $accepted.Count) -ForegroundColor Green
  $accepted | ForEach-Object { Write-Host ("  - {0}  [{1}]" -f $_.Name, $_.Code) -ForegroundColor Green }
  Write-Host ""
  Write-Host "Next step: re-run with the accepted strategy in the provisioner." -ForegroundColor Green
} else {
  Write-Host "All mutation strategies failed. Preview API surface for OperationsAgent" -ForegroundColor Yellow
  Write-Host "updateDefinition is still broken across the alternative paths." -ForegroundColor Yellow
  Write-Host "Recommend: retry later, or finalize via portal." -ForegroundColor Yellow
}
