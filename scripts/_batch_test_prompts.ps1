param(
  [string]$PromptsFile = 'src\assets\data\agent-chat-suggestions.json',
  [string]$Out = 'scripts\_prompt_test_results.json'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'

$ENDPOINT = "https://002-ai-poc-private.services.ai.azure.com/api/projects/proj-default"
Write-Host "[init] Acquiring AAD token for https://ai.azure.com ..."
$TOKEN = (az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv).Trim()
if (-not $TOKEN) { throw "Failed to obtain AAD token" }

# UI page -> Foundry agent name. The Recommendation Copilot page is wired to
# the 'chat-assistant' agent (see recommendation-copilot.page.html tool="chat-assistant").
$AgentMap = @{
  'fabric-data-agent'      = 'fabric-data-agent'
  'recommendation-copilot' = 'chat-assistant'
  'foundry-orchestrator'   = 'foundry-orchestrator'
}

$cfg = Get-Content $PromptsFile -Raw | ConvertFrom-Json
$suggestions = $cfg.chatSuggestions

# Identify the agent refusal-style sentences the UI considers "no data"
$RefusalPatterns = @(
  "I couldn't find",
  "I could not find",
  "No data was found",
  "No rows were found",
  "no at-risk shortages",
  "no shortages meeting",
  "no records found"
)

$results = @()
foreach ($assistant in $suggestions.PSObject.Properties.Name) {
  $agentName = $AgentMap[$assistant]
  if (-not $agentName) { continue }
  $prompts = $suggestions.$assistant
  $i = 0
  foreach ($p in $prompts) {
    $i++
    Write-Host ""
    Write-Host "[$assistant $i/$($prompts.Count)] $p"
    $body = @{
      input = $p
      store = $false
      agent_reference = @{ name = $agentName; type = 'agent_reference' }
    } | ConvertTo-Json -Compress -Depth 5
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
    $H = @{ Authorization = "Bearer $TOKEN"; 'Content-Type' = 'application/json; charset=utf-8' }

    $assistantText = ''
    $httpStatus = 0
    $err = ''
    try {
      $r = Invoke-WebRequest -Method POST -Uri "$ENDPOINT/openai/v1/responses" -Headers $H -Body $bytes -UseBasicParsing -TimeoutSec 240
      $httpStatus = [int]$r.StatusCode
      $resp = $r.Content | ConvertFrom-Json
      foreach ($item in $resp.output) {
        if ($item.type -eq 'message') {
          foreach ($c in $item.content) {
            if ($c.type -in @('output_text','text')) { $assistantText += $c.text }
          }
        }
      }
    } catch {
      $err = $_.Exception.Message
      try { $err += " | " + (New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())).ReadToEnd() } catch {}
    }

    $hasTable = $assistantText -match '\|.*\|.*\|'
    $isRefusal = $false
    foreach ($pat in $RefusalPatterns) { if ($assistantText -match $pat) { $isRefusal = $true; break } }
    $verdict = if ($err) { 'ERROR' } elseif ($isRefusal) { 'REFUSAL' } elseif ($hasTable) { 'PASS_TABLE' } elseif ($assistantText.Trim()) { 'PASS_TEXT' } else { 'EMPTY' }

    Write-Host "  -> $verdict (http=$httpStatus, chars=$($assistantText.Length))"
    if ($verdict -in 'REFUSAL','EMPTY','ERROR') {
      Write-Host "  text head: $($assistantText.Substring(0, [Math]::Min(200, $assistantText.Length)))"
    }

    $results += [pscustomobject]@{
      assistant = $assistant
      agentName = $agentName
      idx       = $i
      prompt    = $p
      http      = $httpStatus
      verdict   = $verdict
      length    = $assistantText.Length
      head      = if ($assistantText.Length -gt 0) { $assistantText.Substring(0, [Math]::Min(400, $assistantText.Length)) } else { '' }
      error     = $err
    }
  }
}

$results | ConvertTo-Json -Depth 5 | Set-Content -Path $Out -Encoding UTF8
Write-Host ""
Write-Host "==================== SUMMARY ===================="
$results | Group-Object verdict | ForEach-Object { Write-Host "  $($_.Name): $($_.Count)" }
Write-Host "Saved $($results.Count) results to $Out"
