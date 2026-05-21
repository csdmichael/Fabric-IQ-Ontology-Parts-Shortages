-- Fabric IQ: Customer-contracted OneLake table structures (strict 20-table scope).

CREATE SCHEMA IF NOT EXISTS ecc;
CREATE SCHEMA IF NOT EXISTS eng;
CREATE SCHEMA IF NOT EXISTS mdm;
CREATE SCHEMA IF NOT EXISTS quality;
CREATE SCHEMA IF NOT EXISTS scm;

CREATE TABLE IF NOT EXISTS ecc.ekko (
  ebeln STRING
);

CREATE TABLE IF NOT EXISTS ecc.marc (
  matnr STRING,
  werks STRING,
  eisbe STRING,
  minbe STRING,
  mabst STRING,
  ekgrp STRING
);

CREATE TABLE IF NOT EXISTS ecc.mbew (
  matnr STRING,
  bwkey STRING,
  lbkum STRING
);

CREATE TABLE IF NOT EXISTS ecc.mdkp (
  dtart STRING,
  dtnum STRING,
  matnr STRING,
  plwrk STRING,
  dsdat STRING
);

CREATE TABLE IF NOT EXISTS ecc.mdtb (
  dtnum STRING,
  wrk02 STRING,
  mng01 STRING,
  dat01 STRING,
  dtpos STRING,
  plumi STRING,
  delnr STRING,
  delps STRING,
  delet STRING,
  umdat STRING,
  delkz STRING,
  baart STRING
);

CREATE TABLE IF NOT EXISTS ecc.resb (
  matnr STRING,
  aufnr STRING,
  plnum STRING,
  rsnum STRING,
  rspos STRING,
  lgort STRING,
  bdart STRING,
  wempf STRING
);

CREATE TABLE IF NOT EXISTS ecc.vbap (
  pstyv STRING,
  vbeln STRING,
  posnr STRING
);

CREATE TABLE IF NOT EXISTS ecc.zmmforecast (
  matnr STRING,
  werks STRING,
  cons STRING,
  eisbe STRING
);

CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_detl (
  inactive STRING,
  knum STRING,
  milestone STRING,
  milestone_date STRING
);

CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_head (
  knum STRING,
  fcid STRING,
  vbeln_vauf STRING,
  configtype STRING
);

CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_mch_item (
  knum STRING,
  parentknum STRING,
  ben STRING,
  pom STRING,
  product STRING,
  vbelp STRING,
  serialnum STRING,
  ship_compl STRING,
  zposition STRING,
  inactive STRING
);

CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_pom (
  pom STRING,
  description STRING
);

CREATE TABLE IF NOT EXISTS ecc.zpp_lpr_product (
  product STRING
);

CREATE TABLE IF NOT EXISTS ecc.zspm_shortages (
  zshortno STRING,
  zmgrcd STRING,
  ekgrp STRING,
  eknam STRING,
  invoh_flag STRING,
  mrbqoh STRING,
  fcid STRING,
  sernr STRING,
  matnr STRING,
  maktx STRING,
  name1 STRING,
  plifz STRING,
  shrt_qty STRING,
  zsoft STRING,
  zhtfg STRING,
  ebeln STRING,
  ebelp STRING,
  etenr STRING,
  poqty STRING,
  short_notes STRING,
  sbm_comments STRING,
  zneed_dt STRING,
  zmudt STRING,
  eindt STRING,
  zsupway STRING,
  gap STRING,
  zdone_cd STRING,
  supkz STRING,
  mfg_cmmt_dt STRING,
  werks STRING,
  majmod_dsnam STRING,
  customer STRING,
  zerfg STRING,
  vbeln STRING,
  ztype STRING,
  lifnr STRING,
  posnr STRING,
  vornr STRING,
  tsd STRING,
  sobsl STRING,
  delkz STRING,
  delnr STRING,
  delps STRING,
  shortdate STRING,
  pmatnr STRING,
  majmod STRING,
  majmod_code STRING,
  sup_qty STRING,
  menge STRING,
  seqrel STRING,
  knum STRING
);

CREATE TABLE IF NOT EXISTS ecc.zsupp_code_mstr (
  zcode STRING,
  zdesc STRING
);

CREATE TABLE IF NOT EXISTS eng.zt_iplm_part_pr (
  part_name STRING,
  pr_name STRING
);

CREATE TABLE IF NOT EXISTS eng.zt_iplm_problem_report (
  name STRING,
  state STRING,
  priority STRING,
  reason STRING
);

CREATE TABLE IF NOT EXISTS mdm.supplier (
  supplier_code STRING,
  supplier_business_mgr_text STRING,
  sqad_grp_lead_text STRING,
  commodity_head_text STRING,
  commodity_sub_head_text STRING,
  scm_lead_text STRING,
  strat_commodity_mgr_text STRING,
  supplier_engnr_text STRING
);

CREATE TABLE IF NOT EXISTS quality.rpt_nci_legacy (
  iqms_id STRING,
  part_number STRING,
  date_opened STRING,
  is_closed STRING
);

CREATE TABLE IF NOT EXISTS scm.rpt_purchase_orders (
  po_number STRING,
  po_line STRING,
  po_final_create_date STRING,
  po_line_creation_date STRING,
  buyer_group STRING,
  buyer_group_name STRING,
  loekz STRING,
  open_qty STRING
);
