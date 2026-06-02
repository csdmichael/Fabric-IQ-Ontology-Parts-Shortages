[CmdletBinding()]
param(
  [string]$WorkspaceId = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d",
  [string]$AgentId = "19b27ae5-6c88-4a9d-9833-8cbf82f9f041",
  [switch]$FailOnMissing
)

$ErrorActionPreference = "Stop"

function Get-FabricToken {
  $tok = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv 2>$null
  if ([string]::IsNullOrWhiteSpace($tok)) {
    throw "Failed to acquire Fabric token. Run 'az login' first."
  }
  return $tok.Trim()
}

$token = Get-FabricToken
$headers = @{ Authorization = "Bearer $token" }
$url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition"

Write-Host "Reading current operations-agent definition..." -ForegroundColor Cyan
$r = Invoke-WebRequest -Method POST -Uri $url -Headers $headers -UseBasicParsing
$j = $r.Content | ConvertFrom-Json
$cfgPart = $j.definition.parts | Where-Object { $_.path -eq "Configurations.json" } | Select-Object -First 1
if ($null -eq $cfgPart) {
  throw "Configurations.json not found in agent definition parts."
}

$cfg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($cfgPart.payload)) | ConvertFrom-Json
$dataSources = @()
if ($cfg.configuration -and $cfg.configuration.dataSources) {
  $dataSources = @($cfg.configuration.dataSources.PSObject.Properties.Name | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
}

$actions = @()
if ($cfg.configuration -and $cfg.configuration.actions) {
  foreach ($k in $cfg.configuration.actions.PSObject.Properties.Name) {
    $a = $cfg.configuration.actions.$k
    $keys = @($a.PSObject.Properties.Name)
    $extra = @($keys | Where-Object { $_ -notin @("id","displayName","description","kind","parameters") })
    $actions += [pscustomobject]@{
      Id = [string]$a.id
      Name = [string]$a.displayName
      Kind = [string]$a.kind
      ExtraBindingFields = ($extra -join ",")
      IsLikelyConnected = ($extra.Count -gt 0)
    }
  }
}

Write-Host ""
Write-Host "Knowledge sources:" -ForegroundColor Cyan
if ($dataSources.Count -eq 0) {
  Write-Host "- NONE" -ForegroundColor Yellow
} else {
  foreach ($d in $dataSources) { Write-Host "- $d" -ForegroundColor Green }
}

Write-Host ""
Write-Host "Actions:" -ForegroundColor Cyan
if ($actions.Count -eq 0) {
  Write-Host "- NONE" -ForegroundColor Yellow
} else {
  $actions | Format-Table -AutoSize
}

$missingKnowledge = ($dataSources.Count -eq 0)
$disconnected = @($actions | Where-Object { -not $_.IsLikelyConnected })

Write-Host ""
if (-not $missingKnowledge -and $disconnected.Count -eq 0) {
  Write-Host "PASS: Knowledge source and action bindings look present." -ForegroundColor Green
  exit 0
}

if ($missingKnowledge) {
  Write-Host "MISSING: No knowledge source is attached." -ForegroundColor Yellow
}
if ($disconnected.Count -gt 0) {
  Write-Host ("MISSING: {0} action(s) appear not connected." -f $disconnected.Count) -ForegroundColor Yellow
  foreach ($a in $disconnected) { Write-Host ("- {0}" -f $a.Name) -ForegroundColor Yellow }
}

if ($FailOnMissing) {
  exit 1
}

exit 0
