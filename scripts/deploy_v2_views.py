"""Materialise the v2 business-ontology views in lh_part_shortages_v2.

Steps:
  1. Connect to the Fabric Lakehouse SQL analytics endpoint via pyodbc+AAD.
  2. Probe that all required source tables exist (ecc.*, ml.*, mdm.*, scm.*,
     quality.*, eng.*). Bail with a clear list if any are missing.
  3. Ensure the `bv` schema exists (T-SQL: no CREATE SCHEMA IF NOT EXISTS).
  4. Execute each vw_*.sql file in dependency order, stripping the file's
     own `CREATE SCHEMA IF NOT EXISTS bv;` line and SQLCMD `GO` separators
     (they are batch terminators for sqlcmd, not statements for pyodbc).

Run from repo root:

    python scripts/deploy_v2_views.py            # check + create
    python scripts/deploy_v2_views.py --probe    # check only, no DDL
    python scripts/deploy_v2_views.py --drop     # DROP each vw_* then re-create
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path

import pyodbc
from azure.identity import AzureCliCredential, ChainedTokenCredential, DefaultAzureCredential

REPO = Path(__file__).resolve().parents[1]
VIEW_DIR = REPO / "fabric" / "ontology" / "v2-business" / "views"

# Dependency order: catalog must exist before clearing_event / clearing_path_option,
# which reference bv.vw_clearing_path_catalog.
VIEW_ORDER = [
    "vw_part.sql",
    "vw_supplier_360.sql",
    "vw_part_shortage_360.sql",
    "vw_clearing_path_catalog.sql",
    "vw_clearing_event.sql",
    "vw_clearing_path_option.sql",
    "vw_machine_build.sql",
    "vw_material_demand_plan.sql",
    "vw_purchase_commitment.sql",
    "vw_quality_signal.sql",
]

# Source tables harvested via grep over views/*.sql.
REQUIRED_TABLES = [
    ("ecc", "zsupp_code_mstr"),
    ("ecc", "zspm_shortages"),
    ("ecc", "zpp_lpr_mch_detl"),
    ("ecc", "zpp_lpr_mch_head"),
    ("ecc", "zpp_lpr_mch_item"),
    ("ecc", "mdkp"),
    ("ecc", "mdtb"),
    ("ecc", "resb"),
    ("ecc", "zmmforecast"),
    ("ecc", "marc"),
    ("ecc", "mbew"),
    ("ecc", "ekko"),
    ("ml", "pred_shortage_insights"),
    ("ml", "pred_shortage_risk"),
    ("ml", "pred_action_recommendation"),
    ("ml", "pred_demand_forecast"),
    ("mdm", "supplier"),
    ("scm", "rpt_purchase_orders"),
    ("quality", "rpt_nci_legacy"),
    ("eng", "zt_iplm_part_pr"),
    ("eng", "zt_iplm_problem_report"),
]

SQL_COPT_SS_ACCESS_TOKEN = 1256
SQL_TOKEN_RESOURCE = "https://database.windows.net/.default"
DRIVER_CANDIDATES = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
)

# Load deployment target.
import json as _json

DT = _json.loads((REPO / "deployments" / "config" / "deployment.target.json").read_text(encoding="utf-8-sig"))
SERVER = DT["fabricItems"]["lakehouseSqlEndpoint"]
DATABASE = DT["fabricItems"].get("lakehouse", "lh_part_shortages_v2")


def _driver() -> str:
    avail = {d.strip() for d in pyodbc.drivers()}
    for c in DRIVER_CANDIDATES:
        if c in avail:
            return c
    raise RuntimeError(f"No supported ODBC driver. Have: {sorted(avail)}")


def _connect() -> pyodbc.Connection:
    cred = ChainedTokenCredential(AzureCliCredential(), DefaultAzureCredential(exclude_interactive_browser_credential=True))
    tok = cred.get_token(SQL_TOKEN_RESOURCE).token.encode("utf-16-le")
    tok_struct = struct.pack(f"=I{len(tok)}s", len(tok), tok)
    conn_str = (
        f"Driver={{{_driver()}}};"
        f"Server={SERVER},1433;"
        f"Database={DATABASE};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    return pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: tok_struct}, timeout=30)


def _existing_tables(conn: pyodbc.Connection) -> set[tuple[str, str]]:
    rows = conn.cursor().execute(
        "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def _existing_schemas(conn: pyodbc.Connection) -> set[str]:
    rows = conn.cursor().execute("SELECT name FROM sys.schemas").fetchall()
    return {r[0] for r in rows}


def probe(conn: pyodbc.Connection) -> bool:
    have = _existing_tables(conn)
    schemas = _existing_schemas(conn)
    print(f"Schemas present: {sorted(schemas)}")
    missing = [t for t in REQUIRED_TABLES if t not in have]
    if missing:
        print(f"\n  MISSING {len(missing)} of {len(REQUIRED_TABLES)} required tables:")
        for s, t in missing:
            print(f"    - {s}.{t}")
        return False
    print(f"\n  OK — all {len(REQUIRED_TABLES)} required source tables present.")
    return True


def _strip_sqlcmd(sql: str) -> list[str]:
    """Return one or more *executable* T-SQL batches from a sqlcmd-style script.

    pyodbc executes one batch per ``cursor.execute`` call, and ``CREATE VIEW``
    must be the first statement of its batch. So we split the source on lines
    that contain only ``GO`` (the sqlcmd terminator), strip the
    PostgreSQL-flavoured ``CREATE SCHEMA IF NOT EXISTS …`` line that the v2
    view DDLs include for documentation but T-SQL can't parse, and drop
    comment-only / whitespace-only batches so the caller only sees real DDL.
    """
    # Remove `CREATE SCHEMA IF NOT EXISTS bv;` (PG-flavoured, invalid T-SQL).
    sql = re.sub(r"CREATE\s+SCHEMA\s+IF\s+NOT\s+EXISTS\s+\w+\s*;\s*\n?", "", sql, flags=re.IGNORECASE)
    # Split on lines that are only `GO` (case-insensitive, optional whitespace).
    parts = re.split(r"(?im)^\s*GO\s*$", sql)
    out: list[str] = []
    for raw in parts:
        if not raw or not raw.strip():
            continue
        # Drop lines that are entirely T-SQL line comments. If nothing
        # executable remains, skip the batch — comment-only batches succeed
        # silently in pyodbc but pollute the log with bogus "created" lines.
        executable = []
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            executable.append(line)
        if not executable:
            continue
        out.append(raw.strip())
    return out


def ensure_schema(conn: pyodbc.Connection, name: str) -> None:
    cur = conn.cursor()
    if name in _existing_schemas(conn):
        print(f"  schema '{name}' already exists")
        return
    cur.execute(f"CREATE SCHEMA {name}")
    conn.commit()
    print(f"  created schema '{name}'")


def drop_views(conn: pyodbc.Connection) -> None:
    cur = conn.cursor()
    # Reverse dep order. vw_machine_build owns a sibling view (vw_machine_build_part)
    # so add it explicitly.
    extra = {"vw_machine_build.sql": ["vw_machine_build_part"]}
    for fname in VIEW_ORDER[::-1]:
        view_names = [fname.removesuffix(".sql"), *extra.get(fname, [])]
        for vn in view_names:
            _drop_bv_object(cur, conn, vn)


def _drop_bv_object(cur: pyodbc.Cursor, conn: pyodbc.Connection, name: str) -> None:
    """Drop bv.<name> regardless of whether it currently exists as a VIEW or a TABLE.

    A prior Spark/Delta experiment may have materialised ``bv.vw_*`` as a
    managed table; in that case ``CREATE OR ALTER VIEW`` errors with
    "Cannot perform alter on 'bv.<name>' because it is an incompatible object
    type". We can't know the object type from a single DROP statement, so try
    both forms and report whichever one succeeds.
    """
    dropped_any = False
    for kind in ("VIEW", "TABLE"):
        try:
            cur.execute(f"DROP {kind} IF EXISTS bv.{name}")
            conn.commit()
            dropped_any = True
            print(f"  dropped {kind.lower()} bv.{name} (if it existed)")
        except pyodbc.Error as exc:
            print(f"  (note) DROP {kind} bv.{name} raised: {exc}")
    if not dropped_any:
        # Both DROPs raised — surface a single clear message.
        print(f"  (warn) could not drop bv.{name} as either view or table")


def create_views(conn: pyodbc.Connection) -> None:
    cur = conn.cursor()
    for fname in VIEW_ORDER:
        path = VIEW_DIR / fname
        batches = _strip_sqlcmd(path.read_text(encoding="utf-8"))
        view_name = fname.removesuffix(".sql")
        for idx, ddl in enumerate(batches, 1):
            tag = f"bv.{view_name}" if len(batches) == 1 else f"bv.{view_name} [batch {idx}/{len(batches)}]"
            try:
                cur.execute(ddl)
                conn.commit()
                print(f"  created {tag}")
            except pyodbc.Error as exc:
                print(f"\n  FAILED {tag}: {exc}\n--- SQL ---\n{ddl}\n--- END ---")
                raise


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="Check tables only; do not run DDL.")
    ap.add_argument("--drop", action="store_true", help="DROP each bv.vw_* before CREATE.")
    ap.add_argument(
        "--drop-only",
        action="store_true",
        help="DROP each bv.vw_* and exit (no CREATE). Use before Spark materialisation.",
    )
    args = ap.parse_args()

    print(f"Server   : {SERVER}")
    print(f"Database : {DATABASE}")
    print()

    with _connect() as conn:
        if args.drop_only:
            drop_views(conn)
            print("\nDone (drop-only).")
            return 0
        if not probe(conn):
            return 2
        if args.probe:
            return 0
        print()
        ensure_schema(conn, "bv")
        if args.drop:
            print()
            drop_views(conn)
        print()
        create_views(conn)
    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
