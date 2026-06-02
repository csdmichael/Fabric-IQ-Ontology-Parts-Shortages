"""Export the 20 Lakehouse INPUT tables to CSV under ``fabric/data/inputs/``.

The canonical list of input tables lives in
``fabric/config/onelake-table-descriptions.json`` (entries where
``category == "input"`` -- displayOrder 1..20 across the
``ecc``, ``eng``, ``mdm``, ``quality`` and ``scm`` schemas).

The script connects to the Fabric Lakehouse SQL endpoint with
``DefaultAzureCredential`` (the same auth path the FastAPI service uses),
streams each ``SELECT *`` result via ``cursor.fetchmany`` so we never buffer
an entire table in memory, and writes RFC-4180-compatible UTF-8 CSV files
(one per table) named ``<schema>.<table>.csv``.

Usage::

    python scripts/export_input_tables_to_csv.py
    python scripts/export_input_tables_to_csv.py --only ecc.zspm_shortages,mdm.supplier
    python scripts/export_input_tables_to_csv.py --limit 5000      # cap rows per table
    python scripts/export_input_tables_to_csv.py --out some/other/dir
    python scripts/export_input_tables_to_csv.py --dry-run         # just list what would run
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

# Imported after sys.path fix -- onelake_sql lives under api/.
from onelake_sql import OneLakeClient, OneLakeUnavailable  # noqa: E402

DESCRIPTIONS_FILE = ROOT / "fabric" / "config" / "onelake-table-descriptions.json"
DEFAULT_OUTPUT_DIR = ROOT / "fabric" / "data" / "inputs"

# Fetch in batches so memory stays bounded for the largest tables.
FETCH_BATCH = 5_000

# Identifier guard for the values we splice into T-SQL (schemas + table names
# come from a checked-in config file, so this is belt-and-braces).
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _load_input_tables() -> list[dict[str, Any]]:
    if not DESCRIPTIONS_FILE.exists():
        raise SystemExit(f"Missing descriptions file: {DESCRIPTIONS_FILE}")
    payload = json.loads(DESCRIPTIONS_FILE.read_text(encoding="utf-8-sig"))
    tables = payload.get("tables") or []
    inputs = [t for t in tables if (t.get("category") or "").lower() == "input"]
    inputs.sort(key=lambda t: int(t.get("displayOrder") or 0))
    return inputs


def _split_qualified(qualified: str) -> tuple[str, str]:
    schema, _, table = qualified.partition(".")
    if not table:
        raise SystemExit(f"Table name '{qualified}' is not schema-qualified")
    return schema, table


def _quote_ident(schema: str, table: str) -> str:
    for part in (schema, table):
        if not _IDENT_RE.match(part):
            raise SystemExit(f"Refusing to query unsafe identifier '{schema}.{table}'")
    return f"[{schema}].[{table}]"


def _to_csv_cell(value: Any) -> Any:
    """Coerce DB-API values into a stable CSV-friendly representation."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        # Preserve exact text representation (no float rounding).
        return format(value, "f")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return value


def _human_bytes(n: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    f = float(n)
    for u in units:
        if f < 1024 or u == units[-1]:
            return f"{f:,.1f} {u}"
        f /= 1024
    return f"{n} B"


def _export_one(
    client: OneLakeClient,
    qualified: str,
    out_path: Path,
    limit: int | None,
) -> tuple[int, int]:
    schema, table = _split_qualified(qualified)
    sql = f"SELECT * FROM {_quote_ident(schema, table)}"
    if limit is not None:
        # T-SQL TOP keeps the streaming cursor; OFFSET/FETCH would need an
        # ORDER BY which we don't have a stable key for across 20 schemas.
        sql = f"SELECT TOP {int(limit)} * FROM {_quote_ident(schema, table)}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".part")

    started = time.monotonic()
    rows_written = 0

    # Use the client's private _connect() helper so we get the same
    # DefaultAzureCredential + ODBC18 + token-cache wiring as the API.
    with client._connect() as conn:  # noqa: SLF001 -- intentional reuse
        cursor = conn.cursor()
        cursor.execute(sql)
        columns = [col[0] for col in cursor.description or []]
        if not columns:
            raise SystemExit(f"{qualified}: no columns returned (does the table exist?)")

        with tmp_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
            writer.writerow(columns)
            while True:
                batch = cursor.fetchmany(FETCH_BATCH)
                if not batch:
                    break
                writer.writerows([_to_csv_cell(v) for v in row] for row in batch)
                rows_written += len(batch)

    tmp_path.replace(out_path)
    elapsed = time.monotonic() - started
    size = out_path.stat().st_size
    print(
        f"  ok  {qualified:<32} rows={rows_written:>9,}  "
        f"size={_human_bytes(size):>11}  in {elapsed:>5.1f}s"
    )
    return rows_written, size


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Output directory (default: {DEFAULT_OUTPUT_DIR.relative_to(ROOT)})",
    )
    ap.add_argument(
        "--only",
        default="",
        help="Comma-separated subset of qualified table names to export "
             "(e.g. 'ecc.zspm_shortages,mdm.supplier')",
    )
    ap.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap rows per table via SELECT TOP N. Omit for full export.",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="List the tables that would be exported and exit.",
    )
    args = ap.parse_args(list(argv) if argv is not None else None)

    inputs = _load_input_tables()
    if not inputs:
        print("No input tables found in descriptions file", file=sys.stderr)
        return 1

    if args.only:
        wanted = {n.strip().lower() for n in args.only.split(",") if n.strip()}
        inputs = [t for t in inputs if str(t.get("tableName", "")).lower() in wanted]
        if not inputs:
            print(f"--only filter matched zero tables", file=sys.stderr)
            return 1

    print(f"Target dir : {args.out.relative_to(ROOT) if args.out.is_absolute() and ROOT in args.out.parents else args.out}")
    print(f"Tables     : {len(inputs)}" + (f" (TOP {args.limit:,} each)" if args.limit else " (full export)"))
    for t in inputs:
        print(f"  - {t['tableName']:<32} {t.get('description', '')}")

    if args.dry_run:
        print("\n--dry-run: not querying the lakehouse.")
        return 0

    try:
        client = OneLakeClient()
    except OneLakeUnavailable as exc:
        print(f"Could not init OneLakeClient: {exc}", file=sys.stderr)
        return 2

    print(f"\nLakehouse  : {client.database} @ {client.server}\n")

    total_rows = 0
    total_bytes = 0
    failures: list[tuple[str, str]] = []
    overall_started = time.monotonic()

    for t in inputs:
        qualified = str(t["tableName"])
        schema, table = _split_qualified(qualified)
        out_path = args.out / f"{schema}.{table}.csv"
        try:
            rows, size = _export_one(client, qualified, out_path, args.limit)
        except Exception as exc:  # noqa: BLE001 -- surface and continue
            print(f"  FAIL {qualified:<32} {exc}", file=sys.stderr)
            failures.append((qualified, str(exc)))
            continue
        total_rows += rows
        total_bytes += size

    overall = time.monotonic() - overall_started
    print(
        f"\nDone in {overall:.1f}s -- {len(inputs) - len(failures)}/{len(inputs)} tables, "
        f"{total_rows:,} rows, {_human_bytes(total_bytes)}"
    )
    if failures:
        print("\nFailures:", file=sys.stderr)
        for name, err in failures:
            print(f"  - {name}: {err}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
