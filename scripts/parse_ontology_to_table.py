from __future__ import annotations

import argparse
import csv
from datetime import UTC, datetime
from pathlib import Path


def _split_qname(value: str) -> tuple[str, str]:
    if ":" in value:
        prefix, local = value.split(":", 1)
        return prefix.strip(), local.strip()
    return "", value.strip()


def _expand_token(token: str, prefixes: dict[str, str]) -> tuple[str, str]:
    token = token.strip()
    if token.startswith("<") and token.endswith(">"):
        return token[1:-1], ""
    if ":" in token:
        prefix, local = _split_qname(token)
        if prefix in prefixes:
            return f"{prefixes[prefix]}{local}", prefix
    return token, ""


def _parse_statement(statement: str, prefixes: dict[str, str]) -> list[dict[str, str]]:
    normalized = " ".join(statement.strip().split())
    if not normalized or normalized.startswith("@prefix"):
        return []
    if normalized.endswith("."):
        normalized = normalized[:-1].strip()

    first_space = normalized.find(" ")
    if first_space <= 0:
        return []

    subject_token = normalized[:first_space].strip()
    predicates_block = normalized[first_space + 1 :].strip()
    predicate_entries = [entry.strip() for entry in predicates_block.split(" ; ") if entry.strip()]

    subject, subject_prefix = _expand_token(subject_token, prefixes)
    triples: list[dict[str, str]] = []

    for entry in predicate_entries:
        pred_space = entry.find(" ")
        if pred_space <= 0:
            continue
        predicate_token = entry[:pred_space].strip()
        object_token = entry[pred_space + 1 :].strip()

        if predicate_token == "a":
            predicate_token = "rdf:type"

        if object_token.startswith('"') and object_token.endswith('"') and len(object_token) >= 2:
            object_value = object_token[1:-1]
            object_type = "literal"
            object_prefix = ""
        else:
            object_value, object_prefix = _expand_token(object_token, prefixes)
            object_type = "iri"

        predicate_value, predicate_prefix = _expand_token(predicate_token, prefixes)

        triples.append(
            {
                "subject": subject,
                "predicate": predicate_value,
                "object": object_value,
                "object_type": object_type,
                "subject_prefix": subject_prefix,
                "predicate_prefix": predicate_prefix,
                "object_prefix": object_prefix,
            }
        )

    return triples


def parse_ttl_to_rows(ttl_path: Path, ontology_name: str) -> list[dict[str, str]]:
    text = ttl_path.read_text(encoding="utf-8")
    lines = text.splitlines()

    prefixes: dict[str, str] = {
        "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    }

    statements: list[str] = []
    current: list[str] = []

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        if line.startswith("@prefix"):
            try:
                body = line[len("@prefix") :].strip()
                name_part, uri_part = body.split(" ", 1)
                prefix = name_part.rstrip(":").strip()
                uri = uri_part.strip().rstrip(".").strip()
                if uri.startswith("<") and uri.endswith(">"):
                    prefixes[prefix] = uri[1:-1]
            except Exception:
                pass
            continue

        current.append(line)
        if line.endswith("."):
            statements.append(" ".join(current))
            current = []

    if current:
        statements.append(" ".join(current))

    rows: list[dict[str, str]] = []
    loaded_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

    triple_index = 1
    for statement in statements:
        triples = _parse_statement(statement, prefixes)
        for triple in triples:
            rows.append(
                {
                    "triple_id": f"trp_{triple_index:06d}",
                    "subject": triple["subject"],
                    "predicate": triple["predicate"],
                    "object": triple["object"],
                    "object_type": triple["object_type"],
                    "subject_prefix": triple["subject_prefix"],
                    "predicate_prefix": triple["predicate_prefix"],
                    "object_prefix": triple["object_prefix"],
                    "ontology_name": ontology_name,
                    "loaded_at_utc": loaded_at,
                }
            )
            triple_index += 1

    return rows


def write_rows_to_csv(rows: list[dict[str, str]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "triple_id",
        "subject",
        "predicate",
        "object",
        "object_type",
        "subject_prefix",
        "predicate_prefix",
        "object_prefix",
        "ontology_name",
        "loaded_at_utc",
    ]

    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse ontology TTL into ontology_triples.csv")
    parser.add_argument("--ontology", default="fabric/ontology/fabric_iq_ontology.ttl", help="Path to ontology TTL file")
    parser.add_argument("--output", default="fabric/output/objects/ontology_triples.csv", help="Path to output CSV")
    parser.add_argument("--name", default="fabric_iq_ontology", help="Ontology logical name")
    args = parser.parse_args()

    ontology_path = Path(args.ontology)
    output_path = Path(args.output)

    if not ontology_path.exists():
        raise FileNotFoundError(f"Ontology file not found: {ontology_path}")

    rows = parse_ttl_to_rows(ttl_path=ontology_path, ontology_name=args.name)
    write_rows_to_csv(rows, output_path)

    print(f"Generated ontology triples CSV: {output_path} ({len(rows)} triples)")


if __name__ == "__main__":
    main()
