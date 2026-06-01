# Fabric IQ Business Ontology

The `on_part_shortages` ontology is the business knowledge graph for the Part Shortages domain. It is built directly from the 20 customer-provided source tables loaded into the `lh_part_shortages_v2` lakehouse.

- Item type: Microsoft Fabric Ontology (preview)
- Namespace: `usertypes` (Custom)
- Lakehouse: `lh_part_shortages_v2` (schema `dbo`)
- File: `fabric/ontology/fabric_iq_ontology.ttl`
- Source-of-truth JSON: `fabric/ontology/entities/`
- Rebuild: `python scripts/build_ontology_artifacts.py`

## Ontology graph

```mermaid
flowchart LR
  subgraph Procurement["Procurement"]
    PurchaseOrderHeader["Purchase Order<br/><small>ekko</small>"]
    PurchaseOrderLine["Purchase Order Line<br/><small>rpt_purchase_orders</small>"]
    Supplier["Supplier<br/><small>supplier</small>"]
    SupplierActionCode["Supplier Action Code<br/><small>zsupp_code_mstr</small>"]
  end
  subgraph Material["Material"]
    MaterialPlant["Material @ Plant<br/><small>marc</small>"]
    MaterialValuation["Material Valuation<br/><small>mbew</small>"]
    DemandForecast["Demand Forecast<br/><small>zmmforecast</small>"]
  end
  subgraph Planning["Planning"]
    MrpHeader["MRP Header<br/><small>mdkp</small>"]
    MrpElement["MRP Element<br/><small>mdtb</small>"]
    Reservation["Reservation<br/><small>resb</small>"]
  end
  subgraph Sales["Sales"]
    SalesOrderItem["Sales Order Line<br/><small>vbap</small>"]
  end
  subgraph Configuration["Configuration"]
    MachineConfigHeader["Machine Config Header<br/><small>zpp_lpr_mch_head</small>"]
    MachineConfigItem["Machine Config Item<br/><small>zpp_lpr_mch_item</small>"]
    MachineConfigDetail["Machine Config Milestone<br/><small>zpp_lpr_mch_detl</small>"]
    Product["Product<br/><small>zpp_lpr_product</small>"]
    ProductionOperationModule["POM<br/><small>zpp_lpr_pom</small>"]
  end
  subgraph Shortage["Shortage"]
    ShortageEvent["Shortage Event<br/><small>zspm_shortages</small>"]
  end
  subgraph Quality["Quality"]
    NonConformanceRecord["Non-Conformance<br/><small>rpt_nci_legacy</small>"]
    ProblemReport["Problem Report<br/><small>zt_iplm_problem_report</small>"]
    PartProblemReportLink["Part ↔ Problem Report<br/><small>zt_iplm_part_pr</small>"]
  end
  subgraph MLPredictions["ML Predictions"]
    PredictedShortageRisk["Predicted Shortage Risk<br/><small>pred_shortage_risk</small>"]
    PredictedActionRecommendation["Predicted Action<br/><small>pred_action_recommendation</small>"]
    PredictedDemandForecast["Predicted Demand Forecast<br/><small>pred_demand_forecast</small>"]
    PredictedShortageInsight["Predicted Shortage Insight<br/><small>pred_shortage_insights</small>"]
  end
  ShortageEvent -- forMaterial --> MaterialPlant
  ShortageEvent -- fromSupplier --> Supplier
  ShortageEvent -- againstPurchaseOrder --> PurchaseOrderHeader
  ShortageEvent -- forSalesOrderItem --> SalesOrderItem
  ShortageEvent -- againstMachineConfig --> MachineConfigHeader
  ShortageEvent -- classifiedAs --> SupplierActionCode
  MaterialPlant -- hasValuation --> MaterialValuation
  MaterialPlant -- hasForecast --> DemandForecast
  MrpElement -- belongsToMrpHeader --> MrpHeader
  MrpHeader -- plansMaterial --> MaterialPlant
  MrpElement -- triggersPurchaseOrder --> PurchaseOrderHeader
  Reservation -- reservesMaterial --> MaterialPlant
  MachineConfigHeader -- configuresSalesOrder --> SalesOrderItem
  MachineConfigItem -- partOfConfig --> MachineConfigHeader
  MachineConfigItem -- forProduct --> Product
  MachineConfigItem -- usesPom --> ProductionOperationModule
  MachineConfigDetail -- milestoneOfConfig --> MachineConfigHeader
  PartProblemReportLink -- aboutMaterial --> MaterialPlant
  PartProblemReportLink -- reportsProblem --> ProblemReport
  NonConformanceRecord -- nonConformanceOnMaterial --> MaterialPlant
  PurchaseOrderLine -- purchaseLineOfHeader --> PurchaseOrderHeader
  PredictedShortageRisk -- predictsShortage --> ShortageEvent
  PredictedShortageRisk -- risksMaterial --> MaterialPlant
  PredictedShortageRisk -- riskFromSupplier --> Supplier
  PredictedActionRecommendation -- recommendsForShortage --> ShortageEvent
  PredictedActionRecommendation -- recommendsForMaterial --> MaterialPlant
  PredictedDemandForecast -- forecastsMaterial --> MaterialPlant
  PredictedShortageInsight -- insightsForShortage --> ShortageEvent
  PredictedShortageInsight -- insightsForMaterial --> MaterialPlant
```

