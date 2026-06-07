# OpsAgent_part_shortages_v2 — Setup and Recovery Guide

This guide explains how the **v2 Fabric Operations Agent**
(`OpsAgent_part_shortages_v2`, item id `2e19724a-502b-40f7-b194-b6290ab36812`)
is wired together, how to recover from the *"could not discover any entity types
or properties"* error, and what the GitHub workflow
`.github/workflows/10-dataflow-deploy-opsagent-v2.yml` actually does.

The v1 agent (`opsAgent_part_shortages`, id `19b27ae5-6c88-4a9d-9833-8cbf82f9f041`)
is **untouched** by anything in this guide — it continues to run against the
flat `on_part_shortages` ontology.

---

## TL;DR (why you were seeing the discovery error)

> *"The system could not discover any entity types or properties in your data
> source. Please ensure that your data is connected and accessible, and that
> the ontology schema is available for exploration."*

That error appears in the v2 agent config UI
([portal link](https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/2e19724a-502b-40f7-b194-b6290ab36812/config))
when the agent has **no data source bound** at all. The v2 ontology
(`on_part_shortages_business`) and its underlying `bv.vw_*` views existed in
the lakehouse, but the agent itself had not been pointed at any knowledge
source yet, so introspection found zero entity types and zero properties.

The fix has three parts, and the workflow does the first two automatically:

| # | Step                                                              | Owner             |
|---|-------------------------------------------------------------------|-------------------|
| 1 | Deploy / refresh the `on_part_shortages_business` Ontology item   | GitHub workflow   |
| 2 | Deploy / refresh the `sm_part_shortages_v2` SemanticModel item    | GitHub workflow   |
| 3 | **Bind both items as Knowledge Sources on the v2 agent (in the portal)** | **You, one time** |

After step 3, every subsequent run of the workflow preserves the binding via
the provisioner's `getDefinition` readback — see the constraint section below.

---

## What got deployed

| Artifact                                                            | Where                                              | Why                                                                                                                                          |
|---------------------------------------------------------------------|-----------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| 10 SQL views `bv.vw_*` in `lh_part_shortages_v2`                    | Lakehouse SQL endpoint                              | Flatten/blend `ecc.*`, `ml.*`, `mdm.*`, `scm.*`, `quality.*`, `eng.*` tables into one row per business entity.                                |
| Fabric Ontology item `on_part_shortages_business`                   | `fabric/ontology/v2-business/`                      | Declares 10 business entities (PartShortage, ClearingEvent, ClearingPathOption, Supplier360, MachineBuild, ...) bound to the `bv.vw_*` views. |
| Fabric SemanticModel item `sm_part_shortages_v2` (Direct Lake)      | `fabric/semantic-model-v2/model.bim`                | Tabular schema (TMSL 1604) bound to `bv.vw_*` — this is the surface the Operations Agent introspects for entity / property discovery.        |
| Operations Agent spec                                               | `fabric/operations-agent/operations_agent_v2_spec.json` | Goals, instructions, actions, playbook, Teams card templates written in v2 business vocabulary (PartShortage, ml_risk_band, etc.).            |
| Human-readable playbook                                            | `fabric/operations-agent/PLAYBOOK_v2.md`               | Canonical business rules, daily-brief email action, and threshold summary for the v2 Operations Agent.                                      |

Generators that produce the deployable artifacts:

* `scripts/deploy_v2_views.py` — `pyodbc + AAD` against the lakehouse SQL endpoint
* `scripts/generate_v2_semantic_model.py` — emits `model.bim` + `definition.pbism`
* `scripts/deploy_fabric_ontology.py --source fabric/ontology/v2-business` — pushes the Ontology item
* `scripts/publish_v2_semantic_model.py` — pushes the SemanticModel item
* `scripts/provision_operations_agent.ps1 -SpecPath ... -AgentId ...` — pushes goals/instructions/actions

---

## Manual portal step (one time)

