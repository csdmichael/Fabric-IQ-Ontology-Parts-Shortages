#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Local UI deploy via raw Kudu zipdeploy. Target App Service is read from
  deployments/config/azure.config.json (apps.ui.name) -- no resource names
  are hardcoded in this script. Mirrors the GitHub Actions deploy step in
  05-dataflow-deploy-ui.yml.
#>
param(
  [string]$AppName,
  [string]$ZipPath = "ui-dist/ui-package.zip",
  [string]$AzureConfigPath = "deployments/config/azure.config.json"
)

$ErrorActionPreference = "Stop"

if (-not $AppName) {
  if (-not (Test-Path $AzureConfigPath)) {
    throw "AppName not supplied and config file '$AzureConfigPath' is missing."
  }
  try {
    $azCfg = Get-Content $AzureConfigPath -Raw | ConvertFrom-Json
  } catch {
    throw "Failed to parse ${AzureConfigPath}: $_"
  }
  if (-not $azCfg.apps.ui.name) {
    throw "$AzureConfigPath is missing apps.ui.name. Populate it before running this script."
  }
  $AppName = $azCfg.apps.ui.name
}

if (-not (Test-Path $ZipPath)) {
  throw "Zip not found at $ZipPath"
}
$fullZip = (Resolve-Path $ZipPath).Path
$zipMb = [math]::Round((Get-Item $fullZip).Length / 1MB, 2)
Write-Host "Deploying $fullZip ($zipMb MB) to $AppName"

$token = az account get-access-token --resource https://management.azure.com --query accessToken -o tsv
if (-not $token) { throw "Failed to acquire AAD token" }

$outFile = Join-Path $env:TEMP "zipdeploy.out"
$kuduUrl = "https://$AppName.scm.azurewebsites.net/api/zipdeploy?isAsync=true&clean=true"

Write-Host "Posting to $kuduUrl ..."
$started = Get-Date
$httpCode = & curl.exe -sS -o $outFile -w "%{http_code}" `
  -X POST `
  -H "Authorization: Bearer $token" `
  -H "Content-Type: application/zip" `
  --data-binary "@$fullZip" `
  --max-time 300 `
  $kuduUrl
$elapsed = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
Write-Host "Kudu zipdeploy HTTP $httpCode in ${elapsed}s"

if ($httpCode -ne "200" -and $httpCode -ne "202") {
  Write-Host "Kudu response body (first 1000 chars):"
  Get-Content $outFile -TotalCount 30 -ErrorAction SilentlyContinue
  throw "Kudu rejected the upload (HTTP $httpCode)"
}

Write-Host "Polling deployment status (max 5 min)..."
$deadline = (Get-Date).AddMinutes(5)
$status = $null
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 10
  try {
    $body = & curl.exe -sS --max-time 20 -H "Authorization: Bearer $token" `
      "https://$AppName.scm.azurewebsites.net/api/deployments?`$top=1"
    if ($body) {
      $arr = $body | ConvertFrom-Json -ErrorAction SilentlyContinue
      if ($arr -and $arr.Count -gt 0) {
        $latest = $arr[0]
        $status = $latest.status
        $complete = $latest.complete
        Write-Host ("  status={0} complete={1} message='{2}'" -f $status, $complete, $latest.message)
        if ($status -eq 4) { Write-Host "Deployment succeeded."; break }
        if ($status -eq 3) { throw "Kudu deployment failed (status=3)" }
        if ($complete -eq $true -and $status -ne 4) { throw "Kudu deployment complete but not status 4 (status=$status)" }
      }
    }
  } catch {
    Write-Host "  poll error: $_"
  }
}

if ($status -ne 4) {
  Write-Host "Deployment did not reach status 4 within timeout. Last status: $status"
  throw "Deployment timeout"
}

Write-Host "Restarting web app..."
az webapp restart --name $AppName --resource-group (az resource list --name $AppName --resource-type "Microsoft.Web/sites" --query "[0].resourceGroup" -o tsv) | Out-Null
Write-Host "Deploy complete: https://$AppName.azurewebsites.net/"
