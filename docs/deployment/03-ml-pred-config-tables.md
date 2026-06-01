# 03 — Fabric ML `pred_*` + `mlcfg_*` Tables (separate PS script)

Provisions the **ML output / config tables** in the Lakehouse Delta
schema as a standalone step — independent from notebook deployment so
you can rebuild the empty tables without retraining anything.

Tables created:

| Schema | Table | Purpose |
|---|---|---|
| `ml` | `pred_shortage_risk` | Risk-classifier scoring output (per part × plant × period) |
| `ml` | `pred_action_recommendation` | Action-recommender ranked paths |
| `ml` | `pred_demand_forecast` | Demand-forecast point + interval forecast |
| `ml` | `pred_shortage_insights` | Joined ML insight surface (rebuilt by notebook 06) |
| `ml` | `ml_model_registry`, `ml_training_metrics`, `ml_feature_importance`, `ml_coefficient_matrix`, `ml_selected_features`, `ml_performance`, `ml_efficiency` | Versioned model registry + metrics + per-version artifacts |
| `mlcfg` | `ml_config_model_selection`, `ml_config_feature_engineering`, `ml_config_action_paths`, `ml_config_training_params` | Customer-editable ML config (no-code) |

## Prerequisites

- Components 01 + 02 complete (so the Lakehouse exists with input data).
- `pip` available to the caller (script will `pip install` the small deps it needs unless `-SkipInstall`).
- `az login` already done; caller has Fabric Workspace `Contributor`.

## Source folder

| Artifact | Path |
|---|---|
| PowerShell launcher | [`scripts/ensure_ml_output_tables.ps1`](../../scripts/ensure_ml_output_tables.ps1) |
| Python implementation | [`scripts/ensure_ml_output_tables.py`](../../scripts/ensure_ml_output_tables.py) |
| `mlcfg.*` seed payload (used when `-IncludeConfig`) | [`scripts/seed_mlcfg_delta_tables.py`](../../scripts/seed_mlcfg_delta_tables.py) |
| Target config | [`deployments/config/deployment.target.json`](../../deployments/config/deployment.target.json) |

## Script + parameters

```powershell
powershell -NoProfile -File scripts\ensure_ml_output_tables.ps1 `
  -WorkspaceId    <fabric-workspace-guid> `
  -LakehouseId    <lakehouse-guid> `
  -LakehouseName  lh_part_shortages_v2 `
  -Schema         ml `
  -ConfigSchema   mlcfg `
  -IncludeConfig
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-WorkspaceId` | from `deployment.target.json` if omitted | Fabric workspace GUID. |
| `-LakehouseId` | from `deployment.target.json` | Lakehouse GUID. |
| `-LakehouseName` | from `deployment.target.json` | Lakehouse display name. |
| `-Schema` | `ml` | Schema for the 4 `pred_*` + 7 `ml_*` registry tables. |
| `-ConfigSchema` | `mlcfg` | Schema for the 4 `ml_config_*` tables. Only used with `-IncludeConfig`. |
| `-IncludeConfig` | (off) | Also seed the 4 `mlcfg.ml_config_*` tables (calls `seed_mlcfg_delta_tables.py`). Use the first time and any time the config contract changes. |
| `-DryRun` | (off) | Print the plan, make no Fabric writes. |
| `-SkipInstall` | (off) | Skip the `pip install` step (use when running in a pre-baked environment). |

## Verification

```powershell
# Lakehouse tables endpoint — expect 4 ml.pred_*, 7 ml.ml_*, 4 mlcfg.ml_config_*
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/lakehouses/<lakehouseId>/tables" `
  --query "data[?starts_with(name, 'ml.') || starts_with(name, 'mlcfg.')].name" --output tsv | Sort-Object
```

You should see 15 entries (11 in `ml.*`, 4 in `mlcfg.*`) when
`-IncludeConfig` was used.

Quick sanity over the config tables (any SQL endpoint against the
Lakehouse):

```sql
SELECT COUNT(*) FROM mlcfg.ml_config_action_paths;            -- 4 paths (A,B,C,D)
SELECT COUNT(*) FROM mlcfg.ml_config_model_selection;         -- one row per task
```

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `Empty/null path` errors during seeding | `mlcfg.ml_config_action_paths` written without `path_label` column | Re-run with `-IncludeConfig` — the current seeder writes `path_label` (notebooks 02 + 05 expect it). |
| Tables exist but are empty after re-run | Script preserves existing rows by design; only creates schema if missing | Drop the table in the Fabric portal, then re-run — or use the dedicated notebook to repopulate. |
| `pip install` fails behind a corporate proxy | No outbound PyPI | Pre-stage wheels and pass `-SkipInstall`. |
| `409 Conflict` from Fabric on schema create | Schema already exists with different casing | Use the existing schema name verbatim in `-Schema` / `-ConfigSchema`. |
