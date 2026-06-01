"""Probe column dtypes + verify universal SQL convert pattern."""
import sys
sys.path.insert(0, "api")
from onelake_sql import get_client

c = get_client()

print("=== date column dtypes ===")
rows = c.query("""
SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE COLUMN_NAME IN ('eindt','shortdate','zneed_dt','zmudt','po_final_create_date','po_line_creation_date')
ORDER BY TABLE_NAME, COLUMN_NAME
""")
for r in rows:
    print(f"  {r['TABLE_NAME']:30s} {r['COLUMN_NAME']:25s} {r['DATA_TYPE']}")

print("\n=== universal pattern test: CONVERT(varchar(20), col, 112) ===")
try:
    rows = c.query("""
    SELECT TOP 1
      CONVERT(varchar(20), eindt, 112) AS via_style112,
      TRY_CONVERT(int, CONVERT(varchar(8), eindt, 112)) AS as_yyyymmdd_int,
      TRY_CONVERT(date, CONVERT(varchar(8), eindt, 112), 112) AS as_date
    FROM ecc.zspm_shortages
    WHERE eindt IS NOT NULL
    """)
    for r in rows:
        for k, v in r.items():
            print(f"  {k}: {v!r}")
except Exception as e:
    print(f"  FAIL: {e}")

print("\n=== bonus: direct CONVERT(date, datetime2_col) ===")
try:
    rows = c.query("SELECT TOP 1 CONVERT(date, eindt) AS d FROM ecc.zspm_shortages WHERE eindt IS NOT NULL")
    print(f"  {rows[0]['d']!r}")
except Exception as e:
    print(f"  FAIL: {e}")
