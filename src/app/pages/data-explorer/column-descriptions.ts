/**
 * Column-level descriptions for the OneLake tables surfaced by the
 * Admin > Data Explorer page. Used to render hover tooltips on every
 * column header so customers can understand each field without having
 * to consult SAP documentation.
 *
 * The registry is keyed first by the *logical* table name (matching
 * EXPLORER_TABS in data-explorer.page.ts), then by the physical column
 * name returned by the OneLake SQL endpoint.
 *
 * Common SAP technical-name fallbacks live in COMMON_SAP_COLUMNS and
 * are consulted whenever a column is not declared on a specific table.
 */

export type ColumnDescriptionMap = Readonly<Record<string, string>>;

/**
 * Per-table column descriptions. Tables not listed here fall back to
 * COMMON_SAP_COLUMNS, then to a generic placeholder.
 */
export const COLUMN_DESCRIPTIONS: Readonly<Record<string, ColumnDescriptionMap>> = {
  /* ----------------------------- Shortages ----------------------------- */
  'ecc.zspm_shortages': {
    zshortno: 'Shortage number — unique identifier for this shortage record (e.g. SHRT-2026-0001).',
    zmgrcd: 'Manager / owner code responsible for resolving this shortage.',
    ekgrp: 'SAP purchasing group (EKGRP) — the buyer team that owns the material.',
    eknam: 'Display name of the purchasing group (EKNAM).',
    invoh_flag: 'Inventory-on-hand flag (Y/N) — whether usable stock is currently available.',
    mrbqoh: 'Material Review Board quantity on hand — stock held in MRB pending disposition.',
    fcid: 'Forecast / configuration id linking back to the production plan.',
    sernr: 'Serial number of the affected unit or assembly.',
    matnr: 'SAP material number (MATNR) — the part that is short.',
    maktx: 'Material description (MAKTX) — short text for the part.',
    name1: 'Supplier name (NAME1) — vendor of record for this part.',
    plifz: 'Planned delivery time in days (PLIFZ).',
    shrt_qty: 'Shortage quantity — units needed but not currently available.',
    zsoft: 'Soft (S) vs Hard (H) shortage indicator. Hard shortages stop production.',
    zhtfg: 'Hot-flag (Y/N) — emergency expedite required.',
    ebeln: 'SAP Purchasing Document number (EBELN) — the PO covering this part.',
    ebelp: 'PO line item number (EBELP) inside the EBELN document.',
    etenr: 'Schedule line number (ETENR) for the PO line.',
    poqty: 'Open PO quantity — units still expected on this PO line.',
    short_notes: 'Free-text notes captured by the buyer about this shortage.',
    sbm_comments: 'Supplier Base Management commentary captured during status reviews.',
    zneed_dt: 'Need date (YYYYMMDD) — when production needs the part.',
    zmudt: 'Last-modified date (YYYYMMDD) on the shortage record.',
    eindt: 'Expected delivery date (EINDT) from the supplier.',
    zsupway: 'Supply path — DIRECT, EXPEDITE, ALTERNATE, etc.',
    gap: 'Gap quantity — short_qty minus on-hand and in-transit.',
    zdone_cd: 'Completion code — populated when the shortage is closed.',
    supkz: 'Supplier code / vendor classification tag.',
    mfg_cmmt_dt: 'Manufacturing commitment date — when supplier promised to ship.',
    werks: 'Plant key (WERKS) — the receiving plant for this material.',
    majmod_dsnam: 'Major modification display name — programme / product line.',
    customer: 'End customer impacted by this shortage.',
    zerfg: 'ERFG flag — engineering release indicator.',
    vbeln: 'Sales document number (VBELN) — sales order linked to this shortage.',
    ztype: 'Shortage severity classification (RED / YELLOW / GREEN).',
    lifnr: 'SAP supplier code (LIFNR) — vendor account number.',
    posnr: 'Sales document item number (POSNR).',
    vornr: 'Operation / routing number (VORNR) in the production order.',
    tsd: 'Target ship date (YYYYMMDD).',
    sobsl: 'Special procurement key (SOBSL).',
    delkz: 'MRP element indicator (DELKZ) — BB stock, BE purchase order, ZU receipts, AB issues.',
    delnr: 'Reference document number (DELNR) for the MRP element.',
    delps: 'Reference document item (DELPS).',
    shortdate: 'Date the shortage was first flagged.',
    pmatnr: 'Pricing-reference material (PMATNR) for cost rollup.',
    majmod: 'Major modification flag.',
    majmod_code: 'Major modification code.',
    sup_qty: 'Quantity already supplied / received so far.',
    menge: 'Quantity field (MENGE) — generic unit quantity.',
    seqrel: 'Sequence release indicator.',
    knum: 'Machine configuration number (custom KNUM) — links to ZPP_LPR_MCH_HEAD.'
  },

  /* --------------------------- Procurement reports --------------------------- */
  'scm.rpt_purchase_orders': {
    po_number: 'Purchase order number (equivalent to SAP EBELN).',
    po_line: 'Line item number on the PO.',
    po_final_create_date: 'Date the PO was finally released.',
    po_line_creation_date: 'Date the specific line was added to the PO.',
    buyer_group: 'Purchasing group code (EKGRP).',
    buyer_group_name: 'Friendly name of the purchasing group.',
    loekz: 'Deletion indicator (X = line deleted in SAP).',
    open_qty: 'Quantity still open / not yet received against the PO line.'
  },

  /* --------------------------- Quality reports --------------------------- */
  'quality.rpt_nci_legacy': {
    iqms_id: 'IQMS / quality system identifier for the non-conformance issue.',
    part_number: 'Part / material number associated with the NCI.',
    date_opened: 'Date the NCI was raised.',
    is_closed: 'Closure flag (Y/N) — whether disposition is complete.'
  },

  /* ----------------------------- SAP ECC core ----------------------------- */
  'ecc.ekko': {
    ebeln: 'Purchasing document number (EBELN) — the PO header key.'
  },

  'ecc.marc': {
    matnr: 'Material number (MATNR).',
    werks: 'Plant key (WERKS).',
    eisbe: 'Safety stock quantity (EISBE).',
    minbe: 'Reorder point quantity (MINBE).',
    mabst: 'Maximum stock level (MABST).',
    ekgrp: 'Purchasing group (EKGRP).'
  },

  'ecc.mbew': {
    matnr: 'Material number (MATNR).',
    bwkey: 'Valuation area (BWKEY) — typically the plant.',
    lbkum: 'Total valuated stock quantity (LBKUM).'
  },

  'ecc.zmmforecast': {
    matnr: 'Material number (MATNR).',
    werks: 'Plant key (WERKS).',
    cons: 'Forecast consumption / demand rate.',
    eisbe: 'Safety stock target used for forecasting.'
  },

  /* --------------------------- MRP & reservations --------------------------- */
  'ecc.mdkp': {
    dtart: 'MRP planning file entry type (DTART).',
    dtnum: 'MRP run identifier (DTNUM) — joins to MDTB line items.',
    matnr: 'Material number (MATNR) the run was scoped to.',
    plwrk: 'Planning plant (PLWRK).',
    dsdat: 'Date of last MRP run (DSDAT).'
  },

  'ecc.mdtb': {
    dtnum: 'MRP run identifier (DTNUM) joining back to MDKP.',
    wrk02: 'Issuing plant (WRK02).',
    mng01: 'Quantity for this MRP element (MNG01).',
    dat01: 'Date of this MRP element (DAT01).',
    dtpos: 'Position of this element inside the MRP run (DTPOS).',
    plumi: 'Plus / minus sign for the quantity (PLUMI).',
    delnr: 'Reference document number (DELNR).',
    delps: 'Reference document item (DELPS).',
    delet: 'Reference schedule line (DELET).',
    umdat: 'Conversion / posting date (UMDAT).',
    delkz: 'MRP element indicator — BE PO, BA PReq, BB stock, ZU receipts, AB issues.',
    baart: 'Order type for the planned / production order (BAART).'
  },

  'ecc.resb': {
    matnr: 'Reserved material number (MATNR).',
    aufnr: 'Production order number (AUFNR).',
    plnum: 'Planned order number (PLNUM).',
    rsnum: 'Reservation number (RSNUM).',
    rspos: 'Reservation item number (RSPOS).',
    lgort: 'Storage location (LGORT).',
    bdart: 'Reservation type (BDART) — dependent vs manual.',
    wempf: 'Goods recipient (WEMPF).'
  },

  'ecc.vbap': {
    pstyv: 'Sales document item category (PSTYV).',
    vbeln: 'Sales document number (VBELN).',
    posnr: 'Sales document item number (POSNR).'
  },

  /* --------------------------- Production planning --------------------------- */
  'ecc.zpp_lpr_mch_head': {
    knum: 'Machine configuration number (KNUM) — production header key.',
    fcid: 'Forecast / configuration id (FCID).',
    vbeln_vauf: 'Originating sales document (VBELN_VAUF).',
    configtype: 'Configuration type (e.g. TOOL_BUILD, SPARE).'
  },

  'ecc.zpp_lpr_mch_item': {
    knum: 'Machine configuration number (KNUM) — joins back to the header.',
    parentknum: 'Parent KNUM for tree / BOM hierarchy.',
    ben: 'Benefit / item identifier inside the configuration.',
    pom: 'Production order material code (POM) — lookup into ZPP_LPR_POM.',
    product: 'Product identifier — lookup into ZPP_LPR_PRODUCT.',
    vbelp: 'Sales document item link (VBELP).',
    serialnum: 'Serial number for the configured unit.',
    ship_compl: 'Ship-complete flag — must this item ship with the rest of the order.',
    zposition: 'Position number inside the configuration.',
    inactive: 'Inactive flag — X = removed from active configuration.'
  },

  'ecc.zpp_lpr_mch_detl': {
    inactive: 'Inactive flag — X = milestone removed from active plan.',
    knum: 'Machine configuration number (KNUM) — joins to the header.',
    milestone: 'Milestone identifier.',
    milestone_date: 'Date / target for this milestone.'
  },

  'ecc.zpp_lpr_product': {
    product: 'Product identifier — primary key for product rollup lookup.'
  },

  'ecc.zpp_lpr_pom': {
    pom: 'Production order material code — primary key for POM lookup.',
    description: 'Free-text description of the POM entry.'
  },

  /* ----------------------------- Master data ----------------------------- */
  'mdm.supplier': {
    supplier_code: 'Supplier code (matches SAP LIFNR).',
    supplier_business_mgr_text: 'Supplier business manager — primary commercial contact.',
    sqad_grp_lead_text: 'Supplier Quality Assurance / Development lead.',
    commodity_head_text: 'Commodity head responsible for the supplier category.',
    commodity_sub_head_text: 'Commodity sub-head — specialised sub-category owner.',
    scm_lead_text: 'Supply Chain Management lead for this supplier.',
    strat_commodity_mgr_text: 'Strategic commodity manager.',
    supplier_engnr_text: 'Supplier engineering contact for technical issues.'
  },

  'ecc.zsupp_code_mstr': {
    zcode: 'Supplier action / classification code (custom Z-code).',
    zdesc: 'Description of the Z-code.'
  },

  /* ----------------------------- Engineering ----------------------------- */
  'eng.zt_iplm_part_pr': {
    part_name: 'Engineering part name / number.',
    pr_name: 'Problem report name — joins to ZT_IPLM_PROBLEM_REPORT.name.'
  },

  'eng.zt_iplm_problem_report': {
    name: 'Problem report identifier (primary key).',
    state: 'Lifecycle state — Open, Investigating, Closed, etc.',
    priority: 'Priority rating — P1 (critical) through P4.',
    reason: 'Reason / root-cause classification.'
  },

  /* ----------------------------- ML outputs ----------------------------- */
  'ml.pred_shortage_insights': {
    part_number: 'Part / material number.',
    plant: 'Plant identifier (WERKS).',
    shortage_id: 'Source shortage id (matches zspm_shortages.zshortno).',
    risk_score: 'Composite risk score 0–1 for this shortage (higher = riskier).',
    supplier_health_score: 'Supplier-health component of the risk score.',
    quality_risk_score: 'Quality / NCI component of the risk score.',
    logistics_risk_score: 'Logistics / on-time-delivery component.',
    recommended_path: 'Recommended remediation path — A (expedite), B (alternate), C (substitute), D (escalate).',
    expected_impact_usd: 'Estimated cost impact of inaction in USD.',
    scored_at: 'Timestamp the score was produced.',
    model_version_id: 'Version id of the model that produced this row.'
  },

  'ml.pred_shortage_risk': {
    part_number: 'Part / material number.',
    plant: 'Plant identifier.',
    supplier_id: 'Supplier code (LIFNR) that owns the at-risk PO.',
    shortage_id: 'Source shortage id.',
    risk_score: 'Risk score 0–1 (higher = riskier).',
    risk_band: 'Discrete risk band — LOW / MEDIUM / HIGH / CRITICAL.',
    days_until_need: 'Days remaining until zneed_dt.',
    gap_qty: 'Quantity gap between need and on-hand + in-transit.',
    scored_at: 'Timestamp the score was produced.',
    model_version_id: 'Model version id.'
  },

  'ml.pred_action_recommendation': {
    part_number: 'Part / material number.',
    plant: 'Plant identifier.',
    shortage_id: 'Source shortage id.',
    recommended_path: 'Recommended path code (A/B/C/D).',
    expected_impact_usd: 'Expected USD impact for taking the recommended action.',
    rationale: 'Human-readable rationale generated by the recommender.',
    scored_at: 'Timestamp the recommendation was produced.',
    model_version_id: 'Model version id.'
  },

  'ml.pred_demand_forecast': {
    part_number: 'Part / material number.',
    plant: 'Plant identifier.',
    forecast_week_starting: 'Monday of the forecast week (ISO date).',
    forecast_horizon_weeks: 'How many weeks ahead the forecast looks (1..N).',
    forecast_qty: 'Point estimate of expected demand (units).',
    forecast_low: 'Lower bound of the forecast confidence interval.',
    forecast_high: 'Upper bound of the forecast confidence interval.',
    scored_at: 'Timestamp the forecast was produced.',
    model_version_id: 'Model version id.'
  },

  'ml.ml_model_registry': {
    model_version_id: 'Unique version id for this trained model.',
    task: 'Task the model addresses — risk, recommendation, forecast.',
    model_id: 'Family identifier (e.g. lgbm_spark for the primary distributed LightGBM model).',
    algorithm: 'Algorithm class string written by the 01-03 design notebooks under fabric/notebooks/ (e.g. LightGBMClassifier(Spark), LightGBMClassifier(Spark,multiclass), LightGBMRegressor(Spark), GBTClassifier(SparkML), RandomForestClassifier(SparkML), LogisticRegression(SparkML)).',,
    hyperparams_json: 'Serialized hyperparameter set used for training.',
    ensemble_weight: 'Weight in the live ensemble (0–1).',
    artifact_path: 'OneLake / blob path of the serialized model artifact.',
    trained_rows: 'Number of training rows used.',
    config_version: 'Config-table version snapshot used during training.',
    metrics_json: 'Compact JSON snapshot of headline metrics.',
    status: 'Lifecycle status — staged, active, deprecated.',
    parent_version_id: 'Previous version id this model was derived from.',
    notes: 'Free-text notes captured at registration.'
  },

  'ml.ml_feature_importance': {
    model_version_id: 'Model version this importance row belongs to.',
    task: 'Task (risk / recommendation / forecast).',
    model_id: 'Model family identifier.',
    feature_name: 'Feature name as seen by the model.',
    importance_score: 'Importance score (algorithm-specific units).',
    rank: 'Rank position when sorted by importance.'
  },

  'ml.ml_coefficient_matrix': {
    model_version_id: 'Model version this coefficient belongs to.',
    task: 'Task.',
    model_id: 'Model family identifier.',
    feature_name: 'Feature name.',
    target_class: 'Target class for multi-class models.',
    coefficient_value: 'Coefficient / weight assigned to this feature.'
  },

  'ml.ml_selected_features': {
    model_version_id: 'Model version this selection belongs to.',
    task: 'Task.',
    feature_name: 'Candidate feature name.',
    retained: 'Y/N — whether the feature survived selection.',
    reason: 'Reason for retention or rejection.'
  },

  'ml.ml_training_metrics': {
    model_version_id: 'Model version evaluated.',
    task: 'Task.',
    model_id: 'Model family identifier.',
    metric_name: 'Metric name — F1, precision, recall, MAE, etc.',
    observed_value: 'Observed metric value on the split.',
    target_value: 'Target / acceptance threshold for the metric.',
    split: 'Data split — train, validation, holdout.'
  },

  'ml.ml_performance': {
    model_version_id: 'Model version monitored.',
    task: 'Task.',
    evaluation_date: 'Date of the evaluation window.',
    metric_name: 'Live metric being tracked.',
    value: 'Observed value.',
    sample_size: 'Number of predictions in the evaluation window.'
  },

  'ml.ml_efficiency': {
    model_version_id: 'Model version monitored.',
    task: 'Task.',
    evaluation_date: 'Date of the efficiency snapshot.',
    latency_p50_ms: 'Median (P50) inference latency in milliseconds.',
    latency_p95_ms: '95th-percentile inference latency in milliseconds.',
    throughput_rps: 'Predictions served per second.',
    prediction_count: 'Total predictions served in the window.'
  },

  /* --------------------------- ML configuration --------------------------- */
  'mlcfg.ml_config_action_paths': {
    severity: 'Severity bucket the playbook entry applies to.',
    path_code: 'Action path code — A / B / C / D.',
    path_label: 'Human-readable path label (e.g. Expedite).',
    expected_impact_usd: 'Expected USD impact of taking this path.',
    is_active: 'Y/N — whether the playbook entry is in force.',
    notes: 'Free-text notes.',
    config_version: 'Config snapshot version.',
    updated_by: 'User that last updated this row.'
  },

  'mlcfg.ml_config_feature_engineering': {
    task: 'Task that the feature applies to.',
    feature_name: 'Feature name.',
    source_table: 'Source OneLake table the feature is derived from.',
    transform_expr: 'Transform / SQL expression used to build the feature.',
    include_in_model: 'Y/N — whether to include in training.',
    fill_default: 'Default value to fill when source is null.',
    is_active: 'Y/N — whether the row is active.',
    notes: 'Free-text notes.',
    config_version: 'Config snapshot version.',
    updated_by: 'User that last updated this row.'
  },

  'mlcfg.ml_config_model_selection': {
    task: 'Task name (risk, recommendation, forecast).',
    model_id: 'Model family identifier.',
    is_active: 'Y/N — whether this model is selected for serving.',
    notes: 'Free-text notes.',
    config_version: 'Config snapshot version.',
    updated_by: 'User that last updated this row.'
  },

  'mlcfg.ml_config_training_params': {
    task: 'Task.',
    model_id: 'Model family identifier.',
    param_name: 'Hyperparameter name.',
    param_value: 'Hyperparameter value (string).',
    is_active: 'Y/N — whether the param is active.',
    notes: 'Free-text notes.',
    config_version: 'Config snapshot version.',
    updated_by: 'User that last updated this row.'
  }
};

