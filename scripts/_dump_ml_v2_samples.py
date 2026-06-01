"""Dump 3 sample rows from each of the 8 ML source tables in v2 so we can
remap notebook column references."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pyodbc
from azure.identity import DefaultAzureCredential

ROOT = Path(__file__).resolve().parent.parent
TARGET = json.loads((ROOT / "deployments" / "config" / "deployment.target.json").read_text("utf-8-sig"))
SERVER = TARGET["fabricItems"]["lakehouseSqlEndpoint"]
DB = TARGET["fabricItems"]["lakehouse"]

TABLES = [
    ("ecc", "zspm_shortages"),
    ("ecc", "marc"),
    ("ecc", "mbew"),
    ("ecc", "mdkp"),
    ("ecc", "zmmforecast"),
    ("mdm", "supplier"),
    ("scm", "rpt_purchase_orders"),
    ("quality", "rpt_nci_legacy"),
]


def _token():
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    return struct.pack(f"=I{len(tok)}s", len(tok), tok)


def main() -> None:
    conn = pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={SERVER},1433;"
        f"Database={DB};Encrypt=yes;TrustServerCertificate=no;",
        attrs_before={1256: _token()},
    )
    cur = conn.cursor()
    for sch, tbl in TABLES:
        print("\n" + "=" * 70)
        print(f"  {sch}.{tbl}")
        print("=" * 70)
        cur.execute(
            "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=? AND TABLE_NAME=? ORDER BY ORDINAL_POSITION",
            sch, tbl,
        )
        cols = [(r[0], r[1]) for r in cur.fetchall()]
        for c, t in cols:
            print(f"    {c:<35} {t}")
        try:
            cur.execute(f"SELECT TOP 3 * FROM [{sch}].[{tbl}]")
            colnames = [d[0] for d in cur.description]
            rows = cur.fetchall()
            print(f"  -- sample rows ({len(rows)}) --")
            for r in rows:
                print("   ", dict(zip(colnames, r)))
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR: {exc}")
    conn.close()


if __name__ == "__main__":
    main()
