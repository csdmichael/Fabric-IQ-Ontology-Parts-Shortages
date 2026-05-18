-- Fabric IQ: Core table structures for shortage analytics.
-- Keep all endpoints and connection values in config files.

CREATE SCHEMA IF NOT EXISTS ecc;
CREATE SCHEMA IF NOT EXISTS mdm;
CREATE SCHEMA IF NOT EXISTS cdm;
CREATE SCHEMA IF NOT EXISTS scm;
CREATE SCHEMA IF NOT EXISTS eng;
CREATE SCHEMA IF NOT EXISTS quality;
CREATE SCHEMA IF NOT EXISTS plan;
CREATE SCHEMA IF NOT EXISTS ontology;

CREATE TABLE IF NOT EXISTS ecc.afko (
  order_id STRING,
  plant STRING,
  material_id STRING,
  start_date DATE,
  finish_date DATE
);

CREATE TABLE IF NOT EXISTS ecc.afpo (
  order_id STRING,
  item_id STRING,
  material_id STRING,
  req_qty DOUBLE,
  uom STRING
);

CREATE TABLE IF NOT EXISTS ecc.aufk (
  order_id STRING,
  order_type STRING,
  planner_group STRING,
  status STRING,
  created_on DATE
);

CREATE TABLE IF NOT EXISTS ecc.jest (
  object_number STRING,
  status_code STRING,
  status_text STRING,
  is_inactive BOOLEAN,
  status_date DATE
);

