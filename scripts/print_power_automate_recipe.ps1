<#
.SYNOPSIS
    Prints a copy/paste-ready Power Automate wiring recipe for each action on the
    live opsAgent_part_shortages Operations Agent.

.DESCRIPTION
    Reads the canonical spec at fabric/operations-agent/operations_agent_spec.json
    and (when -Live is supplied) cross-checks the running agent's action GUIDs and
    connector bindings via the Fabric REST getDefinition surface. For every action
    it prints:

      * Connection status (CONNECTED -> downstream connector already bound;
        NOT CONNECTED -> still showing "Connect" button in the portal).
      * The "Add a trigger" / "Add an action" sequence to build in
        make.powerautomate.com (Data Activator trigger + Teams card and/or
        HTTP POST to the feedback API).
      * Parameter table the Data Activator trigger will expose.
      * Path to the matching Adaptive Card v1.5 template under
        fabric/operations-agent/teams-cards/.
      * Target URLs (Teams channel id, API feedback endpoint, cockpit deep link).
      * A short manual smoke test the operator can run from the portal.

.PARAMETER ActionName
    Optional. Print the recipe for just one action (e.g. ApproveClearingPath).

.PARAMETER Live
    Query the live agent definition via REST to mark each spec action as
    PUBLISHED (present on the running agent) or MISSING. Requires az login.
    The Fabric preview API does NOT expose the Power Automate connectionId /
    flowId, so true "Connected vs Connect" status can only be confirmed in the
    portal -- the script always prints both the publish status AND the portal
    URL so you can confirm with a single glance.

.PARAMETER Open
    Open the Fabric portal's Operations Agent config page in the default browser
    after printing. From there click "Connect" on each unconnected action.

.PARAMETER ShowCard
    Inline the full Adaptive Card JSON for each action's Teams card. Off by
    default (the script prints the file path instead -- open it in your editor
    and copy when you are at the Teams "Post adaptive card" step).

.EXAMPLE
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 -Live -Open

