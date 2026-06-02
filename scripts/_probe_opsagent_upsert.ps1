#requires -Version 5.1
$ErrorActionPreference = "Stop"
$ProgressPreference    = "SilentlyContinue"

$ws  = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$aid = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"
$tok = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv

$specPath = Join-Path $PSScriptRoot "..\fabric\operations-agent\operations_agent_spec.json"
$spec = Get-Content -Raw -LiteralPath $specPath | ConvertFrom-Json

# Build goals string (one bullet per line).
$goals = ($spec.businessGoals | ForEach-Object { "- $_" }) -join "`r`n"

# Build instructions string (flatten the operationalInstructions array verbatim).
$instructions = ($spec.operationalInstructions) -join "`r`n"

$cfg = [ordered]@{
  '$schema'      = "https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json"
  configuration  = [ordered]@{
    goals        = $goals
    instructions = $instructions
    dataSources  = @{}
    actions      = @{}
  }
  shouldRun      = $false
}

$platform = [ordered]@{
  '$schema'  = "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json"
  metadata   = [ordered]@{
    type        = "OperationsAgent"
    displayName = "opsAgent_part_shortages"
  }
  config     = [ordered]@{
    version   = "2.0"
    logicalId = "00000000-0000-0000-0000-000000000000"
  }
}

function To-B64([object]$obj) {
  $json  = ($obj | ConvertTo-Json -Depth 50 -Compress:$false)
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
  return [Convert]::ToBase64String($bytes)
}

$cfgB64 = To-B64 $cfg
$pltB64 = To-B64 $platform

$body = [ordered]@{
  definition = [ordered]@{
    format = "OperationsAgentV1"
    parts  = @(
      [ordered]@{ path = "Configurations.json"; payload = $cfgB64; payloadType = "InlineBase64" },
      [ordered]@{ path = ".platform";           payload = $pltB64; payloadType = "InlineBase64" }
    )
  }
} | ConvertTo-Json -Depth 50 -Compress

$headers = @{ Authorization = "Bearer $tok"; "Content-Type" = "application/json" }
$uri = "https://api.fabric.microsoft.com/v1/workspaces/$ws/operationsAgents/$aid/updateDefinition?updateMetadata=False"

Write-Host "POST $uri"
Write-Host "Body bytes: $($body.Length)"

try {
  $r = Invoke-WebRequest -Method POST -Uri $uri -Headers $headers -Body $body -UseBasicParsing -ErrorAction Stop
  Write-Host "STATUS: $($r.StatusCode)"
  Write-Host "LOCATION: $($r.Headers.Location)"
  $r.Content | Out-String | Write-Host
}
catch {
  $resp = $_.Exception.Response
  if ($resp) {
    $code = $resp.StatusCode.value__
    $stream = $resp.GetResponseStream()
    $reader = New-Object System.IO.StreamReader($stream)
    $errText = $reader.ReadToEnd()
    Write-Host "ERR HTTP $code"
    Write-Host $errText
  }
  else {
    Write-Host "ERR $($_.Exception.Message)"
  }
}
