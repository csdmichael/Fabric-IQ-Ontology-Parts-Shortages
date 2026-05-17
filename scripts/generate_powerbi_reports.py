from __future__ import annotations

import argparse
import json
from pathlib import Path


PBIR_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json"
SEMANTIC_MODEL_ID_PLACEHOLDER = "__SEMANTIC_MODEL_ID__"


def _slug(value: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")


def _build_pbir_content() -> dict:
    return {
        "$schema": PBIR_SCHEMA,
        "version": "4.0",
        "datasetReference": {
            "byConnection": {
                "connectionString": f"semanticmodelid={SEMANTIC_MODEL_ID_PLACEHOLDER}"
            }
        }
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate PBIR report definitions for Fabric deployment")
    parser.add_argument(
        "--semantic-model",
        default="fabric/semantic-model/fabric_iq_semantic_model.json",
        help="Path to semantic model JSON",
    )
    parser.add_argument(
        "--output-dir",
        default="fabric/reports",
        help="Output directory for generated .pbir files",
    )
    args = parser.parse_args()

    semantic_model_path = Path(args.semantic_model)
    output_dir = Path(args.output_dir)

    if not semantic_model_path.exists():
        raise FileNotFoundError(f"Semantic model file not found: {semantic_model_path}")

    semantic_model = json.loads(semantic_model_path.read_text(encoding="utf-8"))
    semantic_model_name = str(semantic_model.get("name", "sm_part_shortages"))

    report_defs = [
        {
            "name": "Shortages Executive Report",
            "description": "Executive report for shortage exposure and recommendation posture.",
        },
        {
            "name": "SPM Feedback and Resolution Report",
            "description": "Operational report for SPM approvals, outcomes, and closure trend.",
        },
    ]

    output_dir.mkdir(parents=True, exist_ok=True)

    for report in report_defs:
        report_name = report["name"]
        pbir = _build_pbir_content()
        pbir["reportDescription"] = report["description"]
        pbir["semanticModelName"] = semantic_model_name

        output_path = output_dir / f"{_slug(report_name)}.pbir"
        output_path.write_text(json.dumps(pbir, indent=2), encoding="utf-8")
        print(f"Generated report definition: {output_path}")


if __name__ == "__main__":
    main()
