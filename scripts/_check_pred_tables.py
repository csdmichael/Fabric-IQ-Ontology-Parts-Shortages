"""Sanity-check the ml.pred_* tables that the prediction notebook writes."""
import sys
sys.path.insert(0, "api")
from onelake_sql import get_client

c = get_client()

TABLES = [
    "ml.pred_shortage_risk",
    "ml.pred_action_recommendation",
    "ml.pred_demand_forecast",
    "ml.pred_shortage_insights",
]

for t in TABLES:
    print(f"\n=== {t} ===")
    try:
        rows = c.query(f"SELECT COUNT(*) AS n FROM {t}")
        n = rows[0]["n"] if rows else 0
        print(f"  rows: {n:,}")
    except Exception as e:
        print(f"  ERR count: {e}")
        continue
    try:
        rows = c.query(f"SELECT TOP 1 * FROM {t}")
        if rows:
            for k, v in rows[0].items():
                print(f"    {k}: {v}")
    except Exception as e:
        print(f"  ERR sample: {e}")
    try:
        rows = c.query(f"SELECT MAX(scored_at) AS latest FROM {t}")
        print(f"  latest scored_at: {rows[0]['latest']}")
    except Exception:
        pass
