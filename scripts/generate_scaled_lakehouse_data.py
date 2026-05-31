"""Generate scaled synthetic data for the Fabric IQ Parts Shortages
schema-enabled lakehouse and write it directly to OneLake as Delta tables.

Layout (matches `fabric/ontology/entities/entities/*.json` + the
deployment.target.json schema list ecc / eng / mdm / quality / scm):

    ecc/zspm_shortages, ecc/marc, ecc/mbew, ecc/mdkp, ecc/mdtb,
    ecc/ekko, ecc/resb, ecc/vbap, ecc/zmmforecast,
    ecc/zpp_lpr_mch_detl, ecc/zpp_lpr_mch_head, ecc/zpp_lpr_mch_item,
    ecc/zpp_lpr_pom, ecc/zpp_lpr_product, ecc/zsupp_code_mstr,
    eng/zt_iplm_part_pr, eng/zt_iplm_problem_report,
    mdm/supplier,
    quality/rpt_nci_legacy,
    scm/rpt_purchase_orders

Scale defaults (sized for an F2 / F4 Fabric SKU sandbox; mimics prod
distribution shape without millions of rows):

    --shortages 5000  --parts 2000  --suppliers 500  --pos 50000
    --forecasts 50000

Auth: DefaultAzureCredential (uses `az login`).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import string
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
from azure.identity import DefaultAzureCredential
from deltalake import write_deltalake

# ---------------------------------------------------------------------------
# Deployment target
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]
TARGET_PATH = ROOT / "deployments" / "config" / "deployment.target.json"


def _load_target() -> dict:
    return json.loads(TARGET_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# OneLake URIs + auth
# ---------------------------------------------------------------------------

def _table_uri(workspace_id: str, lakehouse_id: str, schema: str, table: str) -> str:
    return (
        f"abfss://{workspace_id}@onelake.dfs.fabric.microsoft.com/"
        f"{lakehouse_id}/Tables/{schema}/{table}"
    )


def _storage_options(token: str) -> dict[str, str]:
    # Limit the deltalake/object_store retry storm — on Windows the default
    # `max_retries=10` blows past the ephemeral port range when probing
    # _delta_log/_last_checkpoint on a brand-new table.
    return {
        "bearer_token": token,
        "use_fabric_endpoint": "true",
        "max_retries": "2",
        "retry_backoff_initial": "500ms",
        "retry_backoff_max": "5s",
        "timeout": "60s",
        "connect_timeout": "30s",
    }


# ---------------------------------------------------------------------------
# Reference dimension generators (small)
# ---------------------------------------------------------------------------

PLANTS = [f"P{1000 + i:04d}" for i in range(20)]
BUYER_GROUPS = [f"BG{i:03d}" for i in range(40)]
BUYER_GROUP_NAMES = [
    "Mechanical", "Electrical", "Hydraulics", "Avionics", "Structures",
    "Composites", "Fasteners", "Castings", "Forgings", "Machined",
    "Subassemblies", "Wire Harness", "PCB Assembly", "Optics", "Sensors",
    "Actuators", "Engines", "Power Systems", "Thermal Mgmt", "Test Equipment",
]
ACTION_PATHS = [
    "EXPEDITE_PO", "FIND_ALTERNATE_SUPPLIER", "USE_SUBSTITUTE_PART",
    "ESCALATE_TO_BUYER", "SPLIT_SHIPMENT", "RELEASE_FROM_INVENTORY",
    "REOPEN_MRP", "WAIT_PER_FORECAST",
]
SUPPLIER_NAMES_TEMPLATES = [
    "Aero {city} Mfg", "{city} Precision", "{city} Industries",
    "Northrop {city}", "{city} Components", "{city} Forge",
    "{city} Machine Works", "Pacific {city}",
]
CITIES = [
    "Denver", "Boise", "Tucson", "Reno", "Spokane", "Fresno", "Mesa",
    "Wichita", "Tulsa", "Mobile", "Omaha", "Tampa", "Akron", "Erie",
    "Salem", "Boulder", "Plano", "Tempe", "Eugene", "Macon",
]


def _rand_alpha(n: int) -> str:
    return "".join(random.choices(string.ascii_uppercase, k=n))


def _rand_date(start: datetime, end: datetime) -> datetime:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, max(delta, 1)))


# ---------------------------------------------------------------------------
# Table builders — return (pa.Table, schema_name)
# ---------------------------------------------------------------------------

def build_suppliers(n: int) -> pa.Table:
    rows = []
    for i in range(n):
        city = random.choice(CITIES)
        rows.append({
            "supplier_code": f"S{100000 + i:06d}",
            "supplier_business_mgr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "sqad_grp_lead_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "commodity_head_text": random.choice(BUYER_GROUP_NAMES),
            "commodity_sub_head_text": random.choice(BUYER_GROUP_NAMES),
            "scm_lead_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "strat_commodity_mgr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "supplier_engnr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
        })
    return pa.Table.from_pylist(rows)


def build_zsupp_code_mstr() -> pa.Table:
    rows = [
        {"zcode": "A01", "zdesc": "Active - Performing"},
        {"zcode": "A02", "zdesc": "Active - At Risk"},
        {"zcode": "A03", "zdesc": "Active - Watchlist"},
        {"zcode": "H01", "zdesc": "Hold - Quality"},
        {"zcode": "H02", "zdesc": "Hold - Delivery"},
        {"zcode": "I01", "zdesc": "Inactive - Terminated"},
        {"zcode": "I02", "zdesc": "Inactive - Suspended"},
        {"zcode": "N01", "zdesc": "New - Onboarding"},
    ]
    return pa.Table.from_pylist(rows)


def build_marc(parts: list[str]) -> pa.Table:
    rows = []
    for matnr in parts:
        for werks in random.sample(PLANTS, k=random.randint(1, 3)):
            rows.append({
                "matnr": matnr,
                "werks": werks,
                "eisbe": float(random.randint(0, 500)),
                "minbe": float(random.randint(0, 200)),
                "mabst": float(random.randint(100, 5000)),
                "ekgrp": random.choice(BUYER_GROUPS),
            })
    return pa.Table.from_pylist(rows)


def build_mbew(parts: list[str]) -> pa.Table:
    rows = [{
        "matnr": matnr,
        "bwkey": random.choice(PLANTS),
        "lbkum": float(random.randint(0, 10000)),
    } for matnr in parts]
    return pa.Table.from_pylist(rows)


def build_mdkp(n: int) -> pa.Table:
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=180)
    for i in range(n):
        rows.append({
            "dtart": random.choice(["NB", "ND", "VB"]),
            "dtnum": f"MRP{i:08d}",
            "matnr": f"M{100000 + random.randint(0, 1999):07d}",
            "plwrk": random.choice(PLANTS),
            "dsdat": _rand_date(start, datetime.now(timezone.utc)),
        })
    return pa.Table.from_pylist(rows)


def build_mdtb(n: int) -> pa.Table:
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=180)
    end = datetime.now(timezone.utc) + timedelta(days=90)
    for i in range(n):
        rows.append({
            "dtnum": f"MRP{random.randint(0, n // 5):08d}",
            "wrk02": random.choice(PLANTS),
            "mng01": float(random.randint(1, 1000)),
            "dat01": _rand_date(start, end),
            "dtpos": f"{i:05d}",
            "plumi": random.choice(["+", "-"]),
            "delnr": f"D{random.randint(1000000, 9999999)}",
            "delps": f"{random.randint(10, 990):03d}",
            "delet": f"{random.randint(1, 9):04d}",
            "umdat": _rand_date(start, end),
            "delkz": random.choice(["BA", "BE", "LA", "PA", ""]),
            "baart": random.choice(["NB", "UB", "FO"]),
        })
    return pa.Table.from_pylist(rows)


def build_ekko(n: int) -> pa.Table:
    return pa.Table.from_pylist([
        {"ebeln": f"45{i:08d}"} for i in range(n)
    ])


def build_resb(n: int) -> pa.Table:
    rows = []
    for i in range(n):
        rows.append({
            "matnr": f"M{100000 + random.randint(0, 1999):07d}",
            "aufnr": f"WO{random.randint(1000000, 9999999)}",
            "plnum": f"PL{random.randint(100000, 999999)}",
            "rsnum": f"{i:010d}",
            "rspos": f"{random.randint(1, 999):04d}",
            "lgort": random.choice(["0001", "0002", "0010", "0050"]),
            "bdart": random.choice(["AR", "SB"]),
            "wempf": _rand_alpha(8),
        })
    return pa.Table.from_pylist(rows)


def build_vbap(n: int) -> pa.Table:
    rows = []
    for i in range(n):
        rows.append({
            "pstyv": random.choice(["TAN", "TAP", "TANN"]),
            "vbeln": f"55{i:08d}",
            "posnr": f"{(i % 10 + 1) * 10:06d}",
        })
    return pa.Table.from_pylist(rows)


def build_zmmforecast(parts: list[str], n: int) -> pa.Table:
    rows = []
    for _ in range(n):
        rows.append({
            "matnr": random.choice(parts),
            "werks": random.choice(PLANTS),
            "cons": float(random.randint(0, 5000)),
            "eisbe": float(random.randint(0, 500)),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_head(n: int) -> pa.Table:
    rows = []
    for i in range(n):
        rows.append({
            "knum": f"K{i:08d}",
            "fcid": f"FC{random.randint(100000, 999999)}",
            "vbeln_vauf": f"55{random.randint(0, n):08d}",
            "configtype": random.choice(["BASE", "OPTION", "VARIANT"]),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_detl(n_head: int) -> pa.Table:
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=90)
    end = datetime.now(timezone.utc) + timedelta(days=60)
    milestones = ["MS_KICKOFF", "MS_PARTS_AVAIL", "MS_ASSEMBLY", "MS_TEST", "MS_SHIP"]
    for i in range(n_head * 3):
        rows.append({
            "inactive": random.choice(["X", ""]),
            "knum": f"K{random.randint(0, n_head - 1):08d}",
            "milestone": random.choice(milestones),
            "milestone_date": _rand_date(start, end),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_item(n_head: int) -> pa.Table:
    rows = []
    for i in range(n_head * 4):
        knum = f"K{random.randint(0, n_head - 1):08d}"
        rows.append({
            "knum": knum,
            "parentknum": knum if random.random() > 0.3 else f"K{random.randint(0, n_head - 1):08d}",
            "ben": _rand_alpha(4),
            "pom": f"POM{random.randint(1000, 9999)}",
            "product": f"PR{random.randint(100, 999)}",
            "vbelp": f"{(i % 10 + 1) * 10:06d}",
            "serialnum": f"SN{random.randint(10000000, 99999999)}",
            "ship_compl": random.choice(["X", ""]),
            "zposition": f"{random.randint(10, 990):04d}",
            "inactive": random.choice(["X", ""]),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_pom() -> pa.Table:
    rows = [{
        "pom": f"POM{1000 + i:04d}",
        "description": f"Production Operation Module {i + 1}",
    } for i in range(40)]
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_product() -> pa.Table:
    return pa.Table.from_pylist([
        {"product": f"PR{100 + i:03d}"} for i in range(50)
    ])


def build_rpt_purchase_orders(n: int, suppliers: list[str]) -> pa.Table:
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=365)
    end = datetime.now(timezone.utc)
    for i in range(n):
        bg_idx = random.randint(0, len(BUYER_GROUPS) - 1)
        rows.append({
            "po_number": f"45{i:08d}",
            "po_line": f"{(i % 10 + 1) * 10:06d}",
            "po_final_create_date": _rand_date(start, end),
            "po_line_creation_date": _rand_date(start, end),
            "buyer_group": BUYER_GROUPS[bg_idx],
            "buyer_group_name": BUYER_GROUP_NAMES[bg_idx % len(BUYER_GROUP_NAMES)],
            "loekz": "" if random.random() > 0.05 else "X",
            "open_qty": float(random.randint(0, 500)),
        })
    return pa.Table.from_pylist(rows)


def build_rpt_nci_legacy(n: int, parts: list[str]) -> pa.Table:
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=365)
    end = datetime.now(timezone.utc)
    for i in range(n):
        rows.append({
            "iqms_id": f"NCI{i:08d}",
            "part_number": random.choice(parts),
            "date_opened": _rand_date(start, end),
            "is_closed": random.random() > 0.4,
        })
    return pa.Table.from_pylist(rows)


def build_zt_iplm_problem_report(n: int) -> pa.Table:
    states = ["Open", "Under Review", "Resolved", "Closed", "Deferred"]
    priorities = ["P1", "P2", "P3", "P4"]
    reasons = [
        "Quality Defect", "Late Delivery", "Wrong Part Shipped",
        "Documentation Issue", "Engineering Change", "Supplier Capacity",
        "Material Shortage Upstream", "Test Failure",
    ]
    rows = [{
        "name": f"PR{i:08d}",
        "state": random.choice(states),
        "priority": random.choice(priorities),
        "reason": random.choice(reasons),
    } for i in range(n)]
    return pa.Table.from_pylist(rows)


def build_zt_iplm_part_pr(n_pr: int, parts: list[str]) -> pa.Table:
    rows = []
    for _ in range(n_pr * 2):
        rows.append({
            "part_name": random.choice(parts),
            "pr_name": f"PR{random.randint(0, n_pr - 1):08d}",
        })
    return pa.Table.from_pylist(rows)


def build_zspm_shortages(
    n: int,
    *,
    parts: list[str],
    suppliers: list[str],
) -> pa.Table:
    """Big one. 51 columns matching ontology entity ShortageEvent."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=180)
    end = datetime.now(timezone.utc) + timedelta(days=60)
    earlier_start = datetime.now(timezone.utc) - timedelta(days=365)
    customers = ["CUST_A", "CUST_B", "CUST_C", "CUST_D", "CUST_E", "INTERNAL"]
    ztypes = ["HARD", "SOFT", "CRITICAL", "STANDARD"]
    zsupways = ["AIR", "OCEAN", "GROUND", "EXPEDITE"]
    zdone_cds = ["", "", "", "", "RESOLVED", "CANCELLED", "DEFERRED"]
    supkzs = ["", "X"]
    seqrels = ["", "REL", "FRZ"]
    delkzs = ["", "BE", "BA", "LA"]
    for i in range(n):
        bg_idx = random.randint(0, len(BUYER_GROUPS) - 1)
        matnr = random.choice(parts)
        rows.append({
            "zshortno": f"SH{i:09d}",
            "zmgrcd": f"MGR{random.randint(100, 999)}",
            "ekgrp": BUYER_GROUPS[bg_idx],
            "eknam": BUYER_GROUP_NAMES[bg_idx % len(BUYER_GROUP_NAMES)],
            "invoh_flag": random.choice(["X", ""]),
            "mrbqoh": float(random.randint(0, 1000)),
            "fcid": f"FC{random.randint(100000, 999999)}",
            "sernr": f"SN{random.randint(10000000, 99999999)}",
            "matnr": matnr,
            "maktx": f"Material {matnr} description",
            "name1": random.choice(suppliers),
            "plifz": float(random.randint(1, 180)),
            "shrt_qty": float(random.randint(1, 500)),
            "zsoft": random.choice(["X", ""]),
            "zhtfg": random.choice(["X", ""]),
            "ebeln": f"45{random.randint(0, 99999999):08d}",
            "ebelp": f"{(i % 10 + 1) * 10:06d}",
            "etenr": f"{random.randint(1, 9):04d}",
            "poqty": float(random.randint(1, 1000)),
            "short_notes": random.choice([
                "Awaiting supplier confirmation",
                "Quality hold - inspection pending",
                "Late shipment expected next week",
                "Engineering review in progress",
                "Expedite authorized by buyer",
                "Alternate part being qualified",
                "",
            ]),
            "sbm_comments": random.choice([
                "Escalated to commodity manager",
                "Risk to production line 3",
                "Customer notified",
                "",
            ]),
            "zneed_dt": _rand_date(start, end),
            "zmudt": _rand_date(earlier_start, datetime.now(timezone.utc)),
            "eindt": _rand_date(start, end),
            "zsupway": random.choice(zsupways),
            "gap": float(random.randint(0, 200)),
            "zdone_cd": random.choice(zdone_cds),
            "supkz": random.choice(supkzs),
            "mfg_cmmt_dt": _rand_date(start, end),
            "werks": random.choice(PLANTS),
            "majmod_dsnam": f"ASSY_{_rand_alpha(4)}",
            "customer": random.choice(customers),
            "zerfg": random.choice(["X", ""]),
            "vbeln": f"55{random.randint(0, 99999999):08d}",
            "ztype": random.choice(ztypes),
            "lifnr": random.choice(suppliers),
            "posnr": f"{(i % 10 + 1) * 10:06d}",
            "vornr": f"{random.randint(10, 990):04d}",
            "tsd": _rand_alpha(6),
            "sobsl": random.choice(["", "30", "40", "50"]),
            "delkz": random.choice(delkzs),
            "delnr": f"D{random.randint(1000000, 9999999)}",
            "delps": f"{random.randint(10, 990):03d}",
            "shortdate": _rand_date(earlier_start, datetime.now(timezone.utc)),
            "pmatnr": matnr if random.random() > 0.7 else f"M{100000 + random.randint(0, 1999):07d}",
            "majmod": f"MM{random.randint(100, 999)}",
            "majmod_code": f"MC{random.randint(1000, 9999)}",
            "sup_qty": float(random.randint(0, 1000)),
            "menge": float(random.randint(1, 1000)),
            "seqrel": random.choice(seqrels),
            "knum": f"K{random.randint(0, 99999):08d}",
        })
    return pa.Table.from_pylist(rows)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

