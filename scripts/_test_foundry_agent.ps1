param([string]$AgentName='fabric-data-agent', [string]$Prompt='List the top 3 BRICKRED shortages by quantity, with material number, plant, supplier, and need date.')
$ProgressPreference='SilentlyContinue'
$ENDPOINT = "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default"
$TOKEN = (az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv).Trim()
$H = @{ Authorization="Bearer $TOKEN"; "Content-Type"="application/json" }

$thread = (Invoke-WebRequest -Method POST -Uri "$ENDPOINT/threads?api-version=v1" -Headers $H -Body '{}' -UseBasicParsing -TimeoutSec 30).Content | ConvertFrom-Json
$tid = $thread.id
Write-Host "thread=$tid"

$msgBody = @{ role='user'; content=$Prompt } | ConvertTo-Json -Compress
Invoke-WebRequest -Method POST -Uri "$ENDPOINT/threads/$tid/messages?api-version=v1" -Headers $H -Body $msgBody -UseBasicParsing -TimeoutSec 30 | Out-Null

$runBody = @{ assistant_id=$AgentName } | ConvertTo-Json -Compress
$run = (Invoke-WebRequest -Method POST -Uri "$ENDPOINT/threads/$tid/runs?api-version=v1" -Headers $H -Body $runBody -UseBasicParsing -TimeoutSec 30).Content | ConvertFrom-Json
$rid = $run.id
Write-Host "run=$rid status=$($run.status)"

$deadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $deadline -and $run.status -notin @('completed','failed','cancelled','expired')) {
  Start-Sleep -Seconds 2
  $run = (Invoke-WebRequest -Uri "$ENDPOINT/threads/$tid/runs/$rid`?api-version=v1" -Headers $H -UseBasicParsing -TimeoutSec 30).Content | ConvertFrom-Json
  Write-Host "  status=$($run.status)"
}
Write-Host "FINAL status=$($run.status)"
if ($run.last_error) { Write-Host "LAST_ERROR: $($run.last_error | ConvertTo-Json -Compress)" }

# Also dump run-steps to see tool calls
try {
  $steps = (Invoke-WebRequest -Uri "$ENDPOINT/threads/$tid/runs/$rid/steps?api-version=v1" -Headers $H -UseBasicParsing -TimeoutSec 30).Content | ConvertFrom-Json
  Write-Host "--- run steps ---"
  foreach ($s in $steps.data) {
    Write-Host "STEP type=$($s.type) status=$($s.status)"
    if ($s.step_details) { Write-Host ($s.step_details | ConvertTo-Json -Depth 10 -Compress) }
    if ($s.last_error)   { Write-Host ("STEP-ERR: " + ($s.last_error | ConvertTo-Json -Compress)) }
  }
} catch { Write-Host "steps fetch err: $($_.Exception.Message)" }

$msgs = (Invoke-WebRequest -Uri "$ENDPOINT/threads/$tid/messages?api-version=v1&order=desc&limit=5" -Headers $H -UseBasicParsing -TimeoutSec 30).Content | ConvertFrom-Json
foreach ($m in $msgs.data) {
  Write-Host "--- role=$($m.role) ---"
  foreach ($c in $m.content) {
    if ($c.type -eq 'text') { Write-Host $c.text.value }
  }
}
