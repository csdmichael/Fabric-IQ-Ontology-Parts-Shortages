$ErrorActionPreference = "Stop"
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv).Trim()
$ws = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$smId = "96cabc5e-0c2a-453d-9ded-b2ec5046ee63"
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

$dax = 'EVALUATE ROW("shortages_rows", COUNTROWS(''zspm_shortages''), "feedback_rows", COUNTROWS(''zspm_shortages_feedback''), "ontology_rows", COUNTROWS(''ontology_triples''), "material_rows", COUNTROWS(''material''), "supplier_rows", COUNTROWS(''supplier''), "plant_rows", COUNTROWS(''t001w''))'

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
