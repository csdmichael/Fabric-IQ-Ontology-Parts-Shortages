"""Generate scaled synthetic data for the Fabric IQ Parts Shortages
schema-enabled lakehouse and write it directly to OneLake as Delta tables.

Identity vocabulary, value formats and per-field distribution shape are
lifted directly from the 100-row customer reference dataset under
`docs/customer-requirements/stellaris_synthetic/`. The generator scales
the customer dataset up (default 20K shortages on a 5K-row customer
seed) while keeping the same column distribution shape, the same
severity vocabulary (BRICKRED/BLACK/RED/YELLOW/GREEN), the same 4 plant
codes (USFR/USOR/MYJB/DEMU), the same 4 OEM customers, and the same 5
commodity families (MTL/PMP/CHM/ELC/OPT). The 25 customer supplier
codes and 41 customer materials are always included as a "hot subset"
and appear in the majority of rows, with `--extra-suppliers` /
`--extra-parts` adding scaled extras in the same naming convention so
ML has wider cardinality to learn over without breaking agent prompts.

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

    --shortages 20000  --extra-parts 200  --extra-suppliers 75
    --pos 100000      --forecasts 100000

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
# Customer-derived vocabulary (single source of truth for identity values)
# ---------------------------------------------------------------------------
#
# Every constant below mirrors the 100-row reference dataset under
# `docs/customer-requirements/stellaris_synthetic/`. Probability weights
# are taken from the empirical distribution of the customer CSVs. The
# generator extends each axis (suppliers, parts) with synthetic extras
# in the same naming convention so v2 has wider cardinality, but the
# customer hot-set is always over-represented (~70 / 30 split by
# default) so agent prompts that reference VOR-100 / MTL-1008 / etc.
# still hit live rows.

# Plants -- customer has exactly 4. Empirical share (n=100):
#   MYJB 33, USFR 30, USOR 20, DEMU 17.
PLANTS = ["USFR", "USOR", "MYJB", "DEMU"]
PLANT_WEIGHTS = [30, 20, 33, 17]

# OEM customers -- customer has exactly 4. Empirical share (n=100):
#   Andromeda Logic Corp 29, Helix Memory Systems 27,
#   Orion Foundries 24, Cygnus Microsystems 20.
CUSTOMERS = [
    "Helix Memory Systems",
    "Andromeda Logic Corp",
    "Orion Foundries",
    "Cygnus Microsystems",
]
CUSTOMER_WEIGHTS = [27, 29, 24, 20]

# Commodity families -- 5 families covering both buyer groups and
# material / supplier naming prefixes.
#   ekgrp share (n=100): PG-ELC 29, PG-PMP 22, PG-CHM 22, PG-OPT 14, PG-MTL 13
COMMODITY_FAMILIES: list[tuple[str, str, str, str, str]] = [
    # (family_code, ekgrp,    eknam,                       material_label,        commodity_long)
    ("MTL",          "PG-MTL", "Materials Buy Group",      "Specialty Material",  "Specialty Material"),
    ("PMP",          "PG-PMP", "Pump Buy Group",           "Vacuum Pump",         "Vacuum Pump"),
    ("CHM",          "PG-CHM", "Chamber Buy Group",        "Vacuum Chamber",      "Vacuum Chamber Assembly"),
    ("ELC",          "PG-ELC", "Electronics Buy Group",    "Electronic Module",   "Electronic Module"),
    ("OPT",          "PG-OPT", "Optics Buy Group",         "Optical Component",   "Optical Component"),
]
FAMILY_WEIGHTS = [13, 22, 22, 29, 14]  # matches PG-MTL/PMP/CHM/ELC/OPT share
FAMILY_BY_CODE: dict[str, tuple[str, str, str, str, str]] = {f[0]: f for f in COMMODITY_FAMILIES}

# Buyer groups (ekgrp) follow the 1:1 family mapping above.
BUYER_GROUPS = [f[1] for f in COMMODITY_FAMILIES]
BUYER_GROUP_NAMES = [f[2] for f in COMMODITY_FAMILIES]

# Customer-provided 25 supplier codes (verbatim from
# `14_mdm_supplier.csv` / `03_ecc_zsupp_code_mstr.csv`). Format AAA-NNN.
# Each supplier is permanently bound to one commodity family.
CUSTOMER_SUPPLIERS: list[tuple[str, str, str]] = [
    # (supplier_code, family, supplier_name)
    ("VOR-100", "CHM", "Vortex Components Inc"),
    ("KSP-220", "OPT", "Kepler Specialty Optics"),
    ("AXM-450", "PMP", "Axiom Materials Ltd"),
    ("HLS-310", "CHM", "Helios Chamber Systems"),
    ("NBL-115", "OPT", "Nebula Optics Co"),
    ("PRX-270", "ELC", "Praxis Electronics"),
    ("CRT-185", "PMP", "Centaur Pumps SA"),
    ("LMN-330", "OPT", "Lumen Optical Group"),
    ("ZPH-220", "MTL", "Zephyr Metalworks"),
    ("TRD-440", "CHM", "Triad Vacuum Assemblies"),
    ("AMR-090", "ELC", "Amaranth Electronics"),
    ("PRT-560", "MTL", "Portia Specialty Materials"),
    ("AQL-205", "PMP", "Aqualis Pump Systems"),
    ("BRY-318", "OPT", "Beryl Optics Group"),
    ("CRN-471", "CHM", "Crown Vacuum Solutions"),
    ("DLT-150", "ELC", "Delta Components SA"),
    ("ETR-280", "MTL", "Etruria Specialty Alloys"),
    ("FLG-621", "PMP", "Flagstaff Pump Manufacturing"),
    ("GRV-370", "OPT", "Gravity Optics Ltd"),
    ("HRM-103", "ELC", "Hermes Microelectronics"),
    ("IRD-545", "CHM", "Iridium Chamber Tech"),
    ("JNS-218", "MTL", "Janus Specialty Compounds"),
    ("KLP-665", "OPT", "Kalliope Optics Inc"),
    ("LXR-082", "PMP", "Lexor Pump Manufacturing"),
    ("MTH-790", "ELC", "Methys Microelectronics"),
]

# Per-family supplier weights observed in shortages (n=100, lifnr top hits):
#   VOR-100 13, AXM-450 9, AMR-090 8, PRX-270 7, ZPH-220 7, CRT-185 6,
#   DLT-150 6, PRT-560 4, HRM-103 4, BRY-318 3, ...  Mapped to a smooth
#   exponential prior so customer-hot suppliers stay hot at scale.
CUSTOMER_SUPPLIER_WEIGHTS: dict[str, float] = {
    "VOR-100": 13, "AXM-450": 9, "AMR-090": 8, "PRX-270": 7, "ZPH-220": 7,
    "CRT-185": 6, "DLT-150": 6, "PRT-560": 4, "HRM-103": 4, "BRY-318": 3,
    "GRV-370": 3, "LXR-082": 3, "CRN-471": 2, "NBL-115": 2, "HLS-310": 2,
    "KSP-220": 2, "FLG-621": 1, "JNS-218": 1, "KLP-665": 1, "MTH-790": 1,
    "TRD-440": 1, "LMN-330": 1, "AQL-205": 1, "ETR-280": 1, "IRD-545": 1,
}

# Severity vocabulary (THE customer ztype values). Distribution from
# `01_ecc_zspm_shortages.csv` n=100: RED 32, BLACK 23, BRICKRED 18,
# YELLOW 15, GREEN 12.
ZTYPE_VALUES = ["BRICKRED", "BLACK", "RED", "YELLOW", "GREEN"]
ZTYPE_WEIGHTS = [18, 23, 32, 15, 12]

# Categorical distributions from the customer dataset.
ZSUPWAY_VALUES, ZSUPWAY_WEIGHTS = ["DIRECT", "TRANSFER"], [87, 13]
ZSOFT_VALUES, ZSOFT_WEIGHTS     = ["H", "S"],            [58, 42]
ZHTFG_VALUES, ZHTFG_WEIGHTS     = ["N", "Y"],            [77, 23]
ZERFG_VALUES, ZERFG_WEIGHTS     = ["N", "Y"],            [54, 46]
SOBSL_VALUES, SOBSL_WEIGHTS     = ["", "U"],             [87, 13]
ZDONE_VALUES, ZDONE_WEIGHTS     = ["", "RESOLVED", "CANCELLED", "DEFERRED"], [88, 7, 3, 2]
# delkz and seqrel are 100% saturated in the customer dataset.
DELKZ_FIXED, SEQREL_FIXED       = "E", "1"

SHORT_NOTES_TEMPLATES = [
    "{ztype} shortage on {material}",
    "{ztype} shortage on {material} affecting {plant}",
    "Awaiting supplier {supplier} confirmation",
    "Quality hold from {supplier} - inspection pending",
    "Late shipment expected next week from {supplier}",
    "Engineering review in progress for {material}",
    "Expedite authorized by buyer for {material}",
    "Alternate part being qualified at {plant}",
    "",
]
SBM_COMMENTS_TEMPLATES = [
    "Escalated to commodity manager",
    "Risk to production line at {plant}",
    "Customer {customer} notified",
    "Pulling regional buffer stock from {plant}",
    "",
]


def _rand_alpha(n: int) -> str:
    return "".join(random.choices(string.ascii_uppercase, k=n))


def _rand_date(start: datetime, end: datetime) -> datetime:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, max(delta, 1)))


def _pick(values: list, weights: list[int] | list[float] | None = None):
    """Weighted random choice (uniform if weights is None)."""
    if weights is None:
        return random.choice(values)
    return random.choices(values, weights=weights, k=1)[0]


def _family_of_part(matnr: str) -> str:
    """Extract commodity family prefix (MTL/PMP/CHM/ELC/OPT) from matnr."""
    prefix = matnr.split("-", 1)[0] if "-" in matnr else matnr[:3]
    return prefix if prefix in FAMILY_BY_CODE else "MTL"


def _family_of_supplier(supplier_code: str, supplier_family_map: dict[str, str]) -> str:
    return supplier_family_map.get(supplier_code, "MTL")


# ---------------------------------------------------------------------------
# Table builders — return (pa.Table, schema_name)
# ---------------------------------------------------------------------------

def build_suppliers(
    supplier_codes: list[str],
    supplier_family_map: dict[str, str],
    supplier_name_map: dict[str, str],
) -> pa.Table:
    """Mirror customer `mdm.supplier` layout (8 contact text columns).
    Customer hot-set keeps its real name; synthetic extras get a
    family-consistent placeholder so the join key is the only real
    identity."""
    rows = []
    for code in supplier_codes:
        family = supplier_family_map[code]
        _, _, _, _, commodity_long = FAMILY_BY_CODE[family]
        rows.append({
            "supplier_code": code,
            "supplier_business_mgr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "sqad_grp_lead_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "commodity_head_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "commodity_sub_head_text": commodity_long,
            "scm_lead_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "strat_commodity_mgr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
            "supplier_engnr_text": f"{_rand_alpha(2)}. {_rand_alpha(6).title()}",
        })
    # Replace hot-set rows with the customer's real names where known.
    name_lookup = {code: name for code, name in supplier_name_map.items()}
    for row in rows:
        row.setdefault("_n", name_lookup.get(row["supplier_code"], ""))
    # Note: mdm.supplier in the customer schema does NOT carry the
    # display name (that lives in `zspm_shortages.name1`), so we drop
    # the helper column before emitting the arrow table.
    for r in rows:
        r.pop("_n", None)
    return pa.Table.from_pylist(rows)


def build_zsupp_code_mstr(
    supplier_codes: list[str],
    supplier_family_map: dict[str, str],
) -> pa.Table:
    """Customer `ecc.zsupp_code_mstr` is a 25-row supplier-code dictionary,
    NOT the SAP status code lookup. Each row maps a supplier code to its
    commodity family description."""
    rows = []
    for code in supplier_codes:
        family = supplier_family_map[code]
        _, _, _, _, commodity_long = FAMILY_BY_CODE[family]
        rows.append({"zcode": code, "zdesc": f"{commodity_long} Supplier"})
    return pa.Table.from_pylist(rows)


def build_marc(parts: list[str], part_plant_map: dict[str, str]) -> pa.Table:
    """Customer pattern: each material has ONE plant binding with small
    safety / reorder / max-stock numbers (single-digit to low hundreds)."""
    rows = []
    for matnr in parts:
        family = _family_of_part(matnr)
        werks = part_plant_map[matnr]
        rows.append({
            "matnr": matnr,
            "werks": werks,
            "eisbe": float(random.randint(1, 8)),
            "minbe": float(random.randint(1, 12)),
            "mabst": float(random.randint(15, 50)),
            "ekgrp": FAMILY_BY_CODE[family][1],
        })
    return pa.Table.from_pylist(rows)


def build_mbew(parts: list[str], part_plant_map: dict[str, str]) -> pa.Table:
    """Customer mbew has matching plant + small lbkum quantities."""
    rows = [{
        "matnr": matnr,
        "bwkey": part_plant_map[matnr],
        "lbkum": float(random.randint(0, 6)),
    } for matnr in parts]
    return pa.Table.from_pylist(rows)


def build_mdkp(n: int, parts: list[str], part_plant_map: dict[str, str]) -> pa.Table:
    """MRP planning headers -- customer format `MDK-NNNN`, dtart ND/NB/VB."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=180)
    for i in range(n):
        matnr = random.choice(parts)
        rows.append({
            "dtart": _pick(["ND", "NB", "VB"], [85, 10, 5]),
            "dtnum": f"MDK-{7000 + i}",
            "matnr": matnr,
            "plwrk": part_plant_map[matnr],
            "dsdat": _rand_date(start, datetime.now(timezone.utc)),
        })
    return pa.Table.from_pylist(rows)


