# 07 — Power BI Reports + Dashboards

Deploys the 2 `.pbir` reports and 2 `.json` dashboards into the Fabric
workspace. The reports bind by name to the semantic model from
component 06.

## Prerequisites

- Component 06 (semantic model) deployed — the reports embed dataset
  references and will fail to render if the model is missing.
- Fabric Workspace `Member` or higher.

## Source folder

| Artifact | Path |
|---|---|
| Reports (PBIR format, version-controlled) | [`fabric/reports/shortages-executive-report/`](../../fabric/reports/) and [`fabric/reports/spm-feedback-and-resolution-report/`](../../fabric/reports/) |
| Report-level README + version manifest | [`fabric/reports/README.md`](../../fabric/reports/README.md), [`fabric/reports/version.json`](../../fabric/reports/version.json) |
| Dashboards (per-page JSON contracts) | [`fabric/dashboards/shortages-executive-dashboard.json`](../../fabric/dashboards/shortages-executive-dashboard.json) and [`fabric/dashboards/spm-feedback-and-resolution-dashboard.json`](../../fabric/dashboards/spm-feedback-and-resolution-dashboard.json) |
| Combined deploy script (semantic model + reports + dashboards) | [`fabric/deploy/deploy-fabric-components.ps1`](../../fabric/deploy/deploy-fabric-components.ps1) |
| Report-only push (`.pbir` → workspace) | [`scripts/push_report_definition.ps1`](../../scripts/push_report_definition.ps1) |
| Report query verification | [`scripts/verify_report_queries.ps1`](../../scripts/verify_report_queries.ps1) |

## Script + parameters

### Full deploy (reports + dashboards together with semantic model)

```powershell
powershell -NoProfile -File fabric\deploy\deploy-fabric-components.ps1 `
  -TargetConfigPath  deployments\config\deployment.target.json `
  -RuntimeConfigPath fabric\config\runtime.config.json
```

### Patch a single report

```powershell
powershell -NoProfile -File scripts\push_report_definition.ps1 `
  -WorkspaceId  <workspaceId> `
  -ReportPath   fabric\reports\shortages-executive-report `
  -ReportName   "Shortages Executive Report"
```

Parameters (`push_report_definition.ps1`):

| Parameter | Default | Notes |
|---|---|---|
| `-WorkspaceId` | (required) | Fabric workspace GUID. |
| `-ReportPath` | (required) | Path to a `.pbir` folder under `fabric/reports/`. |
| `-ReportName` | (required) | Display name to create/update. |
| `-WhatIf` | (off) | Print planned import call. |

## Verification

```powershell
# 1) Run all baked-in DAX queries against the live workspace; exit 0 on full pass.
powershell -NoProfile -File scripts\verify_report_queries.ps1 `
  -WorkspaceId   <workspaceId> `
  -DatasetName   fabric_iq_semantic_model

# 2) Reports + dashboards listed by Fabric.
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/reports" `
  --query "value[].displayName" --output tsv
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/dashboards" `
  --query "value[].displayName" --output tsv
```

You should see 2 reports and 2 dashboards.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| Report opens but visuals show `Unable to load model` | Semantic model name mismatch | Make sure the dataset is exactly `fabric_iq_semantic_model`; rename in the workspace if needed. |
| `400 InvalidContract` on dashboard import | Dashboard JSON references a missing measure | Run `verify_report_queries.ps1` first — it identifies the broken DAX before the dashboard reaches the workspace. |
| Report cards show `(Blank)` | Underlying `ml.pred_*` tables empty | Run component 04 with `-RunAfterDeploy`. |
| `.pbir` import succeeds but visuals are stale | Browser cache | Hard-refresh; or unpublish + republish from the script. |
