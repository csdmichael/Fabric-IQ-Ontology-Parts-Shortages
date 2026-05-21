$ErrorActionPreference = "Stop"
$token = (az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv).Trim()
$runtimeCfg = Get-Content "fabric/config/runtime.config.json" -Raw | ConvertFrom-Json
$ws = $runtimeCfg.workspace.fabricWorkspaceId
$smId = "96cabc5e-0c2a-453d-9ded-b2ec5046ee63"
$headers = @{ Authorization = "Bearer $token"; "Content-Type" = "application/json" }

# Each tuple = (label, DAX); DAX should mimic the actual report visual's underlying query shape.
$queries = @(
  @{ label = "shortages_kpi (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('zspm_shortages'[zshortno], 'zspm_shortages'[matnr], 'zspm_shortages'[werks], 'zspm_shortages'[lifnr], 'zspm_shortages'[ztype], 'zspm_shortages'[gap]))" },
  @{ label = "planning_requirements (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('mdtb'[dtnum], 'mdtb'[wrk02], 'mdtb'[mng01], 'mdtb'[dat01], 'mdtb'[delnr], 'mdtb'[delps]))" },
  @{ label = "feedback_summary (top 5)"; dax = "EVALUATE TOPN(5, SUMMARIZECOLUMNS('zspm_shortages'[zshortno], 'zspm_shortages'[recommended_path], 'zspm_shortages'[zdone_cd], 'zspm_shortages'[sbm_comments]))" }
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
