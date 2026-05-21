"""Seed the customer-editable mlcfg.* OneLake tables with default config.

Idempotent: only writes if the target table is empty (or --force is passed).
The defaults mirror the values previously hardcoded in
``fabric/notebooks/ml_pipeline.py``, so the first post-refactor pipeline run
behaves identically to the pre-refactor pipeline.

The customer (data scientist / ops admin) can subsequently edit these rows
via the Admin UI (or directly via SQL) to retune the pipeline without a
code change.

Usage:
    python scripts/seed_ml_config_tables.py            # write only if empty
    python scripts/seed_ml_config_tables.py --force    # overwrite

Reads OneLake coordinates from deployments/config/deployment.target.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "api"))

from onelake_sql import OneLakeUnavailable, _load_deployment_target, get_client  # noqa: E402


CONFIG_VERSION = "v1"
NOW = datetime.now(UTC).replace(tzinfo=None)


# --- Defaults extracted from fabric/notebooks/ml_pipeline.py (pre-refactor) ---

DEFAULT_MODEL_SELECTION: list[dict[str, Any]] = [
    {
        "task": "risk_classifier",
        "model_id": "rf_primary",
        "algorithm": "RandomForestClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 200, "max_depth": 10, "class_weight": "balanced", "n_jobs": -1,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
        "notes": "Pre-refactor default. Single-model ensemble.",
    },
    {
        "task": "action_recommender",
        "model_id": "rf_primary",
        "algorithm": "RandomForestClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 200, "max_depth": 8, "class_weight": "balanced", "n_jobs": -1,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
        "notes": "Pre-refactor default. Single-model ensemble.",
    },
    {
        "task": "demand_forecast",
        "model_id": "gb_primary",
        "algorithm": "GradientBoostingRegressor",
        "hyperparams_json": json.dumps({
            "n_estimators": 300, "max_depth": 4, "learning_rate": 0.05,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
        "notes": "Pre-refactor default. Single-model ensemble.",
    },
]


_BASE_FEATURES = [
    ("shrt_qty",              "zspm_shortages",      "Numeric shortage qty"),
    ("plifz",                 "zspm_shortages",      "Planned delivery time (days)"),
    ("gap",                   "zspm_shortages",      "Open gap qty"),
    ("mrbqoh",                "zspm_shortages",      "MRB qty on hand"),
    ("zsoft",                 "zspm_shortages",      "Customer softness flag"),
    ("days_until_need",       "zspm_shortages",      "Derived: zneed_dt - today"),
    ("days_open",             "zspm_shortages",      "Derived: today - shortdate"),
    ("supplier_health_score", "supplier",            "Hash-bucket placeholder (replace w/ scorecard)"),
    ("marc_lead_time_days",   "marc",                "Material master lead time"),
    ("forecast_mean_qty",     "zmmforecast",         "Avg forecast qty per matnr"),
    ("forecast_max_qty",      "zmmforecast",         "Max forecast qty per matnr"),
    ("open_po_count",         "rpt_purchase_orders", "Count of open POs per matnr"),
    ("open_po_avg_age",       "rpt_purchase_orders", "Avg PO age days per matnr"),
    ("quality_risk_score",    "rpt_nci_legacy",      "Derived: zsoft / 5"),
    ("logistics_risk_score",  "zspm_shortages",      "Derived: gap / shrt_qty"),
    ("lead_time_pressure",    "marc",                "Derived: marc_lead_time - days_until_need"),
]

# Forecast model excludes target-leaking features.
FORECAST_LEAK = {"shrt_qty", "gap", "logistics_risk_score"}


def _features_for_task(task: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for feature, source, transform in _BASE_FEATURES:
        include = not (task == "demand_forecast" and feature in FORECAST_LEAK)
        rows.append({
            "task": task,
            "feature_name": feature,
            "source_table": source,
            "transform_expr": transform,
            "include_in_model": include,
            "fill_default": 0.0,
            "is_active": True,
            "notes": "Excluded for forecast: target leakage." if (not include) else None,
        })
    return rows


DEFAULT_FEATURE_ENGINEERING: list[dict[str, Any]] = (
    _features_for_task("risk_classifier")
    + _features_for_task("action_recommender")
    + _features_for_task("demand_forecast")
)


DEFAULT_ACTION_PATHS: list[dict[str, Any]] = [
    {"severity": "brickred", "path_code": "Path A",
     "path_label": "Path A: Expedite Alternate Source",  "expected_impact_usd": 25_000.0, "is_active": True, "notes": None},
    {"severity": "red",      "path_code": "Path A",
     "path_label": "Path A: Expedite Alternate Source",  "expected_impact_usd": 25_000.0, "is_active": True, "notes": None},
    {"severity": "yellow",   "path_code": "Path B",
     "path_label": "Path B: Pull Regional Buffer Stock", "expected_impact_usd": 12_000.0, "is_active": True, "notes": None},
    {"severity": "orange",   "path_code": "Path C",
     "path_label": "Path C: Re-sequence Production",     "expected_impact_usd":  6_500.0, "is_active": True, "notes": None},
    {"severity": "green",    "path_code": "Path D",
     "path_label": "Path D: Monitor Only",               "expected_impact_usd":  1_000.0, "is_active": True, "notes": None},
]


# ---------------------------------------------------------------------------
# OneLake write helpers (mirrors ml_pipeline.py)
# ---------------------------------------------------------------------------


def _storage_options() -> dict[str, str]:
    from azure.identity import DefaultAzureCredential
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def _table_uri(workspace_id: str, lakehouse_ref: str, table: str) -> str:
    if len(lakehouse_ref) == 36 and lakehouse_ref.count("-") == 4:
        item = lakehouse_ref
    else:
        item = f"{lakehouse_ref}.Lakehouse"
    return (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{item}/Tables/{table}"
    )


def _row_count(client, table: str) -> int:
    try:
        rows = client.query(f"SELECT COUNT(*) AS n FROM dbo.{table}", ttl=0)
        return int(rows[0]["n"]) if rows else 0
    except OneLakeUnavailable:
        return 0
    except Exception:
        return 0


def _write_table(deployment: dict[str, Any], table: str, df: pd.DataFrame) -> str:
    from deltalake import write_deltalake
    import pyarrow as pa

    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_ref = (
        str(items.get("lakehouseId", "")).strip()
        or str(items.get("lakehouse", "")).strip()
        or "lh_part_shortages"
    )
    if not workspace_id:
        raise OneLakeUnavailable("workspaceId missing from deployment.target.json")

    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].astype(str).replace({"None": None})

    uri = _table_uri(workspace_id, lakehouse_ref, table)
    arrow_table = pa.Table.from_pandas(df, preserve_index=False)

    # Delta Lake rejects pa.null() column types (happens when a column is
    # all-None, e.g. "notes" in ml_config_action_paths). Recast any null-type
    # column to nullable string so write_deltalake can serialize it.
    new_fields = [
        pa.field(f.name, pa.string(), nullable=True) if pa.types.is_null(f.type) else f
        for f in arrow_table.schema
    ]
    arrow_table = arrow_table.cast(pa.schema(new_fields))
    write_deltalake(
        uri,
        arrow_table,
        mode="overwrite",
        storage_options=_storage_options(),
        schema_mode="overwrite",
    )
    return uri


def _stamp(rows: list[dict[str, Any]], updated_by: str) -> pd.DataFrame:
    enriched: list[dict[str, Any]] = []
    for row in rows:
        r = dict(row)
        r["config_version"] = CONFIG_VERSION
        r["created_at"] = NOW
        r["updated_by"] = updated_by
        enriched.append(r)
    return pd.DataFrame(enriched)


def seed(force: bool = False, updated_by: str = "system:seed") -> dict[str, str]:
    deployment = _load_deployment_target()
    client = get_client()

    targets = [
        ("ml_config_model_selection",    DEFAULT_MODEL_SELECTION),
        ("ml_config_feature_engineering", DEFAULT_FEATURE_ENGINEERING),
        ("ml_config_action_paths",       DEFAULT_ACTION_PATHS),
    ]
    results: dict[str, str] = {}
    for table, rows in targets:
        existing = _row_count(client, table)
        if existing > 0 and not force:
            results[table] = f"skipped (already has {existing} rows; use --force to overwrite)"
            continue
        df = _stamp(rows, updated_by)
        uri = _write_table(deployment, table, df)
        results[table] = f"wrote {len(df)} rows -> {uri}"
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true",
                        help="Overwrite tables even when they already contain rows.")
    parser.add_argument("--updated-by", default="system:seed")
    args = parser.parse_args(argv)

    try:
        results = seed(force=args.force, updated_by=args.updated_by)
    except OneLakeUnavailable as exc:
        print(f"[seed] OneLake unavailable: {exc}", file=sys.stderr)
        return 2

    for table, msg in results.items():
        print(f"[seed] {table}: {msg}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
