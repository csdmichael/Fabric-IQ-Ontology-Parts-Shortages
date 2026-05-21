from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOCX_PATH = ROOT / "docs/customer-requirements/Data.docx"
TABLES_TXT_PATH = ROOT / "docs/customer-requirements/Tables.txt"
SOURCE_DIR = ROOT / "docs/customer-requirements/stellaris_synthetic"
OBJECTS_DIR = ROOT / "fabric/output/objects"
DESCRIPTIONS_PATH = ROOT / "fabric/config/onelake-table-descriptions.json"
MANIFEST_PATH = OBJECTS_DIR / "object_generation_manifest.json"
SUMMARY_PATH = ROOT / "docs/customer-requirements/CUSTOMER_CONTRACT_SYNC.md"

TABLE_RE = re.compile(r"\b(?:ecc|eng|mdm|quality|scm|cdm)\.[a-z0-9_]+\b", re.IGNORECASE)

ALIAS_MAP = {
    "ecc.b": "ecc.b502",
    "ecc.zmcmo": "ecc.zmcmo_lifnr",
    "ecc.zmmfg": "ecc.zmmfg_plant",
    "ecc.zmmrr": "ecc.zmmrr_peg",
    "ecc.zopen": "ecc.zopen_order_com",
    "ecc.zspm": "ecc.zspm_shortages",
    "ecc.zspo": "ecc.zspo_location",
    "ecc.zsupp": "ecc.zsupp_code_mstr",
    "ecc.ztms": "ecc.ztms_hu",
    "eng.zt": "eng.zt_iplm_problem_report",
    "mdm.functional": "mdm.functional_location",
}

REQUIRED_CUSTOMER_TABLES = {
    "ecc.zspm_shortages",
    "ecc.marc",
    "ecc.zsupp_code_mstr",
    "ecc.zpp_lpr_mch_head",
    "ecc.zpp_lpr_mch_item",
    "ecc.zpp_lpr_mch_detl",
    "ecc.zpp_lpr_pom",
    "ecc.zpp_lpr_product",
    "eng.zt_iplm_problem_report",
    "eng.zt_iplm_part_pr",
    "ecc.ekko",
    "ecc.mbew",
    "ecc.resb",
    "mdm.supplier",
    "quality.rpt_nci_legacy",
    "scm.rpt_purchase_orders",
    "ecc.vbap",
    "ecc.mdkp",
    "ecc.mdtb",
    "ecc.zmmforecast",
}


def normalize_table(table_name: str) -> str:
    table_name = table_name.lower().strip()
    return ALIAS_MAP.get(table_name, table_name)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def parse_docx_tables(path: Path) -> set[str]:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", errors="ignore")
    return {m.group(0).lower() for m in TABLE_RE.finditer(xml)}


def parse_tables_txt(path: Path) -> tuple[set[str], dict[str, str]]:
    tables: set[str] = set()
    descriptions: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        m = TABLE_RE.search(line)
        if not m:
            continue
        table = m.group(0).lower()
        tables.add(table)
        rest = line[m.end() :].strip(" -:\t")
        if rest:
            descriptions[table] = rest
    return tables, descriptions


def csv_file_to_table(csv_file: Path) -> str:
    name = csv_file.stem.lower()
    name = re.sub(r"^\d+_", "", name)
    if "_" not in name:
        return name
    namespace, local = name.split("_", 1)
    return normalize_table(f"{namespace}.{local}")


def infer_domain(table_name: str) -> str:
    prefix = table_name.split(".", 1)[0]
    return {
        "ecc": "SAP ECC",
        "scm": "Supply Chain Reporting",
        "mdm": "Master Data Management",
        "quality": "Quality",
        "eng": "Engineering / IPLM",
        "cdm": "Common Data Mart",
    }.get(prefix, "Other")


