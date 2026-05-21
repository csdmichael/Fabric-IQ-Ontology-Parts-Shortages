"""Quick smoke for list_known_tables + read_table_rows."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

import onelake_queries  # noqa: E402


def main() -> None:
    tbls = onelake_queries.list_known_tables()
    print(f"total physical tables visible to API: {len(tbls)}")
    for t in tbls:
        print(f"  {t['logicalName']:<36} rows={t['rowCount']:<6} cols={len(t['columns'])}")

    print()
    print("=== sample rows from ecc.zspm_shortages (page 1, 3 rows) ===")
    res = onelake_queries.read_table_rows("ecc.zspm_shortages", page=1, page_size=3)
    print(json.dumps(res, indent=2, default=str)[:2000])

    print()
    print("=== sample rows from mdm.supplier (page 1, 3 rows) ===")
    res = onelake_queries.read_table_rows("mdm.supplier", page=1, page_size=3)
    print(json.dumps(res, indent=2, default=str)[:1500])


if __name__ == "__main__":
    main()
