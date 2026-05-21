"""Probe what feature-engineering ML data is actually visible in OneLake.

Mirrors the API queries used by `get_feature_importance`, `get_coefficient_matrix`,
`get_selected_features`, plus the `_active_model_version_id` helper, so we can
see whether the screen is empty because the table is empty, the active model
isn't being picked up, or the columns don't match.
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from api.onelake_sql import get_client  # noqa: E402

c = get_client()

print("\n=== ml_model_registry recent rows ===")
try:
    rows = c.query(
        """
        SELECT TOP 10 model_version_id, task, status, trained_at
        FROM dbo.ml_model_registry
        ORDER BY trained_at DESC
        """
    )
    for r in rows:
        print(" ", r)
    active_rows = c.query(
        "SELECT COUNT(*) AS n FROM dbo.ml_model_registry WHERE status = 'active'"
    )
    print("active rows:", active_rows)
except Exception as exc:  # noqa: BLE001
    print("ml_model_registry NOT queryable:", exc)

print("\n=== resolved active model_version_id ===")
try:
    row = c.query_one(
        """
        SELECT TOP 1 model_version_id
        FROM dbo.ml_model_registry
        WHERE status = 'active'
        ORDER BY trained_at DESC
        """
    )
    active = row.get("model_version_id") if row else None
    print("active model_version_id:", active)
except Exception as exc:  # noqa: BLE001
    print("active lookup failed:", exc)
    active = None

for table, sample_cols in [
    ("ml_feature_importance", "feature_name, importance_score, rank"),
    ("ml_coefficient_matrix", "feature_name, target_class, coefficient_value"),
    ("ml_selected_features", "feature_name, retained, reason"),
    ("ml_training_metrics", "metric_name, observed_value, target_value, split"),
]:
    print(f"\n=== dbo.{table} ===")
    try:
        total = c.query(f"SELECT COUNT(*) AS n FROM dbo.{table}")
        print(f"total rows: {total}")
        if active:
            scoped = c.query(
                f"SELECT COUNT(*) AS n FROM dbo.{table} WHERE model_version_id = ?",
                params=(active,),
            )
            print(f"rows for active version: {scoped}")
        rows = c.query(
            f"SELECT TOP 3 model_version_id, task, {sample_cols} FROM dbo.{table}"
        )
        for r in rows:
            print(" ", r)
    except Exception as exc:  # noqa: BLE001
        print(f"dbo.{table} NOT queryable:", exc)
