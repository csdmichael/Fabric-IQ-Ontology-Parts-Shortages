# 01 — Customer Input Tables (schema-prefixed)

Provisions the 20 schema-prefixed Delta tables in the OneLake Lakehouse
that hold the customer's source data (ECC, SCM, MDM, ENG, Quality).
This step **defines the tables**; component 02 **loads the data** into
them.

## Prerequisites

- Fabric workspace and Lakehouse already exist (see `docs/deployment/README.md` → Tenant prerequisites).
- `deployments/config/deployment.target.json` populated with `workspaceId` + `lakehouseId`.
- Caller is a Fabric workspace `Contributor` or higher.
- `az login` already done in the current shell.

## Source folder

| Artifact | Path |
|---|---|
| Table catalog (20 entries, with schema + description) | [`fabric/config/onelake-table-descriptions.json`](../../fabric/config/onelake-table-descriptions.json) |
| Per-table column / type contract | [`fabric/config/customer-table-contract.json`](../../fabric/config/customer-table-contract.json) |
| Customer CSV headers used to infer columns | [`docs/customer-requirements/stellaris_synthetic/*.csv`](../../docs/customer-requirements/stellaris_synthetic) (NN_{schema}_{table}.csv) |

The 20 tables span 5 schemas:

| Schema | Tables (count) | Purpose |
|---|---|---|
| `ecc` | 11 | SAP ECC source rows (shortages, MARC, suppliers, BOM, PO header, valuation, reservations, MDKP, MDTB, VBAP, ZMMFORECAST) |
| `eng` | 2 | Engineering / IPLM (problem reports, part PRs) |
| `quality` | 1 | Quality NCI legacy report |
| `scm` | 1 | SCM PO report |
| `mdm` | 1 | Supplier master data |
| `ml` | 4 | (Created later by component 03 — not loaded from CSV) |

## Script + parameters

Tables are (re)created by:

```powershell
powershell -NoProfile -File fabric\deploy\reset-lakehouse-from-contract.ps1 `
  -TargetConfigPath  deployments\config\deployment.target.json `
  -RuntimeConfigPath fabric\config\runtime.config.json
```

Parameters:

| Parameter | Default | Notes |
|---|---|---|
| `-TargetConfigPath` | `deployments/config/deployment.target.json` | Supplies `workspaceId`, `lakehouseId`, `lakehouseName`. |
| `-RuntimeConfigPath` | `fabric/config/runtime.config.json` | Supplies the schema list and naming defaults. |
| `-WhatIf` | (off) | Dry-run — prints what it would create/drop, makes no REST calls. |

For tenants that prefer to skip the destructive reset and use the
demo-population script's create-if-missing path, you can go straight
to component 02 — `populate-demo-lakehouse-tables.ps1` will create any
missing table from its CSV on first load.

## Verification

Open the Lakehouse in the Fabric portal and confirm 20 schema-qualified
tables show up. CLI equivalent (any Fabric-aware tool):

```powershell
az rest --method get --resource https://api.fabric.microsoft.com `
  --uri "https://api.fabric.microsoft.com/v1/workspaces/<workspaceId>/lakehouses/<lakehouseId>/tables" `
  --query "data[].name" --output tsv | Sort-Object
```

You should see 20 entries with `{schema}.` prefixes. (Note: the 4
`ml.pred_*` entries appear only after component 03 has run.)

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `403 Forbidden` from Fabric API | Caller is not workspace Admin/Member/Contributor | Add the principal in Fabric portal → Workspace → Manage access. |
| Tables created without schema prefix | Lakehouse not configured for schema mode | Recreate the Lakehouse with **Schema preview** enabled, then re-run. |
| `lakehouseId` mismatch | Two Lakehouses with the same name exist | Set `lakehouseId` (GUID) explicitly in `deployments/config/deployment.target.json` instead of relying on the name. |
