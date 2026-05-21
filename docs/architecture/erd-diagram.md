# Part Shortages — Entity Relationship Diagram

This ER diagram is generated from the same spec as the business ontology and the Fabric semantic model. Each entity corresponds to exactly one OneLake table.

```mermaid
erDiagram
  PurchaseOrderHeader {
    String ebeln PK
  }
  PurchaseOrderLine {
    String po_number PK
    String po_line PK
    DateTime po_final_create_date
    DateTime po_line_creation_date
    String buyer_group
    String buyer_group_name
    String loekz
    Double open_qty
  }
  Supplier {
    String supplier_code PK
    String supplier_business_mgr_text
    String sqad_grp_lead_text
    String commodity_head_text
    String commodity_sub_head_text
    String scm_lead_text
    String strat_commodity_mgr_text
    String supplier_engnr_text
  }
  SupplierActionCode {
    String zcode PK
    String zdesc
  }
  MaterialPlant {
    String matnr PK
    String werks
    Double eisbe
    Double minbe
    Double mabst
    String ekgrp
  }
  MaterialValuation {
    String matnr PK
    String bwkey
    Double lbkum
  }
  DemandForecast {
    String matnr PK
    String werks
    Double cons
    Double eisbe
  }
  MrpHeader {
    String dtart
    String dtnum PK
    String matnr
    String plwrk
    DateTime dsdat
  }
  MrpElement {
    String dtnum PK
    String wrk02
    Double mng01
    DateTime dat01
    String dtpos PK
    String plumi
    String delnr
    String delps
    String delet
    DateTime umdat
    String delkz
    String baart
  }
  Reservation {
    String matnr
    String aufnr
    String plnum
    String rsnum PK
    String rspos PK
    String lgort
    String bdart
    String wempf
  }
  SalesOrderItem {
    String pstyv
    String vbeln PK
    String posnr
  }
  MachineConfigHeader {
    String knum PK
    String fcid
    String vbeln_vauf
    String configtype
  }
  MachineConfigItem {
    String knum PK
    String parentknum PK
    String ben PK
    String pom
    String product
    String vbelp
    String serialnum
    String ship_compl
    String zposition
    String inactive
  }
  MachineConfigDetail {
    String inactive
    String knum PK
    String milestone PK
    DateTime milestone_date
  }
  Product {
    String product PK
  }
  ProductionOperationModule {
    String pom PK
    String description
  }
  ShortageEvent {
    String zshortno PK
    String zmgrcd
    String ekgrp
    String eknam
    String invoh_flag
    Double mrbqoh
    String fcid
    String sernr
    String matnr
    String maktx
    String name1
    Double plifz
    string …  +39 more
  }
  NonConformanceRecord {
    String iqms_id PK
    String part_number
    DateTime date_opened
    Boolean is_closed
  }
  ProblemReport {
    String name PK
    String state
    String priority
    String reason
  }
  PartProblemReportLink {
    String part_name PK
    String pr_name PK
  }
  ShortageEvent }o--|| MaterialPlant : "forMaterial"
  ShortageEvent }o--|| Supplier : "fromSupplier"
  ShortageEvent }o--|| PurchaseOrderHeader : "againstPurchaseOrder"
  ShortageEvent }o--|| SalesOrderItem : "forSalesOrderItem"
  ShortageEvent }o--|| MachineConfigHeader : "againstMachineConfig"
  ShortageEvent }o--|| SupplierActionCode : "classifiedAs"
  MaterialPlant }o--|| MaterialValuation : "hasValuation"
  MaterialPlant }o--|| DemandForecast : "hasForecast"
  MrpElement }o--|| MrpHeader : "belongsToMrpHeader"
  MrpHeader }o--|| MaterialPlant : "plansMaterial"
  MrpElement }o--|| PurchaseOrderHeader : "triggersPurchaseOrder"
  Reservation }o--|| MaterialPlant : "reservesMaterial"
  MachineConfigHeader }o--|| SalesOrderItem : "configuresSalesOrder"
  MachineConfigItem }o--|| MachineConfigHeader : "partOfConfig"
  MachineConfigItem }o--|| Product : "forProduct"
  MachineConfigItem }o--|| ProductionOperationModule : "usesPom"
  MachineConfigDetail }o--|| MachineConfigHeader : "milestoneOfConfig"
  PartProblemReportLink }o--|| MaterialPlant : "aboutMaterial"
  PartProblemReportLink }o--|| ProblemReport : "reportsProblem"
  NonConformanceRecord }o--|| MaterialPlant : "nonConformanceOnMaterial"
  PurchaseOrderLine }o--|| PurchaseOrderHeader : "purchaseLineOfHeader"
```

Rebuild: `python scripts/build_ontology_artifacts.py`.

