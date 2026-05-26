# Deploy api chunks via OneDeploy (/api/publish) with clean=false so each chunk
# MERGES into wwwroot instead of wiping it. Kudu /api/zipdeploy always cleans
# wwwroot regardless of any clean= query param — only OneDeploy honors it.
$ErrorActionPreference = 'Stop'
$app = 'fabriciq-shortages-api-b3'
$rg = 'ai-myaacoub'
$base = "https://$app.scm.azurewebsites.net"

function Get-Tok { az account get-access-token --resource https://management.core.windows.net/ --query accessToken -o tsv }

function Wait-Deploy {
  param([string]$tok)
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 5
    $raw = curl.exe -sS -H ("Authorization: Bearer " + $tok) "$base/api/deployments?`$top=1"
    $d = ($raw | ConvertFrom-Json)[0]
    if ($d.complete -eq $true) {
      Write-Host "  done: id=$($d.id) status=$($d.status) end=$($d.end_time)"
      return $d.status
    }
    Write-Host "  ... waiting (poll $i) progress=$($d.progress)"
  }
  Write-Host "  TIMEOUT waiting for deploy"
  return -1
}

$chunks = @(
  'ui-dist\fabriciq-api-chunk02.zip',
  'ui-dist\fabriciq-api-chunk03.zip',
  'ui-dist\fabriciq-api-chunk04.zip',
  'ui-dist\fabriciq-api-chunk05.zip',
  'ui-dist\fabriciq-api-chunk00.zip'
)

# Wait for any in-flight deploy first
Write-Host "Waiting for any in-flight deploys..."
$tok = Get-Tok
Wait-Deploy -tok $tok | Out-Null

# OneDeploy with clean=false&restart=false merges into wwwroot without wiping.
# Final restart happens once after all chunks land.
foreach ($c in $chunks) {
  $path = (Resolve-Path $c).Path
  $sz = [math]::Round((Get-Item $path).Length/1MB, 2)
  Write-Host ""
  Write-Host "=== OneDeploy $c ($sz MB) ==="
  $tok = Get-Tok
  $url = "$base/api/publish?type=zip&async=true&clean=false&restart=false"
  $resp = curl.exe -sS -i -X POST -H ("Authorization: Bearer " + $tok) -H "Content-Type: application/zip" --data-binary "@$path" --max-time 300 $url 2>&1 | Out-String
  $ok = $resp -match 'HTTP/1\.[01]\s+(20[0-2])'
  if ($ok) {
    Write-Host "  HTTP: accepted"
  } else {
    Write-Host "  FAIL: $resp"
    exit 1
  }
  $tok = Get-Tok
  $s = Wait-Deploy -tok $tok
  if ($s -ne 4) {
    Write-Host "  Deploy did not reach status=4 (got $s). Aborting."
    exit 2
  }
}

Write-Host ""
Write-Host "All chunks deployed. Restarting app..."
az webapp restart --name $app --resource-group $rg
Write-Host "Done."
