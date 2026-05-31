"""One-shot: verify ML/pred Delta tables landed in the Fabric Lakehouse SQL endpoint."""
import os
import sys

# Make sure repo root is on sys.path so `api.onelake_sql` imports cleanly when
# invoked from anywhere.
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from api.onelake_sql import get_client  # noqa: E402

EXPECTED = [
    "pred_shortage_risk",
    "pred_action_recommendation",
    "pred_demand_forecast",
    "pred_shortage_insights",
    "ml_model_registry",
    "ml_feature_importance",
    "ml_coefficient_matrix",
    "ml_selected_features",
    "ml_training_metrics",
    "ml_efficiency",
    "ml_performance",
]


def main() -> int:
    client = get_client()

    catalog_sql = (
        "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_SCHEMA IN ('ml','mlcfg') AND "
        "(TABLE_NAME LIKE 'pred_%' OR TABLE_NAME LIKE 'ml_%') "
        "ORDER BY TABLE_SCHEMA, TABLE_NAME"
    )
    rows = client.query(catalog_sql)
    visible = {r["TABLE_NAME"]: r["TABLE_SCHEMA"] for r in rows}
    print(f"Found {len(visible)} ML/pred tables in ml/mlcfg schemas:")
    for name, schema in visible.items():
        print(f"  [{schema}].[{name}]")

    missing = [t for t in EXPECTED if t not in visible]
    if missing:
        print(f"\n[WARN] missing {len(missing)} expected table(s): {missing}")

    print("\nRow counts:")
    for table in EXPECTED:
        schema = visible.get(table)
        if not schema:
            print(f"  {table}: <not visible>")
            continue
        try:
            n = client.query_scalar(f"SELECT COUNT(*) FROM [{schema}].[{table}]")
            print(f"  [{schema}].[{table}]: {n}")
        except Exception as exc:  # noqa: BLE001
            print(f"  [{schema}].[{table}]: ERROR {exc}")

    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
