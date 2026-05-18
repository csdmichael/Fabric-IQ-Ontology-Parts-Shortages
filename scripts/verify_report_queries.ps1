$ErrorActionPreference = "Stop"
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv).Trim()
$ws = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$smId = "96cabc5e-0c2a-453d-9ded-b2ec5046ee63"
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

# Each tuple = (label, DAX); DAX should mimic the actual report visual's underlying query shape.
$queries = @(
  @{ label = "shortages_kpi (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('zspm_shortages'[shortage_id], 'zspm_shortages'[material_id], 'zspm_shortages'[plant], 'zspm_shortages'[supplier_id], 'zspm_shortages'[severity], 'zspm_shortages'[shortage_probability], 'zspm_shortages'[recommended_path]))" },
  @{ label = "ontology_browse (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('ontology_triples'[subject], 'ontology_triples'[predicate], 'ontology_triples'[object], 'ontology_triples'[object_type], 'ontology_triples'[ontology_name]))" },
  @{ label = "feedback_summary (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('zspm_shortages_feedback'[shortage_id], 'zspm_shortages_feedback'[approved_path], 'zspm_shortages_feedback'[outcome_status], 'zspm_shortages_feedback'[approved_by], 'zspm_shortages_feedback'[approved_at]))" }
)

$url = "https://api.powerbi.com/v1.0/myorg/groups/$ws/datasets/$smId/executeQueries"

foreach ($q in $queries) {
  Write-Host ""
  Write-Host "==[ $($q.label) ]==" -ForegroundColor Cyan
  $body = @{
    queries = @(@{ query = $q.dax })
    serializerSettings = @{ includeNulls = $true }
  } | ConvertTo-Json -Depth 8
  try {
    $resp = Invoke-RestMethod -Method POST -Uri $url -Headers $headers -Body $body
    $rows = $resp.results[0].tables[0].rows
    Write-Host ("rows={0}" -f $rows.Count)
    $rows | Format-Table -AutoSize
  }
  catch {
    Write-Host "FAILED: $($_.Exception.Message)" -ForegroundColor Red
    if ($_.ErrorDetails) { Write-Host $_.ErrorDetails.Message }
  }
}
