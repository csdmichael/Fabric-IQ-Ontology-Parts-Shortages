"""Validate that the v2 lakehouse contains every (schema, table, column) the
ML notebooks expect. Writes a JSON report to stdout that flags any missing
pieces; the design + prediction notebooks both consume the same source
tables so a single sweep covers both.

Usage:  python scripts/_verify_ml_v2_tables.py
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from typing import Any

import pyodbc
from azure.identity import DefaultAzureCredential

ROOT = Path(__file__).resolve().parent.parent
TARGET = json.loads((ROOT / "deployments" / "config" / "deployment.target.json").read_text("utf-8-sig"))
SERVER = TARGET["fabricItems"]["lakehouseSqlEndpoint"]
DB = TARGET["fabricItems"]["lakehouse"]

# Tables + columns the notebooks expect (post v2 migration).
EXPECTED = {
    # zspm_shortages now also needs ekgrp + eknam (buyer group categoricals)
    # and ebeln + ebelp (PO key) so the joins land.
    ("ecc", "zspm_shortages"): [
        "zshortno", "matnr", "werks", "lifnr", "name1", "maktx", "ztype",
        "zdone_cd", "shrt_qty", "gap", "menge", "sup_qty", "plifz", "eindt",
        "shortdate", "ekgrp", "eknam", "ebeln", "ebelp",
    ],
    # marc now provides safety_stock / reorder_point / max_stock numerics.
    ("ecc", "marc"): ["matnr", "werks", "eisbe", "minbe", "mabst"],
    # mbew lost salk3 - only lbkum remains.
    ("ecc", "mbew"): ["matnr", "bwkey", "lbkum"],
    ("ecc", "mdkp"): [],
    ("ecc", "zmmforecast"): ["matnr", "werks", "cons"],
    # supplier dim uses supplier_code + commodity_head_text in v2.
    ("mdm", "supplier"): ["supplier_code", "commodity_head_text"],
    # rpt_purchase_orders is at PO-line grain - no matnr.
    ("scm", "rpt_purchase_orders"): ["po_number", "po_line", "po_final_create_date"],
    # rpt_nci_legacy renamed matnr -> part_number.
    ("quality", "rpt_nci_legacy"): ["part_number"],
}


def _token():
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    tok = cred.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
    return struct.pack(f"=I{len(tok)}s", len(tok), tok)


def _connect():
    return pyodbc.connect(
        f"Driver={{ODBC Driver 18 for SQL Server}};Server={SERVER},1433;"
        f"Database={DB};Encrypt=yes;TrustServerCertificate=no;",
        attrs_before={1256: _token()},
    )


def main() -> int:
    print(f"[verify] server = {SERVER}")
    print(f"[verify] db     = {DB}")
    conn = _connect()
    cur = conn.cursor()

    cur.execute(
        "SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_TYPE='BASE TABLE' ORDER BY TABLE_SCHEMA, TABLE_NAME"
    )
    all_tables = [(r[0], r[1]) for r in cur.fetchall()]
    print(f"[verify] discovered {len(all_tables)} BASE TABLEs")
    by_schema: dict[str, list[str]] = {}
    for sch, tbl in all_tables:
        by_schema.setdefault(sch, []).append(tbl)
    for sch in sorted(by_schema):
        print(f"  schema {sch!r}: {len(by_schema[sch])} tables -> {by_schema[sch]}")

    report: dict[str, Any] = {"missing_tables": [], "missing_columns": {}, "ok": []}
    for (sch, tbl), wanted_cols in EXPECTED.items():
        if (sch, tbl) not in all_tables:
            report["missing_tables"].append(f"{sch}.{tbl}")
            print(f"[MISSING] {sch}.{tbl}")
            continue
        cur.execute(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=? AND TABLE_NAME=? ORDER BY ORDINAL_POSITION",
            sch, tbl,
        )
        actual = {r[0].lower() for r in cur.fetchall()}
        missing = [c for c in wanted_cols if c.lower() not in actual]
        if missing:
            report["missing_columns"][f"{sch}.{tbl}"] = {
                "missing": missing,
                "actual": sorted(actual),
            }
            print(f"[MISSING COLS] {sch}.{tbl}: {missing}")
        else:
            report["ok"].append(f"{sch}.{tbl} ({len(actual)} cols)")
            print(f"[ OK ] {sch}.{tbl} ({len(actual)} cols)")

    conn.close()
    out = ROOT / "scripts" / "_verify_ml_v2_tables.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[verify] report -> {out}")
    if report["missing_tables"] or report["missing_columns"]:
        print("[verify] STATUS: ISSUES FOUND")
        return 2
    print("[verify] STATUS: ALL GREEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
