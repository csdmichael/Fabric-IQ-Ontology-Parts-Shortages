import struct
import pyodbc
from azure.identity import AzureCliCredential

hosts = [
    "4ed01805-71a4-4ca6-8aaf-4af7518db6c6.datawarehouse.fabric.microsoft.com",
    "2b2c447d-86e1-4982-a5b6-09d2e0f3482d.datawarehouse.fabric.microsoft.com",
    "wh_part_shortages.datawarehouse.fabric.microsoft.com",
    "wh-part-shortages.datawarehouse.fabric.microsoft.com",
]
dbs = ["wh_part_shortages", "4ed01805-71a4-4ca6-8aaf-4af7518db6c6", "master"]

cred = AzureCliCredential()
tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
token_struct = struct.pack("<I", len(tok)) + tok
SQL_COPT_SS_ACCESS_TOKEN = 1256

for h in hosts:
    for d in dbs:
        conn_str = (
            "Driver={ODBC Driver 18 for SQL Server};"
            f"Server=tcp:{h},1433;"
            f"Database={d};"
            "Encrypt=yes;TrustServerCertificate=no;"
            "Connection Timeout=12;"
        )
        print(f"TRY host={h} db={d}")
        try:
            with pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct}) as conn:
                cur = conn.cursor()
                cur.execute("SELECT DB_NAME() AS dbname, SUSER_SNAME() AS principal")
                row = cur.fetchone()
                print("OK", row[0], row[1])
                raise SystemExit(0)
        except Exception as e:
            print("FAIL", str(e).splitlines()[0])

print("NO_WORKING_CONNECTION")
