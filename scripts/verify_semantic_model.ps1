$ErrorActionPreference = "Stop"
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv).Trim()
$ws = (Get-Content "fabric/config/runtime.config.json" -Raw | ConvertFrom-Json).workspace.fabricWorkspaceId
$smId = "96cabc5e-0c2a-453d-9ded-b2ec5046ee63"
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

$dax = 'EVALUATE ROW("shortages_rows", COUNTROWS(''zspm_shortages''), "supplier_rows", COUNTROWS(''supplier''), "purchase_order_rows", COUNTROWS(''rpt_purchase_orders''), "planning_rows", COUNTROWS(''mdtb''), "forecast_rows", COUNTROWS(''zmmforecast''))'

$body = @{
  queries = @(@{ query = $dax })
  serializerSettings = @{ includeNulls = $true }
} | ConvertTo-Json -Depth 6

$url = "https://api.powerbi.com/v1.0/myorg/groups/$ws/datasets/$smId/executeQueries"
try {
  $resp = Invoke-RestMethod -Method POST -Uri $url -Headers $headers -Body $body
  $resp.results[0].tables[0].rows | Format-List
}
catch {
  Write-Host "HTTP ERROR: $($_.Exception.Message)" -ForegroundColor Red
  if ($_.ErrorDetails) { Write-Host $_.ErrorDetails.Message }
}
