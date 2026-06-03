# 11 — Operations Agent (Fabric Real-Time Intelligence)

Provisions the always-on **`on_part_shortages`** Operations Agent in Microsoft Fabric
Real-Time Intelligence. While the 3 persistent Foundry agents (component 08) answer when
an operator asks, the Operations Agent watches the warehouse on a 5-minute cadence,
applies the operator playbook, and pushes one-click Approve / Decline cards into
Microsoft Teams before a launch slips.

> Microsoft Fabric Operations Agents are a **preview** Real-Time Intelligence feature.
> The OperationalAgent item type does not yet have a fully documented public CRUD
> surface, so the provisioning script is **hybrid**: it best-effort attempts the
> REST upsert and, on failure, prints copy/paste-ready blocks for the portal config
> screen. The canonical spec JSON in the repo is the source of truth either way.

## Prerequisites

- Components 01-08 done (lakehouse populated, ML pred tables refreshed, ontology
  loaded, Foundry data agent connection wired).
- A Fabric capacity in a region that **supports** Real-Time Intelligence
  Operations Agents. The feature is **excluded from South Central US and East US**
  in preview — confirm capacity region before going live.
- Caller principal is **Member** on Fabric workspace
  `2b2c447d-86e1-4982-a5b6-09d2e0f3482d` (or your override).
- Azure CLI logged in as that identity: `az login --tenant b158173c-91f6-4f99-b5e9-aa9bcb463863`.
- (Optional) Power Automate flows already published in the same workspace for the
  custom actions (`ApproveClearingPath`, `EscalateToProcurement`, `FlagDemandSpike`,
  `PostDailyDigest`). Without them the agent still alerts in Teams; the connectors
  are bound during the in-portal step.

## Source folder

| Artifact | Path |
|---|---|
| Canonical agent spec (source of truth) | [`fabric/operations-agent/operations_agent_spec.json`](../../fabric/operations-agent/operations_agent_spec.json) |
| Human-readable playbook | [`fabric/operations-agent/PLAYBOOK.md`](../../fabric/operations-agent/PLAYBOOK.md) |
| Microsoft Teams adaptive-card templates (one per action) | [`fabric/operations-agent/teams-cards/`](../../fabric/operations-agent/teams-cards/) |
| Provisioning script (idempotent, overwrites if exists) | [`scripts/provision_operations_agent.ps1`](../../scripts/provision_operations_agent.ps1) |
| Live preview-API echo-back probe | [`scripts/_probe_opsagent_echo.ps1`](../../scripts/_probe_opsagent_echo.ps1) |
| Multi-strategy REST surface probe (Items API, LRO, lowercase, aiSkills) | [`scripts/_probe_opsagent_alt_apis.ps1`](../../scripts/_probe_opsagent_alt_apis.ps1) |
| Payload-size / payload-shape isolation probe (which collection the API rejects) | [`scripts/_probe_opsagent_min_payload.ps1`](../../scripts/_probe_opsagent_min_payload.ps1) |
| Portal config (deep link) | https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/19b27ae5-6c88-4a9d-9833-8cbf82f9f041/config |

## Script + parameters

