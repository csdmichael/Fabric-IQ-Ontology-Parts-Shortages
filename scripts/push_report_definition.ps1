param(
  [Parameter(Mandatory=$true)][string]$WorkspaceId,
  [Parameter(Mandatory=$true)][string]$ItemId,
  [Parameter(Mandatory=$true)][string]$Kind,
  [Parameter(Mandatory=$true)][string]$PbirPath,
  [Parameter(Mandatory=$true)][string]$SemanticModelId
)

$ErrorActionPreference = "Stop"

$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv).Trim()
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

$PbirPath = (Resolve-Path $PbirPath).Path

function Encode-Path([string]$p) {
  $bytes = [System.IO.File]::ReadAllBytes($p)
  return [Convert]::ToBase64String($bytes)
}

function Encode-Bytes([byte[]]$bytes) {
  return [Convert]::ToBase64String($bytes)
}

$parts = New-Object System.Collections.Generic.List[Object]

# Substitute semantic model id in pbir
$pbirText = (Get-Content -Path $PbirPath -Raw).Replace("__SEMANTIC_MODEL_ID__", $SemanticModelId)
$pbirBytes = [Text.Encoding]::UTF8.GetBytes($pbirText)
$parts.Add(@{ path = "definition.pbir"; payload = Encode-Bytes $pbirBytes; payloadType = "InlineBase64" }) | Out-Null

$reportDir = [System.IO.Path]::GetDirectoryName($PbirPath)
$baseName  = [System.IO.Path]::GetFileNameWithoutExtension($PbirPath)

$reportJsonPath = Join-Path $reportDir "$baseName.report.json"
if (Test-Path $reportJsonPath) {
  $parts.Add(@{ path = "definition/report.json"; payload = Encode-Path $reportJsonPath; payloadType = "InlineBase64" }) | Out-Null
}

$versionJsonPath = Join-Path $reportDir "$baseName.version.json"
if (Test-Path $versionJsonPath) {
  $parts.Add(@{ path = "definition/version.json"; payload = Encode-Path $versionJsonPath; payloadType = "InlineBase64" }) | Out-Null
}

$pagesDir = (Resolve-Path (Join-Path $reportDir "$baseName.pages")).Path
if (Test-Path $pagesDir) {
  Get-ChildItem -Path $pagesDir -File -Recurse | ForEach-Object {
    $rel = $_.FullName.Substring($pagesDir.Length).TrimStart('\','/').Replace('\','/')
    $parts.Add(@{ path = "definition/pages/$rel"; payload = Encode-Path $_.FullName; payloadType = "InlineBase64" }) | Out-Null
  }
}

Write-Host "Parts:" ($parts | ForEach-Object { $_.path })

$body = @{ definition = @{ parts = $parts } } | ConvertTo-Json -Depth 30

$url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/$Kind/$ItemId/updateDefinition?updateMetadata=False"
Write-Host "POST $url"
$resp = Invoke-WebRequest -Method POST -Uri $url -Headers $headers -Body $body -UseBasicParsing
Write-Host "Status=$($resp.StatusCode)"

if ($resp.StatusCode -eq 202) {
  $loc = $resp.Headers["Location"]
  Write-Host "Operation: $loc"
  do {
    Start-Sleep -Seconds 4
    $p = Invoke-RestMethod -Uri $loc -Headers $headers
    Write-Host "status=$($p.status)"
  } while ($p.status -in @("Running","NotStarted"))
  if ($p.status -ne "Succeeded") {
    Write-Host "FAILED:"
    $p | ConvertTo-Json -Depth 12
    exit 1
  }
}
Write-Host "OK"
