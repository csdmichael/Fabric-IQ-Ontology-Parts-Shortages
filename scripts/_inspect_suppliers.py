"""Inspect supplier data in OneLake: zspm_shortages.name1, mdm_supplier, zsupp_code_mstr.

Used to verify whether the names appearing in shortages-supplier-health page
(e.g. "Praxis Electronics", "Vortex Components Inc", "Centaur Pumps SA")
actually live in OneLake and why the chart shows duplicates.
"""
from __future__ import annotations

import struct
import sys

import pyodbc
from azure.identity import DefaultAzureCredential

SQL_ENDPOINT = "hqlvrmpwsgmu7npjvkn4wrrymm-pvccyk7bq2betjnwbhjob42ifu.datawarehouse.fabric.microsoft.com"
DATABASE = "lh_part_shortages_v2"


def _connect() -> pyodbc.Connection:
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    token_struct = struct.pack(f"=I{len(token)}s", len(token), token)
    conn_str = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server={SQL_ENDPOINT},1433;"
        f"Database={DATABASE};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    return pyodbc.connect(conn_str, attrs_before={1256: token_struct})


def _run(cur: pyodbc.Cursor, title: str, sql: str) -> None:
    print(f"\n=== {title} ===")
    try:
        cur.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall()
        if not rows:
            print("  (no rows)")
            return
        print("  " + " | ".join(cols))
        for r in rows:
            print("  " + " | ".join("" if v is None else str(v) for v in r))
    except Exception as exc:  # noqa: BLE001
        print(f"  ERROR: {exc}")


def main() -> int:
    with _connect() as conn:
        cur = conn.cursor()

        _run(
            cur,
            "All supplier tables present in lakehouse",
            """
            SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_NAME LIKE '%supplier%'
               OR TABLE_NAME LIKE '%lifnr%'
               OR TABLE_NAME LIKE 'mdm_%'
               OR TABLE_NAME LIKE 'zsupp%'
            ORDER BY TABLE_SCHEMA, TABLE_NAME
            """,
        )

        _run(
            cur,
            "zspm_shortages: distinct (lifnr, name1) — first 50",
            """
            SELECT TOP 50
                ISNULL(lifnr,'') AS lifnr,
                ISNULL(name1,'') AS name1,
                COUNT_BIG(*) AS shortages
            FROM [ecc].[zspm_shortages]
            GROUP BY lifnr, name1
            ORDER BY shortages DESC
            """,
        )

        _run(
            cur,
            "zspm_shortages: name1 values appearing under multiple lifnr",
            """
            SELECT name1, COUNT(DISTINCT lifnr) AS distinct_lifnr
            FROM [ecc].[zspm_shortages]
            WHERE ISNULL(name1,'') <> ''
            GROUP BY name1
            HAVING COUNT(DISTINCT lifnr) > 1
            ORDER BY distinct_lifnr DESC
            """,
        )

        _run(
            cur,
            "zspm_shortages: lifnr values with no name1",
            """
            SELECT TOP 20 ISNULL(lifnr,'') AS lifnr, COUNT_BIG(*) AS rows_missing_name
            FROM [ecc].[zspm_shortages]
            WHERE LTRIM(RTRIM(ISNULL(name1,''))) = ''
            GROUP BY lifnr
            ORDER BY rows_missing_name DESC
            """,
        )

        _run(
            cur,
            "Counts: zspm_shortages",
            "SELECT COUNT_BIG(*) AS total_rows, COUNT(DISTINCT lifnr) AS distinct_lifnr, COUNT(DISTINCT name1) AS distinct_name1 FROM [ecc].[zspm_shortages]",
        )

        _run(
            cur,
            "mdm.supplier sample (if exists)",
            "SELECT TOP 10 * FROM [mdm].[supplier]",
        )

        _run(
            cur,
            "ecc.zsupp_code_mstr sample (if exists)",
            "SELECT TOP 10 * FROM [ecc].[zsupp_code_mstr]",
        )

        _run(
            cur,
            "supplier short-name lookup (if exists)",
            "SELECT TOP 10 * FROM [mdm].[supplier]",
        )

        # Per-supplier OTD computation — exact replica of API logic
        _run(
            cur,
            "Per-supplier OTD via PO bridge (replica of /supplier-health query)",
            """
            SELECT TOP 50
                ISNULL(s.lifnr,'') AS supplier_code,
                ISNULL(s.name1,'') AS supplier,
                COUNT_BIG(*) AS po_lines_total,
                SUM(CASE WHEN TRY_CONVERT(date, CAST(po.po_final_create_date AS varchar(8)), 112)
                             <= TRY_CONVERT(date, CAST(po.po_line_creation_date AS varchar(8)), 112)
                         THEN 1 ELSE 0 END) AS po_lines_on_time
            FROM [ecc].[zspm_shortages] AS s
            INNER JOIN [scm].[rpt_purchase_orders] AS po
                ON LTRIM(RTRIM(ISNULL(s.ebeln, ''))) = LTRIM(RTRIM(ISNULL(po.po_number, '')))
               AND LTRIM(RTRIM(ISNULL(s.ebelp, ''))) = LTRIM(RTRIM(ISNULL(po.po_line, '')))
            WHERE LTRIM(RTRIM(ISNULL(s.lifnr, ''))) <> ''
              AND po.po_final_create_date IS NOT NULL
              AND po.po_line_creation_date IS NOT NULL
            GROUP BY s.lifnr, s.name1
            ORDER BY po_lines_total DESC
            """,
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