def main() -> None:
    docx_tables = {normalize_table(t) for t in parse_docx_tables(DOCX_PATH)}
    txt_tables, descriptions = parse_tables_txt(TABLES_TXT_PATH)
    txt_tables = {normalize_table(t) for t in txt_tables}

    csv_files = sorted(SOURCE_DIR.glob("*.csv"))
    csv_table_map: dict[str, Path] = {}
    for csv_file in csv_files:
        table = normalize_table(csv_file_to_table(csv_file))
        csv_table_map[table] = csv_file

    missing_required = sorted(t for t in REQUIRED_CUSTOMER_TABLES if t not in csv_table_map)
    if missing_required:
        raise RuntimeError(
            "Missing required customer CSV tables: " + ", ".join(missing_required)
        )

    # Strict mode: only the required customer CSV-backed 20 tables are allowed.
    tables = sorted(REQUIRED_CUSTOMER_TABLES)

    OBJECTS_DIR.mkdir(parents=True, exist_ok=True)

    # Remove stale objects so downstream deployment/model generation cannot include non-customer tables.
    keep_files = {f"{t}.csv" for t in tables} | {"object_generation_manifest.json"}
    for existing in OBJECTS_DIR.glob("*.csv"):
        if existing.name not in keep_files:
            existing.unlink()

    objects: list[dict[str, object]] = []

    for table in tables:
        out_file = OBJECTS_DIR / f"{table}.csv"
        source = csv_table_map.get(table)
        if source is None:
            raise RuntimeError(f"Required table '{table}' has no source CSV file.")

        df = pd.read_csv(source)
        df.to_csv(out_file, index=False)
        source_type = "customer_csv"

        objects.append(
            {
                "table": table,
                "file": out_file.name,
                "rows": int(df.shape[0]),
                "columns": [str(c) for c in df.columns.tolist()],
                "sha256": sha256_file(out_file),
                "source": source_type,
            }
        )

    descriptions_payload = {
        "schemaVersion": 2,
        "dataSource": "Customer Contract (Data.docx + stellaris_synthetic)",
        "generatedAtUtc": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "generatedFor": "Fabric IQ customer-aligned lakehouse baseline",
        "tables": [
            {
                "tableName": table,
                "displayOrder": i + 1,
                "domain": infer_domain(table),
                "dataSource": "stellaris_synthetic",
                "category": "input",
                "description": descriptions.get(table, "Customer-provided source table."),
            }
            for i, table in enumerate(tables)
        ],
    }
    DESCRIPTIONS_PATH.write_text(json.dumps(descriptions_payload, indent=2), encoding="utf-8")

    manifest_payload = {
        "generatedAtUtc": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "seed": None,
        "days": None,
        "totalTables": len(tables),
        "requiredTables": tables,
        "objects": objects,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")

    with SUMMARY_PATH.open("w", encoding="utf-8", newline="") as handle:
        handle.write("# Customer Contract Sync Summary\n\n")
        handle.write(f"- Generated at: {manifest_payload['generatedAtUtc']}\n")
        handle.write(f"- Total tables: {len(tables)}\n")
        handle.write(f"- CSV-backed tables: {sum(1 for o in objects if o['source'] == 'customer_csv')}\n")
        handle.write("- Generated-empty tables: 0\n\n")
        handle.write("## CSV-backed tables\n")
        for o in objects:
            if o["source"] == "customer_csv":
                handle.write(f"- {o['table']} ({o['rows']} rows)\n")
        handle.write("\n## Validation\n")
        handle.write(f"- Data.docx discovered tables: {len(docx_tables)}\n")
        handle.write(f"- Tables.txt discovered tables: {len(txt_tables)}\n")
        handle.write("- Enforcement mode: strict customer CSV only (no generated data).\n")

    print(f"Synced customer contract tables: {len(tables)}")
    print(f"CSV-backed: {sum(1 for o in objects if o['source'] == 'customer_csv')}")
    print("Generated-empty: 0")


if __name__ == "__main__":
    main()
