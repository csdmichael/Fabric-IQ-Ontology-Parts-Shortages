# Data Model

## Source Schemas
- `ecc`
- `mdm`
- `scm`
- `eng`
- `quality`

## Required Tables
The following tables are included in the strict customer-contract creation script:

- `ecc.ekko`
- `ecc.marc`
- `ecc.mbew`
- `ecc.mdkp`
- `ecc.mdtb`
- `ecc.resb`
- `ecc.vbap`
- `ecc.zmmforecast`
- `ecc.zpp_lpr_mch_detl`
- `ecc.zpp_lpr_mch_head`
- `ecc.zpp_lpr_mch_item`
- `ecc.zpp_lpr_pom`
- `ecc.zpp_lpr_product`
- `ecc.zspm_shortages`
- `ecc.zsupp_code_mstr`
- `eng.zt_iplm_part_pr`
- `eng.zt_iplm_problem_report`
- `mdm.supplier`
- `quality.rpt_nci_legacy`
- `scm.rpt_purchase_orders`

## Feature Set for Prediction
- Demand and on-hand gap
- Lead-time volatility
- Supplier quality and logistics signals
- BOM explosion pressure
- Open purchase order slippage

## Label Definition
`is_shortage` is set to true where predicted probability and downstream outcomes indicate material shortage risk above operational threshold.

## Feedback Schema
Feedback is maintained through API stores and operational workflow telemetry rather than a dedicated OneLake feedback table in the strict 20-table customer contract.