## Entities

| Entity | Source table | Identifier | Domain | Description |
| --- | --- | --- | --- | --- |
| `PurchaseOrderHeader` | `ekko` | `ebeln` | Procurement | Header record of a purchase order placed with a supplier (SAP EKKO). |
| `PurchaseOrderLine` | `rpt_purchase_orders` | `po_number`, `po_line` | Procurement | Reporting line of an open or recently created purchase order (rpt_purchase_orders). |
| `Supplier` | `supplier` | `supplier_code` | Procurement | Master record for a supplier, including SCM and commodity ownership (mdm.supplier). |
| `SupplierActionCode` | `zsupp_code_mstr` | `zcode` | Procurement | Reference list of supplier disposition / closure codes used when working a shortage (ecc.zsupp_code_mstr). |
| `MaterialPlant` | `marc` | `matnr` | Material | Material master at a plant: safety stock, reorder point, max stock and purchasing group (SAP MARC). Identified by material number for the customer data scope (one plant per material in the active dataset). |
| `MaterialValuation` | `mbew` | `matnr` | Material | Per-valuation-area inventory accounting record for a material (SAP MBEW). Identified by material number for the customer data scope (one valuation row per material in the active dataset). |
| `DemandForecast` | `zmmforecast` | `matnr` | Material | Forecast of consumption per material (ecc.zmmforecast). Identified by material number for the customer data scope. |
| `MrpHeader` | `mdkp` | `dtnum` | Planning | Header of an MRP planning document for a material at a plant (SAP MDKP). |
| `MrpElement` | `mdtb` | `dtnum`, `dtpos` | Planning | Line item of an MRP document representing a supply or demand element (SAP MDTB). |
| `Reservation` | `resb` | `rsnum`, `rspos` | Planning | Material reservation tied to a production order or planned order (SAP RESB). |
| `SalesOrderItem` | `vbap` | `vbeln` | Sales | Sales document line item representing a customer commitment (SAP VBAP). Identified by sales document number for the customer data scope (one line per sales document in the active dataset). |
| `MachineConfigHeader` | `zpp_lpr_mch_head` | `knum` | Configuration | Header of an LPR machine configuration aligned to a sales order (ecc.zpp_lpr_mch_head). |
| `MachineConfigItem` | `zpp_lpr_mch_item` | `knum`, `parentknum`, `ben` | Configuration | Component / part inside a machine configuration tree (ecc.zpp_lpr_mch_item). |
| `MachineConfigDetail` | `zpp_lpr_mch_detl` | `knum`, `milestone` | Configuration | Milestone / detail row attached to a machine configuration (ecc.zpp_lpr_mch_detl). |
| `Product` | `zpp_lpr_product` | `product` | Configuration | Product master record consumed by machine configurations (ecc.zpp_lpr_product). |
| `ProductionOperationModule` | `zpp_lpr_pom` | `pom` | Configuration | Production Operation Module referenced by configuration items (ecc.zpp_lpr_pom). |
| `ShortageEvent` | `zspm_shortages` | `zshortno` | Shortage | A confirmed or predicted part shortage, with all linkage to the upstream PO/MRP/sales/config records (ecc.zspm_shortages). |
| `NonConformanceRecord` | `rpt_nci_legacy` | `iqms_id` | Quality | Quality non-conformance record from the legacy IQMS extract (quality.rpt_nci_legacy). |
| `ProblemReport` | `zt_iplm_problem_report` | `name` | Quality | Engineering problem report record (eng.zt_iplm_problem_report). |
| `PartProblemReportLink` | `zt_iplm_part_pr` | `part_name`, `pr_name` | Quality | Link table between a part and an engineering problem report (eng.zt_iplm_part_pr). |
| `PredictedShortageRisk` | `pred_shortage_risk` | `shortage_id` | ML Predictions | ML risk score per open shortage (ml.pred_shortage_risk). Produced by the risk_classifier model in fabric/notebooks/01_ml_design_risk_classifier.fabric.py (training) and 04_ml_prediction_risk_classifier.fabric.py (scoring) and refreshed on every scoring run. |
| `PredictedActionRecommendation` | `pred_action_recommendation` | `shortage_id` | ML Predictions | ML recommended remediation path per open shortage (ml.pred_action_recommendation). Produced by the action_recommender model in fabric/notebooks/02_ml_design_action_recommender.fabric.py (training) and 05_ml_prediction_action_recommender.fabric.py (scoring). |
| `PredictedDemandForecast` | `pred_demand_forecast` | `part_number`, `forecast_week_starting` | ML Predictions | Forward-looking per-week demand forecast per part-plant (ml.pred_demand_forecast). Produced by the demand_forecast model in fabric/notebooks/03_ml_design_demand_forecast.fabric.py (training) and 06_ml_prediction_demand_forecast.fabric.py (scoring) for the configured forecast horizon. |
| `PredictedShortageInsight` | `pred_shortage_insights` | `shortage_id` | ML Predictions | Composite ML insight per open shortage (ml.pred_shortage_insights) blending the risk classifier, supplier health, quality risk, logistics risk, and the recommended action. |

