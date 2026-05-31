"""Smoke test: query the Fabric Lakehouse SQL endpoint via pyodbc + AAD."""

from __future__ import annotations

import struct
import sys

import pyodbc
from azure.identity import DefaultAzureCredential


SQL_ENDPOINT = "hqlvrmpwsgmu7npjvkn4wrrymm-pvccyk7bq2betjnwbhjob42ifu.datawarehouse.fabric.microsoft.com"
DATABASE = "lh_part_shortages_v2"


def main() -> int:
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    token_struct = struct.pack(f"=I{len(token)}s", len(token), token)
    # 1256 == SQL_COPT_SS_ACCESS_TOKEN
    SQL_COPT_SS_ACCESS_TOKEN = 1256

    conn_str = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server={SQL_ENDPOINT},1433;"
        f"Database={DATABASE};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    with pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct}) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_SCHEMA, TABLE_NAME")
        rows = cursor.fetchall()
        print(f"Discovered {len(rows)} tables:")
        for r in rows:
            print(f"  {r.TABLE_SCHEMA}.{r.TABLE_NAME}")

        cursor.execute("SELECT TOP 3 zshortno, matnr, werks, ztype, name1 FROM zspm_shortages")
        for r in cursor.fetchall():
            print(f"  shortage: {r.zshortno} | {r.matnr} | {r.werks} | {r.ztype} | {r.name1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
