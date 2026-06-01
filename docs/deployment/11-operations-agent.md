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
| Provisioning script (idempotent, overwrites if exists) | [`scripts/provision_operations_agent.ps1`](../../scripts/provision_operations_agent.ps1) |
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
3. Best-effort tries `POST .../updateDefinition` under each plausible item-type segment
   (`operationalAgents`, `OperationalAgent`, `operationsAgents`, `items`).
4. On `202 Accepted` polls the `Location` header until a terminal status.
5. On every-variant failure, prints a **Manual portal completion** block with the
   deep link and copy/paste-ready sections for Business Goals, Operational
   Instructions, Knowledge Source, and Custom Actions.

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

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `Spec file not found` | Wrong working directory | Run from repo root, or pass an absolute `-SpecPath`. |
| `Failed to acquire Fabric API token` | `az login` not run | `az login --tenant <tid>` then re-run. |
| Every REST variant returns 404 / 405 / 501 | OperationalAgent item type not yet public for this tenant | Expected today — script prints the Manual portal block; finish in the portal. |
| Async poll status = `Failed` | Spec rejected by Fabric backend | Open the printed `Location` URL in the browser for the structured error; usually a missing `workspaceId` / `lakehouseId` on the knowledge binding. |
| Agent runs but never fires a card | Region excluded (South Central US / East US) | Move the Fabric capacity to a supported region. |
| Agent fires but Teams card has no Approve / Decline | Power Automate flow URL not bound to the custom action | In the portal action editor, paste the flow's HTTP trigger URL. |
| Agent answers contain `AMBER` / `Watch` | Operator edited semantic instructions in the portal | Re-run the script — it restores the canonical spec. |
