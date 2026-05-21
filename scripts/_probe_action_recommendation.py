"""Inspect pred_action_recommendation schema + sample rows for actionMixQueue."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "api"))

from onelake_sql import get_client  # noqa: E402


def main() -> None:
    client = get_client()

    print("=== columns: dbo.pred_action_recommendation ===")
    cols = client.query(
        """
        SELECT COLUMN_NAME, DATA_TYPE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'pred_action_recommendation'
        ORDER BY ORDINAL_POSITION
        """,
        ttl=60,
    )
    for c in cols:
        print(f"  - {c['COLUMN_NAME']:<32} {c['DATA_TYPE']}")

    print()
    print("=== first 5 rows ===")
    rows = client.query(
        "SELECT TOP 5 * FROM dbo.pred_action_recommendation",
        ttl=60,
    )
    for r in rows:
        print(json.dumps(r, default=str, indent=2))


if __name__ == "__main__":
    main()
