"""Throwaway probe to inspect OneLake column types and sample values."""
from __future__ import annotations

import sys
from pathlib import Path

# Allow `import onelake_sql` from /api
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

import onelake_sql  # noqa: E402


def main() -> None:
    client = onelake_sql.get_client()

    print("=== rpt_purchase_orders date columns (live sample) ===")
    rows = client.query(
        "SELECT TOP 5 po_final_create_date, po_line_creation_date "
        "FROM dbo.rpt_purchase_orders "
        "WHERE po_final_create_date IS NOT NULL",
        ttl=0,
    )
    for row in rows:
        print(row)

    print()
    print("=== zspm_shortages columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'zspm_shortages' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")

    print()
    print("=== zmmforecast columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'zmmforecast' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")

    print()
    print("=== marc columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'marc' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")

    print()
    print("=== mbew columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'mbew' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")

    print()
    print("=== rpt_nci_legacy columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'rpt_nci_legacy' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")

    print()
    print("=== rpt_purchase_orders columns ===")
    rows = client.query(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = 'rpt_purchase_orders' ORDER BY ORDINAL_POSITION",
        ttl=0,
    )
    for row in rows:
        print(f"  {row['COLUMN_NAME']:<32} {row['DATA_TYPE']}")


if __name__ == "__main__":
    main()
