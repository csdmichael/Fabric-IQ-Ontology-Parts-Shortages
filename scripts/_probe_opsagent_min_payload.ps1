# Diagnostic v2: Test whether payload SIZE or payload SHAPE is the trigger for the
# updateDefinition 500/timeout. The v1 alt-APIs probe (_probe_opsagent_alt_apis.ps1)
# proved the write path is broken across all spellings of the endpoint when echoing
# the full 8 KB live definition back. This probe sends a series of progressively
# smaller payloads down the canonical operationsAgents updateDefinition path to
# isolate the failure mode.
#
# Strategies:
#   A. Empty goals + empty instructions + no dataSources + no actions (~120 bytes)
#   B. Original .platform part ONLY (preserve metadata, drop Configurations.json)
#   C. Configurations.json with goals only (no instructions, no actions, no DS)
#   D. Configurations.json with instructions only (no goals, no actions, no DS)
#   E. echo back (current full payload baseline)
#
# Each call is given a hard 45s timeout so a slow-failing handler still produces a
# captured HTTP code/body rather than [0]/timeout.

$ErrorActionPreference = "Stop"
$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$AgentId     = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"
$BaseUrl     = "https://api.fabric.microsoft.com"

Write-Host "Acquiring Fabric token ..." -ForegroundColor DarkGray
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv)
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }
try { [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12 } catch { }

$getUrl = "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"
$g  = Invoke-WebRequest -Method POST -Uri $getUrl -Headers $headers -TimeoutSec 45 -UseBasicParsing -ErrorAction Stop
$gd = $g.Content | ConvertFrom-Json
Write-Host ("getDefinition OK -- parts={0}" -f $gd.definition.parts.Count) -ForegroundColor Green

$cfgPart = $gd.definition.parts | Where-Object { $_.path -eq 'Configurations.json' }
$pltPart = $gd.definition.parts | Where-Object { $_.path -eq '.platform' }
$cfgJson = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($cfgPart.payload))
$pltJson = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($pltPart.payload))
Write-Host ("  Configurations.json: {0} bytes" -f $cfgJson.Length)
Write-Host ("  .platform           : {0} bytes" -f $pltJson.Length)

$updUrl = "$BaseUrl/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False"
$results = New-Object System.Collections.Generic.List[object]

function Send-Variant {
  param([string]$Name, [string]$BodyJson)
  $bytes = [System.Text.Encoding]::UTF8.GetByteCount($BodyJson)
  Write-Host ""
  Write-Host ("--- {0} ({1} bytes)" -f $Name, $bytes) -ForegroundColor Cyan
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try {
    $r = Invoke-WebRequest -Method POST -Uri $updUrl -Headers $headers -Body $BodyJson -TimeoutSec 45 -UseBasicParsing -ErrorAction Stop
    $sw.Stop()
    Write-Host ("    [{0}] OK ({1} ms)" -f [int]$r.StatusCode, $sw.ElapsedMilliseconds) -ForegroundColor Green
    $results.Add([pscustomobject]@{ Name=$Name; Bytes=$bytes; Code=[int]$r.StatusCode; Ms=$sw.ElapsedMilliseconds; ErrorCode=""; }) | Out-Null
  } catch {
    $sw.Stop()
    $code = 0; $eb = ""; $err = ""
    try { $code = [int]$_.Exception.Response.StatusCode } catch {}
    try { $s = $_.Exception.Response.GetResponseStream(); $rd = New-Object System.IO.StreamReader($s); $eb = $rd.ReadToEnd() } catch {}
    if ($eb) { try { $err = ($eb | ConvertFrom-Json).errorCode } catch { $err = "" } }
    Write-Host ("    [{0}] FAIL after {1} ms -- {2}" -f $code, $sw.ElapsedMilliseconds, $(if ($err) { $err } else { "(no body)" })) -ForegroundColor Yellow
    if ($eb -and -not $err) { Write-Host ("    body: {0}" -f $eb.Substring(0, [Math]::Min(180, $eb.Length))) -ForegroundColor DarkYellow }
    $results.Add([pscustomobject]@{ Name=$Name; Bytes=$bytes; Code=$code; Ms=$sw.ElapsedMilliseconds; ErrorCode=$err; }) | Out-Null
  }
}

function Encode-B64 { param([string]$Text) [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($Text)) }

