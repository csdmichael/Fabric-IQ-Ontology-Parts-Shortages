# Data Model

## Source Schemas
- `ecc`
- `mdm`
- `cdm`
- `scm`
- `eng`
- `quality`
- `plan`

## Required Tables
The following tables are included in the table creation script:

- `ecc.afko`
- `ecc.afpo`
- `ecc.aufk`
- `ecc.jest`
- `ecc.eord`
- `ecc.zmcmo_lifnr`
- `ecc.zspo_location`
- `ecc.t001w`
- `ecc.zmmfg_plant`
- `ecc.zopen_order_com`
- `ecc.zmmrr_peg`
- `ecc.vbuk`
- `ecc.vekp`
- `ecc.ztms_hu`
- `mdm.supplier`
- `mdm.material`
- `mdm.functional_location`
- `cdm.rpt_mast_snap`
- `cdm.rpt_ww_inventory_onhand_snapshot`
- `scm.rpt_purchase_orders`
- `eng.rpt_matbom_flat`
- `quality.rpt_nci_legacy`
- `quality.rpt_nce_legacy`
- `plan.vw_sobom_explosion`
- `ecc.mard`
- `ecc.mdtb`
- `ecc.mdkp`
- `ecc.marc`
- `ecc.zpp_lpr_mch_head`
- `ecc.zpp_lpr_mch_item`
- `ecc.zpp_lpr_mch_detl`
- `ecc.zpp_lpr_pom`
- `ecc.zpp_lpr_product`
- `ecc.zspm_shortages`
- `ecc.ekko`
- `ecc.zopen_order_po`
- `ecc.zsupp_code_mstr`
- `ecc.mbew`
- `ecc.resb`
- `ecc.vbap`
- `ecc.zmmforecast`
- `ecc.b502`
- `eng.zt_iplm_problem_report`
- `eng.zt_iplm_part_pr`

## Feature Set for Prediction
- Demand and on-hand gap
- Lead-time volatility
- Supplier quality and logistics signals
- BOM explosion pressure
- Open purchase order slippage

## Label Definition
`is_shortage` is set to true where predicted probability and downstream outcomes indicate material shortage risk above operational threshold.

## Feedback Schema
`ecc.zspm_shortages_feedback`
- `feedback_id`
- `shortage_id`
- `approved_path`
- `approved_by`
- `comments`
- `approved_at`
- `outcome_status`
