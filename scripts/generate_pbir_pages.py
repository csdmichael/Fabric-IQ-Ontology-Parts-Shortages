"""
Generate PBIR per-report `<basename>.pages/` directory trees with table visuals.

Layout produced (one folder per report):
    fabric/reports/<reportName>.pages/
        pages.json
        <pageName>/
            page.json
            visuals/
                <visualName>/
                    visual.json

Deploy script picks these up automatically and ships them as PBIR parts:
    definition/pages/pages.json
    definition/pages/<pageName>/page.json
    definition/pages/<pageName>/visuals/<visualName>/visual.json

This script is idempotent: it deletes the .pages directory if it exists and rewrites it.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


PAGE_WIDTH = 1280
PAGE_HEIGHT = 720


def _page(name: str, display: str, ordinal: int) -> dict:
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/1.4.0/schema.json",
        "name": name,
        "displayName": display,
        "displayOption": "FitToPage",
        "height": PAGE_HEIGHT,
        "width": PAGE_WIDTH,
    }


def _column_projection(entity: str, column: str) -> dict:
    qref = f"{entity}.{column}"
    return {
        "field": {
            "Column": {
                "Expression": {"SourceRef": {"Entity": entity}},
                "Property": column,
            }
        },
        "queryRef": qref,
        "nativeQueryRef": qref,
    }


def _table_visual(visual_name: str, entity: str, columns: list[str]) -> dict:
    projections = [_column_projection(entity, c) for c in columns]
    return {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/1.4.0/schema.json",
        "name": visual_name,
        "position": {
            "x": 16,
            "y": 16,
            "z": 0,
            "width": PAGE_WIDTH - 32,
            "height": PAGE_HEIGHT - 32,
            "tabOrder": 0,
        },
        "visual": {
            "visualType": "tableEx",
            "query": {
                "queryState": {
                    "Values": {"projections": projections}
                }
            },
            "drillFilterOtherVisuals": True,
        },
        "howCreated": "InsertVisualButton",
    }


# Report definitions: each report has one or more pages, each page has one table visual.
# Every entity + column referenced here must exist in the customer-provided lakehouse tables
# (lh_part_shortages_v2) and in fabric/semantic-model/fabric_iq_semantic_model.json.
REPORTS = {
    "shortages-executive-report": [
        {
            "page_name": "shortages_kpi",
            "page_display": "Shortages KPIs",
            "visual_name": "zspmShortagesTable",
            "entity": "zspm_shortages",
            "columns": [
                "zshortno",
                "matnr",
                "werks",
                "lifnr",
                "ztype",
                "gap",
                "zsupway",
                "sbm_comments",
            ],
        },
        {
            "page_name": "mrp_pipeline",
            "page_display": "MRP Pipeline",
            "visual_name": "mdtbRequirementsTable",
            "entity": "mdtb",
            "columns": ["dtnum", "wrk02", "mng01", "dat01", "delnr", "delps", "delkz"],
        },
        {
            "page_name": "purchase_order_aging",
            "page_display": "Purchase Order Aging",
            "visual_name": "purchaseOrderAgingTable",
            "entity": "rpt_purchase_orders",
            "columns": [
                "po_number",
                "po_line",
                "buyer_group",
                "buyer_group_name",
                "po_final_create_date",
                "po_line_creation_date",
                "open_qty",
                "loekz",
            ],
        },
        {
            "page_name": "supplier_risk",
            "page_display": "Supplier Risk",
            "visual_name": "supplierRiskTable",
            "entity": "supplier",
            "columns": [
                "supplier_code",
                "supplier_business_mgr_text",
                "commodity_head_text",
                "commodity_sub_head_text",
                "scm_lead_text",
                "strat_commodity_mgr_text",
                "supplier_engnr_text",
            ],
        },
        {
            "page_name": "material_inventory",
            "page_display": "Material Inventory @ Plant",
            "visual_name": "materialInventoryTable",
            "entity": "marc",
            "columns": ["matnr", "werks", "eisbe", "minbe", "mabst", "ekgrp"],
        },
    ],
    "spm-feedback-and-resolution-report": [
        {
            "page_name": "feedback_summary",
            "page_display": "Feedback Summary",
            "visual_name": "feedbackTable",
            "entity": "zspm_shortages",
            "columns": [
                "zshortno",
                "matnr",
                "lifnr",
                "ztype",
                "zdone_cd",
                "zsupway",
                "short_notes",
                "sbm_comments",
            ],
        },
        {
            "page_name": "disposition_codes",
            "page_display": "Disposition Codes",
            "visual_name": "dispositionCodesTable",
            "entity": "zsupp_code_mstr",
            "columns": ["zcode", "zdesc"],
        },
        {
            "page_name": "nonconformance_review",
            "page_display": "Non-Conformance Review",
            "visual_name": "nciReviewTable",
            "entity": "rpt_nci_legacy",
            "columns": ["iqms_id", "part_number", "date_opened", "is_closed"],
        },
        {
            "page_name": "problem_reports",
            "page_display": "Engineering Problem Reports",
            "visual_name": "problemReportTable",
            "entity": "zt_iplm_problem_report",
            "columns": ["name", "state", "priority", "reason"],
        },
        {
            "page_name": "machine_config_status",
            "page_display": "Machine Configuration Status",
            "visual_name": "machineConfigStatusTable",
            "entity": "zpp_lpr_mch_head",
            "columns": ["knum", "fcid", "vbeln_vauf", "configtype"],
        },
    ],
}


def _build_report(reports_dir: Path, report_name: str, pages_spec: list[dict]) -> None:
    pages_dir = reports_dir / f"{report_name}.pages"
    if pages_dir.exists():
        shutil.rmtree(pages_dir)
    pages_dir.mkdir(parents=True, exist_ok=True)

    page_order = []
    for idx, spec in enumerate(pages_spec):
        page_name = spec["page_name"]
        page_dir = pages_dir / page_name
        visuals_dir = page_dir / "visuals" / spec["visual_name"]
        visuals_dir.mkdir(parents=True, exist_ok=True)

        page_json = _page(page_name, spec["page_display"], idx)
        (page_dir / "page.json").write_text(json.dumps(page_json, indent=2), encoding="utf-8")

        visual_json = _table_visual(spec["visual_name"], spec["entity"], spec["columns"])
        (visuals_dir / "visual.json").write_text(json.dumps(visual_json, indent=2), encoding="utf-8")

        page_order.append(page_name)

    pages_json = {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": page_order,
        "activePageName": page_order[0],
    }
    (pages_dir / "pages.json").write_text(json.dumps(pages_json, indent=2), encoding="utf-8")
    print(f"Generated PBIR pages: {pages_dir} ({len(pages_spec)} page(s))")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate PBIR .pages/ trees with table visuals for the demo reports.")
    parser.add_argument("--reports-dir", default="fabric/reports", help="Directory containing the .pbir files")
    args = parser.parse_args()

    reports_dir = Path(args.reports_dir)
    if not reports_dir.exists():
        raise FileNotFoundError(f"Reports directory not found: {reports_dir}")

    for report_name, pages_spec in REPORTS.items():
        pbir_path = reports_dir / f"{report_name}.pbir"
        if not pbir_path.exists():
            print(f"Skipping (no .pbir file): {pbir_path}")
            continue
        _build_report(reports_dir, report_name, pages_spec)


if __name__ == "__main__":
    main()
