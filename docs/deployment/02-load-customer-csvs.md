# 02 — Load Customer CSVs into the 20 OneLake Input Tables

Uploads each of the 20 customer CSVs into the Lakehouse `Files/` area
and calls the Lakehouse **Load Table** API so each CSV materialises as
`{schema}.{table}` Delta.

## Prerequisites

- Component 01 (or a Lakehouse that already has the 20 schema-prefixed
  tables, or that allows create-on-load) is complete.
- 20 CSVs present locally in the configured input directory (see below)
  — file names must follow `NN_{schema}_{table_with_underscores}.csv`
  (e.g. `01_ecc_zspm_shortages.csv` → schema=`ecc`, table=`zspm_shortages`).
- `az login` already done; caller has Fabric Workspace `Contributor`
  on the workspace pointed to by `deployment.target.json`.

## Source folder

| Artifact | Path |
|---|---|
| Default customer CSV directory (the 20 files shipped with the repo) | [`docs/customer-requirements/stellaris_synthetic/`](../../docs/customer-requirements/stellaris_synthetic) |
| Load script | [`fabric/deploy/populate-demo-lakehouse-tables.ps1`](../../fabric/deploy/populate-demo-lakehouse-tables.ps1) |
| Target config (workspace + lakehouse) | [`deployments/config/deployment.target.json`](../../deployments/config/deployment.target.json) |
| Runtime config (file-naming convention, schema list) | [`fabric/config/runtime.config.json`](../../fabric/config/runtime.config.json) |

For a new customer, replace the CSVs at the path you pass to
`-CustomerCsvDirectory` (or replace the shipped synthetic ones in
`docs/customer-requirements/stellaris_synthetic/`). The 20 file names
**must** match the pattern above so the script can derive
`{schema}.{table}` from the file name.

## Script + parameters

```powershell
powershell -NoProfile -File fabric\deploy\populate-demo-lakehouse-tables.ps1 `
  -TargetConfigPath       deployments\config\deployment.target.json `
  -RuntimeConfigPath      fabric\config\runtime.config.json `
  -CustomerCsvDirectory   docs\customer-requirements\stellaris_synthetic `
  -ExpectedCsvCount       20
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-TargetConfigPath` | `deployments/config/deployment.target.json` | `workspaceId`, `lakehouseId`, `lakehouseName`. |
| `-RuntimeConfigPath` | `fabric/config/runtime.config.json` | Runtime overrides. |
| `-CustomerCsvDirectory` | `docs/customer-requirements/stellaris_synthetic` | Folder holding the 20 `NN_{schema}_{table}.csv` files. **Override for real customer data.** |
| `-ExpectedCsvCount` | `20` | Fails fast if a different count is found — protects against partial uploads. |
| `-WhatIf` | (off) | Prints planned uploads + Load-Table calls without executing. |

The script performs two operations per file:

1. Upload to OneLake at `Files/deployment/output/objects/{schema}.{table}.csv`.
2. POST to the Fabric Lakehouse **Load Table** API to materialise
   `{schema}.{table}` from that CSV (CSV inferred schema; subsequent
   loads `mode=overwrite`).

## Verification

```powershell
# 1) Files area — 20 CSV objects under deployment/output/objects/
az rest --method get --resource https://storage.azure.com `
  --uri "https://onelake.dfs.fabric.microsoft.com/<workspaceName>/<lakehouseName>.Lakehouse/Files/deployment/output/objects?recursive=false&resource=filesystem"

# 2) Table row counts (any Spark/SQL endpoint against the lakehouse SQL endpoint)
SELECT table_name, row_count FROM (
  SELECT 'ecc.zspm_shortages' AS table_name, COUNT(*) AS row_count FROM ecc.zspm_shortages
  UNION ALL SELECT 'mdm.supplier', COUNT(*) FROM mdm.supplier
  -- … one row per expected table
)
```

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `Expected 20 CSV files but found N` | Wrong directory or a file is missing | Pass `-CustomerCsvDirectory` explicitly; verify all 20 files exist and follow `NN_{schema}_{table}.csv`. |
| `400 InvalidInput` from Load Table | Header row missing or schema cannot be inferred | Open the CSV — first row must be column names; no trailing empty rows. |
| Table created with no rows | CSV uploaded but Load Table called against the wrong file path | The script uses `Files/deployment/output/objects/{schema}.{table}.csv`. Don't change that location without updating the script. |
| `401 Unauthorized` | Stale `az` token | `az login --tenant <tid>` again; the script uses `DefaultAzureCredential`. |
