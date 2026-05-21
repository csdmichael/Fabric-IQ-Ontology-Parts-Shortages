"""Probe the Fabric DW queryinsights schema to fix pipelineHealth."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "api"))

from onelake_sql import get_client  # noqa: E402


def main() -> None:
    client = get_client()

    print("=== schemas ===")
    for r in client.query(
        "SELECT DISTINCT TABLE_SCHEMA FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_SCHEMA",
        ttl=60,
    ):
        print(" -", r["TABLE_SCHEMA"])

    print()
    print("=== queryinsights tables ===")
    rows = client.query(
        """
        SELECT TABLE_SCHEMA, TABLE_NAME
        FROM INFORMATION_SCHEMA.TABLES
        WHERE LOWER(TABLE_SCHEMA) = 'queryinsights'
        ORDER BY TABLE_NAME
        """,
        ttl=60,
    )
    for r in rows:
        print(f"  - {r['TABLE_SCHEMA']}.{r['TABLE_NAME']}")

    if not rows:
        print("  (no queryinsights schema visible to this principal)")
        return

    print()
    for r in rows:
        schema = r["TABLE_SCHEMA"]
        table = r["TABLE_NAME"]
        print(f"=== columns: {schema}.{table} ===")
        cols = client.query(
            """
            SELECT COLUMN_NAME, DATA_TYPE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
            ORDER BY ORDINAL_POSITION
            """,
            params=[schema, table],
            ttl=60,
        )
        for c in cols:
            print(f"  - {c['COLUMN_NAME']:<32} {c['DATA_TYPE']}")
        print()


if __name__ == "__main__":
    main()
