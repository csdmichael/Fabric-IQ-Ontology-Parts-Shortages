# 04 — ML Models (6 notebooks; multi-select by task)

Publishes the 6 Fabric Spark notebooks (3 design + 3 prediction) and
optionally runs the execution DAG. Multi-select by ML task so you can
patch just one model without retraining the others.

Tasks ↔ notebook pairs:

| Task (`-Tasks` value) | Design notebook | Prediction notebook |
|---|---|---|
| `classification` | `01_ml_design_risk_classifier` | `04_ml_prediction_risk_classifier` |
| `recommender` | `02_ml_design_action_recommender` | `05_ml_prediction_action_recommender` |
| `forecast` | `03_ml_design_demand_forecast` | `06_ml_prediction_demand_forecast` |

The execution DAG is fixed (independent of which tasks you publish):

- **Phase 1 (parallel):** all selected `0[1-3]_ml_design_*` notebooks.
- **Phase 2 (parallel):** all selected `0[4-5]_ml_prediction_*` notebooks.
- **Phase 3 (last):** `06_ml_prediction_demand_forecast` if selected
  — it rebuilds `ml.pred_shortage_insights` after both 04 and 05 land
  their slices.

## Prerequisites

- Components 01 + 02 + 03 complete (so input + ml/mlcfg schemas exist).
- `az login` already done; principal holds Fabric Workspace `Contributor`.
- Python 3.10+ on PATH (the wrapper resolves `python` or `py`).

## Source folder

| Artifact | Path |
|---|---|
| The 6 notebooks (`.fabric.py`) | [`fabric/notebooks/`](../../fabric/notebooks/) |
| Wrapper PowerShell deploy script | [`scripts/deploy_ml_notebooks.ps1`](../../scripts/deploy_ml_notebooks.ps1) |
| Underlying Python publisher (used by the wrapper) | [`scripts/publish_fabric_notebooks.py`](../../scripts/publish_fabric_notebooks.py) |
| Underlying DAG runner (used by the wrapper) | [`scripts/run_ml_notebooks_pipeline.py`](../../scripts/run_ml_notebooks_pipeline.py) |
| Target config | [`deployments/config/deployment.target.json`](../../deployments/config/deployment.target.json) |

## Script + parameters

```powershell
# Deploy all 6 notebooks, do NOT run after deploy.
powershell -NoProfile -File scripts\deploy_ml_notebooks.ps1

# Deploy only the forecast pair (03 + 06); skip legacy cleanup.
powershell -NoProfile -File scripts\deploy_ml_notebooks.ps1 -Tasks forecast

# Multi-select: classification + recommender, then run the DAG
# (which will execute 01+02 in parallel, then 04+05 in parallel; skips 03/06).
powershell -NoProfile -File scripts\deploy_ml_notebooks.ps1 `
  -Tasks classification,recommender `
  -RunAfterDeploy

# Full deploy + full DAG run with a 2-hour per-notebook budget.
powershell -NoProfile -File scripts\deploy_ml_notebooks.ps1 `
  -RunAfterDeploy -WaitMinutes 120
```

Parameters (`scripts/deploy_ml_notebooks.ps1`):

| Parameter | Default | Notes |
|---|---|---|
| `-Tasks` | (none — publishes all 6) | Validated set: `classification`, `recommender`, `forecast`. Comma-separated and/or repeated. When supplied, the publisher skips legacy-notebook cleanup. |
| `-RunAfterDeploy` | (off) | After publish, also invoke `run_ml_notebooks_pipeline.py`. The DAG auto-skips notebooks for tasks you didn't select. |
| `-WaitMinutes` | `90` | Per-notebook wait budget passed to the DAG runner. |
| `-PollSeconds` | `30` | Fabric job-status poll interval. |
| `-WorkspaceId`, `-LakehouseId`, `-LakehouseName` | from `deployment.target.json` | Optional overrides. |
| `-DryRun` | (off) | Pass-through to the publisher — re-injects the lakehouse header on disk only; no Fabric REST calls. |

## Verification

```powershell
# 1) Notebooks listed in the workspace (expect 6 of them after publish).
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/notebooks" `
  --query "value[].displayName" --output tsv | Sort-Object

# 2) After -RunAfterDeploy, pred tables should have today's rows.
SELECT MAX(scored_at) FROM ml.pred_shortage_risk;
SELECT MAX(scored_at) FROM ml.pred_action_recommendation;
SELECT MAX(scored_at) FROM ml.pred_demand_forecast;
SELECT MAX(scored_at) FROM ml.pred_shortage_insights;
```

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `[publish-nb] unknown --tasks values: [...]` | Misspelt task value | Choose from `classification`, `recommender`, `forecast`. |
| Notebook stuck `NotStarted` for >5 min on F2 capacity | F2 only allows 1 concurrent Spark session — DAG queues | Either wait, or scale to F4 temporarily. The DAG already serialises within each phase to respect F2. |
| `KeyError: 'path_label'` in notebook 02 or 05 | `mlcfg.ml_config_action_paths` written without `path_label` column | Re-run component 03 with `-IncludeConfig` to reseed; verified fix in current `seed_mlcfg_delta_tables.py`. |
| All 6 published but pred tables empty | DAG was not run | Re-run wrapper with `-RunAfterDeploy`, or invoke `python scripts/run_ml_notebooks_pipeline.py` directly. |
| 06 fails fast on missing rows | 04 or 05 has not yet landed its slice of `ml.pred_*` | The wrapper preserves the Phase A → B → C ordering; if running notebooks individually, make sure 04 + 05 complete before invoking 06. |
