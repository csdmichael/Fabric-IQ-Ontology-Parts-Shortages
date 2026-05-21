import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from api.onelake_sql import get_client  # noqa: E402

c = get_client()
print("--- ml_model_registry columns ---")
for r in c.query(
    "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_NAME='ml_model_registry' ORDER BY ORDINAL_POSITION"
):
    print(" ", r)

print("\n--- all ml_* tables ---")
for r in c.query(
    "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
    "WHERE TABLE_NAME LIKE 'ml[_]%' ORDER BY TABLE_NAME"
):
    print(" ", r)

print("\n--- ml_model_registry first row ---")
for r in c.query("SELECT TOP 1 * FROM dbo.ml_model_registry"):
    print(" ", r)
