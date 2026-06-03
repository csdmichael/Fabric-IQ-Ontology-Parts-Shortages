# Diagnostic: echo-back the live OperationsAgent definition unchanged.
# If this returns 200, the preview REST surface accepts roundtrip; failure modes
# are caused by our edits. If this returns 500, the preview endpoint is currently
# rejecting any updateDefinition call regardless of body.
$ErrorActionPreference = "Stop"
$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$AgentId     = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041"

Write-Host "Acquiring Fabric token ..." -ForegroundColor DarkGray
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv)
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }
try { [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12 } catch { }

$getUrl = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"
Write-Host "POST $getUrl" -ForegroundColor DarkGray
$g  = Invoke-WebRequest -Method POST -Uri $getUrl -Headers $headers -UseBasicParsing -ErrorAction Stop
$gd = $g.Content | ConvertFrom-Json
Write-Host ("getDefinition OK -- format={0}, parts={1}" -f $gd.definition.format, $gd.definition.parts.Count) -ForegroundColor Green

# Echo the exact body back unchanged.
$body = @{ definition = $gd.definition } | ConvertTo-Json -Depth 50 -Compress
$updUrl = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/updateDefinition?updateMetadata=False"
Write-Host ("POST {0} (body={1} bytes)" -f $updUrl, $body.Length) -ForegroundColor DarkGray
try {
  $r = Invoke-WebRequest -Method POST -Uri $updUrl -Headers $headers -Body $body -UseBasicParsing -ErrorAction Stop
  Write-Host ("Echo-back OK -- status={0}" -f $r.StatusCode) -ForegroundColor Green
} catch {
  $code = 0; $eb = ""
  try { $code = [int]$_.Exception.Response.StatusCode } catch {}
  try { $s = $_.Exception.Response.GetResponseStream(); $rd = New-Object System.IO.StreamReader($s); $eb = $rd.ReadToEnd() } catch {}
  Write-Host ("Echo-back FAILED -- http={0}" -f $code) -ForegroundColor Yellow
  Write-Host ("body: {0}" -f $eb) -ForegroundColor Yellow
}
