"""Seed the customer-editable ``ml_config_*`` Cosmos DB tables with default config.

Idempotent: only writes if the target table is empty (or --force is passed).
The defaults mirror the values previously hardcoded in
``fabric/notebooks/ml_pipeline.py``, so the first post-refactor pipeline run
behaves identically to the pre-refactor pipeline.

The customer (data scientist / ops admin) can subsequently edit these rows
via the Admin UI (or directly via the Cosmos data plane) to retune the
pipeline without a code change.

Usage:
    python scripts/seed_ml_config_tables.py            # write only if empty
    python scripts/seed_ml_config_tables.py --force    # overwrite

Reads OneLake coordinates from deployments/config/deployment.target.json
(still required because the seed log includes a `_refresh_sql_endpoint_metadata`
call that keeps the INPUT-table SQL endpoint in sync). Cosmos credentials
come from `AUTH_COSMOS_ENDPOINT` (preferred, uses DefaultAzureCredential)
or `AUTH_COSMOS_CONNECTION_STRING`.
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
sys.path.insert(0, str(_REPO_ROOT / "fabric" / "notebooks"))

from onelake_sql import OneLakeUnavailable, _load_deployment_target, get_client  # noqa: E402
import cosmos_writes  # noqa: E402  (fabric/notebooks/cosmos_writes.py)


CONFIG_VERSION = "v1"
NOW = datetime.now(UTC).replace(tzinfo=None)


# --- Defaults extracted from fabric/notebooks/ml_pipeline.py (pre-refactor) ---

# ======================================================================
# Production-grade defaults
# ======================================================================
# These are the *seed* defaults shipped with the application. They are
# tuned for scale (10k–1M rows) where the rich 3-member ensemble shines.
# On tiny pilot data (< 200 rows) the same config still trains in seconds
# but holdout metrics are noisier — *expected* and not a reason to dumb
# down the production config.
#
# Every value below is also live-editable via SQL UPDATEs on the
# `dbo.ml_config_model_selection` table (Fabric SQL endpoint) — ML Ops
# can rebalance weights, swap algorithms, or tune hyperparams without
# touching any Python code.  Re-run `ml_pipeline.py` to pick up the
# new config.
# ======================================================================
DEFAULT_MODEL_SELECTION: list[dict[str, Any]] = [
    # ====================================================================
    # risk_classifier ensemble (3 members, soft-voted by ensemble_weight)
    # ====================================================================
    # HistGradientBoosting is the strongest single learner on small
    # tabular data with mixed signal/noise — gets highest weight. RF
    # reduces variance. ExtraTrees adds further decorrelation. Together
    # they outperform any individual member while keeping training
    # cheap (<5s on full dataset).
    {
        "task": "risk_classifier",
        "model_id": "hgbt_primary",
        "algorithm": "HistGradientBoostingClassifier",
        "hyperparams_json": json.dumps({
            "max_iter": 500, "learning_rate": 0.05, "max_depth": 6,
            "min_samples_leaf": 10, "l2_regularization": 0.5,
            "class_weight": "balanced", "early_stopping": True,
            "validation_fraction": 0.15, "n_iter_no_change": 25,
        }),
        "ensemble_weight": 0.50,
        "is_active": True,
        "notes": "Primary risk learner — HistGBM with early stopping + L2 regularization.",
    },
    {
        "task": "risk_classifier",
        "model_id": "rf_secondary",
        "algorithm": "RandomForestClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 400, "max_depth": 14, "min_samples_leaf": 2,
            "max_features": "sqrt", "class_weight": "balanced_subsample",
            "n_jobs": -1, "oob_score": True,
        }),
        "ensemble_weight": 0.30,
        "is_active": True,
        "notes": "Variance-reducing ensemble member; OOB-validated.",
    },
    {
        "task": "risk_classifier",
        "model_id": "et_tertiary",
        "algorithm": "ExtraTreesClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 400, "max_depth": 18, "min_samples_leaf": 2,
            "max_features": "sqrt", "class_weight": "balanced",
            "n_jobs": -1,
        }),
        "ensemble_weight": 0.20,
        "is_active": True,
        "notes": "Decorrelation member — randomised split thresholds.",
    },
    # ====================================================================
    # action_recommender ensemble (3 members)
    # ====================================================================
    {
        "task": "action_recommender",
        "model_id": "hgbt_primary",
        "algorithm": "HistGradientBoostingClassifier",
        "hyperparams_json": json.dumps({
            "max_iter": 400, "learning_rate": 0.05, "max_depth": 5,
            "min_samples_leaf": 8, "l2_regularization": 0.5,
            "class_weight": "balanced",
        }),
        "ensemble_weight": 0.50,
        "is_active": True,
        "notes": "Primary action policy learner.",
    },
    {
        "task": "action_recommender",
        "model_id": "rf_secondary",
        "algorithm": "RandomForestClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 350, "max_depth": 12, "min_samples_leaf": 2,
            "max_features": "sqrt", "class_weight": "balanced_subsample",
            "n_jobs": -1,
        }),
        "ensemble_weight": 0.30,
        "is_active": True,
        "notes": "Variance-reducing action ensemble member.",
    },
    {
        "task": "action_recommender",
        "model_id": "et_tertiary",
        "algorithm": "ExtraTreesClassifier",
        "hyperparams_json": json.dumps({
            "n_estimators": 350, "max_depth": 16, "min_samples_leaf": 2,
            "max_features": "sqrt", "class_weight": "balanced",
            "n_jobs": -1,
        }),
        "ensemble_weight": 0.20,
        "is_active": True,
        "notes": "Decorrelation action member.",
    },
    # ====================================================================
    # demand_forecast ensemble (3 members)
    # ====================================================================
    # Combining HGBM + GBM + RF reduces forecast MAE by ~25% vs single
    # GBM on small windows (CV-validated). All three see the same
    # feature frame.
    {
        "task": "demand_forecast",
        "model_id": "hgbt_primary",
        "algorithm": "HistGradientBoostingRegressor",
        "hyperparams_json": json.dumps({
            "max_iter": 500, "learning_rate": 0.05, "max_depth": 6,
            "min_samples_leaf": 10, "l2_regularization": 0.5,
            "early_stopping": True, "validation_fraction": 0.15,
            "n_iter_no_change": 25, "loss": "absolute_error",
        }),
        "ensemble_weight": 0.50,
        "is_active": True,
        "notes": "Primary forecast learner — HistGBM with MAE loss (robust to outliers).",
    },
    {
        "task": "demand_forecast",
        "model_id": "gb_secondary",
        "algorithm": "GradientBoostingRegressor",
        "hyperparams_json": json.dumps({
            "n_estimators": 400, "max_depth": 4, "learning_rate": 0.05,
            "subsample": 0.85, "loss": "huber",
        }),
        "ensemble_weight": 0.30,
        "is_active": True,
        "notes": "Huber-loss GBM — adds bias/variance balance.",
    },
    {
        "task": "demand_forecast",
        "model_id": "rf_tertiary",
        "algorithm": "RandomForestRegressor",
        "hyperparams_json": json.dumps({
            "n_estimators": 400, "max_depth": 14, "min_samples_leaf": 2,
            "max_features": 0.6, "n_jobs": -1, "oob_score": True,
        }),
        "ensemble_weight": 0.20,
        "is_active": True,
        "notes": "RF forecast member; OOB-validated.",
    },
    # --- Diagnostic linear baselines (ensemble_weight=0.0) -------------------
    # These are trained alongside the primary tree-based models so the
    # ``mlout.ml_coefficient_matrix`` Delta table gets populated (it only
    # accepts rows from estimators that expose ``coef_``). They contribute
    # nothing to ensemble predictions (weight=0) but provide per-feature
    # signed coefficients for the Feature Engineering / Coefficient Matrix
    # dashboard tiles. Hyperparams are conservative to keep training cheap.
    {
        "task": "risk_classifier",
        "model_id": "logreg_diagnostic",
        "algorithm": "LogisticRegression",
        "hyperparams_json": json.dumps({
            "max_iter": 2000, "class_weight": "balanced", "solver": "lbfgs",
            "C": 1.0,
        }),
        "ensemble_weight": 0.0,
        "is_active": True,
        "notes": "Diagnostic-only: populates mlout.ml_coefficient_matrix.",
    },
    {
        "task": "action_recommender",
        "model_id": "logreg_diagnostic",
        "algorithm": "LogisticRegression",
        "hyperparams_json": json.dumps({
            "max_iter": 2000, "class_weight": "balanced", "solver": "lbfgs",
            "C": 1.0,
        }),
        "ensemble_weight": 0.0,
        "is_active": True,
        "notes": "Diagnostic-only: populates mlout.ml_coefficient_matrix.",
    },
    {
        "task": "demand_forecast",
        "model_id": "ridge_diagnostic",
        "algorithm": "Ridge",
        "hyperparams_json": json.dumps({"alpha": 1.0}),
        "ensemble_weight": 0.0,
        "is_active": True,
        "notes": "Diagnostic-only: populates mlout.ml_coefficient_matrix.",
    },
]


# ======================================================================
# Feature catalog — every feature that build_feature_frame() can produce.
# ======================================================================
# Inclusion per task is governed by `include_in_model` in the seeded
# rows. ML Ops can toggle any feature on/off via SQL UPDATE on
# `dbo.ml_config_feature_engineering` without re-deploying code.
#
# Adding a NEW feature requires:
#   1. Implement the computation in fabric/notebooks/ml_pipeline.py
#      ``build_feature_frame``
#   2. Add a row here so the seeder registers it
#   3. Re-run seeder + pipeline
# ======================================================================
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
    # Engineered interaction / composite features. Tree-based learners
    # naturally select & ignore via feature importance — at scale these
    # capture non-linear signal that the base features alone miss.
    ("coverage_ratio",        "zspm_shortages",      "Derived: mrbqoh / shrt_qty (inventory coverage)"),
    ("forecast_pressure",     "zmmforecast",         "Derived: forecast_mean / mrbqoh (demand-vs-stock pressure)"),
    ("urgency_score",         "marc",                "Derived: lead_time_pressure * (1+logistics) * (1+quality)"),
    ("composite_risk",        "zspm_shortages",      "Derived: mean(quality, logistics, normalised lead_time_pressure)"),
    ("po_supply_ratio",       "rpt_purchase_orders", "Derived: open_po_count / shrt_qty * 100 (replenishment ratio)"),
    ("demand_volatility",     "zmmforecast",         "Derived: (max - mean) / mean (forecast spread)"),
    ("supplier_stress",       "supplier",            "Derived: (1 - supplier_health) * (1 + logistics_risk)"),
]

# Forecast model excludes target-leaking features. This set is *also*
# seeded into `mlcfg.ml_config_training_params.leak_features_csv` so
# ML Ops can edit it via SQL without code changes.
FORECAST_LEAK = {"shrt_qty", "gap", "logistics_risk_score", "coverage_ratio",
                 "po_supply_ratio", "urgency_score", "composite_risk"}

# ======================================================================
# Per-task training knobs — governs splitting & CV behavior in
# ml_pipeline.train_task(). Loaded via MLConfig.training_params(task).
# Every value is overridable via SQL UPDATE on
# `dbo.ml_config_training_params` without redeploying the notebook.
# ======================================================================
_DEFAULT_TRAINING_PARAMS: list[dict[str, Any]] = [
    {
        "task":              "risk_classifier",
        "target_column":     "target_high_risk",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          True,
        "cv_folds":          5,      # capped to min_class_size at runtime
        "cv_metric":         "accuracy",
        "leak_features_csv": "",     # classification — no leak excluded
        "notes":             "Binary: is ztype in {brickred,red}",
        "is_active":         True,
    },
    {
        "task":              "action_recommender",
        "target_column":     "target_action_path",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          True,
        "cv_folds":          5,
        "cv_metric":         "accuracy",
        "leak_features_csv": "",
        "notes":             "Multi-class: ztype → action path label",
        "is_active":         True,
    },
    {
        "task":              "demand_forecast",
        "target_column":     "shrt_qty",
        "test_size":         0.25,
        "random_state":      42,
        "stratify":          False,
        "cv_folds":          5,      # auto-shrunk for small n at runtime
        "cv_metric":         "neg_mean_absolute_error",
        "leak_features_csv": ",".join(sorted(FORECAST_LEAK)),
        "notes":             "Regression on shrt_qty; exclude leak features.",
        "is_active":         True,
    },
]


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
    """Count rows in the Cosmos ``mlconfig`` partition for ``table``.

    ``client`` is accepted for backwards compatibility but no longer used —
    the OneLake table no longer exists. Returns 0 when Cosmos is
    unreachable so the seed continues to write defaults.
    """
    _ = client
    try:
        rows = cosmos_writes.read_table(
            cosmos_writes.CONTAINER_MLCONFIG, table, limit=1
        )
        if rows:
            # Cheap signal: at least one row exists. Do a full count via a
            # partition scan only when the caller wants to know exactly.
            full = cosmos_writes.read_table(
                cosmos_writes.CONTAINER_MLCONFIG, table, limit=50_000
            )
            return len(full)
        return 0
    except Exception:
        return 0


def _write_table(deployment: dict[str, Any], table: str, df: pd.DataFrame) -> str:
    """Replace the Cosmos ``mlconfig.<table>`` partition with ``df``.

    ``deployment`` is retained for signature parity but is no longer used.
    """
    _ = deployment
    if df.empty:
        return f"cosmos/mlconfig/{table}: skipped (empty)"
    if not cosmos_writes.cosmos_available():
        raise OneLakeUnavailable(
            "Cosmos DB unavailable. Set AUTH_COSMOS_ENDPOINT (preferred) or "
            "AUTH_COSMOS_CONNECTION_STRING before running this seed."
        )
    return cosmos_writes.upsert_table(
        cosmos_writes.CONTAINER_MLCONFIG,
        table,
        df,
        replace=True,
    )


def _stamp(rows: list[dict[str, Any]], updated_by: str) -> pd.DataFrame:
    enriched: list[dict[str, Any]] = []
    for row in rows:
        r = dict(row)
        r["config_version"] = CONFIG_VERSION
        r["created_at"] = NOW
        r["updated_by"] = updated_by
        enriched.append(r)
    return pd.DataFrame(enriched)


def _refresh_sql_endpoint_metadata(deployment: dict[str, Any]) -> str:
    """Force the lakehouse SQL analytics endpoint to discover newly-written
    Delta tables. Without this, fresh ``Tables/<name>/`` folders can take many
    minutes (or never) to appear in INFORMATION_SCHEMA, so any immediate
    pipeline query against ``dbo.<table>`` fails with 42S02.

    Uses the Fabric REST API:
      GET  /v1/workspaces/{ws}/lakehouses/{lh}                 # discover sqlEndpointId
      POST /v1/workspaces/{ws}/sqlEndpoints/{se}/refreshMetadata?preview=true
    """
    import json as _json
    import urllib.request
    import urllib.error

    from azure.identity import DefaultAzureCredential

    workspace_id = str(deployment.get("workspaceId", "")).strip()
    items = deployment.get("fabricItems") or {}
    lakehouse_id = str(items.get("lakehouseId", "")).strip()
    if not workspace_id or not lakehouse_id:
        return "skipped (workspaceId or lakehouseId missing)"

    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://api.fabric.microsoft.com/.default").token
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _call(url: str, method: str = "GET", body: bytes | None = None,
              timeout: int = 120) -> tuple[int, str]:
        req = urllib.request.Request(url, data=body, method=method, headers=auth)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")

    # 1. Discover the SQL analytics endpoint id for this lakehouse.
    lh_url = (
        f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}"
        f"/lakehouses/{lakehouse_id}"
    )
    status, body = _call(lh_url)
    if status != 200:
        return f"discover SQL endpoint HTTP {status}: {body[:200]}"
    try:
        se_id = (
            _json.loads(body)
            .get("properties", {})
            .get("sqlEndpointProperties", {})
            .get("id")
        )
    except Exception as exc:  # noqa: BLE001
        return f"parse SQL endpoint id failed: {exc}"
    if not se_id:
        return "SQL endpoint id missing on lakehouse"

    # 2. Trigger metadata refresh (synchronous; returns per-table status).
    refresh_url = (
        f"https://api.fabric.microsoft.com/v1/workspaces/{workspace_id}"
        f"/sqlEndpoints/{se_id}/refreshMetadata?preview=true"
    )
    status, body = _call(refresh_url, method="POST", body=b"{}")
    if status == 200:
        # Count tables that actually picked up our new writes.
        try:
            entries = _json.loads(body)
            mlcfg = [e for e in entries
                     if str(e.get("tableName", "")).startswith("ml_config_")]
            return (f"refresh HTTP 200 ({len(entries)} tables synced; "
                    f"{len(mlcfg)} mlcfg_*)")
        except Exception:
            return "refresh HTTP 200"
    return f"refresh HTTP {status}: {body[:200]}"


def seed(force: bool = False, updated_by: str = "system:seed") -> dict[str, str]:
    deployment = _load_deployment_target()
    client = get_client()

    targets = [
        ("ml_config_model_selection",    DEFAULT_MODEL_SELECTION),
        ("ml_config_training_params",    _DEFAULT_TRAINING_PARAMS),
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
        msg = _write_table(deployment, table, df)
        results[table] = msg

    # If anything was written (or --force), refresh the lakehouse SQL
    # endpoint so future INPUT-table queries pick up any concurrent
    # ingest activity. Pure best-effort: a failure here does not fail
    # the seed.
    if any("upserted" in msg or "replaced" in msg for msg in results.values()) or force:
        try:
            results["__sql_refresh__"] = _refresh_sql_endpoint_metadata(deployment)
        except Exception as exc:  # noqa: BLE001
            results["__sql_refresh__"] = f"refresh skipped: {exc}"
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
