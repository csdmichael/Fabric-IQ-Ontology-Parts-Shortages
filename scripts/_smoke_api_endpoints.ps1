$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$base = 'http://127.0.0.1:8765'

Write-Host ''
Write-Host '=== /onelake/tables ===' -ForegroundColor Cyan
$tables = Invoke-RestMethod -Uri "$base/onelake/tables" -TimeoutSec 60
Write-Host ("Total tables: {0}" -f $tables.Count)
$tables | Select-Object -First 8 tableName, tableCategory, rowCount, sourceDomain | Format-Table -AutoSize

Write-Host ''
Write-Host '=== /onelake/tables/ecc.zspm_shortages/rows?pageSize=2 ===' -ForegroundColor Cyan
$rows = Invoke-RestMethod -Uri "$base/onelake/tables/ecc.zspm_shortages/rows?pageSize=2" -TimeoutSec 60
Write-Host ("Table: {0}  Page: {1}/{2}  TotalRows: {3}  Returned: {4}  Cols: {5}" -f `
    $rows.tableName, $rows.page, $rows.totalPages, $rows.totalRows, $rows.rows.Count, $rows.columns.Count)
$rows.rows[0] | ConvertTo-Json -Depth 2 -Compress

Write-Host ''
Write-Host '=== GET /lakehouse/query?topic=shortageKpi ===' -ForegroundColor Cyan
$kpi = Invoke-RestMethod -Uri "$base/lakehouse/query?topic=shortageKpi" -Method Get -TimeoutSec 60
$kpi | ConvertTo-Json -Depth 4

Write-Host ''
Write-Host '=== GET /lakehouse/query?topic=shortageSeverity ===' -ForegroundColor Cyan
$sev = Invoke-RestMethod -Uri "$base/lakehouse/query?topic=shortageSeverity" -Method Get -TimeoutSec 60
$sev | ConvertTo-Json -Depth 4

Write-Host ''
Write-Host '=== GET /lakehouse/query?topic=topAtRiskParts ===' -ForegroundColor Cyan
$top = Invoke-RestMethod -Uri "$base/lakehouse/query?topic=topAtRiskParts" -Method Get -TimeoutSec 60
$top | Select-Object -First 5 | ConvertTo-Json -Depth 4

Write-Host ''
Write-Host '=== GET /lakehouse/query?topic=supplierHealth ===' -ForegroundColor Cyan
$sup = Invoke-RestMethod -Uri "$base/lakehouse/query?topic=supplierHealth" -Method Get -TimeoutSec 60
$sup | Select-Object -First 5 | ConvertTo-Json -Depth 4

Write-Host ''
Write-Host '=== GET /lakehouse/query?topic=shortagesByPlant ===' -ForegroundColor Cyan
$plant = Invoke-RestMethod -Uri "$base/lakehouse/query?topic=shortagesByPlant" -Method Get -TimeoutSec 60
$plant | ConvertTo-Json -Depth 4