/**
 * Common SAP column names — used as a fallback when the per-table
 * registry does not declare a description for a column. This keeps
 * coverage broad for SAP technical fields without having to repeat
 * them on every table.
 */
const COMMON_SAP_COLUMNS: ColumnDescriptionMap = {
  matnr: 'SAP material number (MATNR).',
  maktx: 'Material short description (MAKTX).',
  werks: 'Plant key (WERKS).',
  lifnr: 'Supplier (vendor) account number (LIFNR).',
  name1: 'Supplier / partner name (NAME1).',
  ebeln: 'Purchasing document number (EBELN).',
  ebelp: 'Purchasing document item (EBELP).',
  etenr: 'Schedule line number (ETENR).',
  vbeln: 'Sales document number (VBELN).',
  posnr: 'Sales document item (POSNR).',
  ekgrp: 'Purchasing group (EKGRP).',
  bwkey: 'Valuation area (BWKEY).',
  aufnr: 'Production / process order (AUFNR).',
  plnum: 'Planned order number (PLNUM).',
  rsnum: 'Reservation number (RSNUM).',
  rspos: 'Reservation item (RSPOS).',
  lgort: 'Storage location (LGORT).',
  eindt: 'Delivery date (EINDT).',
  pmatnr: 'Pricing-reference material (PMATNR).',
  delkz: 'MRP element indicator (DELKZ).',
  baart: 'Order type (BAART).',
  bdart: 'Reservation / demand type (BDART).',
  scored_at: 'Timestamp the row was produced by the ML pipeline.',
  model_version_id: 'Identifier of the ML model version that produced this row.',
  config_version: 'Config snapshot version that was in effect.',
  updated_by: 'User that last updated this row.',
  is_active: 'Y/N — whether the row is currently active.',
  notes: 'Free-text notes.'
};

/**
 * Resolve a tooltip description for a (tableName, columnName) pair.
 *
 * Lookup order:
 *   1. Per-table override in COLUMN_DESCRIPTIONS
 *   2. Common SAP / pipeline fallback in COMMON_SAP_COLUMNS
 *   3. Generic placeholder
 */
export function getColumnDescription(tableName: string, column: string): string {
  const key = (column || '').toLowerCase();
  const perTable = COLUMN_DESCRIPTIONS[tableName];
  if (perTable && perTable[key]) {
    return perTable[key];
  }
  if (COMMON_SAP_COLUMNS[key]) {
    return COMMON_SAP_COLUMNS[key];
  }
  return `Column "${column}" — no description available yet.`;
}
