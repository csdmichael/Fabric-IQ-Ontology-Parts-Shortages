# 06 — Semantic Model

Deploys the Direct Lake `fabric_iq_semantic_model` artifact that backs
both Power BI reports and the SPM feedback visuals. The model is
version-controlled as TMDL/BIM in this repo and pushed via the Fabric
items API.

## Prerequisites

- Lakehouse populated (components 01 + 02) — the semantic model uses
  Direct Lake against `lh_part_shortages_v2`.
- (Recommended) ML pred + config tables present (component 03) so the
  ML-related measures resolve.
- Fabric Workspace `Member` or higher.

## Source folder

| Artifact | Path |
|---|---|
| Power BI semantic model definition (TMDL bundle) | [`fabric/semantic-model/definition.pbism`](../../fabric/semantic-model/definition.pbism) |
| Tabular model script (TMSL/BIM) | [`fabric/semantic-model/model.bim`](../../fabric/semantic-model/model.bim) |
| Generator + uploader source | [`fabric/semantic-model/fabric_iq_semantic_model.json`](../../fabric/semantic-model/fabric_iq_semantic_model.json) |
| Deploy script (publishes semantic model + reports + dashboards) | [`fabric/deploy/deploy-fabric-components.ps1`](../../fabric/deploy/deploy-fabric-components.ps1) |
| Standalone verification script | [`scripts/verify_semantic_model.ps1`](../../scripts/verify_semantic_model.ps1) |
| Generator (regenerates `model.bim` from contract — only when adding columns) | [`scripts/generate_directlake_model.py`](../../scripts/generate_directlake_model.py) |

## Script + parameters

```powershell
# Push semantic model + reports + dashboards in one pass.
powershell -NoProfile -File fabric\deploy\deploy-fabric-components.ps1 `
  -TargetConfigPath  deployments\config\deployment.target.json `
  -RuntimeConfigPath fabric\config\runtime.config.json
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-TargetConfigPath` | `deployments/config/deployment.target.json` | Provides `workspaceId`. |
| `-RuntimeConfigPath` | `fabric/config/runtime.config.json` | Provides workspace + capacity naming defaults. |
| `-WhatIf` | (off) | Dry-run; prints planned create/update calls. |

Component 07 (Power BI reports + dashboards) is deployed by the **same**
script. Run it once; this runbook focuses on the semantic-model slice.

If you regenerated `model.bim` from a new contract version, push it
first with the dedicated TMSL deploy step inside the script — it will
overwrite the existing dataset's metadata and trigger a Direct Lake
refresh.

## Verification

```powershell
# 1) Quick assertion script — checks dataset exists + Direct Lake binding + measures resolve.
powershell -NoProfile -File scripts\verify_semantic_model.ps1 `
  -WorkspaceId   <workspaceId> `
  -DatasetName   fabric_iq_semantic_model
```

```powershell
# 2) Manual: dataset listed by Fabric.
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/semanticModels" `
  --query "value[].displayName" --output tsv | Sort-Object
```

You should see `fabric_iq_semantic_model` in the output.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `BadRequest — Direct Lake source table not found` | Lakehouse table referenced by the model is missing | Re-run components 01 + 02 to (re)create the underlying tables; then re-run this script. |
| Measures return blank | ML pred tables empty | Run component 04 with `-RunAfterDeploy` to populate `ml.pred_*`. |
| `409 Conflict` on update | Existing dataset is locked by an open Power BI Desktop session | Close any open Power BI Desktop connected to the workspace; retry. |
| Direct Lake falls back to DirectQuery silently | Lakehouse SQL endpoint not refreshed after schema change | Force-refresh from the Fabric portal (Lakehouse → SQL analytics endpoint → Refresh), then re-run. |
