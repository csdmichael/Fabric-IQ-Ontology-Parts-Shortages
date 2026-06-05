$ErrorActionPreference = 'Stop'
$rg = 'ai-myaacoub'
$src = 'func-fdryvnetgw-bot-eastus'
$dst = 'app-fdryvnetbot-eastus'

"--- copy settings src -> dst (values never echoed) ---"
$json = az webapp config appsettings list -g $rg -n $src -o json
$arr = $json | ConvertFrom-Json
$keep = 'APIM_CHAT_URL','MicrosoftAppId','MicrosoftAppPassword','MicrosoftAppTenantId','MicrosoftAppType'
$pairs = @()
foreach ($s in $arr) { if ($keep -contains $s.name) { $pairs += ("{0}={1}" -f $s.name, $s.value) } }
$pairs += 'SCM_DO_BUILD_DURING_DEPLOYMENT=true'
$pairs += 'WEBSITES_PORT=8000'
"Setting $($pairs.Count) keys (names only): $(($pairs | ForEach-Object { ($_ -split '=',2)[0] }) -join ',')"
az webapp config appsettings set -g $rg -n $dst --settings @pairs -o none
if ($LASTEXITCODE -ne 0) { throw "appsettings set failed" }
Remove-Variable pairs, json, arr -ErrorAction SilentlyContinue
[System.GC]::Collect()

"--- set startup command ---"
az webapp config set -g $rg -n $dst --startup-file "gunicorn --bind=0.0.0.0:8000 --timeout 600 --workers 1 -k aiohttp.GunicornWebWorker bot_app:app" -o none
if ($LASTEXITCODE -ne 0) { throw "config set failed" }

"--- verify ---"
az webapp config appsettings list -g $rg -n $dst --query "[].name" -o tsv
"---"
az webapp config show -g $rg -n $dst --query "{linux:linuxFxVersion, startup:appCommandLine, alwaysOn:alwaysOn}" -o jsonc
