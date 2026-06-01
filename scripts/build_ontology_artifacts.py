"""
Build the Fabric IQ business ontology artifacts from a single curated spec
that is grounded in the 20 customer-provided CSV tables loaded into OneLake.

This script is the single source of truth for the ontology. It writes:

  * fabric/ontology/entities/ontology.json
  * fabric/ontology/entities/entities/<Entity>.json            (one per entity)
  * fabric/ontology/entities/relationships/<Source>_<rel>.json (one per relationship)
  * fabric/ontology/fabric_iq_ontology.ttl                     (TTL projection)
  * fabric/semantic-model/fabric_iq_semantic_model.json        (semantic model spec)
  * docs/architecture/fabric-ontology.md                       (Mermaid + tables)
  * docs/architecture/erd-diagram.md                           (Mermaid ER diagram)
  * src/app/pages/data-sources/ontology-catalog.generated.ts   (UI catalog)

Every entity binds to a real Lakehouse table (lowercase SAP-style name) and
every property maps to a real CSV column. Every relationship key column is
present in the bound source table — no synthetic identifiers are introduced.

The ontology covers seven business sub-domains:
  * Procurement     : PurchaseOrderHeader, PurchaseOrderLine, Supplier, SupplierActionCode
  * Material        : MaterialPlant, MaterialValuation, DemandForecast
  * Planning        : MrpHeader, MrpElement, Reservation
  * Sales           : SalesOrderItem
  * Configuration   : MachineConfigHeader, MachineConfigItem, MachineConfigDetail,
                      Product, ProductionOperationModule
  * Shortage        : ShortageEvent
  * Quality         : NonConformanceRecord, ProblemReport, PartProblemReportLink

Usage
-----
    python scripts/build_ontology_artifacts.py
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


REPO_ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY_DIR = REPO_ROOT / "fabric" / "ontology"
ENTITIES_DIR = ONTOLOGY_DIR / "entities"
ENTITY_FILES_DIR = ENTITIES_DIR / "entities"
RELATIONSHIP_FILES_DIR = ENTITIES_DIR / "relationships"
TTL_PATH = ONTOLOGY_DIR / "fabric_iq_ontology.ttl"
SEMANTIC_MODEL_PATH = REPO_ROOT / "fabric" / "semantic-model" / "fabric_iq_semantic_model.json"
DOC_ONTOLOGY_PATH = REPO_ROOT / "docs" / "architecture" / "fabric-ontology.md"
DOC_ERD_PATH = REPO_ROOT / "docs" / "architecture" / "erd-diagram.md"
UI_CATALOG_PATH = REPO_ROOT / "src" / "app" / "pages" / "data-sources" / "ontology-catalog.generated.ts"


# ---------------------------------------------------------------------------
# Spec
# ---------------------------------------------------------------------------


@dataclass
class Prop:
    name: str
    value_type: str  # String | DateTime | Double | BigInt | Boolean
    description: str


@dataclass
class Entity:
    name: str            # CamelCase ontology entity name
    label: str           # Human label for diagrams / UI
    description: str
    source_table: str    # Lakehouse table (lowercase, no schema)
    source_schema: str   # Lakehouse schema (e.g. ecc, mdm, scm, eng, quality)
    id_properties: list[str]
    display_property: str
    color: str
    domain: str          # Grouping for diagrams / docs
    properties: list[Prop]


@dataclass
class Relationship:
    name: str            # camelCase
    source: str          # source entity name
    target: str          # target entity name
    description: str
    source_table: str    # table used to materialise the join
    source_schema: str   # Lakehouse schema of source_table
    source_keys: list[tuple[str, str]]   # (sourceColumn, targetProperty on source entity)
    target_keys: list[tuple[str, str]]   # (sourceColumn, targetProperty on target entity)


ENTITIES: list[Entity] = [
    Entity(
        name="PurchaseOrderHeader",
        label="Purchase Order",
        description="Header record of a purchase order placed with a supplier (SAP EKKO).",
        source_table="ekko",
        source_schema="ecc",
        id_properties=["ebeln"],
        display_property="ebeln",
        color="#0078d4",
        domain="Procurement",
        properties=[
            Prop("ebeln", "String", "Purchasing document number (primary key)."),
        ],
    ),
    Entity(
        name="PurchaseOrderLine",
        label="Purchase Order Line",
        description="Reporting line of an open or recently created purchase order (rpt_purchase_orders).",
        source_table="rpt_purchase_orders",
        source_schema="scm",
        id_properties=["po_number", "po_line"],
        display_property="po_number",
        color="#1f6feb",
        domain="Procurement",
        properties=[
            Prop("po_number", "String", "Purchase order number (matches PurchaseOrderHeader.ebeln)."),
            Prop("po_line", "String", "Purchase order line item."),
            Prop("po_final_create_date", "DateTime", "Date the PO was finalised."),
            Prop("po_line_creation_date", "DateTime", "Date the PO line was created."),
            Prop("buyer_group", "String", "Buyer group / purchasing group code."),
            Prop("buyer_group_name", "String", "Human-readable buyer group name."),
            Prop("loekz", "String", "Deletion indicator flag from SAP."),
            Prop("open_qty", "Double", "Remaining open quantity on the PO line."),
        ],
    ),
    Entity(
        name="Supplier",
        label="Supplier",
        description="Master record for a supplier, including SCM and commodity ownership (mdm.supplier).",
        source_table="supplier",
        source_schema="mdm",
        id_properties=["supplier_code"],
        display_property="supplier_code",
        color="#d83b01",
        domain="Procurement",
        properties=[
            Prop("supplier_code", "String", "Supplier code (matches SAP LIFNR)."),
            Prop("supplier_business_mgr_text", "String", "Supplier Business Manager (SBM) owning the supplier."),
            Prop("sqad_grp_lead_text", "String", "Supplier Quality Assurance Department group lead."),
            Prop("commodity_head_text", "String", "Commodity head responsible for the supplier."),
            Prop("commodity_sub_head_text", "String", "Commodity sub-head."),
            Prop("scm_lead_text", "String", "SCM lead assigned to the supplier."),
            Prop("strat_commodity_mgr_text", "String", "Strategic commodity manager."),
            Prop("supplier_engnr_text", "String", "Supplier engineer assigned."),
        ],
    ),
    Entity(
        name="SupplierActionCode",
        label="Supplier Action Code",
        description="Reference list of supplier disposition / closure codes used when working a shortage (ecc.zsupp_code_mstr).",
        source_table="zsupp_code_mstr",
        source_schema="ecc",
        id_properties=["zcode"],
        display_property="zcode",
        color="#a4262c",
        domain="Procurement",
        properties=[
            Prop("zcode", "String", "Supplier disposition code (matches zspm_shortages.zdone_cd)."),
            Prop("zdesc", "String", "Description of the disposition code."),
        ],
    ),
    Entity(
        name="MaterialPlant",
        label="Material @ Plant",
        description="Material master at a plant: safety stock, reorder point, max stock and purchasing group (SAP MARC). Identified by material number for the customer data scope (one plant per material in the active dataset).",
        source_table="marc",
        source_schema="ecc",
        id_properties=["matnr"],
        display_property="matnr",
        color="#107c10",
        domain="Material",
        properties=[
            Prop("matnr", "String", "Material number."),
            Prop("werks", "String", "Plant code."),
            Prop("eisbe", "Double", "Safety stock quantity."),
            Prop("minbe", "Double", "Reorder point."),
            Prop("mabst", "Double", "Maximum stock level."),
            Prop("ekgrp", "String", "Purchasing group responsible for the material."),
        ],
    ),
    Entity(
        name="MaterialValuation",
        label="Material Valuation",
        description="Per-valuation-area inventory accounting record for a material (SAP MBEW). Identified by material number for the customer data scope (one valuation row per material in the active dataset).",
        source_table="mbew",
        source_schema="ecc",
        id_properties=["matnr"],
        display_property="matnr",
        color="#498205",
        domain="Material",
        properties=[
            Prop("matnr", "String", "Material number."),
            Prop("bwkey", "String", "Valuation area code (typically the plant)."),
            Prop("lbkum", "Double", "Total valuated stock quantity."),
        ],
    ),
    Entity(
        name="DemandForecast",
        label="Demand Forecast",
        description="Forecast of consumption per material (ecc.zmmforecast). Identified by material number for the customer data scope.",
        source_table="zmmforecast",
        source_schema="ecc",
        id_properties=["matnr"],
        display_property="matnr",
        color="#8764b8",
        domain="Material",
        properties=[
            Prop("matnr", "String", "Material number."),
            Prop("werks", "String", "Plant code."),
            Prop("cons", "Double", "Forecast consumption quantity."),
            Prop("eisbe", "Double", "Forecast safety stock target."),
        ],
    ),
    Entity(
        name="MrpHeader",
        label="MRP Header",
        description="Header of an MRP planning document for a material at a plant (SAP MDKP).",
        source_table="mdkp",
        source_schema="ecc",
        id_properties=["dtnum"],
        display_property="dtnum",
        color="#005a9e",
        domain="Planning",
        properties=[
            Prop("dtart", "String", "MRP list type."),
            Prop("dtnum", "String", "MRP document number (primary key)."),
            Prop("matnr", "String", "Material number planned."),
            Prop("plwrk", "String", "Planning plant (matches MaterialPlant.werks)."),
            Prop("dsdat", "DateTime", "Last MRP run date."),
        ],
    ),
    Entity(
        name="MrpElement",
        label="MRP Element",
        description="Line item of an MRP document representing a supply or demand element (SAP MDTB).",
        source_table="mdtb",
        source_schema="ecc",
        id_properties=["dtnum", "dtpos"],
        display_property="dtnum",
        color="#0078d7",
        domain="Planning",
        properties=[
            Prop("dtnum", "String", "MRP document number."),
            Prop("wrk02", "String", "Plant of the MRP element."),
            Prop("mng01", "Double", "Quantity of the MRP element."),
            Prop("dat01", "DateTime", "Date of the MRP element."),
            Prop("dtpos", "String", "MRP element line position."),
            Prop("plumi", "String", "Plus / minus sign for the quantity."),
            Prop("delnr", "String", "Source document number (matches ekko.ebeln when triggered by a PO)."),
            Prop("delps", "String", "Source document line."),
            Prop("delet", "String", "Source document schedule line."),
            Prop("umdat", "DateTime", "Date of last change."),
            Prop("delkz", "String", "MRP element category code."),
            Prop("baart", "String", "Order type."),
        ],
    ),
    Entity(
        name="Reservation",
        label="Reservation",
        description="Material reservation tied to a production order or planned order (SAP RESB).",
        source_table="resb",
        source_schema="ecc",
        id_properties=["rsnum", "rspos"],
        display_property="rsnum",
        color="#5c2e91",
        domain="Planning",
        properties=[
            Prop("matnr", "String", "Material number reserved."),
            Prop("aufnr", "String", "Order number the reservation belongs to."),
            Prop("plnum", "String", "Planned order number."),
            Prop("rsnum", "String", "Reservation number."),
            Prop("rspos", "String", "Reservation line position."),
            Prop("lgort", "String", "Storage location of the reservation."),
            Prop("bdart", "String", "Reservation category."),
            Prop("wempf", "String", "Goods recipient."),
        ],
    ),
    Entity(
        name="SalesOrderItem",
        label="Sales Order Line",
        description="Sales document line item representing a customer commitment (SAP VBAP). Identified by sales document number for the customer data scope (one line per sales document in the active dataset).",
        source_table="vbap",
        source_schema="ecc",
        id_properties=["vbeln"],
        display_property="vbeln",
        color="#c239b3",
        domain="Sales",
        properties=[
            Prop("pstyv", "String", "Item category."),
            Prop("vbeln", "String", "Sales document number."),
            Prop("posnr", "String", "Sales document line item number."),
        ],
    ),
    Entity(
        name="MachineConfigHeader",
        label="Machine Config Header",
        description="Header of an LPR machine configuration aligned to a sales order (ecc.zpp_lpr_mch_head).",
        source_table="zpp_lpr_mch_head",
        source_schema="ecc",
        id_properties=["knum"],
        display_property="knum",
        color="#038387",
        domain="Configuration",
        properties=[
            Prop("knum", "String", "Configuration number (primary key)."),
            Prop("fcid", "String", "Final configuration identifier."),
            Prop("vbeln_vauf", "String", "Sales order this configuration is attached to (matches vbap.vbeln)."),
            Prop("configtype", "String", "Configuration type code."),
        ],
    ),
    Entity(
        name="MachineConfigItem",
        label="Machine Config Item",
        description="Component / part inside a machine configuration tree (ecc.zpp_lpr_mch_item).",
        source_table="zpp_lpr_mch_item",
        source_schema="ecc",
        id_properties=["knum", "parentknum", "ben"],
        display_property="knum",
        color="#00b294",
        domain="Configuration",
        properties=[
            Prop("knum", "String", "Configuration number this item belongs to."),
            Prop("parentknum", "String", "Parent configuration node."),
            Prop("ben", "String", "Bill of material position."),
            Prop("pom", "String", "Production Operation Module identifier."),
            Prop("product", "String", "Product code installed at this position."),
            Prop("vbelp", "String", "Sales document line linkage."),
            Prop("serialnum", "String", "Serial number of the installed component."),
            Prop("ship_compl", "String", "Ship-complete flag."),
            Prop("zposition", "String", "Internal position code."),
            Prop("inactive", "String", "Inactive flag."),
        ],
    ),
    Entity(
        name="MachineConfigDetail",
        label="Machine Config Milestone",
        description="Milestone / detail row attached to a machine configuration (ecc.zpp_lpr_mch_detl).",
        source_table="zpp_lpr_mch_detl",
        source_schema="ecc",
        id_properties=["knum", "milestone"],
        display_property="knum",
        color="#018574",
        domain="Configuration",
        properties=[
            Prop("inactive", "String", "Inactive flag."),
            Prop("knum", "String", "Configuration number."),
            Prop("milestone", "String", "Milestone identifier."),
            Prop("milestone_date", "DateTime", "Planned or actual milestone date."),
        ],
    ),
    Entity(
        name="Product",
        label="Product",
        description="Product master record consumed by machine configurations (ecc.zpp_lpr_product).",
        source_table="zpp_lpr_product",
        source_schema="ecc",
        id_properties=["product"],
        display_property="product",
        color="#0099bc",
        domain="Configuration",
        properties=[
            Prop("product", "String", "Product code (primary key)."),
        ],
    ),
    Entity(
        name="ProductionOperationModule",
        label="POM",
        description="Production Operation Module referenced by configuration items (ecc.zpp_lpr_pom).",
        source_table="zpp_lpr_pom",
        source_schema="ecc",
        id_properties=["pom"],
        display_property="pom",
        color="#0072c6",
        domain="Configuration",
        properties=[
            Prop("pom", "String", "Production Operation Module identifier."),
            Prop("description", "String", "Human-readable POM description."),
        ],
    ),
    Entity(
        name="ShortageEvent",
        label="Shortage Event",
        description="A confirmed or predicted part shortage, with all linkage to the upstream PO/MRP/sales/config records (ecc.zspm_shortages).",
        source_table="zspm_shortages",
        source_schema="ecc",
        id_properties=["zshortno"],
        display_property="zshortno",
        color="#b4009e",
        domain="Shortage",
        properties=[
            Prop("zshortno", "String", "Shortage tracking number (primary key)."),
            Prop("zmgrcd", "String", "Manager code that owns the shortage."),
            Prop("ekgrp", "String", "Purchasing group involved."),
            Prop("eknam", "String", "Purchasing group display name."),
            Prop("invoh_flag", "String", "Inventory-on-hand indicator."),
            Prop("mrbqoh", "Double", "MRB on-hand quantity."),
            Prop("fcid", "String", "Final configuration identifier impacted."),
            Prop("sernr", "String", "Serial number impacted."),
            Prop("matnr", "String", "Material number affected."),
            Prop("maktx", "String", "Material short text."),
            Prop("name1", "String", "Supplier or customer name snapshot."),
            Prop("plifz", "Double", "Planned delivery time in days."),
            Prop("shrt_qty", "Double", "Quantity short."),
            Prop("zsoft", "String", "Soft-shortage flag."),
            Prop("zhtfg", "String", "Hard-fail flag."),
            Prop("ebeln", "String", "Linked purchase order number."),
            Prop("ebelp", "String", "Linked purchase order line."),
            Prop("etenr", "String", "Schedule line counter."),
            Prop("poqty", "Double", "PO confirmed quantity."),
            Prop("short_notes", "String", "Operator notes on the shortage."),
            Prop("sbm_comments", "String", "SBM (Supplier Business Manager) commentary."),
            Prop("zneed_dt", "DateTime", "Date material is needed."),
            Prop("zmudt", "DateTime", "Last modification date."),
            Prop("eindt", "DateTime", "Expected delivery date."),
            Prop("zsupway", "String", "Supply path / mitigation code."),
            Prop("gap", "Double", "Net supply/demand gap."),
            Prop("zdone_cd", "String", "Disposition / closure code (joins SupplierActionCode.zcode)."),
            Prop("supkz", "String", "Supplier confirmation status."),
            Prop("mfg_cmmt_dt", "DateTime", "Manufacturing committed date."),
            Prop("werks", "String", "Plant where the shortage was recorded."),
            Prop("majmod_dsnam", "String", "Major model design name."),
            Prop("customer", "String", "Impacted customer."),
            Prop("zerfg", "String", "Engineering-review flag."),
            Prop("vbeln", "String", "Linked sales document number."),
            Prop("ztype", "String", "Severity classification (e.g., BLACK, BRICKRED)."),
            Prop("lifnr", "String", "Supplier code responsible (joins Supplier.supplier_code)."),
            Prop("posnr", "String", "Linked sales document line."),
            Prop("vornr", "String", "Operation number."),
            Prop("tsd", "String", "Target ship date (raw)."),
            Prop("sobsl", "String", "Special procurement type."),
            Prop("delkz", "String", "MRP element category."),
            Prop("delnr", "String", "Source document number."),
            Prop("delps", "String", "Source document line."),
            Prop("shortdate", "DateTime", "Date the shortage was logged."),
            Prop("pmatnr", "String", "Parent material number."),
            Prop("majmod", "String", "Major model identifier."),
            Prop("majmod_code", "String", "Major model code."),
            Prop("sup_qty", "Double", "Supplier-committed quantity."),
            Prop("menge", "Double", "Quantity unit baseline."),
            Prop("seqrel", "String", "Sequence release indicator."),
            Prop("knum", "String", "Linked machine configuration number."),
        ],
    ),
    Entity(
        name="NonConformanceRecord",
        label="Non-Conformance",
        description="Quality non-conformance record from the legacy IQMS extract (quality.rpt_nci_legacy).",
        source_table="rpt_nci_legacy",
        source_schema="quality",
        id_properties=["iqms_id"],
        display_property="iqms_id",
        color="#a80000",
        domain="Quality",
        properties=[
            Prop("iqms_id", "String", "IQMS NCI identifier."),
            Prop("part_number", "String", "Affected part number (matches MaterialPlant.matnr)."),
            Prop("date_opened", "DateTime", "Date the NCI was opened."),
            Prop("is_closed", "Boolean", "Whether the NCI is closed."),
        ],
    ),
    Entity(
        name="ProblemReport",
        label="Problem Report",
        description="Engineering problem report record (eng.zt_iplm_problem_report).",
        source_table="zt_iplm_problem_report",
        source_schema="eng",
        id_properties=["name"],
        display_property="name",
        color="#d13438",
        domain="Quality",
        properties=[
            Prop("name", "String", "Problem report identifier."),
            Prop("state", "String", "Workflow state (e.g., Open, Closed)."),
            Prop("priority", "String", "Priority classification."),
            Prop("reason", "String", "Root cause / reason text."),
        ],
    ),
    Entity(
        name="PartProblemReportLink",
        label="Part ↔ Problem Report",
        description="Link table between a part and an engineering problem report (eng.zt_iplm_part_pr).",
        source_table="zt_iplm_part_pr",
        source_schema="eng",
        id_properties=["part_name", "pr_name"],
        display_property="part_name",
        color="#bf2a13",
        domain="Quality",
        properties=[
            Prop("part_name", "String", "Part number (matches MaterialPlant.matnr)."),
            Prop("pr_name", "String", "Problem report identifier (matches ProblemReport.name)."),
        ],
    ),
    # ------------------------------------------------------------------
    # ML Predictions — written by the 01-03 design + 04-06 prediction notebooks under fabric/notebooks/ into
    # the lh_part_shortages_v2 lakehouse (schema ml). Each table is fully
    # overwritten on every scoring run, so within a single run the
    # shortage_id / (part_number, forecast_week_starting) keys are
    # unique and safe to use as the entity identifier.
    # ------------------------------------------------------------------
    Entity(
        name="PredictedShortageRisk",
        label="Predicted Shortage Risk",
        description=(
            "ML risk score per open shortage (ml.pred_shortage_risk). Produced by the "
            "risk_classifier model in fabric/notebooks/01_ml_design_risk_classifier.fabric.py (training) and 04_ml_prediction_risk_classifier.fabric.py (scoring) and refreshed on "
            "every scoring run."
        ),
        source_table="pred_shortage_risk",
        source_schema="ml",
        id_properties=["shortage_id"],
        display_property="shortage_id",
        color="#5c2d91",
        domain="ML Predictions",
        properties=[
            Prop("shortage_id", "String", "Shortage identifier (matches ShortageEvent.zshortno)."),
            Prop("part_number", "String", "Material number (matches MaterialPlant.matnr)."),
            Prop("plant", "String", "Plant code (SAP werks)."),
            Prop("supplier_id", "String", "Supplier code (matches Supplier.supplier_code / SAP LIFNR)."),
            Prop("risk_score", "Double", "Predicted probability of high-impact shortage (0.0–1.0)."),
            Prop("risk_band", "String", "Bucketed risk label: low / medium / high."),
            Prop("days_until_need", "BigInt", "Days remaining until the part is required on the line."),
            Prop("gap_qty", "Double", "Quantity gap (required minus available) at scoring time."),
            Prop("scored_at", "DateTime", "UTC timestamp when the score was produced."),
            Prop("model_version_id", "String", "Model version id that produced this row."),
        ],
    ),
    Entity(
        name="PredictedActionRecommendation",
        label="Predicted Action",
        description=(
            "ML recommended remediation path per open shortage (ml.pred_action_recommendation). "
            "Produced by the action_recommender model in fabric/notebooks/02_ml_design_action_recommender.fabric.py (training) and 05_ml_prediction_action_recommender.fabric.py (scoring)."
        ),
        source_table="pred_action_recommendation",
        source_schema="ml",
        id_properties=["shortage_id"],
        display_property="shortage_id",
        color="#5c2d91",
        domain="ML Predictions",
        properties=[
            Prop("shortage_id", "String", "Shortage identifier (matches ShortageEvent.zshortno)."),
            Prop("part_number", "String", "Material number (matches MaterialPlant.matnr)."),
            Prop("plant", "String", "Plant code (SAP werks)."),
            Prop("recommended_path", "String", "Recommended remediation path (expedite, substitute, redesign, …)."),
            Prop("expected_impact_usd", "Double", "Expected financial impact of acting on the recommendation."),
            Prop("rationale", "String", "Human-readable rationale for the recommendation."),
            Prop("scored_at", "DateTime", "UTC timestamp when the recommendation was produced."),
            Prop("model_version_id", "String", "Model version id that produced this row."),
        ],
    ),
    Entity(
        name="PredictedDemandForecast",
        label="Predicted Demand Forecast",
        description=(
            "Forward-looking per-week demand forecast per part-plant (ml.pred_demand_forecast). "
            "Produced by the demand_forecast model in fabric/notebooks/03_ml_design_demand_forecast.fabric.py (training) and 06_ml_prediction_demand_forecast.fabric.py (scoring) for the "
            "configured forecast horizon."
        ),
        source_table="pred_demand_forecast",
        source_schema="ml",
        id_properties=["part_number", "forecast_week_starting"],
        display_property="part_number",
        color="#5c2d91",
        domain="ML Predictions",
        properties=[
            Prop("part_number", "String", "Material number (matches MaterialPlant.matnr)."),
            Prop("plant", "String", "Plant code (SAP werks)."),
            Prop("forecast_week_starting", "String", "ISO date of the Monday starting the forecast week."),
            Prop("forecast_horizon_weeks", "BigInt", "Number of weeks ahead (1 = next week)."),
            Prop("forecast_qty", "Double", "Point-estimate demand quantity for the week."),
            Prop("forecast_low", "Double", "Lower bound of the demand interval."),
            Prop("forecast_high", "Double", "Upper bound of the demand interval."),
            Prop("scored_at", "DateTime", "UTC timestamp when the forecast was produced."),
            Prop("model_version_id", "String", "Model version id that produced this row."),
        ],
    ),
    Entity(
        name="PredictedShortageInsight",
        label="Predicted Shortage Insight",
        description=(
            "Composite ML insight per open shortage (ml.pred_shortage_insights) blending the risk "
            "classifier, supplier health, quality risk, logistics risk, and the recommended action."
        ),
        source_table="pred_shortage_insights",
        source_schema="ml",
        id_properties=["shortage_id"],
        display_property="shortage_id",
        color="#5c2d91",
        domain="ML Predictions",
        properties=[
            Prop("shortage_id", "String", "Shortage identifier (matches ShortageEvent.zshortno)."),
            Prop("part_number", "String", "Material number (matches MaterialPlant.matnr)."),
            Prop("plant", "String", "Plant code (SAP werks)."),
            Prop("risk_score", "Double", "Predicted probability of high-impact shortage (0.0–1.0)."),
            Prop("supplier_health_score", "Double", "Supplier health composite score (0.0–1.0)."),
            Prop("quality_risk_score", "Double", "Quality risk composite score (0.0–1.0)."),
            Prop("logistics_risk_score", "Double", "Logistics / lead-time risk composite score (0.0–1.0)."),
            Prop("recommended_path", "String", "Recommended remediation path inherited from the action model."),
            Prop("expected_impact_usd", "Double", "Expected financial impact of acting on the recommendation."),
            Prop("scored_at", "DateTime", "UTC timestamp when the insight was produced."),
            Prop("model_version_id", "String", "Model version id that produced this row."),
        ],
    ),
]


RELATIONSHIPS: list[Relationship] = [
    Relationship(
        name="forMaterial",
        source="ShortageEvent",
        target="MaterialPlant",
        description="A shortage event is raised against a material at a plant.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("matnr", "matnr")],
    ),
    Relationship(
        name="fromSupplier",
        source="ShortageEvent",
        target="Supplier",
        description="A shortage event is attributed to the supplier responsible for fulfilment.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("lifnr", "supplier_code")],
    ),
    Relationship(
        name="againstPurchaseOrder",
        source="ShortageEvent",
        target="PurchaseOrderHeader",
        description="A shortage event is linked to the open purchase order driving the expected supply.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("ebeln", "ebeln")],
    ),
    Relationship(
        name="forSalesOrderItem",
        source="ShortageEvent",
        target="SalesOrderItem",
        description="A shortage event is linked to the customer sales-order line it impacts.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("vbeln", "vbeln")],
    ),
    Relationship(
        name="againstMachineConfig",
        source="ShortageEvent",
        target="MachineConfigHeader",
        description="A shortage event is linked to the machine configuration whose build is blocked.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("knum", "knum")],
    ),
    Relationship(
        name="classifiedAs",
        source="ShortageEvent",
        target="SupplierActionCode",
        description="A shortage event carries a disposition / closure code from the action-code reference.",
        source_table="zspm_shortages",
        source_schema="ecc",
        source_keys=[("zshortno", "zshortno")],
        target_keys=[("zdone_cd", "zcode")],
    ),
    Relationship(
        name="hasValuation",
        source="MaterialPlant",
        target="MaterialValuation",
        description="A material at a plant has an associated valuation record per valuation area.",
        source_table="mbew",
        source_schema="ecc",
        source_keys=[("matnr", "matnr")],
        target_keys=[("matnr", "matnr")],
    ),
    Relationship(
        name="hasForecast",
        source="MaterialPlant",
        target="DemandForecast",
        description="A material at a plant has a demand forecast record.",
        source_table="zmmforecast",
        source_schema="ecc",
        source_keys=[("matnr", "matnr")],
        target_keys=[("matnr", "matnr")],
    ),
    Relationship(
        name="belongsToMrpHeader",
        source="MrpElement",
        target="MrpHeader",
        description="An MRP element line belongs to its MRP document header.",
        source_table="mdtb",
        source_schema="ecc",
        source_keys=[("dtnum", "dtnum"), ("dtpos", "dtpos")],
        target_keys=[("dtnum", "dtnum")],
    ),
    Relationship(
        name="plansMaterial",
        source="MrpHeader",
        target="MaterialPlant",
        description="An MRP header plans a specific material at a specific plant.",
        source_table="mdkp",
        source_schema="ecc",
        source_keys=[("dtnum", "dtnum")],
        target_keys=[("matnr", "matnr")],
    ),
    Relationship(
        name="triggersPurchaseOrder",
        source="MrpElement",
        target="PurchaseOrderHeader",
        description="An MRP element line can refer to a purchase order in its source document fields.",
        source_table="mdtb",
        source_schema="ecc",
        source_keys=[("dtnum", "dtnum"), ("dtpos", "dtpos")],
        target_keys=[("delnr", "ebeln")],
    ),
    Relationship(
        name="reservesMaterial",
        source="Reservation",
        target="MaterialPlant",
        description="A reservation reserves a quantity of a specific material.",
        source_table="resb",
        source_schema="ecc",
        source_keys=[("rsnum", "rsnum"), ("rspos", "rspos")],
        target_keys=[("matnr", "matnr")],
    ),
    Relationship(
        name="configuresSalesOrder",
        source="MachineConfigHeader",
        target="SalesOrderItem",
        description="A machine configuration header is anchored to its sales order line.",
        source_table="zpp_lpr_mch_head",
        source_schema="ecc",
        source_keys=[("knum", "knum")],
        target_keys=[("vbeln_vauf", "vbeln")],
    ),
    Relationship(
        name="partOfConfig",
        source="MachineConfigItem",
        target="MachineConfigHeader",
        description="A configuration item is a component of its configuration header.",
        source_table="zpp_lpr_mch_item",
        source_schema="ecc",
        source_keys=[("knum", "knum"), ("parentknum", "parentknum"), ("ben", "ben")],
        target_keys=[("knum", "knum")],
    ),
    Relationship(
        name="forProduct",
        source="MachineConfigItem",
        target="Product",
        description="A configuration item references a product master record.",
        source_table="zpp_lpr_mch_item",
        source_schema="ecc",
        source_keys=[("knum", "knum"), ("parentknum", "parentknum"), ("ben", "ben")],
        target_keys=[("product", "product")],
    ),
    Relationship(
        name="usesPom",
        source="MachineConfigItem",
        target="ProductionOperationModule",
        description="A configuration item consumes a Production Operation Module.",
        source_table="zpp_lpr_mch_item",
        source_schema="ecc",
        source_keys=[("knum", "knum"), ("parentknum", "parentknum"), ("ben", "ben")],
        target_keys=[("pom", "pom")],
    ),
    Relationship(
        name="milestoneOfConfig",
        source="MachineConfigDetail",
        target="MachineConfigHeader",
        description="A configuration milestone row attaches to its configuration header.",
        source_table="zpp_lpr_mch_detl",
        source_schema="ecc",
        source_keys=[("knum", "knum"), ("milestone", "milestone")],
        target_keys=[("knum", "knum")],
    ),
    Relationship(
        name="aboutMaterial",
        source="PartProblemReportLink",
        target="MaterialPlant",
        description="A part / problem-report link describes the affected material.",
        source_table="zt_iplm_part_pr",
        source_schema="eng",
        source_keys=[("part_name", "part_name"), ("pr_name", "pr_name")],
        target_keys=[("part_name", "matnr")],
    ),
    Relationship(
        name="reportsProblem",
        source="PartProblemReportLink",
        target="ProblemReport",
        description="A part / problem-report link references a specific engineering problem report.",
        source_table="zt_iplm_part_pr",
        source_schema="eng",
        source_keys=[("part_name", "part_name"), ("pr_name", "pr_name")],
        target_keys=[("pr_name", "name")],
    ),
    Relationship(
        name="nonConformanceOnMaterial",
        source="NonConformanceRecord",
        target="MaterialPlant",
        description="An NCI record is reported against a specific material.",
        source_table="rpt_nci_legacy",
        source_schema="quality",
        source_keys=[("iqms_id", "iqms_id")],
        target_keys=[("part_number", "matnr")],
    ),
    Relationship(
        name="purchaseLineOfHeader",
        source="PurchaseOrderLine",
        target="PurchaseOrderHeader",
        description="A reporting purchase-order line aggregates against its PO header.",
        source_table="rpt_purchase_orders",
        source_schema="scm",
        source_keys=[("po_number", "po_number"), ("po_line", "po_line")],
        target_keys=[("po_number", "ebeln")],
    ),
    # ------------------------------------------------------------------
    # ML Predictions joined back to the operational ontology so the
    # business graph and downstream agents can pivot from a shortage,
    # part, or supplier to the ML scores that explain it.
    # ------------------------------------------------------------------
    Relationship(
        name="predictsShortage",
        source="PredictedShortageRisk",
        target="ShortageEvent",
        description="A predicted-shortage-risk row scores a specific open shortage event.",
        source_table="pred_shortage_risk",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("shortage_id", "zshortno")],
    ),
    Relationship(
        name="risksMaterial",
        source="PredictedShortageRisk",
        target="MaterialPlant",
        description="A predicted-shortage-risk row is attributed to a material at a plant.",
        source_table="pred_shortage_risk",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("part_number", "matnr")],
    ),
    Relationship(
        name="riskFromSupplier",
        source="PredictedShortageRisk",
        target="Supplier",
        description="A predicted-shortage-risk row is attributed to the supplier on the open shortage.",
        source_table="pred_shortage_risk",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("supplier_id", "supplier_code")],
    ),
    Relationship(
        name="recommendsForShortage",
        source="PredictedActionRecommendation",
        target="ShortageEvent",
        description="A predicted-action-recommendation row recommends a remediation path for a shortage event.",
        source_table="pred_action_recommendation",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("shortage_id", "zshortno")],
    ),
    Relationship(
        name="recommendsForMaterial",
        source="PredictedActionRecommendation",
        target="MaterialPlant",
        description="A predicted-action-recommendation row recommends a remediation path for a material at a plant.",
        source_table="pred_action_recommendation",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("part_number", "matnr")],
    ),
    Relationship(
        name="forecastsMaterial",
        source="PredictedDemandForecast",
        target="MaterialPlant",
        description="A predicted-demand-forecast row forecasts weekly demand for a material at a plant.",
        source_table="pred_demand_forecast",
        source_schema="ml",
        source_keys=[("part_number", "part_number"), ("forecast_week_starting", "forecast_week_starting")],
        target_keys=[("part_number", "matnr")],
    ),
    Relationship(
        name="insightsForShortage",
        source="PredictedShortageInsight",
        target="ShortageEvent",
        description="A predicted-shortage-insight row provides composite scores and a recommended path for a shortage event.",
        source_table="pred_shortage_insights",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("shortage_id", "zshortno")],
    ),
    Relationship(
        name="insightsForMaterial",
        source="PredictedShortageInsight",
        target="MaterialPlant",
        description="A predicted-shortage-insight row provides composite scores for a material at a plant.",
        source_table="pred_shortage_insights",
        source_schema="ml",
        source_keys=[("shortage_id", "shortage_id")],
        target_keys=[("part_number", "matnr")],
    ),
]


# ---------------------------------------------------------------------------
# Sanity checks
# ---------------------------------------------------------------------------


def _validate() -> None:
    entity_by_name = {e.name: e for e in ENTITIES}
    if len(entity_by_name) != len(ENTITIES):
        raise ValueError("Duplicate entity name in spec")
    seen_rel_keys: set[tuple[str, str, str]] = set()
    for rel in RELATIONSHIPS:
        if rel.source not in entity_by_name:
            raise ValueError(f"Relationship {rel.name}: unknown source entity {rel.source}")
        if rel.target not in entity_by_name:
            raise ValueError(f"Relationship {rel.name}: unknown target entity {rel.target}")
        key = (rel.source, rel.name, rel.target)
        if key in seen_rel_keys:
            raise ValueError(f"Duplicate relationship {key}")
        seen_rel_keys.add(key)

        source_entity = entity_by_name[rel.source]
        target_entity = entity_by_name[rel.target]
        source_props = {p.name for p in source_entity.properties}
        target_props = {p.name for p in target_entity.properties}
        for _, prop in rel.source_keys:
            if prop not in source_props:
                raise ValueError(
                    f"Relationship {rel.name}: source key property {prop} not on {rel.source}"
                )
        for _, prop in rel.target_keys:
            if prop not in target_props:
                raise ValueError(
                    f"Relationship {rel.name}: target key property {prop} not on {rel.target}"
                )


# ---------------------------------------------------------------------------
# Emitters
# ---------------------------------------------------------------------------


def _reset_dir(path: Path) -> None:
    if path.exists():
        for child in path.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    else:
        path.mkdir(parents=True, exist_ok=True)


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def write_ontology_root() -> None:
    payload = {
        "displayName": "on_part_shortages",
        "description": (
            "Fabric IQ business ontology for part shortages — built directly from the 20 "
            "customer-provided lakehouse tables. Each entity binds to a real table in "
            "lh_part_shortages_v2 and each relationship is a verifiable join between real columns."
        ),
        "namespace": "usertypes",
        "namespaceType": "Custom",
        "lakehouse": {
            "name": "lh_part_shortages_v2",
            "schemaEnabled": True,
        },
    }
    _write_json(ENTITIES_DIR / "ontology.json", payload)


def write_entity_files() -> None:
    _ensure_dir(ENTITY_FILES_DIR)
    # Remove any stale entity files (out-of-scope entities from previous runs).
    keep = {f"{e.name}.json" for e in ENTITIES}
    for existing in ENTITY_FILES_DIR.glob("*.json"):
        if existing.name not in keep:
            existing.unlink()

    for entity in ENTITIES:
        payload = {
            "name": entity.name,
            "description": entity.description,
            "displayNameProperty": entity.display_property,
            "idProperties": list(entity.id_properties),
            "dataBinding": {
                "sourceTableName": entity.source_table,
                "sourceSchema": entity.source_schema,
                "dataBindingType": "NonTimeSeries",
            },
            "properties": [
                {
                    "name": p.name,
                    "valueType": p.value_type,
                    "sourceColumn": p.name,
                    "description": p.description,
                }
                for p in entity.properties
            ],
        }
        _write_json(ENTITY_FILES_DIR / f"{entity.name}.json", payload)


def write_relationship_files() -> None:
    _ensure_dir(RELATIONSHIP_FILES_DIR)
    keep = {f"{r.source}_{r.name}.json" for r in RELATIONSHIPS}
    for existing in RELATIONSHIP_FILES_DIR.glob("*.json"):
        if existing.name not in keep:
            existing.unlink()

    for rel in RELATIONSHIPS:
        payload = {
            "name": rel.name,
            "description": rel.description,
            "source": {"entity": rel.source},
            "target": {"entity": rel.target},
            "contextualization": {
                "sourceTableName": rel.source_table,
                "sourceSchema": rel.source_schema,
                "sourceKeyBindings": [
                    {"sourceColumn": src_col, "targetProperty": tgt_prop}
                    for src_col, tgt_prop in rel.source_keys
                ],
                "targetKeyBindings": [
                    {"sourceColumn": src_col, "targetProperty": tgt_prop}
                    for src_col, tgt_prop in rel.target_keys
                ],
            },
        }
        _write_json(RELATIONSHIP_FILES_DIR / f"{rel.source}_{rel.name}.json", payload)


def _xsd(value_type: str) -> str:
    mapping = {
        "String": "xsd:string",
        "DateTime": "xsd:dateTime",
        "Double": "xsd:decimal",
        "BigInt": "xsd:integer",
        "Boolean": "xsd:boolean",
    }
    return mapping.get(value_type, "xsd:string")


def write_ttl() -> None:
    lines: list[str] = []
    lines.append("@prefix fiq: <https://fabriciq.example.org/ontology#> .")
    lines.append("@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .")
    lines.append("@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .")
    lines.append("@prefix owl: <http://www.w3.org/2002/07/owl#> .")
    lines.append("@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .")
    lines.append("")
    lines.append("fiq:Ontology a owl:Ontology ;")
    lines.append("  rdfs:label \"Fabric IQ Part Shortages Ontology\" ;")
    lines.append(
        "  rdfs:comment \"Business ontology grounded in the 20 customer-provided lakehouse tables.\" ."
    )
    lines.append("")
    lines.append("fiq:Entity a owl:Class .")
    lines.append("")
    for entity in ENTITIES:
        lines.append(f"fiq:{entity.name} a owl:Class ;")
        lines.append("  rdfs:subClassOf fiq:Entity ;")
        lines.append(f"  rdfs:label \"{entity.label}\" ;")
        lines.append(f"  rdfs:comment \"{entity.description}\" .")
        lines.append("")

    for entity in ENTITIES:
        for prop in entity.properties:
            prop_iri = f"fiq:{entity.name}_{prop.name}"
            lines.append(f"{prop_iri} a owl:DatatypeProperty ;")
            lines.append(f"  rdfs:domain fiq:{entity.name} ;")
            lines.append(f"  rdfs:range {_xsd(prop.value_type)} ;")
            lines.append(f"  rdfs:label \"{entity.source_table}.{prop.name}\" ;")
            lines.append(f"  rdfs:comment \"{prop.description}\" .")
            lines.append("")

    for rel in RELATIONSHIPS:
        rel_iri = f"fiq:{rel.source}_{rel.name}"
        lines.append(f"{rel_iri} a owl:ObjectProperty ;")
        lines.append(f"  rdfs:domain fiq:{rel.source} ;")
        lines.append(f"  rdfs:range fiq:{rel.target} ;")
        lines.append(f"  rdfs:label \"{rel.source}.{rel.name} -> {rel.target}\" ;")
        lines.append(f"  rdfs:comment \"{rel.description}\" .")
        lines.append("")

    TTL_PATH.write_text("\n".join(lines), encoding="utf-8")


def write_semantic_model() -> None:
    """Refresh the semantic model spec to reference the 20 customer tables."""
    tables = []
    for entity in ENTITIES:
        tables.append(
            {
                "name": entity.source_table,
                "source": entity.source_table,
                "grain": ",".join(entity.id_properties),
                "columns": [p.name for p in entity.properties],
            }
        )

    relationships = []
    for rel in RELATIONSHIPS:
        # The materialised join lives in rel.source_table. target_keys map columns in
        # source_table to properties on the target entity, so target_keys[0] is the
        # canonical FK column for a single-column Power BI relationship.
        if not rel.target_keys:
            continue
        target_entity = next(e for e in ENTITIES if e.name == rel.target)
        fk_column = rel.target_keys[0][0]
        pk_column = rel.target_keys[0][1]
        relationships.append(
            {
                "from": f"{rel.source_table}.{fk_column}",
                "to": f"{target_entity.source_table}.{pk_column}",
                "cardinality": "many-to-one",
                "name": rel.name,
            }
        )

    measures = [
        {
            "name": "Total Shortages",
            "expression": "COUNTROWS(zspm_shortages)",
            "formatString": "#,0",
        },
        {
            "name": "Critical Shortages",
            "expression": "CALCULATE([Total Shortages], zspm_shortages[ztype] IN {\"BLACK\", \"BRICKRED\"})",
            "formatString": "#,0",
        },
        {
            "name": "Average Supply Gap",
            "expression": "AVERAGE(zspm_shortages[gap])",
            "formatString": "0.00",
        },
        {
            "name": "Open Quantity",
            "expression": "SUM(rpt_purchase_orders[open_qty])",
            "formatString": "#,0",
        },
        {
            "name": "Open Non-Conformances",
            "expression": "CALCULATE(COUNTROWS(rpt_nci_legacy), rpt_nci_legacy[is_closed] = FALSE())",
            "formatString": "#,0",
        },
        {
            "name": "Forecast Consumption",
            "expression": "SUM(zmmforecast[cons])",
            "formatString": "#,0",
        },
    ]

    perspectives = [
        {
            "name": "Shortage Operations",
            "tables": [
                "zspm_shortages",
                "marc",
                "supplier",
                "ekko",
                "vbap",
                "zpp_lpr_mch_head",
                "zsupp_code_mstr",
            ],
        },
        {
            "name": "Planning & MRP",
            "tables": ["mdkp", "mdtb", "resb", "marc", "zmmforecast", "mbew"],
        },
        {
            "name": "Quality",
            "tables": ["rpt_nci_legacy", "zt_iplm_part_pr", "zt_iplm_problem_report", "marc"],
        },
        {
            "name": "Procurement",
            "tables": ["ekko", "rpt_purchase_orders", "supplier", "zsupp_code_mstr"],
        },
        {
            "name": "Configuration",
            "tables": [
                "zpp_lpr_mch_head",
                "zpp_lpr_mch_item",
                "zpp_lpr_mch_detl",
                "zpp_lpr_product",
                "zpp_lpr_pom",
                "vbap",
            ],
        },
    ]

    payload = {
        "name": "sm_part_shortages",
        "version": "2.0.0",
        "description": (
            "Fabric IQ semantic model bound to the 20 customer-provided lakehouse tables. "
            "Tables and relationships are kept in sync with the on_part_shortages business ontology."
        ),
        "tables": tables,
        "relationships": relationships,
        "measures": measures,
        "perspectives": perspectives,
    }
    _write_json(SEMANTIC_MODEL_PATH, payload)


def _mermaid_diagram() -> str:
    lines: list[str] = ["```mermaid", "flowchart LR"]
    # Group entities by domain for readability.
    domains: dict[str, list[Entity]] = {}
    for entity in ENTITIES:
        domains.setdefault(entity.domain, []).append(entity)

    for domain, members in domains.items():
        slug = domain.replace(" ", "")
        lines.append(f"  subgraph {slug}[\"{domain}\"]")
        for entity in members:
            lines.append(
                f"    {entity.name}[\"{entity.label}<br/>"
                f"<small>{entity.source_table}</small>\"]"
            )
        lines.append("  end")

    for rel in RELATIONSHIPS:
        lines.append(f"  {rel.source} -- {rel.name} --> {rel.target}")
    lines.append("```")
    return "\n".join(lines)


def write_docs() -> None:
    diagram = _mermaid_diagram()

    # fabric-ontology.md
    ontology_md: list[str] = []
    ontology_md.append("# Fabric IQ Business Ontology")
    ontology_md.append("")
    ontology_md.append(
        "The `on_part_shortages` ontology is the business knowledge graph for the Part "
        "Shortages domain. It is built directly from the 20 customer-provided source "
        "tables loaded into the `lh_part_shortages_v2` lakehouse."
    )
    ontology_md.append("")
    ontology_md.append("- Item type: Microsoft Fabric Ontology (preview)")
    ontology_md.append("- Namespace: `usertypes` (Custom)")
    ontology_md.append("- Lakehouse: `lh_part_shortages_v2` (schema `dbo`)")
    ontology_md.append("- File: `fabric/ontology/fabric_iq_ontology.ttl`")
    ontology_md.append("- Source-of-truth JSON: `fabric/ontology/entities/`")
    ontology_md.append("- Rebuild: `python scripts/build_ontology_artifacts.py`")
    ontology_md.append("")
    ontology_md.append("## Ontology graph")
    ontology_md.append("")
    ontology_md.append(diagram)
    ontology_md.append("")
    ontology_md.append("## Entities")
    ontology_md.append("")
    ontology_md.append("| Entity | Source table | Identifier | Domain | Description |")
    ontology_md.append("| --- | --- | --- | --- | --- |")
    for entity in ENTITIES:
        ident = ", ".join(f"`{p}`" for p in entity.id_properties)
        ontology_md.append(
            f"| `{entity.name}` | `{entity.source_table}` | {ident} | {entity.domain} | {entity.description} |"
        )
    ontology_md.append("")
    ontology_md.append("## Relationships")
    ontology_md.append("")
    ontology_md.append("| Relationship | From | To | Join (source → target) | Materialised via |")
    ontology_md.append("| --- | --- | --- | --- | --- |")
    for rel in RELATIONSHIPS:
        join_text = ", ".join(
            f"`{s}` → `{t}`"
            for (s, _), (_, t) in zip(rel.source_keys, rel.target_keys, strict=False)
        )
        ontology_md.append(
            f"| `{rel.name}` | `{rel.source}` | `{rel.target}` | {join_text} | `{rel.source_table}` |"
        )
    ontology_md.append("")
    DOC_ONTOLOGY_PATH.write_text("\n".join(ontology_md) + "\n", encoding="utf-8")

    # erd-diagram.md (ER-style Mermaid diagram)
    erd_md: list[str] = []
    erd_md.append("# Part Shortages — Entity Relationship Diagram")
    erd_md.append("")
    erd_md.append(
        "This ER diagram is generated from the same spec as the business ontology and "
        "the Fabric semantic model. Each entity corresponds to exactly one OneLake table."
    )
    erd_md.append("")
    erd_md.append("```mermaid")
    erd_md.append("erDiagram")
    for entity in ENTITIES:
        erd_md.append(f"  {entity.name} {{")
        for prop in entity.properties[:12]:  # cap for diagram readability
            marker = " PK" if prop.name in entity.id_properties else ""
            erd_md.append(f"    {prop.value_type} {prop.name}{marker}")
        if len(entity.properties) > 12:
            erd_md.append(f"    string …  +{len(entity.properties) - 12} more")
        erd_md.append("  }")

    for rel in RELATIONSHIPS:
        erd_md.append(f"  {rel.source} }}o--|| {rel.target} : \"{rel.name}\"")
    erd_md.append("```")
    erd_md.append("")
    erd_md.append("Rebuild: `python scripts/build_ontology_artifacts.py`.")
    erd_md.append("")
    DOC_ERD_PATH.write_text("\n".join(erd_md) + "\n", encoding="utf-8")


def write_ui_catalog() -> None:
    """Emit a TypeScript module the Angular ontology page reads at build time."""
    domains = sorted({e.domain for e in ENTITIES})
    # Stable grid layout: column = domain index, row = order within domain.
    domain_order = {d: idx for idx, d in enumerate(domains)}
    domain_members: dict[str, list[Entity]] = {d: [] for d in domains}
    for entity in ENTITIES:
        domain_members[entity.domain].append(entity)

    box_w = 170
    box_h = 56
    gap_x = 60
    gap_y = 60
    margin = 40

    positions: dict[str, tuple[int, int]] = {}
    for domain in domains:
        col = domain_order[domain]
        for row_idx, entity in enumerate(domain_members[domain]):
            x = margin + col * (box_w + gap_x)
            y = margin + row_idx * (box_h + gap_y)
            positions[entity.name] = (x, y)

    diagram_width = margin * 2 + len(domains) * (box_w + gap_x) - gap_x
    diagram_height = (
        margin * 2
        + max(len(members) for members in domain_members.values()) * (box_h + gap_y)
        - gap_y
    )

    def js_string(value: str) -> str:
        return json.dumps(value)

    lines: list[str] = []
    lines.append("// AUTO-GENERATED by scripts/build_ontology_artifacts.py. DO NOT EDIT BY HAND.")
    lines.append("")
    lines.append("export interface OntologyPropertyMeta {")
    lines.append("  readonly name: string;")
    lines.append("  readonly valueType: string;")
    lines.append("  readonly description: string;")
    lines.append("  readonly isId?: boolean;")
    lines.append("}")
    lines.append("")
    lines.append("export interface OntologyEntityMeta {")
    lines.append("  readonly name: string;")
    lines.append("  readonly label: string;")
    lines.append("  readonly description: string;")
    lines.append("  readonly sourceTable: string;")
    lines.append("  readonly domain: string;")
    lines.append("  readonly color: string;")
    lines.append("  readonly properties: ReadonlyArray<OntologyPropertyMeta>;")
    lines.append("}")
    lines.append("")
    lines.append("export interface OntologyRelationshipMeta {")
    lines.append("  readonly name: string;")
    lines.append("  readonly from: string;")
    lines.append("  readonly to: string;")
    lines.append("  readonly description: string;")
    lines.append("  readonly sourceTable: string;")
    lines.append("  readonly keys: ReadonlyArray<{ readonly source: string; readonly target: string }>;")
    lines.append("}")
    lines.append("")
    lines.append("export interface OntologyCatalogMeta {")
    lines.append("  readonly ontologyName: string;")
    lines.append("  readonly description: string;")
    lines.append("  readonly namespace: string;")
    lines.append("  readonly lakehouse: string;")
    lines.append("  readonly diagramWidth: number;")
    lines.append("  readonly diagramHeight: number;")
    lines.append("  readonly entityPositions: Readonly<Record<string, { x: number; y: number }>>;")
    lines.append("  readonly entityBoxWidth: number;")
    lines.append("  readonly entityBoxHeight: number;")
    lines.append("  readonly entities: ReadonlyArray<OntologyEntityMeta>;")
    lines.append("  readonly relationships: ReadonlyArray<OntologyRelationshipMeta>;")
    lines.append("}")
    lines.append("")
    lines.append("export const ONTOLOGY_CATALOG: OntologyCatalogMeta = {")
    lines.append("  ontologyName: \"on_part_shortages\",")
    lines.append(
        "  description: \"Fabric IQ business ontology built directly from the 20 customer-provided "
        "lakehouse tables — every entity binds to a real table and every relationship is a "
        "verifiable join.\","
    )
    lines.append("  namespace: \"usertypes (Custom)\",")
    lines.append("  lakehouse: \"lh_part_shortages_v2\",")
    lines.append(f"  diagramWidth: {diagram_width},")
    lines.append(f"  diagramHeight: {diagram_height},")
    lines.append(f"  entityBoxWidth: {box_w},")
    lines.append(f"  entityBoxHeight: {box_h},")
    lines.append("  entityPositions: {")
    for entity_name, (x, y) in positions.items():
        lines.append(f"    {entity_name}: {{ x: {x}, y: {y} }},")
    lines.append("  },")
    lines.append("  entities: [")
    for entity in ENTITIES:
        lines.append("    {")
        lines.append(f"      name: {js_string(entity.name)},")
        lines.append(f"      label: {js_string(entity.label)},")
        lines.append(f"      description: {js_string(entity.description)},")
        lines.append(f"      sourceTable: {js_string(entity.source_table)},")
        lines.append(f"      domain: {js_string(entity.domain)},")
        lines.append(f"      color: {js_string(entity.color)},")
        lines.append("      properties: [")
        for prop in entity.properties:
            is_id = prop.name in entity.id_properties
            id_flag = ", isId: true" if is_id else ""
            lines.append(
                "        { "
                f"name: {js_string(prop.name)}, "
                f"valueType: {js_string(prop.value_type)}, "
                f"description: {js_string(prop.description)}"
                f"{id_flag} }},"
            )
        lines.append("      ],")
        lines.append("    },")
    lines.append("  ],")
    lines.append("  relationships: [")
    for rel in RELATIONSHIPS:
        lines.append("    {")
        lines.append(f"      name: {js_string(rel.name)},")
        lines.append(f"      from: {js_string(rel.source)},")
        lines.append(f"      to: {js_string(rel.target)},")
        lines.append(f"      description: {js_string(rel.description)},")
        lines.append(f"      sourceTable: {js_string(rel.source_table)},")
        lines.append("      keys: [")
        for src_col, tgt_prop in zip(rel.source_keys, rel.target_keys, strict=False):
            s, _ = src_col
            _, t = tgt_prop
            lines.append(
                "        { "
                f"source: {js_string(s)}, "
                f"target: {js_string(t)}"
                " },"
            )
        lines.append("      ],")
        lines.append("    },")
    lines.append("  ],")
    lines.append("};")
    lines.append("")
    UI_CATALOG_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    _validate()
    write_ontology_root()
    write_entity_files()
    write_relationship_files()
    write_ttl()
    write_semantic_model()
    write_docs()
    write_ui_catalog()
    print(
        f"Wrote ontology spec: {len(ENTITIES)} entities, {len(RELATIONSHIPS)} relationships."
    )


if __name__ == "__main__":
    main()
