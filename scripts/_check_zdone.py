import sys
sys.path.insert(0, "api")
from onelake_sql import get_client

c = get_client()
print("schema columns:")
rows = c.query(
    "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_SCHEMA='ecc' AND TABLE_NAME='zspm_shortages' "
    "AND COLUMN_NAME IN ('shortdate','zdone_cd','ztype','zneed_dt','eindt') "
    "ORDER BY COLUMN_NAME"
)
for r in rows:
    print(f"  {r}")

print("\nsample 5 open rows:")
rows = c.query(
    "SELECT TOP 5 zshortno, shortdate, zdone_cd, ztype, eindt "
    "FROM ecc.zspm_shortages WHERE zdone_cd = '' OR zdone_cd IS NULL"
)
for r in rows:
    print(f"  {r}")

print("\nshortdate min/max:")
rows = c.query("SELECT MIN(shortdate) AS mn, MAX(shortdate) AS mx FROM ecc.zspm_shortages")
for r in rows:
    print(f"  {r}")