The Operations Agent **preview** REST surface accepts writes to
`businessGoals`, `operationalInstructions`, `actions`, and `playbook`, but
**rejects writes to the `dataSources` block**. (Confirmed in
`/memories/repo/fabric-deploy-notes.md` — see *"OperationsAgent preview REST
API rejects dataSources writes"*.) The provisioner reads the live definition
back via `getDefinition` and preserves whatever binding the portal has set.

So you have to add the knowledge sources **once** in the UI:

1. Open the v2 agent config UI:
   <https://app.powerbi.com/groups/2b2c447d-86e1-4982-a5b6-09d2e0f3482d/operationalagents/2e19724a-502b-40f7-b194-b6290ab36812/config>
2. Click **Add knowledge source** → **Ontology** → `on_part_shortages_business`. Save.
3. Click **Add knowledge source** → **SemanticModel** → `sm_part_shortages_v2`. Save.
4. Re-run the workflow. From this run forward, the provisioner preserves the
   binding on every push.

Verification: the discovery error should disappear from the agent UI, and
"What entities can you see?" should list `PartShortage`, `ClearingEvent`,
`ClearingPathOption`, `Supplier360`, `MachineBuild`, `MaterialDemandPlan`,
`QualitySignal`, `PurchaseCommitment`, `ClearingPathCatalog`, and `Part`.

---

## Running the workflow

### From GitHub UI

Actions → **10 - Dataflow Deploy Ops Agent v2** → **Run workflow**.

Inputs:

* `skip_views` (default `false`) — set `true` if the source tables (`ecc.*`,
  `ml.*`, etc.) are not populated yet and you just want to refresh the
  ontology, semantic model, and agent definition.
* `skip_agent_provision` (default `false`) — set `true` to deploy just the
  Ontology + SemanticModel and skip the agent provisioner (useful when you
  intentionally want to keep the agent untouched while iterating on schemas).

### Triggers

* `workflow_dispatch` (manual)
* `push` to `main` touching any of:
  * `fabric/ontology/v2-business/**`
  * `fabric/semantic-model-v2/**`
  * `fabric/operations-agent/operations_agent_v2_spec.json`
  * `fabric/operations-agent/teams-cards/**`
  * `scripts/deploy_v2_views.py`
  * `scripts/generate_v2_semantic_model.py`
  * `scripts/publish_v2_semantic_model.py`
  * `scripts/deploy_fabric_ontology.py`
  * `scripts/provision_operations_agent.ps1`
  * `deployments/config/deployment.target.json`

### Required GitHub secrets

Inherited from existing Fabric workflows:

* `AZURE_CLIENT_ID` — `gha-foundry-privatevnet-oidc` service principal
* `AZURE_TENANT_ID`
* `AZURE_SUBSCRIPTION_ID`

The SP **must be a Member** (or Admin / Contributor) of Fabric workspace
`2b2c447d-86e1-4982-a5b6-09d2e0f3482d`. The workflow's `preflight-fabric-access`
job fails fast if that is not the case.

---

## Local re-runs

```powershell
# from repo root, with az already logged in
$env:FABRIC_WORKSPACE_ID  = "2b2c447d-86e1-4982-a5b6-09d2e0f3482d"
$env:FABRIC_LAKEHOUSE_ID  = "d487748c-006e-4945-a2ac-9ddb26c999f1"

python scripts/deploy_v2_views.py
python scripts/generate_v2_semantic_model.py
python scripts/deploy_fabric_ontology.py --source fabric/ontology/v2-business --display-name on_part_shortages_business
python scripts/publish_v2_semantic_model.py --workspace-id $env:FABRIC_WORKSPACE_ID --display-name sm_part_shortages_v2

./scripts/provision_operations_agent.ps1 `
  -WorkspaceId $env:FABRIC_WORKSPACE_ID `
  -AgentId 2e19724a-502b-40f7-b194-b6290ab36812 `
  -SpecPath fabric/operations-agent/operations_agent_v2_spec.json `
  -FailOnError
```

Dry-run the semantic model publisher without touching Fabric:

```powershell
python scripts/publish_v2_semantic_model.py --dry-run --workspace-id $env:FABRIC_WORKSPACE_ID
```

---

## v1 / v2 coexistence

| Aspect             | v1                                       | v2                                                       |
|--------------------|-------------------------------------------|-----------------------------------------------------------|
| Ontology item      | `on_part_shortages`                       | `on_part_shortages_business`                              |
| Semantic model item| `sm_part_shortages`                       | `sm_part_shortages_v2`                                    |
| Operations agent   | `opsAgent_part_shortages`                 | `OpsAgent_part_shortages_v2`                              |
| Spec file          | `operations_agent_spec.json`              | `operations_agent_v2_spec.json`                           |
| Lakehouse          | `lh_part_shortages_v2`                    | `lh_part_shortages_v2` (same, but uses the `bv.*` views) |
| Workflow           | `03-dataflow-deploy-fabric.yml`           | `10-dataflow-deploy-opsagent-v2.yml`                      |

Both agents can run side-by-side. Nothing in workflow 10 touches the v1
ontology, v1 semantic model, or v1 agent. Conversely, the v1 deploy
(`03-dataflow-deploy-fabric.yml` → `deploy-fabric-components.ps1`) does not
publish the v2 semantic model — that lives in workflow 10 only.

---

## Troubleshooting

| Symptom                                                                          | Likely cause                                                                                                | Fix                                                                                                                                            |
|----------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------|
| Agent UI: *"could not discover any entity types or properties"*                  | No data source bound, or only a non-introspectable source bound                                              | Add `on_part_shortages_business` + `sm_part_shortages_v2` as knowledge sources in the portal (manual step above).                                |
| Agent UI shows entities but not properties                                       | Ontology bound, semantic model not                                                                          | Add `sm_part_shortages_v2` as a second knowledge source.                                                                                       |
| Provisioning step fails with *"AgentId not found by displayName"*                | Agent renamed in the portal or deleted                                                                       | Either restore the original displayName, or pass the explicit `-AgentId` (the workflow already does this from `$OPS_AGENT_V2_ID`).             |
| `deploy_v2_views.py` fails with *"No supported ODBC driver"*                     | `msodbcsql18` not installed on the runner / local machine                                                    | The workflow installs it. Locally: `winget install Microsoft.ODBC.Driver.18.SQLServer` (Windows) or follow the workflow's apt steps (Linux). |
| `deploy_v2_views.py` fails on a source table that doesn't exist yet              | Demo data not loaded into the lakehouse for that schema                                                      | Run workflow **08 - Dataflow Demo Populate Lakehouse** first, OR re-run workflow 10 with `skip_views=true`.                                    |
| `publish_v2_semantic_model.py` fails with *"definition.pbism is missing"*        | `generate_v2_semantic_model.py` did not run, or its output was deleted                                       | Re-run `python scripts/generate_v2_semantic_model.py`. The workflow does this automatically.                                                  |
| Provisioner overwrites your portal-bound data source                             | Should not happen — the readback preserves it. If it does, the live agent had its binding removed in the UI | Re-add the binding in the portal; the provisioner's next run will preserve it again.                                                          |

---

## File index

* Spec (source of truth): [operations_agent_v2_spec.json](./operations_agent_v2_spec.json)
* Workflow: [.github/workflows/10-dataflow-deploy-opsagent-v2.yml](../../.github/workflows/10-dataflow-deploy-opsagent-v2.yml)
* Provisioner (shared with v1): [scripts/provision_operations_agent.ps1](../../scripts/provision_operations_agent.ps1)
* Semantic model generator: [scripts/generate_v2_semantic_model.py](../../scripts/generate_v2_semantic_model.py)
* Semantic model publisher: [scripts/publish_v2_semantic_model.py](../../scripts/publish_v2_semantic_model.py)
* Views deploy: [scripts/deploy_v2_views.py](../../scripts/deploy_v2_views.py)
* v2 ontology source tree: [fabric/ontology/v2-business/](../ontology/v2-business/)
* v2 semantic model artifacts: [fabric/semantic-model-v2/](../semantic-model-v2/)
* v1 spec (kept for reference, not deployed by workflow 10): [operations_agent_spec.json](./operations_agent_spec.json)