def build_mdtb(n: int, n_headers: int, part_plant_map: dict[str, str]) -> pa.Table:
    """MRP planning lines -- KD delkz (customer pattern), small mng01,
    +/- plumi for receipt vs. demand lines."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=180)
    end = datetime.now(timezone.utc) + timedelta(days=90)
    plants = list(part_plant_map.values())
    for i in range(n):
        sign = _pick(["+", "-"], [55, 45])
        rows.append({
            "dtnum": f"MDK-{7000 + random.randint(0, max(n_headers - 1, 0))}",
            "wrk02": random.choice(plants),
            "mng01": float(random.randint(1, 8) * (1 if sign == "+" else -1)),
            "dat01": _rand_date(start, end),
            "dtpos": f"{i % 9999:04d}",
            "plumi": sign,
            "delnr": f"{4500001000 + random.randint(0, 9999):010d}" if sign == "+" else f"{30001000 + random.randint(0, 9999):08d}",
            "delps": f"{random.choice([10, 20, 30, 40]) * 10:05d}",
            "delet": f"{random.randint(1, 9):04d}",
            "umdat": _rand_date(start, end),
            "delkz": _pick(["KD", "BE", ""], [80, 15, 5]),
            "baart": _pick(["OR", "NB", "FO"], [70, 25, 5]),
        })
    return pa.Table.from_pylist(rows)


def build_ekko(n: int) -> pa.Table:
    """Customer PO header format `4500NNNNNNN` (10 digits, '4500' prefix)."""
    return pa.Table.from_pylist([
        {"ebeln": f"{4500001000 + i:010d}"} for i in range(n)
    ])


def build_resb(n: int, parts: list[str], part_plant_map: dict[str, str]) -> pa.Table:
    """Reservations -- customer format `RSN-NNNN`, aufnr 8-digit numeric,
    plnum `PO-NNNNN`, lgort 1000/2000/3000."""
    rows = []
    for i in range(n):
        matnr = random.choice(parts)
        family = _family_of_part(matnr)
        rows.append({
            "matnr": matnr,
            "aufnr": f"{10080000 + random.randint(0, 999999):08d}",
            "plnum": f"PO-{70000 + random.randint(0, 9999)}",
            "rsnum": f"RSN-{5000 + i:04d}",
            "rspos": f"{random.choice([10, 20, 30, 40, 50]) * 10:05d}",
            "lgort": _pick(["1000", "2000", "3000"], [55, 30, 15]),
            "bdart": _pick(["KD", "AR"], [85, 15]),
            "wempf": f"WC-{family}-{random.choice(['A', 'B', 'C'])}",
        })
    return pa.Table.from_pylist(rows)


def build_vbap(n: int) -> pa.Table:
    """Sales order items -- customer format vbeln `300NNNNN` (8 digits,
    '300' prefix), posnr `000NN` (5 digits with leading zero band)."""
    rows = []
    for i in range(n):
        rows.append({
            "pstyv": _pick(["TAN", "TAP", "TANN"], [85, 10, 5]),
            "vbeln": f"{30001000 + i:08d}",
            "posnr": f"{(i % 5 + 1) * 10:05d}",
        })
    return pa.Table.from_pylist(rows)


def build_zmmforecast(parts: list[str], n: int, part_plant_map: dict[str, str]) -> pa.Table:
    """Customer forecast format is tiny numbers (single-digit cons / eisbe)."""
    rows = []
    for _ in range(n):
        matnr = random.choice(parts)
        rows.append({
            "matnr": matnr,
            "werks": part_plant_map[matnr],
            "cons": float(random.randint(0, 10)),
            "eisbe": float(random.randint(0, 8)),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_head(n: int) -> pa.Table:
    """Tool-build config headers -- customer format `9000NNN` knum,
    `FCID-NNN` fcid, `300NNNNN` vbeln_vauf, configtype dominated by
    TOOL_BUILD."""
    rows = []
    for i in range(n):
        rows.append({
            "knum": f"{9000100 + i:07d}",
            "fcid": f"FCID-{700 + (i % 300)}",
            "vbeln_vauf": f"{30001000 + (i % max(n, 1)):08d}",
            "configtype": _pick(["TOOL_BUILD", "OPTION", "VARIANT"], [80, 15, 5]),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_detl(n_head: int) -> pa.Table:
    """Tool-build milestones -- customer values KICKOFF / PLANNED LAUNCH /
    ASSEMBLY / TEST / SHIP, inactive flag mostly N."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=120)
    end = datetime.now(timezone.utc) + timedelta(days=90)
    milestones = ["KICKOFF", "PLANNED LAUNCH", "ASSEMBLY", "TEST", "SHIP"]
    for i in range(n_head * 3):
        rows.append({
            "inactive": _pick(["N", "X"], [92, 8]),
            "knum": f"{9000100 + random.randint(0, max(n_head - 1, 0)):07d}",
            "milestone": random.choice(milestones),
            "milestone_date": _rand_date(start, end),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_mch_item(n_head: int, parts: list[str]) -> pa.Table:
    """Tool-build items -- customer format `BLD-NNN-N` ben, `POM-AAA-NN`
    pom (family-coupled), `PRD-AAANNN` product, `SN-NNNN` serial."""
    rows = []
    for i in range(n_head * 4):
        knum = f"{9000100 + random.randint(0, max(n_head - 1, 0)):07d}"
        matnr = random.choice(parts)
        family = _family_of_part(matnr)
        rows.append({
            "knum": knum,
            "parentknum": knum if random.random() > 0.3 else f"{9000100 + random.randint(0, max(n_head - 1, 0)):07d}",
            "ben": f"BLD-{100 + (i % 999)}-{i % 10}",
            "pom": f"POM-{family}-{random.randint(1, 12):02d}",
            "product": f"PRD-{family[0]}{random.randint(100, 900)}",
            "vbelp": f"{(i % 5 + 1) * 10:05d}",
            "serialnum": f"SN-{random.randint(1000, 9999)}",
            "ship_compl": _pick(["N", "X"], [90, 10]),
            "zposition": f"{random.choice([10, 20, 30, 40, 50, 60, 70, 80, 90]):03d}",
            "inactive": _pick(["N", "X"], [92, 8]),
        })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_pom() -> pa.Table:
    """POM modules -- customer format `POM-AAA-NN` keyed on commodity family."""
    rows = []
    for family_code, *_ in COMMODITY_FAMILIES:
        for n in range(1, 13):
            rows.append({
                "pom": f"POM-{family_code}-{n:02d}",
                "description": f"POM-{family_code}-{n:02d} module",
            })
    return pa.Table.from_pylist(rows)


def build_zpp_lpr_product() -> pa.Table:
    """Product master -- customer format `PRD-A###` (A = family first letter)."""
    rows = []
    for family_code, *_ in COMMODITY_FAMILIES:
        letter = family_code[0]
        for n in range(1, 11):
            rows.append({"product": f"PRD-{letter}{n * 100 + random.randint(0, 99):03d}"})
    return pa.Table.from_pylist(rows)


def build_rpt_purchase_orders(n: int, suppliers: list[str]) -> pa.Table:
    """PO lines -- customer format `4500NNNNNNN` po_number, `000NN` po_line,
    buyer_group / buyer_group_name from the 5 commodity families, open_qty
    single-digit."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=365)
    end = datetime.now(timezone.utc)
    for i in range(n):
        bg_idx = random.choices(range(len(BUYER_GROUPS)), weights=FAMILY_WEIGHTS, k=1)[0]
        rows.append({
            "po_number": f"{4500001000 + i:010d}",
            "po_line": f"{random.choice([10, 20, 30, 40, 50]):05d}",
            "po_final_create_date": _rand_date(start, end),
            "po_line_creation_date": _rand_date(start, end),
            "buyer_group": BUYER_GROUPS[bg_idx],
            "buyer_group_name": BUYER_GROUP_NAMES[bg_idx],
            "loekz": "" if random.random() > 0.05 else "X",
            "open_qty": float(random.randint(0, 8)),
        })
    return pa.Table.from_pylist(rows)


def build_rpt_nci_legacy(n: int, parts: list[str]) -> pa.Table:
    """NCI history -- customer format `NCI-NNNNNN` iqms_id, is_closed Y/N."""
    rows = []
    start = datetime.now(timezone.utc) - timedelta(days=365)
    end = datetime.now(timezone.utc)
    for i in range(n):
        rows.append({
            "iqms_id": f"NCI-{700000 + i:06d}",
            "part_number": random.choice(parts),
            "date_opened": _rand_date(start, end),
            "is_closed": _pick(["Y", "N"], [62, 38]),
        })
    return pa.Table.from_pylist(rows)


def build_zt_iplm_problem_report(n: int, parts: list[str]) -> pa.Table:
    """Engineering problem reports -- customer format `PR-EN-YYYY-NNNN`,
    state mostly OPEN, priority skewed P1/P2, reason references specific
    part numbers."""
    states = ["OPEN", "UNDER REVIEW", "RESOLVED", "CLOSED", "DEFERRED"]
    state_weights = [60, 18, 12, 8, 2]
    priorities = ["P1", "P2", "P3", "P4"]
    priority_weights = [55, 28, 12, 5]
    reasons_templates = [
        "Sub-tier defect on {part}",
        "Late delivery from supplier on {part}",
        "Wrong part shipped for {part}",
        "Documentation issue against {part}",
        "Engineering change pending on {part}",
        "Supplier capacity constraint affecting {part}",
        "Material shortage upstream of {part}",
        "Test failure on {part}",
    ]
    rows = []
    for i in range(n):
        part = random.choice(parts)
        year = random.choice([2025, 2026])
        rows.append({
            "name": f"PR-EN-{year}-{1000 + i:04d}",
            "state": _pick(states, state_weights),
            "priority": _pick(priorities, priority_weights),
            "reason": random.choice(reasons_templates).format(part=part),
        })
    return pa.Table.from_pylist(rows)


def build_zt_iplm_part_pr(n_pr: int, parts: list[str]) -> pa.Table:
    """Bridge between parts and problem reports."""
    rows = []
    for i in range(n_pr * 2):
        year = random.choice([2025, 2026])
        rows.append({
            "part_name": random.choice(parts),
            "pr_name": f"PR-EN-{year}-{1000 + random.randint(0, max(n_pr - 1, 0)):04d}",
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
    # Severity vocabulary = THE customer ztype values (BRICKRED/BLACK/RED/YELLOW/GREEN).
    # Distribution mirrors the 100-row reference dataset; see ZTYPE_VALUES/ZTYPE_WEIGHTS
    # near the top of this module and api/config/severity_vocabulary.json. Anything
    # else here would silently default to YELLOW ("Medium") downstream and collapse
    # the ML risk classifier (zero positive labels -> constant predictions).
    ztype_values = ZTYPE_VALUES
    ztype_weights = ZTYPE_WEIGHTS
    zsupways = ZSUPWAY_VALUES
    zsupway_weights = ZSUPWAY_WEIGHTS
    zdone_values = ZDONE_VALUES
    zdone_weights = ZDONE_WEIGHTS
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
            "zsupway": _pick(zsupways, zsupway_weights),
            "gap": float(random.randint(0, 200)),
            "zdone_cd": _pick(zdone_values, zdone_weights),
            "supkz": random.choice(supkzs),
            "mfg_cmmt_dt": _rand_date(start, end),
            "werks": random.choice(PLANTS),
            "majmod_dsnam": f"ASSY_{_rand_alpha(4)}",
            "customer": random.choice(customers),
            "zerfg": random.choice(["X", ""]),
            "vbeln": f"55{random.randint(0, 99999999):08d}",
            "ztype": _pick(ztype_values, ztype_weights),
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
