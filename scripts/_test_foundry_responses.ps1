param([string]$AgentName='fabric-data-agent', [string]$Prompt='List the top 3 BRICKRED shortages by quantity, with material number, plant, supplier, and need date.')
$ProgressPreference='SilentlyContinue'
$ENDPOINT = "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default"
$TOKEN = (az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv).Trim()
$H = @{ Authorization="Bearer $TOKEN"; "Content-Type"="application/json" }
$body = @{
  input = $Prompt
  store = $false
  agent_reference = @{ name = $AgentName; type = 'agent_reference' }
} | ConvertTo-Json -Compress -Depth 5
$bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
$H['Content-Type'] = 'application/json; charset=utf-8'

Write-Host "POST $ENDPOINT/openai/v1/responses agent=$AgentName"
try {
  $r = Invoke-WebRequest -Method POST -Uri "$ENDPOINT/openai/v1/responses" -Headers $H -Body $bytes -UseBasicParsing -TimeoutSec 180
  $resp = $r.Content | ConvertFrom-Json
  Write-Host "HTTP=$($r.StatusCode) id=$($resp.id) status=$($resp.status)"
  if ($resp.error) { Write-Host "ERROR: $($resp.error | ConvertTo-Json -Compress -Depth 5)" }
  Write-Host "--- output items ---"
  foreach ($item in $resp.output) {
    Write-Host "TYPE=$($item.type) status=$($item.status)"
    if ($item.type -eq 'message') {
      foreach ($c in $item.content) {
        if ($c.type -eq 'output_text' -or $c.type -eq 'text') { Write-Host "[ASSISTANT] $($c.text)" }
      }
    }
    if ($item.type -like '*tool*' -or $item.type -like '*function*' -or $item.type -like '*fabric*') {
      Write-Host ($item | ConvertTo-Json -Compress -Depth 6)
    }
  }
  Write-Host "--- output_text shortcut ---"
  Write-Host $resp.output_text
} catch {
  $msg = $_.Exception.Message
  $bodyText = ''
  try { $bodyText = (New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())).ReadToEnd() } catch {}
  Write-Host "FAIL: $msg"
  Write-Host "BODY: $bodyText"
}