CREATE TABLE IF NOT EXISTS ecc.eord (material_id STRING, supplier_id STRING, valid_from DATE, valid_to DATE, source_rank INT);
CREATE TABLE IF NOT EXISTS ecc.zmcmo_lifnr (supplier_id STRING, commodity_code STRING, managed_by STRING);
CREATE TABLE IF NOT EXISTS ecc.zspo_location (supplier_id STRING, location_code STRING, region STRING, country STRING);
CREATE TABLE IF NOT EXISTS ecc.t001w (plant STRING, plant_name STRING, region STRING, country STRING);
CREATE TABLE IF NOT EXISTS ecc.zmmfg_plant (plant STRING, business_unit STRING, manufacturing_group STRING);
CREATE TABLE IF NOT EXISTS ecc.zopen_order_com (order_id STRING, line_id STRING, commit_date DATE, commit_qty DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.zmmrr_peg (peg_id STRING, material_id STRING, demand_ref STRING, pegged_qty DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.vbuk (sales_doc STRING, overall_status STRING, delivery_status STRING, billing_status STRING);
CREATE TABLE IF NOT EXISTS ecc.vekp (handling_unit STRING, material_id STRING, qty DOUBLE, warehouse STRING);
CREATE TABLE IF NOT EXISTS ecc.ztms_hu (handling_unit STRING, shipment_id STRING, planned_departure TIMESTAMP, eta TIMESTAMP);

CREATE TABLE IF NOT EXISTS mdm.supplier (
  supplier_id STRING,
  supplier_name STRING,
  risk_tier STRING,
  preferred_flag BOOLEAN,
  lead_time_days INT
);

CREATE TABLE IF NOT EXISTS mdm.material (
  material_id STRING,
  material_desc STRING,
  commodity STRING,
  abc_class STRING,
  shelf_life_days INT
);

CREATE TABLE IF NOT EXISTS mdm.functional_location (
  location_id STRING,
  plant STRING,
  area_code STRING,
  work_center STRING
);

CREATE TABLE IF NOT EXISTS cdm.rpt_mast_snap (snapshot_date DATE, material_id STRING, plant STRING, available_qty DOUBLE, demand_qty DOUBLE);
CREATE TABLE IF NOT EXISTS cdm.rpt_ww_inventory_onhand_snapshot (snapshot_week STRING, material_id STRING, plant STRING, onhand_qty DOUBLE);
CREATE TABLE IF NOT EXISTS scm.rpt_purchase_orders (po_number STRING, line_id STRING, material_id STRING, supplier_id STRING, due_date DATE, qty DOUBLE, status STRING);
CREATE TABLE IF NOT EXISTS eng.rpt_matbom_flat (assembly_material STRING, component_material STRING, component_qty DOUBLE, effective_from DATE, effective_to DATE);
CREATE TABLE IF NOT EXISTS quality.rpt_nci_legacy (incident_id STRING, material_id STRING, supplier_id STRING, severity STRING, opened_on DATE, closed_on DATE);
CREATE TABLE IF NOT EXISTS quality.rpt_nce_legacy (event_id STRING, material_id STRING, defect_type STRING, event_date DATE, disposition STRING);
CREATE TABLE IF NOT EXISTS plan.vw_sobom_explosion (demand_id STRING, parent_material STRING, component_material STRING, required_qty DOUBLE, due_date DATE);

CREATE TABLE IF NOT EXISTS ecc.mard (material_id STRING, plant STRING, storage_location STRING, unrestricted_stock DOUBLE, blocked_stock DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.mdtb (planning_run_id STRING, material_id STRING, planned_qty DOUBLE, requirement_date DATE);
CREATE TABLE IF NOT EXISTS ecc.mdkp (planning_run_id STRING, run_date DATE, planner STRING, planning_scope STRING);
CREATE TABLE IF NOT EXISTS ecc.marc (material_id STRING, plant STRING, mrp_type STRING, lot_size STRING, safety_stock DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_head (scenario_id STRING, scenario_name STRING, created_on DATE, status STRING);
CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_item (scenario_id STRING, item_id STRING, material_id STRING, demand_qty DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_detl (scenario_id STRING, item_id STRING, operation_seq INT, workstation STRING, capacity_hours DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_pom (plan_id STRING, material_id STRING, target_qty DOUBLE, due_date DATE);
CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_product (product_id STRING, product_family STRING, release_status STRING, launch_date DATE);

CREATE TABLE IF NOT EXISTS ecc.zspm_shortages (
  shortage_id STRING,
  event_date DATE,
  material_id STRING,
  supplier_id STRING,
  plant STRING,
  shortage_probability DOUBLE,
  severity STRING,
  recommended_path STRING,
  is_shortage BOOLEAN
);

CREATE TABLE IF NOT EXISTS ecc.ekko (po_number STRING, po_type STRING, company_code STRING, created_on DATE, vendor_id STRING);
CREATE TABLE IF NOT EXISTS ecc.zopen_order_po (po_number STRING, line_id STRING, material_id STRING, open_qty DOUBLE, due_date DATE);
CREATE TABLE IF NOT EXISTS ecc.zsupp_code_mstr (supplier_code STRING, supplier_name STRING, region STRING, quality_tier STRING);
CREATE TABLE IF NOT EXISTS ecc.mbew (material_id STRING, valuation_area STRING, standard_price DOUBLE, moving_avg_price DOUBLE);
CREATE TABLE IF NOT EXISTS ecc.resb (reservation_number STRING, item_id STRING, material_id STRING, req_qty DOUBLE, req_date DATE);
CREATE TABLE IF NOT EXISTS ecc.vbap (sales_doc STRING, item_id STRING, material_id STRING, order_qty DOUBLE, request_date DATE);
CREATE TABLE IF NOT EXISTS ecc.zmmforecast (forecast_month STRING, material_id STRING, forecast_qty DOUBLE, version STRING);
CREATE TABLE IF NOT EXISTS ecc.b502 (condition_record STRING, material_id STRING, valid_from DATE, valid_to DATE, condition_value DOUBLE);
CREATE TABLE IF NOT EXISTS eng.zt_iplm_problem_report (report_id STRING, material_id STRING, issue_type STRING, opened_on DATE, closed_on DATE, impact_level STRING);
CREATE TABLE IF NOT EXISTS eng.zt_iplm_part_pr (pr_id STRING, material_id STRING, requested_qty DOUBLE, request_date DATE, approval_status STRING);

CREATE TABLE IF NOT EXISTS ecc.zspm_shortages_feedback (
  feedback_id STRING,
  shortage_id STRING,
  approved_path STRING,
  approved_by STRING,
  comments STRING,
  approved_at TIMESTAMP,
  outcome_status STRING
);

CREATE TABLE IF NOT EXISTS ontology.ontology_triples (
  triple_id STRING,
  subject STRING,
  predicate STRING,
  object STRING,
  object_type STRING,
  subject_prefix STRING,
  predicate_prefix STRING,
  object_prefix STRING,
  ontology_name STRING,
  loaded_at_utc TIMESTAMP
);
