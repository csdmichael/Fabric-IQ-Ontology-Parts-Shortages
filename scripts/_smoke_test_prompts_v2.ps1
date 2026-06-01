# Smoke-test rewritten prompts (real lakehouse IDs) against the live agents.
$ErrorActionPreference = 'Continue'
$ui = 'fabriciq-shortages-ui-b3'
$base = "https://$ui.azurewebsites.net/api/agents/chat"
$tests = @(
    @{ tool='fabric-data-agent';      prompt='Return a markdown table with columns Severity Band | Count for the current open-shortage mix grouped by the operational severityBand column (BRICKRED, BLACK, RED, YELLOW, GREEN).'; label='SD-2 severityBand mix' },
    @{ tool='fabric-data-agent';      prompt='For supplier code S100115, return a markdown table with columns Material | Plant | Severity Band | Gap Quantity for every open shortage.'; label='SD-5 S100115 detail' },
    @{ tool='fabric-data-agent';      prompt='Return a markdown table with columns Customer | Open Shortages for the customer values CUST_A, CUST_B, CUST_C, CUST_D, CUST_E and INTERNAL.'; label='SD-4 customer mix' },
    @{ tool='recommendation-copilot'; prompt='Return a markdown table with columns Recommended Path | Shortage Count summarising the clearing path mix using the full labels (PATH A: EXPEDITE ALTERNATE SOURCE, PATH B: PULL REGIONAL BUFFER STOCK, PATH C: RE-SEQUENCE PRODUCTION, PATH D: MONITOR ONLY).'; label='REC-2 path mix' },
    @{ tool='foundry-orchestrator';   prompt='List the 5 currently open shortages where severityBand is BRICKRED, ranked by expected USD impact. Return a markdown table with columns Shortage Id | Part | Plant | Supplier | Recommended Path | Expected USD Impact, then add a one-paragraph daily ops briefing.'; label='ORC-2 BRICKRED top-5' }
)
$results = @()
foreach($t in $tests){
    Write-Host ("=== [{0}] {1}" -f $t.tool, $t.label) -ForegroundColor Cyan
    $body = $t | ConvertTo-Json -Compress
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Method POST -Uri $base -Body $body -ContentType 'application/json' -TimeoutSec 300
        $j = $r.Content | ConvertFrom-Json
        $sw.Stop()
        $bad = ([regex]::Matches($j.response, "couldn't find|no data|no rows|no shortages")).Count
        $col = if($bad -eq 0){'Green'}else{'Red'}
        Write-Host ("    elapsed={0}s acc={1} attempts={2} retried={3} noDataPhrase={4}" -f [int]$sw.Elapsed.TotalSeconds, $j.accuracyScore, $j.attempts, $j.retried, $bad) -ForegroundColor $col
        $preview = if($j.response.Length -gt 600){ $j.response.Substring(0,600) + '...' } else { $j.response }
        Write-Host $preview -ForegroundColor Gray
        $results += [PSCustomObject]@{ tool=$t.tool; label=$t.label; ok=($bad -eq 0 -and $j.accuracyScore -ge 0.5); acc=$j.accuracyScore; attempts=$j.attempts; bad=$bad; elapsed=[int]$sw.Elapsed.TotalSeconds }
    } catch {
        $sw.Stop()
        Write-Host ("    ERROR after {0}s: {1}" -f [int]$sw.Elapsed.TotalSeconds, $_.Exception.Message) -ForegroundColor Red
        $results += [PSCustomObject]@{ tool=$t.tool; label=$t.label; ok=$false; acc='ERR'; attempts='-'; bad='-'; elapsed=[int]$sw.Elapsed.TotalSeconds }
    }
}
Write-Host "`n=== Summary ===" -ForegroundColor Yellow
$results | Format-Table -AutoSize
$pass = ($results | Where-Object { $_.ok }).Count
$pcol = if($pass -eq $results.Count){'Green'}else{'Yellow'}
Write-Host ("PASS: {0}/{1}" -f $pass, $results.Count) -ForegroundColor $pcol