.EXAMPLE
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 `
        -ActionName ApproveClearingPath -ShowCard
#>

[CmdletBinding()]
param(
    [string] $SpecPath   = "fabric/operations-agent/operations_agent_spec.json",
    [string] $WorkspaceId,
    [string] $AgentId,
    [string] $ActionName,
    [switch] $Live,
    [switch] $Open,
    [switch] $ShowCard
)

$ErrorActionPreference = 'Stop'
$repoRoot              = Split-Path -Parent $PSScriptRoot
$specFull              = Join-Path $repoRoot $SpecPath
if (-not (Test-Path $specFull)) {
    throw "Spec file not found: $specFull"
}
$spec = Get-Content -LiteralPath $specFull -Raw | ConvertFrom-Json

# Resolve identifiers from spec when caller did not override.
if (-not $WorkspaceId) {
    $runtimeCfg = Join-Path $repoRoot "fabric/config/runtime.config.json"
    if (Test-Path $runtimeCfg) {
        $cfg          = Get-Content -LiteralPath $runtimeCfg -Raw | ConvertFrom-Json
        $WorkspaceId  = $cfg.workspace.fabricWorkspaceId
    }
}
if (-not $AgentId)   { $AgentId   = $spec.itemId }
$portalUrl   = "https://app.powerbi.com/groups/$WorkspaceId/operationalagents/$AgentId/config"
$apiBaseUrl  = "https://fabriciq-shortages-api-b3.azurewebsites.net"
$uiBaseUrl   = "https://fabriciq-shortages-ui-b3.azurewebsites.net"
$flowEditor  = 'https://make.powerautomate.com/flows/new?trigger=%2Fproviders%2FMicrosoft.PowerApps%2Fapis%2Fshared_dataactivator%2FapiOperations%2FCreatePowerAutomateWorkflow'

# ---------------------------------------------------------------------------
# Live agent definition lookup (optional).
# ---------------------------------------------------------------------------
$liveActions = @{}      # name (lowercased) -> @{ id; kind; published }
if ($Live) {
    Write-Host "[live] requesting Fabric token via az ..." -ForegroundColor DarkCyan
    $tokRaw = az account get-access-token --resource "https://api.fabric.microsoft.com" --query accessToken -o tsv 2>$null
    if (-not $tokRaw) { throw "az login required (or wrong tenant). Run: az login --tenant $($spec.tenantId)" }
    $hdr = @{ Authorization = "Bearer $tokRaw"; 'Content-Type' = 'application/json' }
    $url = "https://api.fabric.microsoft.com/v1/workspaces/$WorkspaceId/operationsAgents/$AgentId/getDefinition?format=OperationsAgentV1"
    try {
        $resp = Invoke-WebRequest -Uri $url -Method POST -Headers $hdr -Body '{}' -TimeoutSec 30 -UseBasicParsing
        $body = $resp.Content | ConvertFrom-Json
        # Live preview API uses Pascal-cased plural part path 'Configurations.json'.
        # Tolerate either casing so the helper survives a backend rename.
        $cfgPart = $body.definition.parts | Where-Object { $_.path -ieq 'Configurations.json' -or $_.path -ieq 'configuration.json' } | Select-Object -First 1
        if ($cfgPart) {
            $cfgBytes = [Convert]::FromBase64String($cfgPart.payload)
            $cfgObj   = [System.Text.Encoding]::UTF8.GetString($cfgBytes) | ConvertFrom-Json
            # actions is a dictionary keyed by action GUID -> { id, displayName, description, kind, parameters }
            foreach ($a in $cfgObj.configuration.actions.PSObject.Properties) {
                $av = $a.Value
                if (-not $av) { continue }
                $name = [string]$av.displayName
                if (-not $name) { continue }
                $liveActions[$name.ToLowerInvariant()] = @{
                    id        = $a.Name
                    kind      = [string]$av.kind
                    published = $true
                }
            }
            Write-Host "[live] found $($liveActions.Count) action(s) published on the running agent." -ForegroundColor DarkCyan
        } else {
            $paths = ($body.definition.parts | ForEach-Object { $_.path }) -join ', '
            Write-Warning "[live] getDefinition returned no Configurations.json part. Parts seen: $paths"
        }
    } catch {
        Write-Warning "[live] getDefinition failed: $($_.Exception.Message). Falling back to spec-only output."
    }
}

# ---------------------------------------------------------------------------
# Per-action recipe metadata. Keyed by spec action name (case-insensitive).
# Each entry: card template path, downstream connector intent, smoke prompt.
# ---------------------------------------------------------------------------
$recipes = @{
    'ApproveClearingPath' = @{
        card    = 'fabric/operations-agent/teams-cards/approve_clearing_path.adaptive.json'
        flow    = 'Teams adaptive card (wait for response) + HTTP POST to feedback API on Approve/Decline/Snooze'
        target  = "$apiBaseUrl/agents/feedback"
        cockpit = "$uiBaseUrl/shortages-cockpit?shortageId={shortage_id}"
        smoke   = "Insert a row into ecc.zspm_shortages with ztype='BRICKRED' and watch for a Teams card."
    }
    'EscalateToProcurement' = @{
        card    = 'fabric/operations-agent/teams-cards/escalate_to_procurement.adaptive.json'
        flow    = 'Teams adaptive card (wait for response). On Acknowledge: HTTP POST to feedback API.'
        target  = "$apiBaseUrl/agents/feedback"
        cockpit = "$uiBaseUrl/supplier-health?supplierCode={supplier_code}"
        smoke   = "Drop a supplier's rolling OTD below otdFloorPct (85.0) while it still has open Critical shortages."
    }
    'FlagDemandSpike' = @{
        card    = 'fabric/operations-agent/teams-cards/flag_demand_spike.adaptive.json'
        flow    = 'Teams adaptive card (wait for response). On Approve Pull-In or Split Order: HTTP POST to feedback API.'
        target  = "$apiBaseUrl/agents/feedback"
        cockpit = "$uiBaseUrl/shortages-cockpit?part={part_number}&plant={plant}"
        smoke   = "Insert ml.pred_demand_forecast row with forecast_qty > on_hand + open PO coverage."
    }
    'PostDailyDigest' = @{
        card    = 'fabric/operations-agent/teams-cards/post_daily_digest.adaptive.json'
        flow    = 'Teams adaptive card (no response wait). Schedule fires from the agent at dailyDigestHourUtc.'
        target  = '(none -- broadcast only)'
        cockpit = "$uiBaseUrl/daily-brief"
        smoke   = "Wait for dailyDigestHourUtc (default 14:00 UTC) or call the action via 'Test agent' in the portal."
    }
    'PostCriticalWarRoomAlert' = @{
        card    = 'fabric/operations-agent/teams-cards/post_critical_war_room.adaptive.json'
        flow    = 'Teams adaptive card (no response wait). @-mentions SBM-on-call AND PlantLead.'
        target  = '(none -- broadcast only; feedback flows via ApproveClearingPath card on the same shortage_id)'
        cockpit = "$uiBaseUrl/shortages-cockpit?shortageId={shortage_id}"
        smoke   = "Promote any open shortage to ztype='BRICKRED' or risk_band='Critical'."
    }
    'WeeklyExecRetrospective' = @{
        card    = 'fabric/operations-agent/teams-cards/weekly_exec_retrospective.adaptive.json'
        flow    = 'Teams adaptive card (no response wait). Fires every Friday at weeklyRetroHourUtc.'
        target  = '(none -- broadcast only)'
        cockpit = "$uiBaseUrl/ml-insights"
        smoke   = "Wait for Friday weeklyRetroHourUtc (default 21:00 UTC), or invoke from 'Test agent'."
    }
    'SupplierScorecardDigest' = @{
        card    = 'fabric/operations-agent/teams-cards/supplier_scorecard_digest.adaptive.json'
        flow    = 'Teams adaptive card (no response wait). Fires every Monday at supplierScorecardHourUtc.'
        target  = '(none -- broadcast only)'
        cockpit = "$uiBaseUrl/supplier-health"
        smoke   = "Wait for Monday supplierScorecardHourUtc (default 13:00 UTC), or invoke from 'Test agent'."
    }
    'SlaBreachProactiveAlert' = @{
        card    = 'fabric/operations-agent/teams-cards/sla_breach_proactive_alert.adaptive.json'
        flow    = 'Teams adaptive card (wait for response). On Escalate: HTTP POST to feedback API with decision=Escalate.'
        target  = "$apiBaseUrl/agents/feedback"
        cockpit = "$uiBaseUrl/shortages-cockpit?shortageId={shortage_id}"
        smoke   = "Drop days_until_need*24 below slaBreachWindowHours (default 8) on an open Critical shortage."
    }
    'HandoffToNextShift' = @{
        card    = 'fabric/operations-agent/teams-cards/handoff_to_next_shift.adaptive.json'
        flow    = 'Teams adaptive card (no response wait). Fires at each entry in handoffHoursUtc.'
        target  = '(none -- broadcast only)'
        cockpit = "$uiBaseUrl/shortages-cockpit"
        smoke   = "Wait for next handoffHoursUtc (default 06:00 / 14:00 / 22:00 UTC) or invoke from 'Test agent'."
    }
    'ResolveShortageWithFeedback' = @{
        card    = '(no card -- this action is the SINK that other cards POST to via the Approve/Decline/Snooze buttons)'
        flow    = 'HTTP POST trigger (When an HTTP request is received) -> Append-only write to /agents/feedback. No Teams card.'
        target  = "$apiBaseUrl/agents/feedback"
        cockpit = '(n/a -- pure logging action)'
        smoke   = "Click Approve on any ApproveClearingPath card and confirm a row lands at GET $apiBaseUrl/agents/feedback?tool=opsagent-shortages."
    }
    'Daily Brief - Operations Manager' = @{
        card    = '(portal-managed -- imported when the agent was first created in the Fabric portal)'
        flow    = 'Already wired. Preserved across re-runs of provision_operations_agent.ps1 via the live action GUID readback.'
        target  = '(portal-managed)'
        cockpit = "$uiBaseUrl/daily-brief"
        smoke   = "Open the portal config URL and click 'Test agent' -> 'Daily Brief'."
    }
}

# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------
function Write-Header([string]$Title, [ConsoleColor]$Color = 'Cyan') {
    Write-Host ""
    Write-Host ("=" * 78) -ForegroundColor $Color
    Write-Host $Title              -ForegroundColor $Color
    Write-Host ("=" * 78) -ForegroundColor $Color
}

function Write-ActionRecipe($action) {
    $name = [string]$action.name
    $key  = $name.ToLowerInvariant()
    $r    = $recipes[$name]
    if (-not $r) {
        # Try a tolerant key (some action names contain spaces / dashes).
        $r = $recipes.GetEnumerator() | Where-Object { $_.Key.ToLowerInvariant() -eq $key } | Select-Object -First 1 -ExpandProperty Value
    }
    if (-not $r) {
        $r = @{ card = '(no recipe registered)'; flow = '(unknown shape)'; target = '(unknown)'; cockpit = '(unknown)'; smoke = '(unknown)' }
    }

    # Live status. The preview API does not surface Power Automate connection state,
    # so we report whether the action is PUBLISHED (present on the running agent) and
    # tell the user to confirm Connect/Connected in the portal UI.
    $statusTag = '(status unknown - pass -Live to check)'
    $statusCol = 'DarkGray'
    if ($Live) {
        if ($liveActions.ContainsKey($key)) {
            $live = $liveActions[$key]
            $statusTag = "PUBLISHED on live agent (kind=$($live.kind), id=$($live.id)) -- confirm Connect/Connected in the portal."
            $statusCol = 'Green'
        } else {
            $statusTag = 'MISSING on live agent (defined in spec but not yet pushed -- re-run scripts\provision_operations_agent.ps1).'
            $statusCol = 'Red'
        }
    }

    Write-Header ("Action: " + $name)
    Write-Host  ("  Status     : " + $statusTag) -ForegroundColor $statusCol
    Write-Host  ("  Flow shape : " + $r.flow)
    Write-Host  ("  Card body  : " + $r.card)
    Write-Host  ("  Target URL : " + $r.target)
    Write-Host  ("  Cockpit    : " + $r.cockpit)

    Write-Host ""
    Write-Host "  Parameters exposed by the Data Activator trigger:"
    if ($action.parameters -and $action.parameters.Count -gt 0) {
        foreach ($p in $action.parameters) {
            $req = '(optional)'; if ($p.required) { $req = '(required)' }
            Write-Host ("    - {0,-26} {1,-8} {2}" -f $p.name, $p.type, $req)
            if ($p.description) {
                Write-Host ("        " + $p.description) -ForegroundColor DarkGray
            }
        }
    } else {
        Write-Host "    (none -- this action takes no parameters)"
    }

    Write-Host ""
    Write-Host "  Recipe (in make.powerautomate.com):"
    Write-Host "    1. From the Fabric portal action row, click 'Connect'. Power Automate opens"
    Write-Host "       a new flow whose trigger is 'When a Fabric Operations Agent action is invoked'."
    Write-Host "       The parameters above are pre-bound to the trigger output."
    if ($r.flow -like 'Teams adaptive card*') {
        Write-Host "    2. Add a new step: Microsoft Teams -> 'Post adaptive card in a chat or channel'."
        Write-Host "         Post as       : Flow bot"
        Write-Host "         Post in       : Channel (use teamsChannelId from the spec)"
        Write-Host "         Team          : 'Parts Shortages War Room'"
        Write-Host "         Channel       : 'launch blockers' (see fabric.config.json)"
        Write-Host ("         Adaptive Card : paste the JSON from " + $r.card + " and replace each")
        Write-Host '                         ${param} placeholder with the matching trigger output.'
        if ($r.flow -like '*wait for response*') {
            Write-Host "         (Use 'Post adaptive card and WAIT for a response' so Action.Http"
            Write-Host "          button clicks come back as the flow's next step.)"
        }
    }
    if ($r.target -like 'http*') {
        Write-Host "    3. Add a new step: HTTP -> 'HTTP'."
        Write-Host "         Method  : POST"
        Write-Host "         Uri     : $($r.target)"
        Write-Host "         Headers : Content-Type=application/json"
        Write-Host "         Body    : JSON containing the action parameters above"
        Write-Host "                   (use 'tool: opsagent-shortages' so /agents/feedback?tool="
        Write-Host "                    opsagent-shortages can pivot on it later)."
    }
    Write-Host "    4. Click Save in the Power Automate editor. Wait ~10 seconds, then refresh the"
    Write-Host "       Fabric portal action row -- the 'Connect' button flips to 'Connected'."
    Write-Host "    5. Smoke test: $($r.smoke)"

    if ($ShowCard -and $r.card -like 'fabric/*') {
        $cardFull = Join-Path $repoRoot $r.card
        if (Test-Path $cardFull) {
            Write-Host ""
            Write-Host "  ---- Adaptive Card JSON ($($r.card)) ----" -ForegroundColor DarkCyan
            Get-Content -LiteralPath $cardFull -Raw | Write-Host
            Write-Host "  ---- end card ----" -ForegroundColor DarkCyan
        } else {
            Write-Warning "  Card file not found: $cardFull"
        }
    }
}

# ---------------------------------------------------------------------------
# Top banner + per-action loop
# ---------------------------------------------------------------------------
Write-Header ("opsAgent_part_shortages - Power Automate wiring recipe") 'Magenta'
Write-Host  ("  Workspace : " + $WorkspaceId)
Write-Host  ("  Agent     : " + $AgentId)
Write-Host  ("  Portal    : " + $portalUrl)
Write-Host  ("  Flow new  : " + $flowEditor)
Write-Host  ("  Spec      : " + $SpecPath)
Write-Host  ("  Cards dir : fabric/operations-agent/teams-cards/")
Write-Host  ("  Tip       : in the portal click 'Connect' on each NOT CONNECTED row,")
Write-Host  ("              then follow the recipe block below for that action.")

$targets = $spec.actions
if ($ActionName) {
    $targets = $spec.actions | Where-Object { $_.name -ieq $ActionName }
    if (-not $targets) { throw "Action not found in spec: $ActionName" }
}
foreach ($a in $targets) { Write-ActionRecipe $a }

Write-Header "Summary"
if ($Live) {
    $specNames = $spec.actions | ForEach-Object { ([string]$_.name).ToLowerInvariant() }
    $published = @()
    $missing   = @()
    foreach ($n in $specNames) {
        if ($liveActions.ContainsKey($n)) { $published += $n } else { $missing += $n }
    }
    Write-Host ("  Published on live agent : {0}" -f $published.Count) -ForegroundColor Green
    if ($published.Count) { foreach ($n in $published) { Write-Host ("    OK " + $n) -ForegroundColor Green } }
    Write-Host ("  Missing on live agent   : {0}" -f $missing.Count)   -ForegroundColor Yellow
    if ($missing.Count)   { foreach ($n in $missing)   { Write-Host ("    -- " + $n) -ForegroundColor Yellow } }
    Write-Host ""
    Write-Host "  NOTE the preview API does not expose Power Automate connection state."
    Write-Host "  To see the green 'Connected' badge per action, open the portal:"
    Write-Host ("    " + $portalUrl) -ForegroundColor DarkCyan
} else {
    Write-Host "  (Pass -Live to query the running agent and confirm each spec action is published.)"
}

if ($Open) {
    Write-Host ""
    Write-Host "Opening portal config URL ..." -ForegroundColor DarkCyan
    Start-Process $portalUrl
}
