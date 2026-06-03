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

.PARAMETER Emit
    Write a per-action paste kit to fabric/operations-agent/power-automate-kits/.
    Each kit contains: trigger metadata, the Adaptive Card body with placeholders
    pre-converted to Power Automate dynamic-content expressions, and the HTTP POST
    body for the /agents/feedback step. Idempotent -- safe to re-run.

.PARAMETER Wire
    Interactive walkthrough. For each action that needs a flow:
      1. Writes the kit (same as -Emit).
      2. Copies the converted Adaptive Card body to the Windows clipboard.
      3. Opens the Power Automate "new flow" URL in the default browser AND the
         Fabric portal config page (so you can also click Connect from there).
      4. Waits for you to press Enter, then advances to the next action.
    Stop the walkthrough any time with Ctrl+C.

.PARAMETER KitsDir
    Output directory for -Emit / -Wire (default fabric/operations-agent/power-automate-kits).

.EXAMPLE
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 -Live -Open

.EXAMPLE
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 `
        -ActionName ApproveClearingPath -ShowCard

.EXAMPLE
    # Generate all 11 kits without opening any browser:
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 -Emit

.EXAMPLE
    # Walk through every action interactively, building the flow alongside:
    powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 -Live -Wire
#>

[CmdletBinding()]
param(
    [string] $SpecPath   = "fabric/operations-agent/operations_agent_spec.json",
    [string] $WorkspaceId,
    [string] $AgentId,
    [string] $ActionName,
    [switch] $Live,
    [switch] $Open,
    [switch] $ShowCard,
    [switch] $Emit,
    [switch] $Wire,
    [string] $KitsDir = "fabric/operations-agent/power-automate-kits"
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

# Spec uses displayName (not itemName); tenantId is embedded as ?ctid= in the
# portalConfigUrl. Fall back to fabric/config/runtime.config.json if present.
$agentDisplayName = if ($spec.displayName) { [string]$spec.displayName } else { '(unknown agent)' }
$tenantId         = ''
if ($spec.portalConfigUrl) {
    $m = [regex]::Match([string]$spec.portalConfigUrl, '[?&]ctid=([0-9a-fA-F-]{36})')
    if ($m.Success) { $tenantId = $m.Groups[1].Value }
}
if (-not $tenantId) { $tenantId = 'b158173c-91f6-4f99-b5e9-aa9bcb463863' }   # observed Default- environment tenant

$portalUrl   = "https://app.powerbi.com/groups/$WorkspaceId/operationalagents/$AgentId/config"
$apiBaseUrl  = "https://fabriciq-shortages-api-b3.azurewebsites.net"
$uiBaseUrl   = "https://fabriciq-shortages-ui-b3.azurewebsites.net"
$flowEditor  = 'https://make.powerautomate.com/flows/new?trigger=%2Fproviders%2FMicrosoft.PowerApps%2Fapis%2Fshared_dataactivator%2FapiOperations%2FCreatePowerAutomateWorkflow'
$flowsList   = "https://make.powerautomate.com/environments/Default-$tenantId/flows"
$kitsDirFull = Join-Path $repoRoot $KitsDir
if (($Emit -or $Wire) -and -not (Test-Path $kitsDirFull)) {
    New-Item -ItemType Directory -Force -Path $kitsDirFull | Out-Null
}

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
# Placeholder converter: turns Adaptive Card ${param} into Power Automate
# workflow-definition-language expressions that resolve at flow runtime.
# ---------------------------------------------------------------------------
function Convert-PlaceholdersToPowerAutomate {
    param(
        [Parameter(Mandatory)] [string]   $Text,
        [Parameter(Mandatory)] [string[]] $ParameterNames
    )

    # 1. Adaptive Card template functions -> Power Automate WDL expressions.
    #    ${formatNumber(expected_impact_usd, 2)} ->
    #      @{formatNumber(triggerOutputs()?['body/expected_impact_usd'], 2, 'en-us')}
    $Text = [regex]::Replace($Text, '\$\{formatNumber\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*(\d+)\s*\)\}', {
        param($m)
        ('@{formatNumber(triggerOutputs()?[''body/' + $m.Groups[1].Value + '''], ' + $m.Groups[2].Value + ', ''en-us'')}')
    })

    # 2. Simple ${param} -> @{triggerOutputs()?['body/param']} when param is a spec
    #    parameter. Leave everything else (severity_style, powerAutomateApproveUrl,
    #    userEmail, etc.) untouched so the operator notices the unresolved tokens.
    $known = @{}
    foreach ($n in $ParameterNames) { $known[$n] = $true }
    $Text = [regex]::Replace($Text, '\$\{([A-Za-z_][A-Za-z0-9_]*)\}', {
        param($m)
        $name = $m.Groups[1].Value
        if ($known.ContainsKey($name)) {
            ('@{triggerOutputs()?[''body/' + $name + ''']}')
        } else {
            $m.Value   # leave alone
        }
    })

    return $Text
}

function Get-UnresolvedTokens {
    param([string]$Text)
    $set = @{}
    foreach ($m in [regex]::Matches($Text, '\$\{[^}]+\}')) {
        $set[$m.Value] = $true
    }
    return ($set.Keys | Sort-Object)
}

# ---------------------------------------------------------------------------
# Kit emitter: writes a copy/paste-ready Markdown kit for one action.
# ---------------------------------------------------------------------------
function Write-PowerAutomateKit {
    param(
        [Parameter(Mandatory)] $Action,
        [Parameter(Mandatory)] $Recipe,
        [Parameter(Mandatory)] [string]$OutDir
    )

    $name      = [string]$Action.name
    $safe      = ($name -replace '[^A-Za-z0-9]+','_').Trim('_')
    $kitPath   = Join-Path $OutDir ("$safe.kit.md")
    $paramNames= @()
    if ($Action.parameters) { $paramNames = $Action.parameters | ForEach-Object { [string]$_.name } }

    # Resolve the live action GUID when we have it.
    $liveId = '(not yet PUBLISHED -- run scripts\provision_operations_agent.ps1)'
    if ($Live -and $liveActions.ContainsKey($name.ToLowerInvariant())) {
        $liveId = $liveActions[$name.ToLowerInvariant()].id
    }

    # Build the converted Adaptive Card body (if the action has one).
    $cardBlock      = '(this action has no Adaptive Card -- it is the HTTP-trigger feedback sink)'
    $unresolvedNote = ''
    if ($Recipe.card -like 'fabric/*') {
        $cardFull = Join-Path $repoRoot $Recipe.card
        if (Test-Path $cardFull) {
            $raw       = Get-Content -LiteralPath $cardFull -Raw
            $converted = Convert-PlaceholdersToPowerAutomate -Text $raw -ParameterNames $paramNames
            $cardBlock = $converted
            $unresolved= Get-UnresolvedTokens -Text $converted
            if ($unresolved.Count -gt 0) {
                $unresolvedNote = "## Unresolved placeholders (still in the card body)`n`n"
                $unresolvedNote += "These are NOT spec parameters -- you must wire them by hand:`n`n"
                foreach ($t in $unresolved) {
                    $hint = switch -Wildcard ($t) {
                        '${severity_style}'           { "Map from severity_band: 'attention' (Critical/BRICKRED), 'warning' (High/RED), 'accent' (Medium/YELLOW), 'good' (Low/GREEN). In the flow, add a 'Compose' step or use an inline `if()` WDL expression on triggerOutputs()?['body/severity_band']." }
                        '${powerAutomateApproveUrl}'  { "HTTP trigger URL of the ResolveShortageWithFeedback flow. Build that flow FIRST, copy the trigger URL, paste it here verbatim." }
                        '${userEmail}'                { "Email of the operator who clicked the button. The Teams 'Post adaptive card and wait for response' step exposes it as outputs('Post_adaptive_card...')?['body/responder/email'] -- replace this token AFTER that step exists, in the HTTP body of the feedback POST." }
                        default                       { "(unknown token; review and replace by hand)" }
                    }
                    $unresolvedNote += ("* ``" + $t + "`` -- " + $hint + "`n")
                }
            }
        }
    }

    # Build the feedback HTTP body (only for actions that POST feedback).
    $feedbackBlock = '(this action does not post to /agents/feedback)'
    if ($Recipe.target -like 'http*') {
        $fields = [ordered]@{
            tool   = 'opsagent-shortages'
            action = $name
        }
        foreach ($p in $paramNames) {
            $fields[$p] = '@{triggerOutputs()?[''body/' + $p + ''']}'
        }
        if ($Recipe.flow -like '*wait for response*') {
            $fields['decision']        = "@{outputs('Post_adaptive_card_and_wait_for_a_response')?['body/submitActionId']}"
            $fields['operator_email']  = "@{outputs('Post_adaptive_card_and_wait_for_a_response')?['body/responder/email']}"
        }
        $feedbackBlock = ($fields | ConvertTo-Json -Depth 4) -replace '\\u0027', "'"
    }

    $teamsTeam    = 'Parts Shortages War Room'
    $teamsChannel = 'launch blockers'
    $waitMode     = if ($Recipe.flow -like '*wait for response*') { 'YES (Action.Http button clicks come back to the flow)' } else { 'NO (broadcast only)' }
    $hasCard      = ($Recipe.card -like 'fabric/*')

    if ($hasCard) {
        $teamsStepBlock = @"
## Step: Microsoft Teams -- Post adaptive card

* **Post as**: Flow bot
* **Post in**: Channel
* **Team**: ``$teamsTeam``
* **Channel**: ``$teamsChannel``
* **Update message**: optional
* **Wait for a response**: $waitMode

Paste the JSON below into the **Adaptive Card** input verbatim. The ``@{...}``
expressions evaluate at flow runtime against the Data Activator trigger outputs.

``````json
$cardBlock
``````
"@
    } else {
        $teamsStepBlock = @"
## Step: Microsoft Teams -- Post adaptive card

_(not used by this action -- this is the HTTP-trigger feedback sink that the
other cards' Action.Http buttons POST to via the ```$`{powerAutomateApproveUrl}```
placeholder. Skip straight to the HTTP step below.)_
"@
    }

    $md = @"
# Power Automate kit -- $name

Auto-generated by ``scripts/print_power_automate_recipe.ps1 -Emit``. Re-run any
time to refresh.

## Trigger

| Field | Value |
|---|---|
| Connector | When a Fabric Operations Agent action is invoked |
| Tenant | $tenantId |
| Workspace | $WorkspaceId |
| Agent | $agentDisplayName (id $AgentId) |
| Action name | $name |
| Action id (live) | $liveId |
| Flows list | $flowsList |
| Portal config | $portalUrl |

## Trigger outputs (Power Automate dynamic content)

"@
    if ($Action.parameters -and $Action.parameters.Count -gt 0) {
        $md += "| Name | Type | Required | Description |`n|---|---|---|---|`n"
        foreach ($p in $Action.parameters) {
            $req = if ($p.required) { 'yes' } else { 'no' }
            $md += ("| {0} | {1} | {2} | {3} |`n" -f $p.name, $p.type, $req, $p.description)
        }
    } else {
        $md += "_(this action has no parameters)_`n"
    }

    $md += @"

$teamsStepBlock

## Step: HTTP -- POST to /agents/feedback

* **Method**: POST
* **Uri**: $($Recipe.target)
* **Headers**: ``Content-Type: application/json``
* **Body**:

``````json
$feedbackBlock
``````

$unresolvedNote
## Smoke test

$($Recipe.smoke)
"@

    Set-Content -LiteralPath $kitPath -Value $md -Encoding utf8
    return $kitPath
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

    if ($Emit -or $Wire) {
        $kitPath = Write-PowerAutomateKit -Action $action -Recipe $r -OutDir $kitsDirFull
        Write-Host ""
        Write-Host ("  Kit written: " + ($kitPath.Substring($repoRoot.Length).TrimStart('\','/'))) -ForegroundColor Green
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

# ---------------------------------------------------------------------------
# Interactive walkthrough: open the flow editor + portal Connect page for each
# action in turn, copy the converted card to the clipboard, and wait between
# actions. Build ResolveShortageWithFeedback FIRST so its HTTP trigger URL is
# ready to paste into the other 9 cards' ${powerAutomateApproveUrl} slot.
# ---------------------------------------------------------------------------
if ($Wire) {
    Write-Header 'Interactive wiring walkthrough' 'Magenta'
    Write-Host "  For each action below the script will:"
    Write-Host "    1. Write the paste kit to $KitsDir\<action>.kit.md"
    Write-Host "    2. Copy the converted Adaptive Card JSON to the clipboard"
    Write-Host "    3. Open Power Automate (new flow) AND the Fabric portal config page"
    Write-Host "    4. Pause -- press Enter to advance to the next action, Ctrl+C to stop."
    Write-Host ""
    Write-Host "  RECOMMENDED BUILD ORDER:" -ForegroundColor Yellow
    Write-Host "    ResolveShortageWithFeedback first  (HTTP-trigger sink -- copy its URL)"
    Write-Host "    then ApproveClearingPath, then the other 9 in any order."
    Write-Host ""

    # Build-first ordering: HTTP sink, then card-with-response, then broadcast cards,
    # then the portal-managed Daily Brief last.
    $orderRank = @{
        'ResolveShortageWithFeedback'    = 0
        'ApproveClearingPath'            = 1
        'EscalateToProcurement'          = 2
        'FlagDemandSpike'                = 3
        'SlaBreachProactiveAlert'        = 4
        'PostCriticalWarRoomAlert'       = 5
        'PostDailyDigest'                = 6
        'HandoffToNextShift'             = 7
        'SupplierScorecardDigest'        = 8
        'WeeklyExecRetrospective'        = 9
        'Daily Brief - Operations Manager' = 99
    }
    $ordered = $targets | Sort-Object @{ Expression = { if ($orderRank.ContainsKey([string]$_.name)) { $orderRank[[string]$_.name] } else { 50 } } }

    $i = 0
    foreach ($a in $ordered) {
        $i++
        $name = [string]$a.name
        Write-Host ""
        Write-Host ("[{0}/{1}] {2}" -f $i, @($ordered).Count, $name) -ForegroundColor Cyan

        if ($name -ieq 'Daily Brief - Operations Manager') {
            Write-Host "  Skipping -- this action is portal-managed and already Connected." -ForegroundColor DarkGray
            continue
        }

        $r = $recipes[$name]
        if (-not $r) { Write-Warning "  No recipe registered. Skipping."; continue }

        $kitPath = Write-PowerAutomateKit -Action $a -Recipe $r -OutDir $kitsDirFull
        Write-Host ("  Kit       : " + ($kitPath.Substring($repoRoot.Length).TrimStart('\','/'))) -ForegroundColor Green

        # Copy the converted card body to clipboard for the Teams step.
        if ($r.card -like 'fabric/*') {
            $cardFull = Join-Path $repoRoot $r.card
            if (Test-Path $cardFull) {
                $paramNames = @()
                if ($a.parameters) { $paramNames = $a.parameters | ForEach-Object { [string]$_.name } }
                $cv = Convert-PlaceholdersToPowerAutomate -Text (Get-Content -LiteralPath $cardFull -Raw) -ParameterNames $paramNames
                try {
                    Set-Clipboard -Value $cv
                    Write-Host "  Clipboard : converted Adaptive Card body copied (paste into Teams 'Post adaptive card' step)." -ForegroundColor Green
                } catch {
                    Write-Warning "  Clipboard copy failed: $($_.Exception.Message). Open the kit file and copy manually."
                }
            }
        } else {
            Write-Host "  Clipboard : (no card -- this is the HTTP-trigger sink action)" -ForegroundColor DarkGray
        }

        Write-Host "  Opening   : Power Automate (new flow) and Fabric portal config" -ForegroundColor DarkCyan
        Start-Process $flowEditor
        Start-Process $portalUrl

        Write-Host ""
        Write-Host "  >> In the Fabric portal, click Connect on '$name'." -ForegroundColor Yellow
        Write-Host "  >> In Power Automate, build the flow per the kit file above." -ForegroundColor Yellow
        Write-Host "  >> Save the flow, refresh the Fabric portal, and confirm the" -ForegroundColor Yellow
        Write-Host "     'Connect' button flipped to 'Connected'." -ForegroundColor Yellow
        Write-Host ""
        Read-Host "  Press Enter when this action is wired (Ctrl+C to stop)"
    }

    Write-Host ""
    Write-Host "Walkthrough complete. Re-run with -Live to confirm publish status:" -ForegroundColor Green
    Write-Host "  powershell -NoProfile -File scripts\print_power_automate_recipe.ps1 -Live" -ForegroundColor Green
}
