"""Seed the lakehouse ``mlcfg.*`` Delta tables that drive the simplified
sklearn-on-Spark ML notebooks.

This replaces the legacy Cosmos-backed seed for the ML notebooks. The
notebooks read every config row directly from the lakehouse Delta tables
via ``spark.read.format("delta").load(abfss://.../Tables/mlcfg/<table>)``,
so the only thing we need is to make sure these 4 tables are populated.

Tables seeded (under ``lh_part_shortages_v2.mlcfg``):
    * ml_config_action_paths      -- one row per severity band
    * ml_config_model_selection   -- one row per active model
    * ml_config_feature_engineering  -- one row per feature per task
    * ml_config_training_params   -- one row per training task

The action-paths content is the verbatim projection of
``api/config/severity_vocabulary.json``. The model_selection rows are
sklearn-only (RandomForest / GradientBoosting / LinearRegression), keyed
by task. The other two tables encode the feature catalog + per-task
training knobs.

Usage:
    python scripts/seed_mlcfg_delta_tables.py            # writes ml v2 config
    python scripts/seed_mlcfg_delta_tables.py --config-version v2
    python scripts/seed_mlcfg_delta_tables.py --dry-run

Auth: ``DefaultAzureCredential`` (uses ``az login``).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
from azure.identity import DefaultAzureCredential
from deltalake import write_deltalake

_REPO_ROOT = Path(__file__).resolve().parents[1]
_VOCAB_PATH = _REPO_ROOT / "api" / "config" / "severity_vocabulary.json"
_DEPLOY_PATH = _REPO_ROOT / "deployments" / "config" / "deployment.target.json"

CONFIG_VERSION_DEFAULT = "v2"
NOW = datetime.now(UTC).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Defaults -- one row per task. Keep the model_id strings stable across runs
# so the registry/prediction notebooks can address them by name.
# ---------------------------------------------------------------------------

_MODEL_SELECTION = [
    {
        "task": "risk_classifier",
        "model_id": "sk_rf",
        "algorithm": "RandomForestClassifier(sklearn)",
        "hyperparams_json": json.dumps({
            "n_estimators": 200, "max_depth": 14, "min_samples_split": 4,
            "class_weight": "balanced", "n_jobs": -1, "random_state": 42,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
    },
    {
        "task": "action_recommender",
        "model_id": "sk_rf",
        "algorithm": "RandomForestClassifier(sklearn,multiclass)",
        "hyperparams_json": json.dumps({
            "n_estimators": 200, "max_depth": 14, "min_samples_split": 4,
            "class_weight": "balanced", "n_jobs": -1, "random_state": 42,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
    },
    {
        "task": "demand_forecast",
        "model_id": "sk_gbr",
        "algorithm": "GradientBoostingRegressor(sklearn)",
        "hyperparams_json": json.dumps({
            "n_estimators": 200, "max_depth": 5, "learning_rate": 0.05,
            "random_state": 42,
        }),
        "ensemble_weight": 1.0,
        "is_active": True,
    },
]


# Feature catalog -- the design notebook computes each of these from the
# joined source tables. include_in_model + fill_default are governance
# knobs ML Ops can flip without touching code.
_BASE_FEATURES = [
    ("shrt_qty",              0.0),
    ("plifz",                 14.0),
    ("gap",                   0.0),
    ("days_until_need",       7.0),
    ("days_open",             0.0),
    ("marc_lead_time_days",   14.0),
    ("forecast_mean_qty",     0.0),
    ("forecast_max_qty",      0.0),
    ("open_po_count",         0.0),
    ("open_po_avg_age",       0.0),
    ("quality_open_count",    0.0),
    ("supplier_health_score", 0.5),
    ("coverage_ratio",        0.0),
    ("lead_time_pressure",    0.0),
    ("logistics_risk_score",  0.0),
]
# Features the forecast model must NOT see (target leakage).
_FORECAST_LEAK = {"shrt_qty", "gap", "logistics_risk_score", "coverage_ratio"}


def _feature_rows(config_version: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for task in ("risk_classifier", "action_recommender", "demand_forecast"):
        for feat, default in _BASE_FEATURES:
            include = not (task == "demand_forecast" and feat in _FORECAST_LEAK)
            rows.append({
                "config_version":   config_version,
                "task":             task,
                "feature_name":     feat,
                "include_in_model": include,
                "fill_default":     float(default),
                "is_active":        True,
            })
    return rows


_TRAINING_PARAMS = [
    {
        "task":              "risk_classifier",
        "target_column":     "target_high_risk",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          True,
        "cv_folds":          0,                    # 0 = no CV in simplified path
        "cv_metric":         "accuracy",
        "leak_features_csv": "",
        "is_active":         True,
    },
    {
        "task":              "action_recommender",
        "target_column":     "target_action_path",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          True,
        "cv_folds":          0,
        "cv_metric":         "accuracy",
        "leak_features_csv": "",
        "is_active":         True,
    },
    {
        "task":              "demand_forecast",
        "target_column":     "shrt_qty",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          False,
        "cv_folds":          0,
        "cv_metric":         "neg_mean_absolute_error",
        "leak_features_csv": ",".join(sorted(_FORECAST_LEAK)),
        "is_active":         True,
    },
]


def _load_action_paths(config_version: str) -> list[dict[str, Any]]:
    """Project severity_vocabulary.json into the seeder's row schema."""
    if not _VOCAB_PATH.exists():
        raise FileNotFoundError(f"severity vocabulary not found at {_VOCAB_PATH}")
    vocab = json.loads(_VOCAB_PATH.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for entry in vocab.get("action_paths", []):
        rows.append({
            "config_version":      config_version,
            "severity":            str(entry["severity"]).strip().lower(),
            "path_code":           str(entry["path_code"]),
            "path_label":          str(entry["path_label"]),
            "expected_impact_usd": float(entry.get("expected_impact_usd", 0.0) or 0.0),
            "is_active":           bool(entry.get("is_active", True)),
        })
    if not rows:
        raise RuntimeError(f"{_VOCAB_PATH} has no action_paths entries")
    return rows


def _stamp_version(rows: list[dict[str, Any]], config_version: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        r = dict(row)
        r.setdefault("config_version", config_version)
        out.append(r)
    return out


def _make_storage_options() -> dict[str, str]:
    """Return deltalake storage_options that point at the v2 lakehouse."""
    cred = DefaultAzureCredential()
    token = cred.get_token("https://storage.azure.com/.default").token
    return {"bearer_token": token, "use_fabric_endpoint": "true"}


def _table_uri(workspace_id: str, lakehouse_id: str, schema: str, table: str) -> str:
    return (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{lakehouse_id}/Tables/{schema}/{table}"
    )


def _load_deployment() -> tuple[str, str]:
    blob = json.loads(_DEPLOY_PATH.read_text(encoding="utf-8"))
    items = blob.get("fabricItems", {})
    ws = str(blob.get("workspaceId", "")).strip()
    lh = str(items.get("lakehouseId", "")).strip()
    if not ws or not lh:
        raise RuntimeError(
            f"{_DEPLOY_PATH} is missing workspaceId or fabricItems.lakehouseId"
        )
    return ws, lh


def _write(
    table: str,
    rows: list[dict[str, Any]],
    *,
    workspace_id: str,
    lakehouse_id: str,
    storage_options: dict[str, str],
    dry_run: bool,
) -> None:
    if not rows:
        print(f"  mlcfg/{table}: SKIPPED (no rows)")
        return
    arr = pa.Table.from_pylist(rows)
    if dry_run:
        print(f"  mlcfg/{table}: dry-run -> would write {arr.num_rows} rows  "
              f"cols={arr.column_names}")
        return
    uri = _table_uri(workspace_id, lakehouse_id, "mlcfg", table)
    # Windows ephemeral-port exhaustion (os error 10048) hits us when we
    # write multiple tables back-to-back. Retry with exponential backoff
    # so each table eventually wins a fresh socket.
    import time as _time
    last_err: Exception | None = None
    for attempt in range(6):
        try:
            write_deltalake(
                uri,
                arr,
                mode="overwrite",
                schema_mode="overwrite",
                storage_options=storage_options,
            )
            print(f"  mlcfg/{table}: wrote {arr.num_rows} rows"
                  f"{' (after retry)' if attempt else ''}")
            return
        except OSError as exc:
            last_err = exc
            wait = min(60, 5 * (2 ** attempt))
            print(f"  mlcfg/{table}: OSError on attempt {attempt + 1} -> "
                  f"backing off {wait}s")
            _time.sleep(wait)
    raise RuntimeError(f"mlcfg/{table}: gave up after retries") from last_err


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config-version", default=CONFIG_VERSION_DEFAULT,
                    help=f"config_version tag (default {CONFIG_VERSION_DEFAULT})")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print row counts and columns; do not write to OneLake.")
    args = ap.parse_args()
    cv = args.config_version

    ws, lh = _load_deployment()
    print(f"Seeding mlcfg.* in workspace={ws} lakehouse={lh} "
          f"config_version={cv}{' (dry-run)' if args.dry_run else ''}")

    action_rows   = _load_action_paths(cv)
    model_rows    = _stamp_version(_MODEL_SELECTION, cv)
    feature_rows  = _feature_rows(cv)
    training_rows = _stamp_version(_TRAINING_PARAMS, cv)

    storage_options = _make_storage_options() if not args.dry_run else {}

    _write("ml_config_action_paths", action_rows,
           workspace_id=ws, lakehouse_id=lh,
           storage_options=storage_options, dry_run=args.dry_run)
    _write("ml_config_model_selection", model_rows,
           workspace_id=ws, lakehouse_id=lh,
           storage_options=storage_options, dry_run=args.dry_run)
    _write("ml_config_feature_engineering", feature_rows,
           workspace_id=ws, lakehouse_id=lh,
           storage_options=storage_options, dry_run=args.dry_run)
    _write("ml_config_training_params", training_rows,
           workspace_id=ws, lakehouse_id=lh,
           storage_options=storage_options, dry_run=args.dry_run)

    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
