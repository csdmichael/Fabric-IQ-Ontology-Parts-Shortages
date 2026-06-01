"""Standalone regenerator for the single `ecc.zspm_shortages` table.

The full `scripts/generate_scaled_lakehouse_data.py` `main()` has signature
drift across several builder functions (`build_suppliers`,
`build_zsupp_code_mstr`, ...) -- it builds every table in memory before
honoring `--only`, so a partial regen via that entrypoint currently fails
during the in-memory build phase.

We only need to rewrite the ztype distribution on `ecc.zspm_shortages`, so
this script calls just `build_zspm_shortages` (which IS correct after the
line-591 fix) and writes it back to OneLake Delta with `mode=overwrite`.

Run:
    az login
    python scripts/_regen_zspm_shortages_only.py --shortages 5000

Verify after:
    python scripts/_check_distributions.py
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

from azure.identity import DefaultAzureCredential
from deltalake import write_deltalake

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

# Import from the existing module so we inherit the line-591 fix.
from generate_scaled_lakehouse_data import (  # type: ignore  # noqa: E402
    build_zspm_shortages,
    _load_target,
    _storage_options,
    _table_uri,
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--shortages", type=int, default=5000)
    p.add_argument("--parts", type=int, default=2000)
    p.add_argument("--suppliers", type=int, default=500)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--workspace-id", default=None)
    p.add_argument("--lakehouse-id", default=None)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    random.seed(args.seed)

    tgt = _load_target()
    workspace_id = args.workspace_id or tgt["workspaceId"]
    lakehouse_id = args.lakehouse_id or tgt["fabricItems"]["lakehouseId"]

    print(f"[regen-zspm] workspace={workspace_id}")
    print(f"[regen-zspm] lakehouse={lakehouse_id}")
    print(f"[regen-zspm] generating {args.shortages:,} rows...")

    parts = [f"M{100000 + i:07d}" for i in range(args.parts)]
    suppliers_codes = [f"S{100000 + i:06d}" for i in range(args.suppliers)]

    tbl = build_zspm_shortages(args.shortages, parts=parts, suppliers=suppliers_codes)
    print(f"[regen-zspm]   built {tbl.num_rows:,} rows x {len(tbl.column_names)} cols")

    # Quick sanity check: ztype distribution
    import pyarrow.compute as pc
    ztypes = tbl.column("ztype")
    counts = pc.value_counts(ztypes)
    dist: dict[str, int] = {}
    for entry in counts.to_pylist():
        dist[str(entry["values"])] = int(entry["counts"])
    print(f"[regen-zspm]   ztype distribution: {json.dumps(dist, sort_keys=True)}")
    expected = {"BRICKRED", "BLACK", "RED", "YELLOW", "GREEN"}
    if set(dist.keys()) != expected:
        print(
            f"[regen-zspm] ERROR: ztype values {set(dist.keys())} do not match "
            f"canonical {expected}. Refusing to write."
        )
        return 1

    print("[regen-zspm] acquiring AAD token...")
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://storage.azure.com/.default").token
    storage = _storage_options(token)

    uri = _table_uri(workspace_id, lakehouse_id, "ecc", "zspm_shortages")
    print(f"[regen-zspm] writing -> {uri}")
    t0 = time.time()
    last_err: Exception | None = None
    for attempt in range(1, 5):
        try:
            write_deltalake(
                table_or_uri=uri,
                data=tbl,
                mode="overwrite",
                storage_options=storage,
                schema_mode="overwrite",
            )
            last_err = None
            break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            print(f"[regen-zspm]   attempt {attempt} failed: {exc}")
            time.sleep(10 * attempt)
    if last_err is not None:
        raise last_err
    print(f"[regen-zspm] done in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
