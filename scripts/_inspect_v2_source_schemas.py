"""Print full column lists for all source tables consumed by v2 views."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import pyodbc
from azure.identity import AzureCliCredential, ChainedTokenCredential, DefaultAzureCredential

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from deploy_v2_views import (  # noqa: E402
    REQUIRED_TABLES,
    SERVER,
    DATABASE,
    SQL_COPT_SS_ACCESS_TOKEN,
    SQL_TOKEN_RESOURCE,
    DRIVER_CANDIDATES,
)


def _driver() -> str:
    avail = {d.strip() for d in pyodbc.drivers()}
    for c in DRIVER_CANDIDATES:
        if c in avail:
            return c
    raise RuntimeError(f"No supported ODBC driver. Have: {sorted(avail)}")


def main() -> int:
    cred = ChainedTokenCredential(AzureCliCredential(), DefaultAzureCredential(exclude_interactive_browser_credential=True))
    tok = cred.get_token(SQL_TOKEN_RESOURCE).token.encode("utf-16-le")
    tok_struct = struct.pack(f"=I{len(tok)}s", len(tok), tok)
    conn_str = (
        f"Driver={{{_driver()}}};"
        f"Server={SERVER},1433;"
        f"Database={DATABASE};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    with pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: tok_struct}, timeout=30) as conn:
        cur = conn.cursor()
        for schema, table in REQUIRED_TABLES:
            rows = cur.execute(
                "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA=? AND TABLE_NAME=? ORDER BY ORDINAL_POSITION",
                schema, table,
            ).fetchall()
            cols = ", ".join(f"{r[0]}({r[1]})" for r in rows)
            print(f"{schema}.{table:30s} [{len(rows):3d}] {cols}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
