# Fabric IQ — Deployment Runbooks

This folder is the single entry point for deploying Fabric IQ into a new
tenant (developer sandbox, customer staging, customer production).

Each component below has its own short, focused runbook (1–2 pages):
**source folder**, **PowerShell / Python script to run**, **parameters to
update**, **verification**, and **common errors**. Run them in order for
a clean tenant; re-run any individual one when patching.

> Replaces the previous monolithic `docs/DEPLOYMENT_GUIDE.md`. The legacy
> guide is preserved at [`legacy-monolithic-guide.md`](legacy-monolithic-guide.md)
> for the deeper-detail sections (manual Kudu fallback, full network
> topology, troubleshooting matrix).

## Single source of truth: [deployments/config/azure.config.json](../../deployments/config/azure.config.json)

Every PowerShell script in this repo loads `deployments/config/azure.config.json`
on startup and reads tenant-specific values from it (subscription, RG,
Fabric workspace, Cosmos, app names, Foundry endpoint). For a new tenant,
copy [`azure.config.template.json`](../../deployments/config/azure.config.template.json)
to `azure.config.json` and fill the `<PLACEHOLDER>` values **once** —
nothing else needs to change.

## Components, in deploy order

| # | Component | Runbook | Owns |
|---|---|---|---|
| 1 | Customer input tables (schema-prefixed) | [01-customer-input-tables.md](01-customer-input-tables.md) | The 20 `{schema}.{table}` Delta tables in the Lakehouse, sourced from the contract |
| 2 | Load customer CSVs into the 20 OneLake input tables | [02-load-customer-csvs.md](02-load-customer-csvs.md) | Upload + Load-Table for every CSV under `docs/customer-requirements/...` |
| 3 | Fabric ML pred + config tables (separate PS script) | [03-ml-pred-config-tables.md](03-ml-pred-config-tables.md) | The 4 `ml.pred_*` outputs, 7 `ml.*` registry tables, and 4 `mlcfg.*` config tables |
| 4 | ML models (6 notebooks; multi-select by task) | [04-ml-models-notebooks.md](04-ml-models-notebooks.md) | Publish + run the 6 design/prediction notebooks for any subset of {forecast, classification, recommender} |
| 5 | Fabric Data Agent | [05-data-agent.md](05-data-agent.md) | The Microsoft Fabric data agent + its Foundry connection used by every persistent agent |
| 6 | Semantic model | [06-semantic-model.md](06-semantic-model.md) | The Direct Lake `fabric_iq_semantic_model` artifact |
| 7 | Power BI reports + dashboards | [07-powerbi-reports-dashboards.md](07-powerbi-reports-dashboards.md) | The 2 `.pbir` reports and the 2 `.json` dashboards |
| 8 | Foundry agents | [08-foundry-agents.md](08-foundry-agents.md) | The 3 persistent Foundry agents, each wired to the Fabric data agent tool |
| 9 | API app (FastAPI) | [09-api-app.md](09-api-app.md) | `api/` → `fabriciq-shortages-api-b3` (or your override) |
| 10 | UI app (Angular + Ionic + Express host) | [10-ui-app.md](10-ui-app.md) | `src/` → `fabriciq-shortages-ui-b3` (or your override) |
| 11 | Operations Agent (Fabric Real-Time Intelligence) | [11-operations-agent.md](11-operations-agent.md) | The always-on `on_part_shortages` agent that monitors the ML pred tables every 5 min and pushes Approve / Decline cards to Teams |

## Tenant prerequisites (manual, one-time)

Before any of the runbooks above will succeed, the following must exist
and be reachable by the principal you run scripts as:

1. **Azure Resource Group** for the workload (per `azure.config.json → resourceGroup`).
2. **Microsoft Fabric capacity** (F2 is the validated minimum) assigned to the workspace.
3. **Azure AI Foundry** account + project + at least one model deployment
   (validated with `gpt-4.1`); endpoint goes into `azure.config.json → foundry.projectEndpoint`.
4. **Fabric workspace** assigned to the capacity; `workspaceId` goes into
   `deployments/config/deployment.target.json`.
5. **Lakehouse** in that workspace (`lh_part_shortages_v2` by default);
   `lakehouseId` goes into `deployments/config/deployment.target.json`.

The deeper infra (VNet, private endpoints, Cosmos, App Service plan,
managed identities, Entra app regs, RBAC) is created by
[`scripts/deploy/01_provision_infra.ps1`](../../scripts/deploy/01_provision_infra.ps1)
and [`scripts/deploy/02_bootstrap_identity.ps1`](../../scripts/deploy/02_bootstrap_identity.ps1).
Run those once **before** components 9 and 10. See
[legacy-monolithic-guide.md](legacy-monolithic-guide.md) §1–§3 for the
full 5-script pipeline.

## How to read each runbook

Every component file uses the same 5-section layout:

1. **Prerequisites** — what must already exist in the tenant.
2. **Source folder** — where the code / artifacts live in this repo.
3. **Script + parameters** — exact command, plus which `azure.config.json`
   keys feed it.
4. **Verification** — the one or two commands that prove it worked.
5. **Common errors** — known failures + fixes.

If a runbook is longer than 2 pages, that is a bug — file an issue.
