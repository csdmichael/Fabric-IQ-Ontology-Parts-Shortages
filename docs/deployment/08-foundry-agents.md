# 08 — Foundry Agents

Provisions the 3 persistent Foundry agents, each wired to the Microsoft
Fabric data agent tool (from component 05) so it can ground answers in
the live Lakehouse. These same agent definitions back the web UI and
any Teams / M365 Copilot package built from the Packaging Console.

## Prerequisites

- Component 05 done — `FABRIC_DATAAGENT_CONNECTION_ID` and
  `FOUNDRY_PROJECT_ENDPOINT` must be set (either as GitHub repo
  variables, or as environment variables in the shell running the
  script).
- A Foundry model deployment in the same project — validated with
  `gpt-4.1` (override with `-ModelDeployment`).
- Caller principal holds `Cognitive Services OpenAI User` on the
  Foundry project (granted automatically by
  `scripts/deploy/02_bootstrap_identity.ps1`).

## Source folder

| Artifact | Path |
|---|---|
| Agent provisioning script (3 agents, idempotent) | [`scripts/provision_foundry_agents.ps1`](../../scripts/provision_foundry_agents.ps1) |
| Workflow that runs the script in CI | [`.github/workflows/07-dataflow-deploy-foundry-agents.yml`](../../.github/workflows/07-dataflow-deploy-foundry-agents.yml) |
| Source config (Foundry project endpoint, etc.) | [`deployments/config/azure.config.json`](../../deployments/config/azure.config.json) → `foundry.*` |

The 3 agents created are:

| Agent name | Tool attached | Purpose |
|---|---|---|
| `fabric-data-agent` | `fabric_dataagent_preview` | Natural-language Q&A over the parts-shortages warehouse. |
| `recommendation-copilot-agent` | `fabric_dataagent_preview` | Ranks the 4 clearing-event paths (A/B/C/D) per shortage. |
| `foundry-orchestration-agent` | `fabric_dataagent_preview` | End-to-end orchestrator across the other two. |

## Script + parameters

```powershell
powershell -NoProfile -File scripts\provision_foundry_agents.ps1 `
  -ProjectEndpoint    "<https://...foundry.../projects/<project>/>" `
  -ModelDeployment    "gpt-4.1" `
  -FabricConnectionId "/subscriptions/.../connections/<name>" `
  -FailOnError
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-ProjectEndpoint` | `$env:FOUNDRY_PROJECT_ENDPOINT` | Required. From `azure.config.json → foundry.projectEndpoint`. |
| `-ModelDeployment` | `$env:FOUNDRY_MODEL_DEPLOYMENT` | Required. Name of the deployed model (e.g. `gpt-4.1`). |
| `-FabricConnectionId` | `$env:FABRIC_DATAAGENT_CONNECTION_ID` | Optional but **recommended** — without it the data agents will be created without the Fabric tool and will refuse data questions. |
| `-WhatIfOnly` | (off) | Print the planned agent specs without creating/updating anything. |
| `-FailOnError` | (off) | Exit non-zero on any provisioning error (use in CI). |

Re-running the script is safe — it locates each agent by name and
updates the model + tools + instructions in place.

## Verification

```powershell
# 1) Dry-run lists all 3 agents with the Fabric tool attached.
powershell -NoProfile -File scripts\provision_foundry_agents.ps1 `
  -ProjectEndpoint   "$env:FOUNDRY_PROJECT_ENDPOINT" `
  -ModelDeployment   "gpt-4.1" `
  -FabricConnectionId "$env:FABRIC_DATAAGENT_CONNECTION_ID" `
  -WhatIfOnly

# 2) End-to-end smoke from the deployed API once components 09 + 10 are up.
curl -s -X POST https://<ui>.azurewebsites.net/api/agents/chat `
  -H "Content-Type: application/json" `
  -d '{"agent":"fabric-data-agent","message":"How many BRICKRED shortages are open right now?"}'
```

The response should contain a grounded answer with a numeric count (or
the explicit refusal phrase if no rows exist) — never a hallucinated
guess.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `ProjectEndpoint is required` | Env var missing | Set `FOUNDRY_PROJECT_ENDPOINT` or pass `-ProjectEndpoint`. |
| Agent created but `tools=[]` | `-FabricConnectionId` empty | Re-run with the connection ID — without it the data agent has no way to query the warehouse. |
| Agent answers with `AMBER` / `ORANGE` / `[value]` placeholders | System prompt was overridden in the portal | Re-run the provisioning script — it restores the canonical instructions. |
| `403 — DeploymentNotFound` | Wrong `-ModelDeployment` name | List with `az cognitiveservices account deployment list -n <foundry-account> -g <rg>` and use the exact name. |
| Tool calls 500 at runtime | Fabric workspace RBAC missing for the agent's managed identity | Add the agent's MI to the Fabric workspace as `Member`. |