# Variant A: minimum-possible Configurations.json + original .platform
$minCfg = '{"$schema":"https://developer.microsoft.com/json-schemas/fabric/item/operationsAgents/definition/1.0.0/schema.json","configuration":{"goals":"","instructions":"","dataSources":{},"actions":{}},"shouldRun":false}'
$bodyA = @{ definition = @{ format = "OperationsAgentV1"; parts = @(
  @{ path = "Configurations.json"; payload = (Encode-B64 $minCfg); payloadType = "InlineBase64" },
  @{ path = ".platform";           payload = (Encode-B64 $pltJson); payloadType = "InlineBase64" }
)}} | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "A: empty goals + empty instructions + no DS + no actions" -BodyJson $bodyA

# Variant B: .platform part ONLY (drop Configurations.json entirely)
$bodyB = @{ definition = @{ format = "OperationsAgentV1"; parts = @(
  @{ path = ".platform"; payload = (Encode-B64 $pltJson); payloadType = "InlineBase64" }
)}} | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "B: .platform part only (no Configurations.json)" -BodyJson $bodyB

# Variant C: original Configurations.json with actions stripped to {}, dataSources stripped to {}
$cfgObj = $cfgJson | ConvertFrom-Json
$cfgObj.configuration.actions     = @{}
$cfgObj.configuration.dataSources = @{}
$cfgC = $cfgObj | ConvertTo-Json -Depth 50 -Compress
$bodyC = @{ definition = @{ format = "OperationsAgentV1"; parts = @(
  @{ path = "Configurations.json"; payload = (Encode-B64 $cfgC); payloadType = "InlineBase64" },
  @{ path = ".platform";           payload = (Encode-B64 $pltJson); payloadType = "InlineBase64" }
)}} | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "C: live goals + live instructions; actions/DS emptied" -BodyJson $bodyC

# Variant F: live actions kept; dataSources emptied (isolate which collection is bad)
$cfgObjF = $cfgJson | ConvertFrom-Json
$cfgObjF.configuration.dataSources = @{}
$cfgF = $cfgObjF | ConvertTo-Json -Depth 50 -Compress
$bodyF = @{ definition = @{ format = "OperationsAgentV1"; parts = @(
  @{ path = "Configurations.json"; payload = (Encode-B64 $cfgF); payloadType = "InlineBase64" },
  @{ path = ".platform";           payload = (Encode-B64 $pltJson); payloadType = "InlineBase64" }
)}} | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "F: live goals + instr + actions; dataSources emptied" -BodyJson $bodyF

# Variant G: live dataSources kept; actions emptied
$cfgObjG = $cfgJson | ConvertFrom-Json
$cfgObjG.configuration.actions = @{}
$cfgG = $cfgObjG | ConvertTo-Json -Depth 50 -Compress
$bodyG = @{ definition = @{ format = "OperationsAgentV1"; parts = @(
  @{ path = "Configurations.json"; payload = (Encode-B64 $cfgG); payloadType = "InlineBase64" },
  @{ path = ".platform";           payload = (Encode-B64 $pltJson); payloadType = "InlineBase64" }
)}} | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "G: live goals + instr + dataSources; actions emptied" -BodyJson $bodyG

# Variant E: full echo baseline
$bodyE = @{ definition = $gd.definition } | ConvertTo-Json -Depth 50 -Compress
Send-Variant -Name "E: full echo (baseline)" -BodyJson $bodyE

Write-Host ""
Write-Host "=================================================================" -ForegroundColor DarkGray
Write-Host " SIZE/SHAPE PROBE SUMMARY" -ForegroundColor Cyan
Write-Host "=================================================================" -ForegroundColor DarkGray
$results | Format-Table -AutoSize Name, Bytes, Code, Ms, ErrorCode

$ok = $results | Where-Object { $_.Code -ge 200 -and $_.Code -lt 300 }
if ($ok) {
  Write-Host ""
  $names = ($ok | ForEach-Object { $_.Name }) -join '; '
  Write-Host ("ACCEPTED variants: {0}" -f $names) -ForegroundColor Green
} else {
  Write-Host ""
  Write-Host "All payload variants rejected. The OperationsAgentV1 write path is broken" -ForegroundColor Yellow
  Write-Host "for ALL payload shapes, not a payload-size or payload-content issue." -ForegroundColor Yellow
  Write-Host "Recommend: wait for Microsoft to repair the preview API and re-run the provisioner." -ForegroundColor Yellow
}
