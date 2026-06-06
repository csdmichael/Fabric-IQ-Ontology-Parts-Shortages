"""Verify v2 business Delta tables exist in lh_part_shortages_v2.

The 10 ``bv.vw_*`` tables MUST already exist as managed Delta tables in
OneLake — they are materialised by the Fabric Spark notebook
``07_materialize_business_views.fabric.py``. This script does **not**
create them (it cannot — the Lakehouse SQL endpoint is read-only against
Delta tables) and does **not** create T-SQL views with the same names
(Fabric ontology data bindings require OneLake Delta tables, not SQL
endpoint views — see the notebook header for the architectural rationale).

Its job is to fail fast in CI when one or more business tables are
missing so the downstream ontology / semantic-model / agent provisioning
steps don't run against an incomplete lakehouse.

Usage::

    python scripts/verify_v2_business_tables.py

Environment::

    FABRIC_LAKEHOUSE_SQL_ENDPOINT  optional override
                                   (defaults to the v2 endpoint).
"""

from __future__ import annotations

import os
import struct
import sys

import pyodbc
from azure.core.credentials import AccessToken
from azure.identity import AzureCliCredential, ChainedTokenCredential, DefaultAzureCredential

SERVER = os.environ.get(
    "FABRIC_LAKEHOUSE_SQL_ENDPOINT",
    "hqlvrmpwsgmu7npjvkn4wrrymm-pvccyk7bq2betjnwbhjob42ifu.datawarehouse.fabric.microsoft.com",
)
DATABASE = os.environ.get("FABRIC_LAKEHOUSE_NAME", "lh_part_shortages_v2")

REQUIRED_TABLES: list[tuple[str, str]] = [
    ("bv", "vw_clearing_path_catalog"),
    ("bv", "vw_part"),
    ("bv", "vw_supplier_360"),
    ("bv", "vw_part_shortage_360"),
    ("bv", "vw_clearing_event"),
    ("bv", "vw_clearing_path_option"),
    ("bv", "vw_machine_build"),
    ("bv", "vw_machine_build_part"),
    ("bv", "vw_material_demand_plan"),
    ("bv", "vw_purchase_commitment"),
    ("bv", "vw_quality_signal"),
]

SQL_COPT_SS_ACCESS_TOKEN = 1256  # mssql-specific connection attribute


def _driver() -> str:
    for d in pyodbc.drivers():
        if "ODBC Driver" in d and "SQL Server" in d:
            return d
    raise RuntimeError(
        f"No 'ODBC Driver NN for SQL Server' installed. Available: {pyodbc.drivers()}"
    )


def _token() -> AccessToken:
    cred = ChainedTokenCredential(
        AzureCliCredential(),
        DefaultAzureCredential(exclude_interactive_browser_credential=True),
    )
    return cred.get_token("https://database.windows.net/.default")


def _connect() -> pyodbc.Connection:
    tok = _token().token.encode("utf-16-le")
    tok_struct = struct.pack(f"=i{len(tok)}s", len(tok), tok)
    conn_str = (
        f"Driver={{{_driver()}}};"
        f"Server={SERVER},1433;"
        f"Database={DATABASE};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    return pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: tok_struct}, timeout=30)


def main() -> int:
    print(f"Server   : {SERVER}")
    print(f"Database : {DATABASE}\n")

    with _connect() as conn:
        cur = conn.cursor()
        # Use sys.objects so we can see the actual type (U = user table,
        # V = view) and report it. INFORMATION_SCHEMA.TABLES would lump
        # both together as BASE TABLE / VIEW.
        rows = cur.execute(
            """
            SELECT  SCHEMA_NAME(o.schema_id) AS schema_name,
                    o.name                   AS object_name,
                    o.type_desc              AS object_type
            FROM    sys.objects o
            WHERE   SCHEMA_NAME(o.schema_id) = 'bv'
            ORDER BY o.name
            """
        ).fetchall()

    found = {(r.schema_name, r.object_name): r.object_type for r in rows}
    print(f"Found {len(found)} object(s) in schema 'bv':")
    for (s, n), t in sorted(found.items()):
        print(f"  - {s}.{n:30s} [{t}]")
    print()

    missing = [(s, n) for s, n in REQUIRED_TABLES if (s, n) not in found]
    if missing:
        print(f"MISSING {len(missing)} of {len(REQUIRED_TABLES)} required business tables:")
        for s, n in missing:
            print(f"  - {s}.{n}")
        print(
            "\nTo materialise the missing tables, run the Fabric Spark notebook\n"
            "  fabric/notebooks/07_materialize_business_views.fabric.py\n"
            "via the Fabric portal (Workspace -> Notebook -> Run). The Lakehouse\n"
            "SQL endpoint is read-only against Delta tables, so CI cannot create\n"
            "them directly via T-SQL."
        )
        return 2

    print(
        f"OK - all {len(REQUIRED_TABLES)} required v2 business Delta tables are present."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
