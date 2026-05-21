"""Look at columns and a few values for zspm_shortages to understand status/resolution."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "api"))

from onelake_sql import get_client  # noqa: E402


def main() -> None:
    client = get_client()

    print("=== columns: dbo.zspm_shortages ===")
    cols = client.query(
        """
        SELECT COLUMN_NAME, DATA_TYPE
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'zspm_shortages'
        ORDER BY ORDINAL_POSITION
        """,
        ttl=60,
    )
    for c in cols:
        print(f"  - {c['COLUMN_NAME']:<32} {c['DATA_TYPE']}")

    print()
    print("=== distinct zdone_cd values ===")
    for r in client.query("SELECT DISTINCT ISNULL(zdone_cd, '(null)') AS zdone_cd, COUNT_BIG(*) AS n FROM dbo.zspm_shortages GROUP BY zdone_cd ORDER BY n DESC", ttl=60):
        print(f"  {r['zdone_cd']!r}: {r['n']}")

    print()
    print("=== recommended_path mix across pred_action_recommendation ===")
    for r in client.query("SELECT recommended_path, COUNT_BIG(*) AS n FROM dbo.pred_action_recommendation GROUP BY recommended_path ORDER BY n DESC", ttl=60):
        print(f"  {r['recommended_path']!r}: {r['n']}")

    print()
    print("=== sample feedback store ===")
    try:
        for r in client.query(
            "SELECT TOP 5 * FROM dbo.pred_action_recommendation par INNER JOIN dbo.zspm_shortages s ON s.zshortno = par.shortage_id",
            ttl=60,
        ):
            print(json.dumps({k: str(v) for k, v in r.items() if k in ('shortage_id', 'recommended_path', 'zdone_cd', 'name1', 'matnr', 'werks', 'ztype', 'eindt')}, indent=2))
    except Exception as e:
        print("join failed:", e)


if __name__ == "__main__":
    main()
