from __future__ import annotations

import argparse
import json
from pathlib import Path


PBIR_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json"
REPORT_JSON_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/1.2.0/schema.json"
VERSION_JSON_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json"
PAGES_JSON_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json"
PAGE_JSON_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/1.3.0/schema.json"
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


def _build_report_json_content(title: str) -> dict:
    # Keep report metadata minimal and schema-compliant for Fabric PBIR imports.
    return {
        "$schema": REPORT_JSON_SCHEMA,
        "themeCollection": {},
        "layoutOptimization": "None",
    }


def _build_pages_json_content(page_name: str) -> dict:
    return {
        "$schema": PAGES_JSON_SCHEMA,
        "pageOrder": [page_name],
        "activePageName": page_name,
    }


def _build_page_json_content(page_name: str) -> dict:
    return {
        "$schema": PAGE_JSON_SCHEMA,
        "name": page_name,
        "displayName": "Page 1",
        "displayOption": "FitToPage",
        "height": 720,
        "width": 1280,
    }


def _build_version_json_content() -> dict:
    return {
        "$schema": VERSION_JSON_SCHEMA,
        "version": "2.0.0"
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
        report_slug = _slug(report_name)
        page_name = "ReportSection"
        pbir = _build_pbir_content()
        report_json = _build_report_json_content(report_name)
        version_json = _build_version_json_content()
        pages_json = _build_pages_json_content(page_name)
        page_json = _build_page_json_content(page_name)

        output_path = output_dir / f"{report_slug}.pbir"
        output_path.write_text(json.dumps(pbir, indent=2), encoding="utf-8")

        report_json_path = output_dir / f"{report_slug}.report.json"
        report_json_path.write_text(json.dumps(report_json, indent=2), encoding="utf-8")

        version_json_path = output_dir / f"{report_slug}.version.json"
        version_json_path.write_text(json.dumps(version_json, indent=2), encoding="utf-8")

        pages_json_path = output_dir / f"{report_slug}.pages.json"
        pages_json_path.write_text(json.dumps(pages_json, indent=2), encoding="utf-8")

        page_json_path = output_dir / f"{report_slug}.page.json"
        page_json_path.write_text(json.dumps(page_json, indent=2), encoding="utf-8")

        print(f"Generated report definition: {output_path}")
        print(f"Generated report layout: {report_json_path}")
        print(f"Generated report version metadata: {version_json_path}")
        print(f"Generated report pages metadata: {pages_json_path}")
        print(f"Generated report page definition: {page_json_path}")


if __name__ == "__main__":
    main()
