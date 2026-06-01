"""Sidecar: create-if-not-exists for every OneLake Delta table the ML
pipeline writes (the "non-input" tables â€” outputs + optional config tables).

Run from PowerShell wrapper ``ensure_ml_output_tables.ps1`` or directly:

    python scripts/ensure_ml_output_tables.py \
        --workspace-id <ws> --lakehouse-id <lh> [--schema mlout] [--include-config]

Behaviour
---------
* Reads ``deployments/config/deployment.target.json`` by default for
  workspace/lakehouse identifiers (overridable via CLI args or env vars).
* For each target table, checks whether a Delta log exists at the OneLake
  ABFSS path. If yes -> skipped. If no -> writes an empty pyarrow.Table
  with the typed schema via ``deltalake.write_deltalake`` (the same primitive
  the ML pipeline uses for runtime writes â€” keeps the on-disk format
  identical).
* All operations are idempotent. Existing tables with data are NEVER
  touched.
* Customer-input tables (``zspm_shortages``, ``supplier``, ``marc``,
  ``mbew``, ``mdkp``, ``mdtb``, ``resb``, ``vbap``, ``ekko``,
  ``zmmforecast``, ``zpp_lpr_*``, ``zsupp_code_mstr``,
  ``rpt_purchase_orders``, ``rpt_nci_legacy``, ``zt_iplm_*``) are NEVER
  created by this script -- those must come from the customer.

Schema policy
-------------
* Default: ``--schema dbo`` matches the current flat-schema lakehouse layout
  (every OneLake Delta table lives directly under ``Tables/``).
* ``--schema mlout`` writes under ``Tables/mlout/`` -- only valid for
  schema-enabled lakehouses (``properties.lakehouseSchemaEnabled = True``).
  When schemas are enabled the SQL endpoint exposes tables as
  ``ml.<name>`` instead of ``dbo.<name>``.

Authentication
--------------
``DefaultAzureCredential`` -- works with ``az login`` locally, Managed
Identity in App Service / Fabric notebook runtimes, environment variables,
and the rest of the standard chain. The storage scope is
``https://storage.azure.com/.default``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
from azure.identity import DefaultAzureCredential


ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Target table schemas
#
# Derived directly from ``fabric/notebooks/ml_pipeline.py::build_prediction_frames``
# and ``fabric/notebooks/ml_config.py::record_{model_registry, training_outputs,
# efficiency, performance}``. The Delta column types match the pandas DataFrame
# columns the pipeline writes at runtime so an empty schema-only create still
# accepts subsequent ``write_deltalake(..., mode='append', schema_mode='merge')``
# writes without conversion errors.
# ---------------------------------------------------------------------------

ML_OUTPUT_SCHEMAS: dict[str, pa.Schema] = {
    # Predictions (write_to_onelake=True overwrite each run)
    "pred_shortage_risk": pa.schema([
        ("part_number",      pa.string()),
        ("plant",            pa.string()),
        ("supplier_id",      pa.string()),
        ("shortage_id",      pa.string()),
        ("risk_score",       pa.float64()),
        ("risk_band",        pa.string()),
        ("days_until_need",  pa.int64()),
        ("gap_qty",          pa.float64()),
        ("scored_at",        pa.string()),
        ("model_version_id", pa.string()),
    ]),
    "pred_action_recommendation": pa.schema([
        ("part_number",         pa.string()),
        ("plant",               pa.string()),
        ("shortage_id",         pa.string()),
        ("recommended_path",    pa.string()),
        ("expected_impact_usd", pa.float64()),
        ("rationale",           pa.string()),
        ("scored_at",           pa.string()),
        ("model_version_id",    pa.string()),
    ]),
    "pred_demand_forecast": pa.schema([
        ("part_number",            pa.string()),
        ("plant",                  pa.string()),
        ("forecast_week_starting", pa.string()),
        ("forecast_horizon_weeks", pa.int64()),
        ("forecast_qty",           pa.float64()),
        ("forecast_low",           pa.float64()),
        ("forecast_high",          pa.float64()),
        ("scored_at",              pa.string()),
        ("model_version_id",       pa.string()),
    ]),
    "pred_shortage_insights": pa.schema([
        ("part_number",           pa.string()),
        ("plant",                 pa.string()),
        ("shortage_id",           pa.string()),
        ("risk_score",            pa.float64()),
        ("supplier_health_score", pa.float64()),
        ("quality_risk_score",    pa.float64()),
        ("logistics_risk_score",  pa.float64()),
        ("recommended_path",      pa.string()),
        ("expected_impact_usd",   pa.float64()),
        ("scored_at",             pa.string()),
        ("model_version_id",      pa.string()),
    ]),
    # Model registry + per-run audit (append each run, partitioned by model_version_id)
    "ml_model_registry": pa.schema([
        ("model_version_id",   pa.string()),
        ("task",               pa.string()),
        ("model_id",           pa.string()),
        ("algorithm",          pa.string()),
        ("hyperparams_json",   pa.string()),
        ("ensemble_weight",    pa.float64()),
        ("artifact_path",      pa.string()),
        ("trained_at",         pa.timestamp("us")),
        ("trained_rows",       pa.int64()),
        ("config_version",     pa.string()),
        ("metrics_json",       pa.string()),
        ("status",             pa.string()),
        ("parent_version_id",  pa.string()),
        ("notes",              pa.string()),
    ]),
    "ml_feature_importance": pa.schema([
        ("model_version_id", pa.string()),
        ("task",             pa.string()),
        ("model_id",         pa.string()),
        ("feature_name",     pa.string()),
        ("importance_score", pa.float64()),
        ("rank",             pa.int64()),
        ("recorded_at",      pa.timestamp("us")),
    ]),
    "ml_coefficient_matrix": pa.schema([
        ("model_version_id",  pa.string()),
        ("task",              pa.string()),
        ("model_id",          pa.string()),
        ("feature_name",      pa.string()),
        ("target_class",      pa.string()),
        ("coefficient_value", pa.float64()),
        ("recorded_at",       pa.timestamp("us")),
    ]),
    "ml_selected_features": pa.schema([
        ("model_version_id", pa.string()),
        ("task",             pa.string()),
        ("feature_name",     pa.string()),
        ("retained",         pa.bool_()),
        ("reason",           pa.string()),
        ("recorded_at",      pa.timestamp("us")),
    ]),
    "ml_training_metrics": pa.schema([
        ("model_version_id", pa.string()),
        ("task",             pa.string()),
        ("model_id",         pa.string()),
        ("metric_name",      pa.string()),
        ("observed_value",   pa.float64()),
        ("target_value",     pa.float64()),
        ("split",            pa.string()),
        ("recorded_at",      pa.timestamp("us")),
    ]),
    "ml_efficiency": pa.schema([
        ("model_version_id", pa.string()),
        ("task",             pa.string()),
        ("evaluation_date",  pa.date32()),
        ("latency_p50_ms",   pa.float64()),
        ("latency_p95_ms",   pa.float64()),
        ("throughput_rps",   pa.float64()),
        ("prediction_count", pa.int64()),
        ("recorded_at",      pa.timestamp("us")),
    ]),
    "ml_performance": pa.schema([
        ("model_version_id", pa.string()),
        ("task",             pa.string()),
        ("evaluation_date",  pa.date32()),
        ("metric_name",      pa.string()),
        ("value",            pa.float64()),
        ("sample_size",      pa.int64()),
        ("recorded_at",      pa.timestamp("us")),
    ]),
}

# Optional: ML config tables. Live in Cosmos (mlconfig container) at runtime,
# but customers occasionally want a Lakehouse mirror for ad-hoc SQL inspection.
ML_CONFIG_SCHEMAS: dict[str, pa.Schema] = {
    "ml_config_model_selection": pa.schema([
        ("config_version",    pa.string()),
        ("task",              pa.string()),
        ("model_id",          pa.string()),
        ("algorithm",         pa.string()),
        ("hyperparams_json",  pa.string()),
        ("ensemble_weight",   pa.float64()),
        ("is_active",         pa.bool_()),
    ]),
    "ml_config_feature_engineering": pa.schema([
        ("config_version",    pa.string()),
        ("task",              pa.string()),
        ("feature_name",      pa.string()),
        ("include_in_model",  pa.bool_()),
        ("fill_default",      pa.float64()),
        ("is_active",         pa.bool_()),
    ]),
    "ml_config_action_paths": pa.schema([
        ("config_version",       pa.string()),
        ("severity",             pa.string()),
        ("path_code",            pa.string()),
        ("path_label",           pa.string()),
        ("expected_impact_usd",  pa.float64()),
        ("is_active",            pa.bool_()),
    ]),
    "ml_config_training_params": pa.schema([
        ("config_version",     pa.string()),
        ("task",               pa.string()),
        ("target_column",      pa.string()),
        ("test_size",          pa.float64()),
        ("random_state",       pa.int64()),
        ("stratify",           pa.bool_()),
        ("cv_folds",           pa.int64()),
        ("cv_metric",          pa.string()),
        ("leak_features_csv",  pa.string()),
        ("is_active",          pa.bool_()),
    ]),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_deployment_target() -> dict[str, Any]:
    """Read deployments/config/deployment.target.json so callers don't have
    to repeat workspace/lakehouse args on every invocation."""
    path = ROOT / "deployments" / "config" / "deployment.target.json"
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def _abfss_uri(workspace_id: str, lakehouse_ref: str, schema: str,
               table: str) -> str:
    """Build the abfss URI for a Delta table under the Lakehouse's Tables root.

    * Flat lakehouse (schema='dbo'): ``Tables/<table>``.
    * Schema-enabled (schema='mlout'/'mlcfg'/...): ``Tables/<schema>/<table>``.
    """
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    suffix = f"Tables/{table}" if schema == "dbo" else f"Tables/{schema}/{table}"
    return f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/{item}/{suffix}"


def _storage_options(token: str | None = None) -> dict[str, str]:
    """Bearer-token storage options for the ``deltalake`` Rust client.

    Re-uses a cached AAD token when supplied; otherwise asks
    DefaultAzureCredential for a fresh one.
    """
    if token is None:
        cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
        token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def _table_exists(uri: str, storage_options: dict[str, str]) -> bool:
    """Return True iff a Delta log already exists at the URI."""
    from deltalake import DeltaTable
    try:
        DeltaTable(uri, storage_options=storage_options)
        return True
    except Exception:
        return False


def _create_empty_table(uri: str, schema: pa.Schema,
                        storage_options: dict[str, str]) -> None:
    """Write a 0-row Delta table at ``uri`` with the given schema.

    Uses ``mode='error'`` so a concurrent create (race) fails loudly rather
    than silently overwriting an existing table.
    """
    from deltalake import write_deltalake
    empty = pa.Table.from_pylist([], schema=schema)
    write_deltalake(
        table_or_uri=uri,
        data=empty,
        mode="error",
        storage_options=storage_options,
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workspace-id", default=os.environ.get("FABRIC_WORKSPACE_ID"),
                   help="Fabric workspace GUID (defaults to deployment.target.json)")
    p.add_argument("--lakehouse-id", default=os.environ.get("FABRIC_LAKEHOUSE_ID"),
                   help="Lakehouse GUID (defaults to deployment.target.json)")
    p.add_argument("--lakehouse-name", default=os.environ.get("FABRIC_LAKEHOUSE_NAME"),
                   help="Lakehouse friendly name (used when GUID missing)")
    p.add_argument("--schema", default="ml",
                   help="OneLake schema for the created tables (default: ml). "
                        "Use 'dbo' for legacy flat (non-schema-enabled) lakehouses.")
    p.add_argument("--config-schema", default="ml",
                   help="Schema for ml_config_* tables when --include-config is set "
                        "(default: ml; overridden to 'dbo' on flat lakehouses).")
    p.add_argument("--include-config", action="store_true",
                   help="Also create the 4 ml_config_* tables. Skip if config "
                        "lives in Cosmos only (the default).")
    p.add_argument("--dry-run", action="store_true",
                   help="Only print which tables would be created; do not write.")
    args = p.parse_args(argv)

    # Resolve workspace + lakehouse
    target = _read_deployment_target()
    workspace_id = args.workspace_id or str(target.get("workspaceId", "")).strip()
    items = target.get("fabricItems") or {}
    lakehouse_id = args.lakehouse_id or str(items.get("lakehouseId", "")).strip()
    lakehouse_name = args.lakehouse_name or str(items.get("lakehouse", "")).strip()
    lakehouse_ref = lakehouse_id or lakehouse_name
    if not workspace_id or not lakehouse_ref:
        print("ERROR: workspace-id and lakehouse-id/name are required "
              "(pass via --workspace-id / --lakehouse-id or seed "
              "deployments/config/deployment.target.json)", file=sys.stderr)
        return 2

    out_schema = args.schema.strip().lower() or "dbo"
    cfg_schema = (args.config_schema if out_schema != "dbo" else "dbo").strip().lower()

    # Build the dispatch list
    tables: list[tuple[str, str, pa.Schema]] = []
    for name, sch in ML_OUTPUT_SCHEMAS.items():
        tables.append((out_schema, name, sch))
    if args.include_config:
        for name, sch in ML_CONFIG_SCHEMAS.items():
            tables.append((cfg_schema, name, sch))

    print(f"[ensure] workspace_id={workspace_id}")
    print(f"[ensure] lakehouse_ref={lakehouse_ref}")
    print(f"[ensure] output schema='{out_schema}' "
          f"(config schema='{cfg_schema}', include_config={args.include_config})")
    print(f"[ensure] targets: {len(tables)} table(s)")
    if args.dry_run:
        for schema, name, _ in tables:
            print(f"  [dry-run] would ensure {schema}.{name}")
        return 0

    # Acquire one token + reuse for every Delta op
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    try:
        token = cred.get_token("https://storage.azure.com/.default").token
    except Exception as exc:
        print(f"ERROR: AAD token acquisition failed: {exc}", file=sys.stderr)
        return 3
    storage_options = _storage_options(token)

    created = 0
    skipped = 0
    failed = 0
    for schema, name, pa_schema in tables:
        uri = _abfss_uri(workspace_id, lakehouse_ref, schema, name)
        try:
            if _table_exists(uri, storage_options):
                print(f"  [skip   ] {schema}.{name:<32s} (exists)")
                skipped += 1
                continue
            _create_empty_table(uri, pa_schema, storage_options)
            print(f"  [created] {schema}.{name:<32s} cols={len(pa_schema)}")
            created += 1
        except Exception as exc:
            print(f"  [FAILED ] {schema}.{name:<32s} {exc}")
            failed += 1

    print()
    print(f"[ensure] created={created}  skipped={skipped}  failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