## Relationships

| Relationship | From | To | Join (source → target) | Materialised via |
| --- | --- | --- | --- | --- |
| `forMaterial` | `ShortageEvent` | `MaterialPlant` | `zshortno` → `matnr` | `zspm_shortages` |
| `fromSupplier` | `ShortageEvent` | `Supplier` | `zshortno` → `supplier_code` | `zspm_shortages` |
| `againstPurchaseOrder` | `ShortageEvent` | `PurchaseOrderHeader` | `zshortno` → `ebeln` | `zspm_shortages` |
| `forSalesOrderItem` | `ShortageEvent` | `SalesOrderItem` | `zshortno` → `vbeln` | `zspm_shortages` |
| `againstMachineConfig` | `ShortageEvent` | `MachineConfigHeader` | `zshortno` → `knum` | `zspm_shortages` |
| `classifiedAs` | `ShortageEvent` | `SupplierActionCode` | `zshortno` → `zcode` | `zspm_shortages` |
| `hasValuation` | `MaterialPlant` | `MaterialValuation` | `matnr` → `matnr` | `mbew` |
| `hasForecast` | `MaterialPlant` | `DemandForecast` | `matnr` → `matnr` | `zmmforecast` |
| `belongsToMrpHeader` | `MrpElement` | `MrpHeader` | `dtnum` → `dtnum` | `mdtb` |
| `plansMaterial` | `MrpHeader` | `MaterialPlant` | `dtnum` → `matnr` | `mdkp` |
| `triggersPurchaseOrder` | `MrpElement` | `PurchaseOrderHeader` | `dtnum` → `ebeln` | `mdtb` |
| `reservesMaterial` | `Reservation` | `MaterialPlant` | `rsnum` → `matnr` | `resb` |
| `configuresSalesOrder` | `MachineConfigHeader` | `SalesOrderItem` | `knum` → `vbeln` | `zpp_lpr_mch_head` |
| `partOfConfig` | `MachineConfigItem` | `MachineConfigHeader` | `knum` → `knum` | `zpp_lpr_mch_item` |
| `forProduct` | `MachineConfigItem` | `Product` | `knum` → `product` | `zpp_lpr_mch_item` |
| `usesPom` | `MachineConfigItem` | `ProductionOperationModule` | `knum` → `pom` | `zpp_lpr_mch_item` |
| `milestoneOfConfig` | `MachineConfigDetail` | `MachineConfigHeader` | `knum` → `knum` | `zpp_lpr_mch_detl` |
| `aboutMaterial` | `PartProblemReportLink` | `MaterialPlant` | `part_name` → `matnr` | `zt_iplm_part_pr` |
| `reportsProblem` | `PartProblemReportLink` | `ProblemReport` | `part_name` → `name` | `zt_iplm_part_pr` |
| `nonConformanceOnMaterial` | `NonConformanceRecord` | `MaterialPlant` | `iqms_id` → `matnr` | `rpt_nci_legacy` |
| `purchaseLineOfHeader` | `PurchaseOrderLine` | `PurchaseOrderHeader` | `po_number` → `ebeln` | `rpt_purchase_orders` |
| `predictsShortage` | `PredictedShortageRisk` | `ShortageEvent` | `shortage_id` → `zshortno` | `pred_shortage_risk` |
| `risksMaterial` | `PredictedShortageRisk` | `MaterialPlant` | `shortage_id` → `matnr` | `pred_shortage_risk` |
| `riskFromSupplier` | `PredictedShortageRisk` | `Supplier` | `shortage_id` → `supplier_code` | `pred_shortage_risk` |
| `recommendsForShortage` | `PredictedActionRecommendation` | `ShortageEvent` | `shortage_id` → `zshortno` | `pred_action_recommendation` |
| `recommendsForMaterial` | `PredictedActionRecommendation` | `MaterialPlant` | `shortage_id` → `matnr` | `pred_action_recommendation` |
| `forecastsMaterial` | `PredictedDemandForecast` | `MaterialPlant` | `part_number` → `matnr` | `pred_demand_forecast` |
| `insightsForShortage` | `PredictedShortageInsight` | `ShortageEvent` | `shortage_id` → `zshortno` | `pred_shortage_insights` |
| `insightsForMaterial` | `PredictedShortageInsight` | `MaterialPlant` | `shortage_id` → `matnr` | `pred_shortage_insights` |

