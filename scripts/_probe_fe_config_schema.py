import sys, pathlib
root = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "api"))
from onelake_sql import get_client  # noqa: E402

c = get_client()
print("--- ml_config_feature_engineering columns ---")
for r in c.query(
    "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_NAME='ml_config_feature_engineering' ORDER BY ORDINAL_POSITION"
):
    print(" ", r)
print("\n--- ml_config_feature_engineering sample rows ---")
for r in c.query("SELECT TOP 5 * FROM dbo.ml_config_feature_engineering"):
    print(" ", r)
