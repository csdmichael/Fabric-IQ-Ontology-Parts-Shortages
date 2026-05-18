"""
Generate a Direct Lake semantic model (model.bim TMSL) bound to a Fabric Lakehouse SQL endpoint.

Reads CSV headers under fabric/output/objects/ to discover the real column lists for the tables
exposed by the Lakehouse, then emits a TMSL model.bim with Direct Lake partitions plus a small
set of measures suitable for a parts-shortages demo.

Usage:
    python scripts/generate_directlake_model.py \
        --output fabric/semantic-model/model.bim \
        --sql-endpoint-server <fqdn>.datawarehouse.fabric.microsoft.com \
        --lakehouse-name lh_part_shortages \
        --model-name sm_part_shortages
"""
from __future__ import annotations

import argparse
import csv
import json
import uuid
from pathlib import Path


# (logical name in the model, lakehouse delta table name, csv file name in fabric/output/objects)
TABLES = [
    ("zspm_shortages",          "zspm_shortages",          "ecc.zspm_shortages.csv"),
    ("zspm_shortages_feedback", "zspm_shortages_feedback", "ecc.zspm_shortages_feedback.csv"),
    ("material",                "material",                "mdm.material.csv"),
    ("supplier",                "supplier",                "mdm.supplier.csv"),
    ("t001w",                   "t001w",                   "ecc.t001w.csv"),
    ("ontology_triples",        "ontology_triples",        "ontology_triples.csv"),
]

# Tables/columns assumed to be numeric for measures and visuals.
NUMERIC_HINTS = {
    "shortage_probability",
    "severity_score",
    "qty",
    "quantity",
    "lead_time_days",
}


def _columns_from_csv(csv_path: Path) -> list[str]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return []
    return [h.strip() for h in header if h and h.strip()]


def _column_data_type(col_name: str) -> str:
    if col_name.lower() in NUMERIC_HINTS:
        return "double"
    return "string"


def _build_table(logical: str, lakehouse_table: str, columns: list[str]) -> dict:
    tbl_id = str(uuid.uuid4())
    table_columns = []
    for col in columns:
        table_columns.append({
            "name": col,
            "dataType": _column_data_type(col),
            "sourceColumn": col,
            "summarizeBy": "none" if _column_data_type(col) == "string" else "sum",
            "lineageTag": str(uuid.uuid4()),
            "sourceLineageTag": col,
        })

    # Always include at least one column so the partition is valid.
    if not table_columns:
        table_columns.append({
            "name": "value",
            "dataType": "string",
            "sourceColumn": "value",
            "summarizeBy": "none",
            "lineageTag": str(uuid.uuid4()),
            "sourceLineageTag": "value",
        })

    return {
        "name": logical,
        "lineageTag": tbl_id,
        "sourceLineageTag": f"[dbo].[{lakehouse_table}]",
        "columns": table_columns,
        "partitions": [
            {
                "name": logical,
                "mode": "directLake",
                "source": {
                    "type": "entity",
                    "entityName": lakehouse_table,
                    "schemaName": "dbo",
                    "expressionSource": "DatabaseQuery",
                },
            }
        ],
        "measures": [
            {
                "name": f"{logical} Row Count",
                "expression": f"COUNTROWS('{logical}')",
                "formatString": "#,0",
                "lineageTag": str(uuid.uuid4()),
            }
        ],
    }


def _build_model(model_name: str, sql_server: str, lakehouse_name: str, objects_dir: Path) -> dict:
    tables = []
    for logical, lh_table, csv_file in TABLES:
        cols = _columns_from_csv(objects_dir / csv_file)
        tables.append(_build_table(logical, lh_table, cols))

    expression = [
        "let",
        f'    database = Sql.Database("{sql_server}", "{lakehouse_name}")',
        "in",
        "    database",
    ]

    return {
        "name": model_name,
        "compatibilityLevel": 1604,
        "model": {
            "culture": "en-US",
            "dataAccessOptions": {
                "legacyRedirects": True,
                "returnErrorValuesAsNull": True,
            },
            "defaultPowerBIDataSourceVersion": "powerBI_V3",
            "sourceQueryCulture": "en-US",
            "tables": tables,
            "expressions": [
                {
                    "name": "DatabaseQuery",
                    "kind": "m",
                    "expression": expression,
                    "lineageTag": str(uuid.uuid4()),
                }
            ],
            "annotations": [
                {"name": "PBI_QueryOrder", "value": json.dumps(["DatabaseQuery"])},
                {"name": "PBIDesktopVersion", "value": "2.130.0.0 (25.04)"},
            ],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Direct Lake model.bim TMSL bound to a Lakehouse SQL endpoint.")
    parser.add_argument("--output", required=True, help="Path to write model.bim")
    parser.add_argument("--sql-endpoint-server", required=True, help="Fabric SQL endpoint server FQDN")
    parser.add_argument("--lakehouse-name", required=True, help="Lakehouse name (also the database name on the SQL endpoint)")
    parser.add_argument("--model-name", default="sm_part_shortages", help="Semantic model name")
    parser.add_argument("--objects-dir", default="fabric/output/objects", help="Directory containing CSV files used to derive column lists")
    args = parser.parse_args()

    objects_dir = Path(args.objects_dir)
    if not objects_dir.exists():
        raise FileNotFoundError(f"Objects directory not found: {objects_dir}")

    model = _build_model(args.model_name, args.sql_endpoint_server, args.lakehouse_name, objects_dir)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(model, indent=2), encoding="utf-8")

    # Companion definition.pbism (required for SemanticModel definition parts).
    pbism_path = output_path.parent / "definition.pbism"
    pbism_path.write_text(json.dumps({"version": "1.0", "settings": {}}, indent=2), encoding="utf-8")

    print(f"Generated Direct Lake model: {output_path} (tables={len(model['model']['tables'])})")


if __name__ == "__main__":
    main()
