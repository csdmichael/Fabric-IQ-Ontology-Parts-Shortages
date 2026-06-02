"""Quick inspection of actual lakehouse IDs vs. what's in fabric-agent-prompts.json.

Pulls top suppliers, plants, materials, customers from the live lakehouse so
we can rewrite the prompts registry to use values that exist in the data.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Reuse the API's existing SQL helper so we hit the same endpoint the dashboard does.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))

from onelake_sql import get_client  # type: ignore


def _q(label: str, sql: str) -> None:
    print(f"\n===== {label} =====")
    try:
        rows = get_client().query(sql, ttl=0.0)
        if not rows:
            print("  (no rows)")
            return
        for r in rows[:25]:
            print(" ", r)
    except Exception as e:  # noqa: BLE001
        print(f"  ERROR: {type(e).__name__}: {e}")


def main() -> None:
    _q(
        "top 10 open shortages by gap_qty (real IDs)",
        """
        SELECT TOP 10 shortage_id, material AS part_number, plant, supplier_code, ztype AS severity,
               (demand_qty - supply_qty) AS gap_qty
        FROM ecc.zspm_shortages
        WHERE done_code IS NULL OR done_code = ''
        ORDER BY (demand_qty - supply_qty) DESC
        """,
    )
    _q(
        "open shortages per plant",
        """
        SELECT plant, COUNT(*) AS open_shortages
        FROM ecc.zspm_shortages
        WHERE done_code IS NULL OR done_code = ''
        GROUP BY plant
        ORDER BY COUNT(*) DESC
        """,
    )
    _q(
        "top 10 suppliers by open shortage count",
        """
        SELECT TOP 10 supplier_code, COUNT(*) AS open_shortages
        FROM ecc.zspm_shortages
        WHERE done_code IS NULL OR done_code = ''
        GROUP BY supplier_code
        ORDER BY COUNT(*) DESC
        """,
    )
    _q(
        "ztype distribution (open)",
        """
        SELECT ztype, COUNT(*) AS n
        FROM ecc.zspm_shortages
        WHERE done_code IS NULL OR done_code = ''
        GROUP BY ztype
        ORDER BY COUNT(*) DESC
        """,
    )
    _q(
        "top 10 customers by open shortage count",
        """
        SELECT TOP 10 customer_name, COUNT(*) AS open_shortages
        FROM ecc.zspm_shortages
        WHERE (done_code IS NULL OR done_code = '')
          AND customer_name IS NOT NULL AND customer_name <> ''
        GROUP BY customer_name
        ORDER BY COUNT(*) DESC
        """,
    )
    _q(
        "tables in ecc + ml schemas",
        """
        SELECT TABLE_SCHEMA, TABLE_NAME
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA IN ('ecc','ml','dbo')
        ORDER BY TABLE_SCHEMA, TABLE_NAME
        """,
    )
    _q(
        "columns in ecc.zspm_shortages",
        """
        SELECT COLUMN_NAME, DATA_TYPE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA='ecc' AND TABLE_NAME='zspm_shortages'
        ORDER BY ORDINAL_POSITION
        """,
    )


if __name__ == "__main__":
    main()
