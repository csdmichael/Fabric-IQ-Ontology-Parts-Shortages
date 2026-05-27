"""Quick smoke test for the rewritten get_supplier_health()."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))

from onelake_queries import get_supplier_health  # noqa: E402


def main() -> int:
    rows = get_supplier_health()
    print(f"rows: {len(rows)}")
    print(f"{'supplier':<28} | OTD     | Q    | open | codes | poLines | band")
    print("-" * 90)
    for r in rows:
        print(
            f"{r['supplier']:<28} | "
            f"{r['otd'] * 100:5.1f}% | "
            f"{r['qualityScore'] * 100:3.0f}% | "
            f"{r['openShortages']:>4} | "
            f"{r.get('supplierCodesCount', 0):>5} | "
            f"{r.get('otdSampleSize', 0):>7} | "
            f"{r['riskBand']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
