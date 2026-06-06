"""Quick verification: list bv.* objects (and row counts) in the v2 lakehouse."""
import pyodbc, struct
from azure.identity import AzureCliCredential

SQL_HOST = "hqlvrmpwsgmu7npjvkn4wrrymm-pvccyk7bq2betjnwbhjob42ifu.datawarehouse.fabric.microsoft.com"
DB = "lh_part_shortages_v2"

tok = AzureCliCredential().get_token("https://database.windows.net/.default").token.encode("utf-16-le")
ts = struct.pack(f"=I{len(tok)}s", len(tok), tok)
conn_str = (
    "Driver={ODBC Driver 18 for SQL Server};"
    f"Server={SQL_HOST},1433;Database={DB};Encrypt=yes;"
)
c = pyodbc.connect(conn_str, attrs_before={1256: ts})
cur = c.cursor()
cur.execute(
    "SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE "
    "FROM INFORMATION_SCHEMA.TABLES "
    "WHERE TABLE_SCHEMA='bv' ORDER BY TABLE_NAME"
)
rows = cur.fetchall()
print(f"Found {len(rows)} object(s) in schema 'bv':")
for r in rows:
    print(f"  {r.TABLE_SCHEMA}.{r.TABLE_NAME:<30s}  {r.TABLE_TYPE}")

print()
print("Row counts:")
for r in rows:
    try:
        cur.execute(f"SELECT COUNT(*) AS n FROM bv.[{r.TABLE_NAME}]")
        n = cur.fetchone().n
        print(f"  bv.{r.TABLE_NAME:<30s}  {n:>10d} rows")
    except Exception as e:
        print(f"  bv.{r.TABLE_NAME:<30s}  ERROR: {e}")