TABLE_PLAN: list[tuple[str, str]] = [
    # (schema, table) — schema_name must match the lakehouse schema list.
    ("ecc", "zspm_shortages"),
    ("ecc", "marc"),
    ("ecc", "mbew"),
    ("ecc", "mdkp"),
    ("ecc", "mdtb"),
    ("ecc", "ekko"),
    ("ecc", "resb"),
    ("ecc", "vbap"),
    ("ecc", "zmmforecast"),
    ("ecc", "zpp_lpr_mch_head"),
    ("ecc", "zpp_lpr_mch_detl"),
    ("ecc", "zpp_lpr_mch_item"),
    ("ecc", "zpp_lpr_pom"),
    ("ecc", "zpp_lpr_product"),
    ("ecc", "zsupp_code_mstr"),
    ("eng", "zt_iplm_part_pr"),
    ("eng", "zt_iplm_problem_report"),
    ("mdm", "supplier"),
    ("quality", "rpt_nci_legacy"),
    ("scm", "rpt_purchase_orders"),
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--shortages", type=int, default=5000)
    p.add_argument("--parts", type=int, default=2000)
    p.add_argument("--suppliers", type=int, default=500)
    p.add_argument("--pos", type=int, default=50000)
    p.add_argument("--forecasts", type=int, default=50000)
    p.add_argument("--mrp-lines", type=int, default=20000)
    p.add_argument("--mrp-headers", type=int, default=2000)
    p.add_argument("--nci", type=int, default=3000)
    p.add_argument("--reservations", type=int, default=8000)
    p.add_argument("--sales-orders", type=int, default=10000)
    p.add_argument("--config-headers", type=int, default=1500)
    p.add_argument("--problem-reports", type=int, default=400)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--workspace-id", default=None)
    p.add_argument("--lakehouse-id", default=None)
    p.add_argument("--only", nargs="*", default=None,
                   help="Optional list of `schema.table` names to limit to.")
    p.add_argument("--dry-run", action="store_true",
                   help="Build all tables in memory, print sizes, skip writes.")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    random.seed(args.seed)

    tgt = _load_target()
    workspace_id = args.workspace_id or tgt["workspaceId"]
    lakehouse_id = args.lakehouse_id or tgt["fabricItems"]["lakehouseId"]

    print(f"[scale-gen] workspace={workspace_id}")
    print(f"[scale-gen] lakehouse={lakehouse_id}")
    print(f"[scale-gen] scale: shortages={args.shortages:,} parts={args.parts:,} "
          f"suppliers={args.suppliers:,} pos={args.pos:,} forecasts={args.forecasts:,}")

    # 1) Build dimension keys first so facts can reference them.
    parts = [f"M{100000 + i:07d}" for i in range(args.parts)]
    suppliers_codes = [f"S{100000 + i:06d}" for i in range(args.suppliers)]

    # 2) Build every table in memory (cheap at this scale).
    builders: dict[tuple[str, str], pa.Table] = {}

    print("[scale-gen] building tables in memory...")
    builders[("mdm", "supplier")] = build_suppliers(args.suppliers)
    builders[("ecc", "zsupp_code_mstr")] = build_zsupp_code_mstr()
    builders[("ecc", "marc")] = build_marc(parts)
    builders[("ecc", "mbew")] = build_mbew(parts)
    builders[("ecc", "mdkp")] = build_mdkp(args.mrp_headers)
    builders[("ecc", "mdtb")] = build_mdtb(args.mrp_lines)
    builders[("ecc", "ekko")] = build_ekko(args.pos)
    builders[("ecc", "resb")] = build_resb(args.reservations)
    builders[("ecc", "vbap")] = build_vbap(args.sales_orders)
    builders[("ecc", "zmmforecast")] = build_zmmforecast(parts, args.forecasts)
    builders[("ecc", "zpp_lpr_mch_head")] = build_zpp_lpr_mch_head(args.config_headers)
    builders[("ecc", "zpp_lpr_mch_detl")] = build_zpp_lpr_mch_detl(args.config_headers)
    builders[("ecc", "zpp_lpr_mch_item")] = build_zpp_lpr_mch_item(args.config_headers)
    builders[("ecc", "zpp_lpr_pom")] = build_zpp_lpr_pom()
    builders[("ecc", "zpp_lpr_product")] = build_zpp_lpr_product()
    builders[("ecc", "zspm_shortages")] = build_zspm_shortages(
        args.shortages, parts=parts, suppliers=suppliers_codes,
    )
    builders[("eng", "zt_iplm_problem_report")] = build_zt_iplm_problem_report(args.problem_reports)
    builders[("eng", "zt_iplm_part_pr")] = build_zt_iplm_part_pr(args.problem_reports, parts)
    builders[("quality", "rpt_nci_legacy")] = build_rpt_nci_legacy(args.nci, parts)
    builders[("scm", "rpt_purchase_orders")] = build_rpt_purchase_orders(args.pos, suppliers_codes)

    total_rows = sum(t.num_rows for t in builders.values())
    print(f"[scale-gen] built {len(builders)} tables, total rows: {total_rows:,}")
    for (s, t), tbl in builders.items():
        print(f"[scale-gen]   {s}.{t}: {tbl.num_rows:,} rows, {len(tbl.column_names)} cols")

    if args.dry_run:
        print("[scale-gen] dry-run: skipping OneLake writes")
        return 0

    # 3) Get a Bearer token once.
    print("[scale-gen] acquiring AAD token...")
    cred = DefaultAzureCredential(exclude_interactive_browser_credential=False)
    token = cred.get_token("https://storage.azure.com/.default").token
    storage = _storage_options(token)

    # 4) Write each table to OneLake under its schema folder.
    only = set(args.only) if args.only else None
    written = 0
    for schema, table in TABLE_PLAN:
        full = f"{schema}.{table}"
        if only and full not in only:
            continue
        tbl = builders[(schema, table)]
        uri = _table_uri(workspace_id, lakehouse_id, schema, table)
        # Pause between writes - the Rust deltalake client opens many short-
        # lived sockets per write (~10 retries x 10 attempts when the
        # _last_checkpoint probe 404s on a new table). Without spacing, Windows
        # exhausts ephemeral ports (os error 10048).
        last_err: Exception | None = None
        for attempt in range(1, 5):
            try:
                print(f"[scale-gen] writing {full} ({tbl.num_rows:,} rows) -> {uri}  "
                      f"(attempt {attempt})")
                write_deltalake(
                    table_or_uri=uri,
                    data=tbl,
                    mode="overwrite",
                    storage_options=storage,
                    schema_mode="overwrite",
                )
                written += 1
                last_err = None
                break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                print(f"[scale-gen]   attempt {attempt} failed: {exc}")
                time.sleep(10 * attempt)  # back off + let TIME_WAIT drain
        if last_err is not None:
            raise last_err
        time.sleep(3)  # space writes so sockets get released
    print(f"[scale-gen] done: wrote {written} tables.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
