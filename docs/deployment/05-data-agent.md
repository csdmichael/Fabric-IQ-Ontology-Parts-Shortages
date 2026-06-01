# 05 — Fabric Data Agent

The Microsoft Fabric data agent is the **grounding tool** wired onto
every persistent Foundry agent (component 08). Without it, the agents
will refuse business-data questions because the system prompt
explicitly forbids answering from prior knowledge.

This step is a **one-time, mostly manual Foundry portal task** plus a
verification step that the auto-discovery in script
`02_bootstrap_identity.ps1` actually found and published the
connection ID.

## Prerequisites

- Lakehouse populated (components 01 + 02 done, ideally 04 too — the
  data agent indexes live Lakehouse tables).
- A Foundry project in the same tenant, with a model deployment
  (validated with `gpt-4.1`).
- `azure.config.json → foundry.projectEndpoint` set.
- `scripts/deploy/02_bootstrap_identity.ps1` has been run at least
  once — it discovers the Fabric data agent connection and publishes
  it as the GitHub repo variable `FABRIC_DATAAGENT_CONNECTION_ID`.

## Source folder

| Artifact | Path |
|---|---|
| Identity / RBAC / connection-discovery script | [`scripts/deploy/02_bootstrap_identity.ps1`](../../scripts/deploy/02_bootstrap_identity.ps1) |
| Agent provisioning script (consumer) | [`scripts/provision_foundry_agents.ps1`](../../scripts/provision_foundry_agents.ps1) |
| Where the connection ID lands | GitHub repo variables: `FABRIC_DATAAGENT_CONNECTION_ID`, `FOUNDRY_PROJECT_ENDPOINT` |

## Steps

### A — Create the Fabric data agent in the Foundry project (manual, portal)

1. Open the Foundry project in the Azure AI Foundry portal.
2. **Connections → + New connection → Microsoft Fabric**.
3. Authenticate as a principal that has at least `Member` on the
   Fabric workspace from component 01.
4. Select the workspace and the Lakehouse `lh_part_shortages_v2`
   (or your override).
5. Save the connection. The Foundry portal will assign it a
   resource-id of the form:
   ```
   /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<account>/projects/<project>/connections/<connection-name>
   ```

### B — Publish the connection ID to GitHub (automated by script 02)

```powershell
powershell -NoProfile -File scripts\deploy\02_bootstrap_identity.ps1
```

The script:
- Calls the Foundry connections REST API to enumerate connections.
- Finds the first one of type `Fabric` and publishes its resource ID
  as the GitHub repo variable `FABRIC_DATAAGENT_CONNECTION_ID`.
- Also publishes `FOUNDRY_PROJECT_ENDPOINT`.

You only need to re-run this script when you swap the Foundry project
or rotate the connection.

## Verification

```powershell
# 1) The repo variable exists and points at a Fabric connection.
gh variable list | Where-Object { $_ -match 'FABRIC_DATAAGENT_CONNECTION_ID' }

# 2) Pass the value into the provisioning script directly and dry-run.
$conn = (gh variable list | Where-Object { $_ -match 'FABRIC_DATAAGENT_CONNECTION_ID' }) -split "\s+" | Select-Object -Index 1
powershell -NoProfile -File scripts\provision_foundry_agents.ps1 `
  -ProjectEndpoint        "$env:FOUNDRY_PROJECT_ENDPOINT" `
  -ModelDeployment        "gpt-4.1" `
  -FabricConnectionId     $conn `
  -WhatIfOnly
```

The dry-run output should list each agent with `tools=[fabric_dataagent_preview]`
populated using your connection ID.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `FabricTool` agents created without the tool | `-FabricConnectionId` empty / variable not set | Run component 05 step B again; confirm the GitHub variable is populated. |
| Foundry returns `403` when invoking the tool at runtime | The principal calling the agent lacks `Reader` on the Fabric workspace | Add the agent's managed identity to the Fabric workspace as `Member`. |
| Agent answers from prior knowledge instead of querying the data | Tool not attached **or** the system prompt was changed | Re-run component 08 to reset to the canonical agent definitions. |
| `Connection not found` from Foundry | Connection ID belongs to a different project | Each Foundry **project** has its own connection list — make sure the connection lives in the project pointed to by `FOUNDRY_PROJECT_ENDPOINT`. |
