# Entity Relationship Diagram (ERD)

This ERD focuses on the shortage prediction and resolution path, showing key master data, transaction data, shortage events, and human feedback entities.

```mermaid
erDiagram
  MDM_SUPPLIER {
    string supplier_id PK
    string supplier_name
    string risk_tier
    int lead_time_days
  }

  MDM_MATERIAL {
    string material_id PK
    string material_desc
    string commodity
    string abc_class
  }

  ECC_T001W {
    string plant PK
    string plant_name
    string region
  }

  ECC_MARC {
    string material_id FK
    string plant FK
    string mrp_type
    string lot_size
    float safety_stock
  }

  ECC_MARD {
    string material_id FK
    string plant FK
    string storage_location
    float unrestricted_stock
    float blocked_stock
  }

  SCM_RPT_PURCHASE_ORDERS {
    string po_number PK
    string line_id PK
    string material_id FK
    string supplier_id FK
    date due_date
    float qty
    string status
  }

  ECC_ZOPEN_ORDER_PO {
    string po_number FK
    string line_id FK
    string material_id FK
    float open_qty
    date due_date
  }

  ENG_RPT_MATBOM_FLAT {
    string assembly_material FK
    string component_material FK
    float component_qty
    date effective_from
    date effective_to
  }

  PLAN_VW_SOBOM_EXPLOSION {
    string demand_id PK
    string parent_material FK
    string component_material FK
    float required_qty
    date due_date
  }

  ECC_ZMMFORECAST {
    string forecast_month PK
    string material_id FK
    float forecast_qty
    string version
  }

  ECC_ZSPM_SHORTAGES {
    string shortage_id PK
    date event_date
    string material_id FK
    string supplier_id FK
    string plant FK
    float shortage_probability
    string severity
    string recommended_path
    boolean is_shortage
  }

  ECC_ZSPM_SHORTAGES_FEEDBACK {
    string feedback_id PK
    string shortage_id FK
    string approved_path
    string approved_by
    string comments
    datetime approved_at
    string outcome_status
  }

  MDM_SUPPLIER ||--o{ SCM_RPT_PURCHASE_ORDERS : fulfills
  MDM_SUPPLIER ||--o{ ECC_ZSPM_SHORTAGES : contributes_to

  MDM_MATERIAL ||--o{ ECC_MARC : planned_in
  MDM_MATERIAL ||--o{ ECC_MARD : stocked_in
  MDM_MATERIAL ||--o{ SCM_RPT_PURCHASE_ORDERS : procured_as
  MDM_MATERIAL ||--o{ ECC_ZOPEN_ORDER_PO : open_order_for
  MDM_MATERIAL ||--o{ ECC_ZMMFORECAST : forecast_for
  MDM_MATERIAL ||--o{ ECC_ZSPM_SHORTAGES : shortage_for

  ECC_T001W ||--o{ ECC_MARC : planning_scope
  ECC_T001W ||--o{ ECC_MARD : inventory_scope
  ECC_T001W ||--o{ ECC_ZSPM_SHORTAGES : shortage_site

  SCM_RPT_PURCHASE_ORDERS ||--o{ ECC_ZOPEN_ORDER_PO : remains_open_as

  MDM_MATERIAL ||--o{ ENG_RPT_MATBOM_FLAT : parent_or_component
  ENG_RPT_MATBOM_FLAT ||--o{ PLAN_VW_SOBOM_EXPLOSION : drives_requirements

  ECC_ZSPM_SHORTAGES ||--o{ ECC_ZSPM_SHORTAGES_FEEDBACK : reviewed_by_spm
```