```powershell
powershell -NoProfile -File scripts\provision_operations_agent.ps1 `
  -WorkspaceId "2b2c447d-86e1-4982-a5b6-09d2e0f3482d" `
  -AgentId     "19b27ae5-6c88-4a9d-9833-8cbf82f9f041" `
  -SpecPath    "fabric\operations-agent\operations_agent_spec.json"
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-WorkspaceId` | from spec (`workspaceId`) | Override only when redeploying to a non-default workspace. |
| `-AgentId` | from spec (`itemId`) | The GUID after `/operationalagents/` in the portal config URL. |
| `-SpecPath` | `fabric/operations-agent/operations_agent_spec.json` | Canonical source-of-truth spec. |
| `-WhatIfOnly` | off | Validates the spec, prints what *would* be sent, exits 0. No REST mutation. |
| `-FailOnError` | off | Exit code 1 when every REST variant fails. Default is graceful fallback (exit 0). |

The script:

1. Acquires a Fabric API token via Azure CLI.
2. Probes the workspace for the existing item by id (`GET /v1/workspaces/{ws}/items/{id}`).
3. Reads back the live definition via `POST .../operationsAgents/{id}/getDefinition`
   and preserves (a) any `dataSources` already wired in the portal (e.g. the
   `on_part_shortages` Ontology) and (b) any **action GUIDs by displayName** —
   so a portal-added action like `Daily Brief - Operations Manager` keeps its
   GUID and its Power Automate connector binding across re-runs.
4. Resolves spec `knowledgeSources[]` by item displayName to `dataSources` entries
   and merges them with the preserved live entries.
5. Renders the spec `businessGoals[]`, `operationalInstructions[]`, plus a fresh
   `*** Teams Playbook ***` block (severity colour map, mention policy, button
   order, suppression rules, escalation chain, refusal sentence) into the two
   string fields the live `OperationsAgentV1` schema expects.
6. POSTs `POST .../operationsAgents/{id}/updateDefinition?updateMetadata=False`
   with a 4-attempt progressively-stripped payload fallback (full -> drop new
   dataSources -> strip action extras to the minimal 5-key shape
   `{id, displayName, description, kind, parameters}` -> instructions/goals only
   with live actions verbatim).
7. On every-attempt failure (preview backend is currently 500-flaky), prints the
   **Manual portal completion** block with the deep link and copy/paste-ready
   blocks for Business Goals, Operational Instructions, Knowledge Source,
   Custom Actions, and the Microsoft Teams Playbook.

Re-running the script is **safe and intended** — it overwrites the existing agent's
definition (the user requirement is "*overwriting this one if it already exist*").

## Verification

```powershell
# 1) Validate the spec without calling REST.
powershell -NoProfile -File scripts\provision_operations_agent.ps1 -WhatIfOnly

# 2) Run the real upsert.
powershell -NoProfile -File scripts\provision_operations_agent.ps1

# 3) Open the agent in the portal and click "Start".
start https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/19b27ae5-6c88-4a9d-9833-8cbf82f9f041/config

