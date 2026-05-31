"""
Generate a Direct Lake semantic model (model.bim TMSL) bound to a Fabric Lakehouse SQL endpoint.

Reads CSV headers under fabric/output/objects/ to discover the real column lists for the tables
exposed by the Lakehouse, then emits a TMSL model.bim with Direct Lake partitions plus a small
set of measures suitable for a parts-shortages demo.

Usage:
    python scripts/generate_directlake_model.py \
        --output fabric/semantic-model/model.bim \
        --sql-endpoint-server <fqdn>.datawarehouse.fabric.microsoft.com \
        --lakehouse-name lh_part_shortages_v2 \
        --model-name sm_part_shortages

CSV files in --objects-dir MUST be named ``<schema>.<table>.csv`` (e.g.
``ecc.zspm_shortages.csv``). The generator emits one TMSL table per CSV,
bound to the corresponding ``[schema].[table]`` in the lakehouse SQL endpoint.
"""
from __future__ import annotations

import argparse
import csv
import json
import uuid
from pathlib import Path


def _table_specs_from_objects(objects_dir: Path) -> list[tuple[str, str, str, str]]:
    # Returns (logical_name, schema_name, lakehouse_table, csv_filename).
    specs: list[tuple[str, str, str, str]] = []
    for csv_path in sorted(objects_dir.glob("*.csv")):
        table_name = csv_path.stem
        # Skip non-table helper artifacts if any appear in the objects dir.
        if table_name in {"dataset_manifest", "object_generation_manifest"}:
            continue
        if "." in table_name:
            schema_name, lakehouse_table = table_name.split(".", 1)
        else:
            schema_name, lakehouse_table = "dbo", table_name
        logical_name = f"{schema_name}_{lakehouse_table}"
        specs.append((logical_name, schema_name, lakehouse_table, csv_path.name))
    return specs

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


def _build_table(logical: str, schema_name: str, lakehouse_table: str, columns: list[str]) -> dict:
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
        "sourceLineageTag": f"[{schema_name}].[{lakehouse_table}]",
        "columns": table_columns,
        "partitions": [
            {
                "name": logical,
                "mode": "directLake",
                "source": {
                    "type": "entity",
                    "entityName": lakehouse_table,
                    "schemaName": schema_name,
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
    table_specs = _table_specs_from_objects(objects_dir)
    if not table_specs:
        raise RuntimeError(f"No CSV table files found in {objects_dir}")

    tables = []
    for logical, schema_name, lh_table, csv_file in table_specs:
        cols = _columns_from_csv(objects_dir / csv_file)
        tables.append(_build_table(logical, schema_name, lh_table, cols))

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
