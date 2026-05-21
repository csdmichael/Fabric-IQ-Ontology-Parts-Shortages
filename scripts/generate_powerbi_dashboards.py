from __future__ import annotations

import argparse
import json
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "-" for ch in name).strip("-")


def _dashboard_payload(
    *,
    name: str,
    description: str,
    semantic_model: str,
    primary_topic: str,
    linked_reports: list[str],
    visual_contracts: list[dict],
) -> dict:
    return {
        "displayName": name,
        "description": description,
        "semanticModel": semantic_model,
        "primaryTopic": primary_topic,
        "linkedReports": linked_reports,
        "visualContracts": visual_contracts,
        "generatedBy": "scripts/generate_powerbi_dashboards.py",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Power BI dashboard JSON definitions for Fabric deployment")
    parser.add_argument(
        "--semantic-model",
        default="fabric/semantic-model/fabric_iq_semantic_model.json",
        help="Path to semantic model JSON",
    )
    parser.add_argument(
        "--output-dir",
        default="fabric/dashboards",
        help="Directory where dashboard JSON files are written",
    )
    args = parser.parse_args()

    semantic_model_path = Path(args.semantic_model)
    output_dir = Path(args.output_dir)

    if not semantic_model_path.exists():
        raise FileNotFoundError(f"Semantic model file not found: {semantic_model_path}")

    semantic_model = _read_json(semantic_model_path)
    semantic_model_name = str(semantic_model.get("name", "sm_part_shortages"))

    dashboards = [
        _dashboard_payload(
            name="Shortages Executive Dashboard",
            description=(
                "Executive overview of confirmed and predicted shortages, supply gap, MRP pressure, "
                "and supplier exposure — sourced entirely from the 20 customer lakehouse tables."
            ),
            semantic_model=semantic_model_name,
            primary_topic="predictionsInsights",
            linked_reports=["shortages-executive-report"],
            visual_contracts=[
                {
                    "title": "Shortage Volume by Severity (ztype)",
                    "chartType": "bar",
                    "topic": "predictionsInsights",
                    "table": "zspm_shortages",
                    "x": "ztype",
                    "y": "Total Shortages",
                },
                {
                    "title": "Critical Shortages",
                    "chartType": "card",
                    "topic": "predictionsInsights",
                    "table": "zspm_shortages",
                    "measure": "Critical Shortages",
                },
                {
                    "title": "Average Supply Gap",
                    "chartType": "card",
                    "topic": "predictionsInsights",
                    "table": "zspm_shortages",
                    "measure": "Average Supply Gap",
                },
                {
                    "title": "Top Suppliers by Open Shortages",
                    "chartType": "bar",
                    "topic": "predictionsInsights",
                    "table": "zspm_shortages",
                    "x": "lifnr",
                    "y": "Total Shortages",
                    "topN": 10,
                },
                {
                    "title": "Open PO Quantity by Buyer Group",
                    "chartType": "bar",
                    "topic": "predictionsInsights",
                    "table": "rpt_purchase_orders",
                    "x": "buyer_group_name",
                    "y": "Open Quantity",
                },
                {
                    "title": "Forecast Consumption by Plant",
                    "chartType": "bar",
                    "topic": "predictionsInsights",
                    "table": "zmmforecast",
                    "x": "werks",
                    "y": "Forecast Consumption",
                },
            ],
        ),
        _dashboard_payload(
            name="SPM Feedback and Resolution Dashboard",
            description=(
                "Tracks SPM supply-path commentary, disposition codes, NCI and engineering "
                "problem-report linkage for shortages — built on the customer-provided tables only."
            ),
            semantic_model=semantic_model_name,
            primary_topic="recentFeedback",
            linked_reports=["spm-feedback-and-resolution-report"],
            visual_contracts=[
                {
                    "title": "Disposition Code Mix",
                    "chartType": "donut",
                    "topic": "recentFeedback",
                    "table": "zspm_shortages",
                    "category": "zdone_cd",
                    "value": "Total Shortages",
                },
                {
                    "title": "Supply Path Mix (zsupway)",
                    "chartType": "donut",
                    "topic": "recentFeedback",
                    "table": "zspm_shortages",
                    "category": "zsupway",
                    "value": "Total Shortages",
                },
                {
                    "title": "Open Non-Conformances",
                    "chartType": "card",
                    "topic": "recentFeedback",
                    "table": "rpt_nci_legacy",
                    "measure": "Open Non-Conformances",
                },
                {
                    "title": "Problem Reports by State",
                    "chartType": "bar",
                    "topic": "recentFeedback",
                    "table": "zt_iplm_problem_report",
                    "x": "state",
                    "y": "Total Problem Reports",
                },
                {
                    "title": "Feedback by Part",
                    "chartType": "table",
                    "topic": "recentFeedback",
                    "table": "zspm_shortages",
                    "columns": [
                        "matnr",
                        "lifnr",
                        "ztype",
                        "zsupway",
                        "zdone_cd",
                        "sbm_comments",
                    ],
                },
            ],
        ),
    ]

    output_dir.mkdir(parents=True, exist_ok=True)

    for item in dashboards:
        file_name = f"{_slug(item['displayName'])}.json"
        destination = output_dir / file_name
        destination.write_text(json.dumps(item, indent=2), encoding="utf-8")
        print(f"Generated dashboard definition: {destination}")


if __name__ == "__main__":
    main()
