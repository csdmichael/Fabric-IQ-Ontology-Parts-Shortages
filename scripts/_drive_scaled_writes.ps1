#requires -Version 5.1
# Drives generate_scaled_lakehouse_data.py one --only per table so that
# Windows ephemeral-port pressure stays bounded across writes.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Already-written tables (skip).
$done = @{
    "ecc.zspm_shortages"  = $true
    "ecc.marc"            = $true
    "ecc.mbew"            = $true
    "ecc.mdkp"            = $true
    "ecc.mdtb"            = $true
    "ecc.ekko"            = $true
    "ecc.resb"            = $true
}

$plan = @(
    "mdm.supplier",
    "ecc.zsupp_code_mstr",
    "ecc.marc",
    "ecc.mbew",
    "ecc.mdkp",
    "ecc.mdtb",
    "ecc.ekko",
    "ecc.resb",
    "ecc.vbap",
    "ecc.zmmforecast",
    "ecc.zpp_lpr_mch_head",
    "ecc.zpp_lpr_mch_detl",
    "ecc.zpp_lpr_mch_item",
    "ecc.zpp_lpr_pom",
    "ecc.zpp_lpr_product",
    "ecc.zspm_shortages",
    "eng.zt_iplm_problem_report",
    "eng.zt_iplm_part_pr",
    "quality.rpt_nci_legacy",
    "scm.rpt_purchase_orders"
)

foreach ($t in $plan) {
    if ($done.ContainsKey($t)) {
        Write-Host "[drive] SKIP $t (already written)"
        continue
    }
    Write-Host "[drive] === writing $t ===" -ForegroundColor Cyan
    $retries = 0
    while ($retries -lt 3) {
        $proc = Start-Process -FilePath "python" `
            -ArgumentList "scripts\generate_scaled_lakehouse_data.py","--only",$t `
            -NoNewWindow -Wait -PassThru
        if ($proc.ExitCode -eq 0) {
            Write-Host "[drive] OK  $t" -ForegroundColor Green
            break
        }
        $retries++
        Write-Host "[drive] FAIL $t exit=$($proc.ExitCode), retry $retries in 30s" -ForegroundColor Yellow
        Start-Sleep -Seconds 30
    }
    if ($proc.ExitCode -ne 0) {
        throw "Could not write $t after 3 attempts"
    }
    Start-Sleep -Seconds 5
}
Write-Host "[drive] ALL DONE" -ForegroundColor Green
