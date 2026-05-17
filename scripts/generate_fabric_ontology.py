from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def to_local_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", value.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        return "Unnamed"
    if cleaned[0].isdigit():
        cleaned = f"N_{cleaned}"
    return cleaned


def to_class_name(table_name: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", table_name)
    words = [p for p in parts if p]
    if not words:
        return "UnnamedTable"
    return "".join(word[:1].upper() + word[1:] for word in words)


def infer_xsd_type(column_name: str) -> str:
    c = column_name.lower()
    if c.endswith("_id"):
        return "xsd:string"
    if "date" in c or c.endswith("_at") or c.endswith("_utc"):
        return "xsd:dateTime"
    if c.startswith("is_") or c.startswith("has_"):
        return "xsd:boolean"
    if c.endswith("_probability") or c.endswith("_rate") or c.endswith("_score"):
        return "xsd:decimal"
    if c.endswith("_qty") or c.endswith("_days") or c in {"year", "quarter", "month", "week"}:
        return "xsd:integer"
    return "xsd:string"


def build_ontology_text(model: dict) -> str:
    model_name = str(model.get("name", "sm_fabric_iq"))
    model_version = str(model.get("version", "1.0.0"))

    tables = model.get("tables", [])
    relationships = model.get("relationships", [])
    measures = model.get("measures", [])

    lines: list[str] = []
    lines.append("@prefix fiq: <https://fabriciq.example.org/ontology#> .")
    lines.append("@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .")
    lines.append("@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .")
    lines.append("@prefix owl: <http://www.w3.org/2002/07/owl#> .")
    lines.append("@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .")
    lines.append("")
    lines.append("fiq:Ontology a owl:Ontology ;")
    lines.append(f"  rdfs:label \"Fabric IQ Ontology ({model_name})\" ;")
    lines.append(
        f"  rdfs:comment \"Generated from semantic model {model_name} version {model_version}.\" ."
    )
    lines.append("")

    lines.append("fiq:Entity a owl:Class .")

    table_class_map: dict[str, str] = {}
    for table in tables:
        table_name = str(table.get("name", "unknown_table"))
        class_name = to_class_name(table_name)
        table_class_map[table_name] = class_name

        lines.append(f"fiq:{class_name} a owl:Class ;")
        lines.append("  rdfs:subClassOf fiq:Entity ;")
        lines.append(f"  rdfs:label \"{table_name}\" .")

    lines.append("")

    for table in tables:
        table_name = str(table.get("name", "unknown_table"))
        class_name = table_class_map[table_name]
        columns = table.get("columns", [])
        for column in columns:
            column_name = str(column)
            prop_name = to_local_name(f"{table_name}_{column_name}")
            xsd_type = infer_xsd_type(column_name)
            lines.append(f"fiq:{prop_name} a owl:DatatypeProperty ;")
            lines.append(f"  rdfs:domain fiq:{class_name} ;")
            lines.append(f"  rdfs:range {xsd_type} ;")
            lines.append(f"  rdfs:label \"{table_name}.{column_name}\" .")

    lines.append("")

    for rel in relationships:
        source = str(rel.get("from", ""))
        target = str(rel.get("to", ""))
        if "." not in source or "." not in target:
            continue

        from_table = source.split(".", 1)[0]
        to_table = target.split(".", 1)[0]
        if from_table not in table_class_map or to_table not in table_class_map:
            continue

        rel_name = to_local_name(f"rel_{from_table}_to_{to_table}")
        lines.append(f"fiq:{rel_name} a owl:ObjectProperty ;")
        lines.append(f"  rdfs:domain fiq:{table_class_map[from_table]} ;")
        lines.append(f"  rdfs:range fiq:{table_class_map[to_table]} ;")
        lines.append(f"  rdfs:label \"{source} -> {target}\" .")

    lines.append("")

    lines.append("fiq:SemanticMeasure a owl:Class ;")
    lines.append("  rdfs:subClassOf fiq:Entity .")
    lines.append("")

    for measure in measures:
        measure_name = str(measure.get("name", "measure"))
        individual = to_local_name(f"measure_{measure_name}")
        lines.append(f"fiq:{individual} a fiq:SemanticMeasure ;")
        lines.append(f"  rdfs:label \"{measure_name}\" .")

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Fabric ontology TTL from semantic model JSON")
    parser.add_argument(
        "--semantic-model",
        default="fabric/semantic-model/fabric_iq_semantic_model.json",
        help="Path to semantic model JSON",
    )
    parser.add_argument(
        "--output",
        default="fabric/ontology/fabric_iq_ontology.ttl",
        help="Path to output ontology TTL",
    )
    args = parser.parse_args()

    model_path = Path(args.semantic_model)
    output_path = Path(args.output)

    if not model_path.exists():
        raise FileNotFoundError(f"Semantic model file not found: {model_path}")

    model = json.loads(model_path.read_text(encoding="utf-8"))
    ontology = build_ontology_text(model)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(ontology, encoding="utf-8")

    print(f"Generated ontology: {output_path}")


if __name__ == "__main__":
    main()