# 4) Drop an obviously-critical row into ecc.zspm_shortages (ztype='BRICKRED') and
#    confirm the agent's Teams card lands within ~5 minutes with the recommended path.
```

The agent should fire its first card on the next 5-minute tick after any new
BRICKRED/BLACK row appears in `ecc.zspm_shortages` *or* any new `Critical`
row appears in `ml.pred_shortage_risk`.

## Manual portal completion (when REST is unavailable)

If the script falls back to "Manual portal completion" mode, open the portal URL
and paste each printed block into the matching panel:

| Portal section | Spec field | Notes |
|---|---|---|
| **Business goals** | `spec.businessGoals` | One bullet per line. |
| **Instructions → Operational** | `spec.operationalInstructions` (lines starting with a digit) | Numbered rules, higher priority first. |
| **Instructions → Semantic** | `spec.operationalInstructions` (lines under `*** Semantic Instructions ***`) | Entity → table mappings + severity vocabulary. |
| **Knowledge source** | `spec.knowledgeSources[0]` | Pick **Ontology** as the kind, point at `lh_part_shortages_v2`, then tick every listed entity. |
| **Custom actions** | `spec.actions[]` | For each, set name/description, add parameters, then bind to the Power Automate flow URL. |
| **Playbook → Rules** | `spec.playbook.rules` | One single-condition rule per row (the preview engine does not support AND-chained conditions). |
| **Playbook → Thresholds** | `spec.playbook.thresholds` | Defaults are tuned for the seed dataset; tune in the portal as needed. |

Click **Start** in the top-right of the portal once all four sections are saved.

## Microsoft Teams Playbook

The agent is wired to act in the launch-blockers **Microsoft Teams channel**
(`19:93f2111f-a592-4dfb-91de-5ff6341a9f88_d7dd3481-96e9-44df-8cc3-fd1f43ce7c61@unq.gbl.spaces`).
Every actionable notification is an Adaptive Card v1.5 with a consistent button order
(Approve -> Decline -> Snooze 4h -> Open in Cockpit) and severity-driven header colour
(BRICKRED/BLACK -> attention; RED -> warning; YELLOW -> accent; GREEN -> good).

Card templates live in [`fabric/operations-agent/teams-cards/`](../../fabric/operations-agent/teams-cards/) — one `.adaptive.json` per action with mustache-style placeholders (`${shortage_id}`, `${formatNumber(expected_impact_usd,2)}`, etc.) ready to be pasted into the Power Automate "Post adaptive card and wait for response" action body.

| Action (spec) | Card template | Trigger / cadence | Owner mention |
|---|---|---|---|
| `ApproveClearingPath` | `approve_clearing_path.adaptive.json` | per-event (Critical/High shortage with recommended path) | risk_band -> @SBM-on-call \| @SCSP \| @MFG \| @PMO |
| `EscalateToProcurement` | `escalate_to_procurement.adaptive.json` | per-event (supplier OTD < floor with open Critical/High) | @Procurement-Lead |
| `FlagDemandSpike` | `flag_demand_spike.adaptive.json` | per-event (forecast > cover in horizon) | @Planning-Lead |
| `PostDailyDigest` | `post_daily_digest.adaptive.json` | daily @ `dailyDigestHourUtc` (15:00 UTC) | none (broadcast) |
| `PostCriticalWarRoomAlert` | `post_critical_war_room.adaptive.json` | per-event (severity = BRICKRED/BLACK or risk = Critical) | @SBM-on-call **AND** @PlantLead |
| `WeeklyExecRetrospective` | `weekly_exec_retrospective.adaptive.json` | weekly @ `weeklyRetroHourUtc` (Friday 21:00 UTC) | @Execs |
| `SupplierScorecardDigest` | `supplier_scorecard_digest.adaptive.json` | weekly @ `supplierScorecardHourUtc` (Monday 13:00 UTC) | @Procurement |
| `SlaBreachProactiveAlert` | `sla_breach_proactive_alert.adaptive.json` | per-event (`days_until_need < slaBreachWindowHours`, no approval) | escalated one tier above normal owner |
| `HandoffToNextShift` | `handoff_to_next_shift.adaptive.json` | shift change @ `handoffHoursUtc` (06:00 / 14:00 / 22:00 UTC) | @ShiftLead-Incoming |
| `ResolveShortageWithFeedback` | _(no card — log only)_ | on Approve/Decline/Snooze response | logs to feedback table |
| `Daily Brief - Operations Manager` | _(portal-managed)_ | per portal cadence | preserved across re-runs; GUID `1789e245-e7e2-4e2f-bfb2-74153ddb5ce9` |

**Suppression rules** (encoded in `spec.teamsPlaybook.suppression`):

- Snooze 4h -> re-card the same `shortage_id` no sooner than 4h later
- Decline -> re-card no sooner than 24h later, unless severity escalates
- BRICKRED/BLACK override both — re-card immediately

See [`fabric/operations-agent/PLAYBOOK.md`](../../fabric/operations-agent/PLAYBOOK.md#microsoft-teams-playbook)
for the full Mermaid flow diagram, escalation-chain table, and refusal sentence.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `Spec file not found` | Wrong working directory | Run from repo root, or pass an absolute `-SpecPath`. |
| `Failed to acquire Fabric API token` | `az login` not run | `az login --tenant <tid>` then re-run. |
| Every REST variant returns 404 / 405 / 501 | OperationalAgent item type not yet public for this tenant | Expected today — script prints the Manual portal block; finish in the portal. |
| Every REST attempt returns 500 `InternalError` (incl. echo-back via `_probe_opsagent_echo.ps1`) | Server-side preview-API outage on `OperationsAgentV1.updateDefinition` | Re-run later; portal config writes still work in the meantime. The provisioner's 4-attempt fallback + manual-portal print-out covers the gap. |
| `updateDefinition` returns 500/400 only on Attempt 1 (with resolved knowledge sources) but Attempt 2 (live dataSources only) succeeds | Preview API currently rejects *modifications* to `dataSources` — accepts read-back of existing entries but not new bindings | Expected today. Provisioner publishes goals/instructions/actions; add the Ontology / lakehouse knowledge source once via the portal — re-runs preserve it. Verified via [`_probe_opsagent_min_payload.ps1`](../../scripts/_probe_opsagent_min_payload.ps1). |
| Provisioner exits 0 but Attempt 1 was 500 | Same — see row above | Open the portal, confirm goals + 11 actions are present, bind the Ontology knowledge source. |
| Async poll status = `Failed` | Spec rejected by Fabric backend | Open the printed `Location` URL in the browser for the structured error; usually a missing `workspaceId` / `lakehouseId` on the knowledge binding. |
| Agent runs but never fires a card | Region excluded (South Central US / East US) | Move the Fabric capacity to a supported region. |
| Agent fires but Teams card has no Approve / Decline | Power Automate flow URL not bound to the custom action | In the portal action editor, paste the flow's HTTP trigger URL. |
| Agent answers contain `AMBER` / `Watch` | Operator edited semantic instructions in the portal | Re-run the script — it restores the canonical spec. |
