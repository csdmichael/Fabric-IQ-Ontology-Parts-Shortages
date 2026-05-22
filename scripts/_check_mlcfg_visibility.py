"""Quick check: is the lakehouse SQL endpoint seeing the mlcfg.* tables yet?"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from api.onelake_sql import get_client

c = get_client()
rows = c.query(
    "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_NAME"
)
print(f"[check] {len(rows)} total tables visible to SQL endpoint:")
for r in rows:
    print("  -", r)

try:
    n = c.query("SELECT COUNT(*) AS n FROM dbo.ml_config_model_selection")
    print("[check] dbo.ml_config_model_selection rows:", n)
except Exception as exc:  # noqa: BLE001
    print("[check] dbo.ml_config_model_selection NOT queryable:", exc)
